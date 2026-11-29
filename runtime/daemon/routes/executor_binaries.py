"""Machine-local executor binary-path registry routes (THR-085).

Bearer-authenticated routes for reading, setting, and validating per-kind
executor binary paths. These are the WRITE surface of the machine-local
registry — a human operator (or setup tool) uses them to tell the daemon
where each executor CLI binary lives on THIS host.

Distinct from ``routes/executors.py`` (THR-052 profile registry — loopback
+ scoped-token for CLI self-registration). This router uses standard bearer
auth like other /api/v1 routes.
"""

from __future__ import annotations

from runtime.org_secrets.content import admit_attached

import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from runtime.daemon.auth import require_token
from runtime.orchestrator.executor_binary_registry import (
    RegistryIsolationError,
    RemoveBinaryResult,
    get_binary,
    is_binary_valid,
    load_registry,
    remove_binary,
    remove_binary_conditional,
    set_binary,
    validate_binary,
)

router = APIRouter(dependencies=[require_token()])

# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class BinaryRegistryEntry(BaseModel):
    """A single executor kind's entry in the registry."""
    kind: str = Field(..., description="Executor kind name, e.g. 'claude'")
    path: str | None = Field(
        None, description="Absolute path to the binary, or None if not registered"
    )
    valid: bool = Field(
        False,
        description="True when the stored path exists and is executable",
    )


class BinaryRegistryList(BaseModel):
    """Full machine-local registry listing."""
    entries: list[BinaryRegistryEntry]


class RegisterBinaryRequest(BaseModel):
    """Request to register or update a binary path for an executor kind."""
    kind: str = Field(..., min_length=1, description="Executor kind, e.g. 'claude'")
    path: str = Field(..., min_length=1, description="Absolute path to the binary")


class RegisterBinaryResponse(BaseModel):
    """Response after successfully registering a binary path."""
    kind: str
    path: str
    valid: bool


class ValidateBinaryRequest(BaseModel):
    """Request to validate a binary path without storing it."""
    path: str = Field(..., min_length=1, description="Absolute path to check")


class ValidateBinaryResponse(BaseModel):
    """Response after path validation."""
    path: str
    valid: bool
    error: str | None = Field(None, description="Error message if invalid")


# ---------------------------------------------------------------------------
# GET /api/v1/executor-binaries — list the registry
# ---------------------------------------------------------------------------


@router.get("/executor-binaries", response_model=BinaryRegistryList)
def list_binaries() -> BinaryRegistryList:
    """List all executor kinds with their stored binary paths and current validity.

    Returns every kind that has a stored path. Kinds never registered are not
    listed (the client can infer these from the absence of an entry + the known
    set of built-in kinds: claude, codex, opencode, pi).
    """
    registry = load_registry()
    entries: list[BinaryRegistryEntry] = []
    for kind in sorted(registry.keys()):
        path = registry[kind]
        entries.append(
            BinaryRegistryEntry(
                kind=kind,
                path=path,
                valid=is_binary_valid(path),
            )
        )
    return BinaryRegistryList(entries=entries)


# ---------------------------------------------------------------------------
# POST /api/v1/executor-binaries/register — set a binary path
# ---------------------------------------------------------------------------


@router.post(
    "/executor-binaries/register",
    response_model=RegisterBinaryResponse,
    status_code=status.HTTP_200_OK,
    responses={
        403: {
            "description": "Refused: the daemon's default registry is the "
            "production registry and the daemon was launched by a test "
            "harness (THR-204 issue 3). Set HAPPYRANCH_DAEMON_HOME to an "
            "isolated temporary daemon home."
        }
    },
)
def register_binary(body: RegisterBinaryRequest, request: Request) -> RegisterBinaryResponse:
    """Register or update the absolute binary path for an executor kind.

    Validates BEFORE storing:
    - Path must be absolute
    - Path must point to an existing file
    - File must be executable

    On success, the path is written to the machine-local registry and takes
    effect immediately for the next spawn.

    Fails closed with 403 (THR-204 issue 3): when this daemon was itself
    launched by a test harness (inherited pytest marker) and its default
    registry IS the production registry, the write is refused BEFORE any
    mkdir/.tmp/write surface — a test/repro can never mutate production
    registry state through the daemon route.
    """
    admit_attached(request.app.state.daemon, body.path)
    try:
        validated_path = validate_binary(body.path)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )

    try:
        set_binary(body.kind, validated_path)
    except RegistryIsolationError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        )
    return RegisterBinaryResponse(
        kind=body.kind,
        path=validated_path,
        valid=True,
    )


