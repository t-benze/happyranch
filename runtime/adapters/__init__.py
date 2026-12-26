"""Private first-party adapter catalog (THR-107 Phase 1 / D2, D8).

This is a **compatibility-only** private implementation detail — NOT a
runtime-writable manifest and NOT a custom-adapter execution or plugin-loader
mechanism. The catalog maps the four built-in executor profile names to their
corresponding first-party adapter classes and profile metadata.

Custom profiles are explicitly excluded — this catalog is solely for the four
built-ins: Claude, Codex, OpenCode, and Pi.

**D2:** The adapter-class catalog provides data-driven adapter injection
into ``build_executor``.

**D8:** ``BuiltinAdapterDescriptor`` is now the authoritative single source
for built-in profile metadata. ``ExecutorRegistry._register_builtins()``
constructs ``ExecutorProfile`` instances exclusively from this catalog;
no literal parallel built-in list remains in ``executor_registry.py``.

**D10/D11 Phase-4:** The D2 if/elif chain in ``build_executor()`` has been
replaced with a static data-driven factory dict derived from this catalog.
Rollback: revert the removal commit.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

from runtime.adapters.claude import ClaudeAdapter
from runtime.adapters.codex import CodexAdapter
from runtime.adapters.opencode import OpencodeAdapter
from runtime.adapters.pi import PiAdapter

# ---------------------------------------------------------------------------
# Built-in adapter descriptor
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BuiltinAdapterDescriptor:
    """Immutable declaration of a built-in first-party adapter profile.

    Profile transport fields map to ``ExecutorProfile`` constructor arguments;
    ``permission_posture`` supplies operator prose, never permission policy.
    ``adapter_cls`` is the D2 first-party adapter class used for argv
    construction in ``build_executor``.

    D6: ``workspace_adapter_id`` and ``command_adapter_id`` are the
    canonical identity fields. ``adapter_id`` carries the same value
    as ``workspace_adapter_id`` (deprecated alias for read compatibility).
    Built-in profiles have ``command_adapter_id`` equal to their
    ``workspace_adapter_id`` (each built-in carries its own first-party
    command adapter).

    **D8 authoritative source:** ``ExecutorRegistry._register_builtins()``
    constructs its built-in ``ExecutorProfile`` instances exclusively from
    the catalog of these descriptors. No literal parallel built-in list or
    table may remain in ``executor_registry.py``.

    This is a **private code-native declaration**, not a runtime-writable
    manifest, dynamic discovery, plugin loader, or external configuration
    format.

    **Immutability:** ``model_arg`` is stored as an immutable tuple to
    prevent alias mutation through the public catalog accessor. Registry
    consumers that need a mutable list must copy it independently.
    """

    name: str
    kind: str
    adapter_id: str
    readiness_marker_fragment: str
    model_arg: tuple[str, ...] | None
    adapter_cls: type
    reasoning_effort_values: tuple[str, ...] = ()
    effort_arg: tuple[str, ...] | None = None
    permission_posture: str = "Permission posture unknown; wrapper-owned."
    # Coarse native naming syntax, never a model/account availability catalog.
    model_pattern: str | None = None
    provider_mode: str | None = None

    @property
    def workspace_adapter_id(self) -> str:
        """D6 canonical workspace adapter id (mirrors adapter_id)."""
        return self.adapter_id

    @property
    def command_adapter_id(self) -> str | None:
        """D6 canonical command adapter id — for built-ins, same as workspace_adapter_id."""
        return self.adapter_id


# ---------------------------------------------------------------------------
# Authoritative built-in catalog (D8)
# ---------------------------------------------------------------------------
# This tuple is the SINGLE source of truth for all four built-in profiles.
# It replaces the literal ExecutorProfile(…) list in _register_builtins().
# Order: claude, codex, opencode, pi (stable, matches legacy registration).
# Immutable — no runtime modification path exists.
# ---------------------------------------------------------------------------

_BUILTIN_CATALOG: tuple[BuiltinAdapterDescriptor, ...] = (
    BuiltinAdapterDescriptor(
        name="claude",
        provider_mode="platform",
        kind="builtin",
        adapter_id="claude",
        readiness_marker_fragment=".claude/skills/start-task/SKILL.md",
        model_arg=("--model", "{model}"),
        adapter_cls=ClaudeAdapter,
        reasoning_effort_values=('low', 'medium', 'high', 'xhigh', 'max'),
        effort_arg=('--effort', '{effort}'),
        model_pattern=(
            r"(?:default|best|opusplan|sonnet|opus|haiku|fable|claude-[A-Za-z0-9._:@-]+|"
            r"(?:[A-Za-z0-9-]+\.)?anthropic\.claude-[A-Za-z0-9._:@-]+|"
            r"arn:[^\s]+:inference-profile/[^\s]+)(?:\[1m\])?"
        ),
        permission_posture=(
            "Claude uses permission-mode {permission_mode} with an allow list generated "
            "from the agent's allow_rules; the selected CLI mode determines permission handling."
        ),
    ),
    BuiltinAdapterDescriptor(
        name="codex",
        provider_mode="config",
        kind="builtin",
        adapter_id="codex",
        readiness_marker_fragment="AGENTS.md",
        model_arg=("-m", "{model}"),
        adapter_cls=CodexAdapter,
        reasoning_effort_values=('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra', 'persistent'),
        effort_arg=('-c', 'model_reasoning_effort="{effort}"'),
        model_pattern=(
            r"(?:(?:gpt|chatgpt|codex)-[A-Za-z0-9][A-Za-z0-9._-]*|"
            r"o[0-9]+(?:-[A-Za-z0-9][A-Za-z0-9._-]*)?)"
        ),
        permission_posture=(
            "Codex uses {codex_posture}; allow_rules ignored."
        ),
    ),
    BuiltinAdapterDescriptor(
        name="opencode",
        provider_mode="prefix",
        kind="builtin",
        adapter_id="opencode",
        readiness_marker_fragment="AGENTS.md",
        model_arg=("-m", "{model}"),
        adapter_cls=OpencodeAdapter,
        reasoning_effort_values=('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'),
        effort_arg=None,
        model_pattern=r"[^\s/#]+(?:/[^\s/#]+)+(?:#[^\s/#]+)?",
        permission_posture=(
            "OpenCode is deny-by-default; only the generated allow list is permitted "
            "({allow_count} command prefixes, including baseline happyranch)."
        ),
    ),
    BuiltinAdapterDescriptor(
        name="pi",
        provider_mode="flag",
        kind="builtin",
        adapter_id="pi",
        readiness_marker_fragment="AGENTS.md",
        model_arg=("--model", "{model}"),
        adapter_cls=PiAdapter,
        reasoning_effort_values=('off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'),
        effort_arg=('--thinking', '{effort}'),
        # Pi resolves bare IDs, provider/IDs, fuzzy/glob patterns and :thinking.
        model_pattern=r"\S+",
        permission_posture=(
            "Pi has no HappyRanch-managed command gate; allow_rules ignored."
        ),
    ),
)


# ---------------------------------------------------------------------------
# Derived adapter-class lookup (D2 — preserved, derived from D8 catalog)
# ---------------------------------------------------------------------------
# Maps built-in executor profile name → adapter class.
# Excludes custom profiles — this catalog is built-in only.
# ``command_adapter_id: custom-adapter:<id>`` profiles route through
# ``CustomAdapterExecutor`` and are not covered by this catalog.
# (D10/D11 shipped a static data-driven factory dict; see executor_registry.py).
# Derived from _BUILTIN_CATALOG so there is no parallel truth.
# ---------------------------------------------------------------------------

_FIRST_PARTY_ADAPTER_CATALOG: dict[str, type] = {
    desc.name: desc.adapter_cls for desc in _BUILTIN_CATALOG
}


# ---------------------------------------------------------------------------
# Public accessors (D2 + D8)
# ---------------------------------------------------------------------------


def get_builtin_catalog() -> tuple[BuiltinAdapterDescriptor, ...]:
    """Return the authoritative immutable built-in adapter catalog (D8).

    ``ExecutorRegistry._register_builtins()`` consumes this to construct
    built-in ``ExecutorProfile`` instances. The catalog is the single source
    of truth — no literal parallel built-in list may remain elsewhere.
    """
    return _BUILTIN_CATALOG


def get_first_party_adapter(name: str) -> type | None:
    """Return the adapter class for a built-in profile name, or None.

    This is the **single import surface** for the first-party adapter
    catalog — the daemon's ``build_executor`` and the executor classes
    consume it, never the raw catalog dict.

    Derived from the D8 authoritative catalog — no parallel truth.
    """
    return _FIRST_PARTY_ADAPTER_CATALOG.get(name.lower())


def describe_permission_posture(
    name: str, *, allow_count: int, permission_mode: str, codex_sandbox_mode: str,
) -> str:
    """Describe built-ins only; a custom wrapper owns its command policy."""
    descriptor = next((d for d in _BUILTIN_CATALOG if d.name == name.lower()), None)
    if descriptor is None:
        return "Permission posture unknown; wrapper-owned."
    codex_posture = {
        "workspace-write": "an OS sandbox (workspace-write, workspace writes permitted, network on)",
        "read-only": (
            "an OS sandbox (read-only filesystem; network follows CLI read-only policy, "
            "off by default; the workspace-write network override does not apply)"
        ),
        "danger-full-access": "danger-full-access (no CLI sandbox, filesystem unrestricted, network on)",
    }.get(codex_sandbox_mode, f"sandbox mode {codex_sandbox_mode} (filesystem/network policy is CLI-owned)")
    return descriptor.permission_posture.format(
        allow_count=allow_count, permission_mode=permission_mode, codex_posture=codex_posture,
    )


# Re-export for convenience — tests and type-checkers reference the concrete
# adapter classes through the runtime.adapters package.
__all__ = [
    "BuiltinAdapterDescriptor",
    "ClaudeAdapter",
    "CodexAdapter",
    "OpencodeAdapter",
    "PiAdapter",
    "get_builtin_catalog",
    "get_first_party_adapter",
    "describe_permission_posture",
]


def validate_builtin_reasoning_effort(reasoning_effort: str) -> None:
    """Validate literal transport syntax, without claiming native support."""
    if not isinstance(reasoning_effort, str) or re.fullmatch(
        r"[A-Za-z][A-Za-z0-9_-]{0,31}", reasoning_effort
    ) is None:
        raise ValueError("reasoning_effort must match [A-Za-z][A-Za-z0-9_-]{0,31}")


def model_effort_args(
    cli: str, model: str | None, model_arg: list[str] | None,
    reasoning_effort: str | None = None,
    model_provider: str | None = None,
) -> list[str]:
    """Literal argv only; unset preserves the existing model transport exactly."""
    descriptor = next(d for d in _BUILTIN_CATALOG if d.name == cli)
    if model_provider is not None:
        from runtime.adapters.model_provider import ModelProviderError, normalize_selection
        model, reasoning_effort = normalize_selection(descriptor, model_provider, model, reasoning_effort)
        if model is not None and not model_arg:
            raise ModelProviderError("Missing model argument for model_provider")
    if reasoning_effort is not None:
        validate_builtin_reasoning_effort(reasoning_effort)
        if cli == "opencode":
            if not isinstance(model, str) or not model or not model_arg:
                raise ValueError("OpenCode reasoning_effort requires a pinned provider/model")
            base, sep, variant = model.partition("#")
            if (
                len(base.split("/")) < 2
                or any(not part for part in base.split("/"))
                or any(char.isspace() or unicodedata.category(char) in ("Cc", "Cf") for char in base)
                or model.count("#") > 1
            ):
                raise ValueError("OpenCode reasoning_effort requires provider/model")
            if sep and variant != reasoning_effort:
                raise ValueError("OpenCode model variant conflicts with reasoning_effort")
            model = f"{base}#{reasoning_effort}"
        elif cli == "pi" and model:
            _, sep, suffix = model.rpartition(":")
            if sep and suffix in descriptor.reasoning_effort_values and suffix != reasoning_effort:
                raise ValueError("Pi model thinking suffix conflicts with reasoning_effort")
    args = [part.replace("{model}", model) for part in (model_arg or [])] if model else []
    if reasoning_effort is not None and descriptor.effort_arg:
        args.extend(part.replace("{effort}", reasoning_effort) for part in descriptor.effort_arg)
    if model_provider is not None:
        if descriptor.provider_mode == "flag":
            return ["--provider", model_provider, *args]
        if descriptor.provider_mode == "config":
            args.extend(["-c", f'model_provider="{model_provider}"'])
    return args
