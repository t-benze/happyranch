"""Per-invocation model routing for built-ins. Never change executor identity."""
from __future__ import annotations

import os
import re
import unicodedata
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from runtime.adapters import BuiltinAdapterDescriptor


class ModelProviderError(ValueError):
    """Invalid explicit selection, safe to report without echoing caller input."""

    def __init__(self, message: str, reason: str = "selection") -> None:
        super().__init__(message)
        self.reason = reason


CLAUDE_SWITCHES = {
    "bedrock": "CLAUDE_CODE_USE_BEDROCK",
    "mantle": "CLAUDE_CODE_USE_MANTLE",
    "vertex": "CLAUDE_CODE_USE_VERTEX",
    "foundry": "CLAUDE_CODE_USE_FOUNDRY",
    "anthropicAws": "CLAUDE_CODE_USE_ANTHROPIC_AWS",
    "anthropicGoogleCloud": "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
}


def validate_provider_id(mode: str | None, provider: str) -> None:
    """Structural check only, also usable for immutable history."""
    if not isinstance(provider, str):
        raise ModelProviderError("model_provider must be a string or null")
    if mode == "platform":
        if provider not in CLAUDE_SWITCHES:
            raise ModelProviderError("Unsupported Claude model_provider platform")
    elif mode is None:
        raise ModelProviderError("Executor does not support model_provider")
    elif not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", provider):
        raise ModelProviderError("model_provider must match [A-Za-z0-9][A-Za-z0-9._-]{0,63}", "id")


def _check_host(value: str) -> None:
    if value.lower() not in ("", "0", "false"):
        raise ModelProviderError("Claude model_provider is managed by the host", "managed")


def claude_environment(env: dict[str, str], provider: str) -> None:
    validate_provider_id("platform", provider)
    _check_host(env.get("CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST", ""))
    # Native launchers overlay the child mapping on the parent. A missing key
    # would revive an inherited switch, including dual Bedrock/Mantle routing.
    for platform, switch in CLAUDE_SWITCHES.items():
        env[switch] = "1" if provider == platform else ""


def _safe(model: str) -> None:
    if (not isinstance(model, str) or not model or model.startswith("-") or len(model) > 512
            or any(c.isspace() or unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in model)
            or len(model.encode()) > 512):
        raise ModelProviderError("Unsafe model for model_provider (maximum 512 UTF-8 bytes)")


def normalize_selection(
    descriptor: BuiltinAdapterDescriptor, provider: str, model: str | None, effort: str | None,
) -> tuple[str | None, str | None]:
    """Return transport values only. Retain the authored pair in files and audits."""
    mode = descriptor.provider_mode
    validate_provider_id(mode, provider)
    if mode in ("prefix", "flag") and model == "":
        model = None
    if model is not None:
        _safe(model)
    if mode == "platform":
        _check_host(os.getenv("CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST", ""))
        if provider == "mantle" and model is not None and (
            not re.fullmatch(r"anthropic\.[A-Za-z0-9._-]+", model) or re.search(r"-v\d+$", model)
        ):
            raise ModelProviderError("Mantle model_provider requires an unversioned anthropic. ID or omit model")
    if mode not in ("prefix", "flag"):
        return model, effort
    if not model:
        raise ModelProviderError("model_provider requires a model", "required")
    if mode == "prefix":
        model, marker, variant = model.partition("#")
        if marker and (not variant or "#" in variant or "/" in variant or effort and variant != effort):
            raise ModelProviderError("Invalid model_provider variant or reasoning effort conflict")
    else:
        base, separator, suffix = model.rpartition(":")
        if separator and suffix in descriptor.reasoning_effort_values:
            if (effort is not None and suffix != effort) or (
                ":" in base and base.rsplit(":", 1)[1] in descriptor.reasoning_effort_values
            ):
                raise ModelProviderError("Conflicting or repeated model_provider thinking suffix")
            model, effort = base, suffix
    first, slash, rest = model.partition("/")
    if slash and mode == "prefix":
        nested, nested_slash, _ = rest.partition("/")
        if first != provider or (nested_slash and nested == provider):
            raise ModelProviderError("Use the selected model_provider prefix once: provider/vendor/model", "prefix")
        model = rest
    elif slash and first.lower() == provider.lower():
        # Pi compares provider prefixes case-insensitively. Reserve the exact
        # prefix for legacy qualification and keep other namespaces literal.
        nested, nested_slash, _ = rest.partition("/")
        if first != provider or (nested_slash and nested.lower() == provider.lower()):
            raise ModelProviderError("Use the exact Pi model_provider prefix at most once", "prefix")
        model = rest
    _safe(model)
    if not all(model.split("/")):
        raise ModelProviderError("Empty model_provider path component")
    if mode == "prefix":
        model = f"{provider}/{model}{marker}{variant}"
    return model, effort