# ---------------------------------------------------------------------------
# POST /api/v1/executor-binaries/validate — check a path without storing
# ---------------------------------------------------------------------------


@router.post(
    "/executor-binaries/validate",
    response_model=ValidateBinaryResponse,
)
def validate_path(body: ValidateBinaryRequest) -> ValidateBinaryResponse:
    """Validate that a path is absolute, exists, and is executable.

    Does NOT store anything — pure validation for pre-commit UI checks.

    THR-107: returns the supplied path (not a resolved canonical target)
    so the UI can display the exact path the operator typed before registering.
    """
    try:
        validated_path = validate_binary(body.path)
        return ValidateBinaryResponse(path=validated_path, valid=True, error=None)
    except ValueError as exc:
        return ValidateBinaryResponse(
            path=body.path, valid=False, error=str(exc)
        )


# ---------------------------------------------------------------------------
# Response models for delete
# ---------------------------------------------------------------------------


class RemoveBinaryRequest(BaseModel):
    """Request to conditionally remove a binary path from the registry.

    Both ``expected_name`` and ``expected_path`` must match exactly for
    the removal to succeed — this prevents race-condition deletion of a
    concurrently-updated record and guards against path-confusion attacks.
    """
    expected_name: str = Field(..., min_length=1, description="Must equal the URL kind exactly")
    expected_path: str = Field(..., min_length=1, description="Must equal the stored path exactly")


class RemoveBinaryResponse(BaseModel):
    """Response after removing a binary path from the registry."""
    kind: str
    removed: bool


# ---------------------------------------------------------------------------
# DELETE /api/v1/executor-binaries/{kind} — conditionally remove a binary path
# ---------------------------------------------------------------------------


@router.delete(
    "/executor-binaries/{kind}",
    response_model=RemoveBinaryResponse,
    responses={
        200: {"description": "Binary path successfully removed."},
        403: {
            "description": "Refused: the daemon's default registry is the "
            "production registry and the daemon was launched by a test "
            "harness (THR-204 issue 3)."
        },
        404: {"description": "Executor kind not found in the binary registry."},
        409: {"description": "Stored path does not match expected_path (concurrent update)."},
        422: {"description": "Validation error — expected_name mismatch, built-in kind, or other rule violation."},
    },
)
def delete_binary(kind: str, body: RemoveBinaryRequest) -> RemoveBinaryResponse:
    """Atomically remove a stored binary path from the machine-local registry.

    Guards:
    - ``expected_name`` must equal ``kind`` exactly (case-sensitive); a
      mismatch returns 422.
    - ``expected_path`` must equal the registry's currently-stored path
      exactly; a mismatch returns 409 (stale-target / race protection).
    - Built-in kind names (claude, codex, opencode, pi) are blocked from
      deletion — only custom/test kinds may be removed.
    - The load-compare-delete-write cycle is guarded by a registry lock
      so a concurrent writer cannot replace the record between the check
      and the removal.

    Returns ``{kind, removed: true}`` on success, 404 if not found,
    409 on expected-path mismatch, 422 on built-in or name mismatch.
    """
    from fastapi import HTTPException, status as http_status

    # Guard 1: expected_name must equal kind exactly
    if body.expected_name != kind:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"expected_name {body.expected_name!r} does not match URL kind {kind!r}.",
        )

    # Guard 2: built-in kinds are blocked
    BUILTIN_KINDS = {"claude", "codex", "opencode", "pi"}
    if kind.lower() in BUILTIN_KINDS:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Cannot remove built-in executor kind {kind!r}.",
        )

    # Guard 3 + 4: atomically check stored path matches expected_path AND remove.
    # The result is derived entirely from the lock-guarded critical section —
    # no re-read afterward to classify a race.
    try:
        result: RemoveBinaryResult = remove_binary_conditional(kind, body.expected_path)
    except RegistryIsolationError as exc:
        # THR-204 issue 3: a test-launched daemon must fail closed BEFORE any
        # write surface (registry bytes unchanged).
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        )
    if result.removed:
        return RemoveBinaryResponse(kind=kind, removed=True)

    # Classify failure from the atomically observed state.
    if result.stored_value is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail=f"Executor kind {kind!r} is not in the binary registry.",
        )

    # Stored path exists but differs from expected_path → conflict
    raise HTTPException(
        status_code=http_status.HTTP_409_CONFLICT,
        detail=(
            f"Stored path for {kind!r} ({result.stored_value!r}) does not match "
            f"expected_path ({body.expected_path!r}). "
            f"The record may have been updated concurrently — refresh and retry."
        ),
    )
