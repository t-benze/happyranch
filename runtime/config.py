from __future__ import annotations

import os
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import (
    BaseSettings,
    InitSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

from runtime import config_input


# Founder-approved THR-200 breaker policy. These values are deliberately not
# Settings fields: environment/config input cannot fork continuity identity or
# alter an already-open episode across daemon restart.
THREAD_REPLY_BREAKER_FAILURE_THRESHOLD = 3
THREAD_REPLY_BREAKER_COOLDOWN_SECONDS = 900


def _daemon_home() -> Path:
    """Resolve the daemon home dir (``~/.happyranch``).

    Honors ``HAPPYRANCH_DAEMON_HOME`` (used by tests to isolate state). Inlined
    from ``runtime.daemon.paths.daemon_home`` on purpose: ``config`` is foundational
    and must not import a ``daemon`` submodule.
    """
    override = os.environ.get("HAPPYRANCH_DAEMON_HOME")
    return Path(override) if override else Path.home() / ".happyranch"


class Settings(BaseSettings):
    # Operational settings load from (highest precedence first):
    #   1. HAPPYRANCH_-prefixed environment variables
    #   2. <daemon-home>/config.yaml  (keys are field names, e.g. `queue_workers: 6`)
    #   3. the code defaults below
    model_config = SettingsConfigDict(
        env_prefix="HAPPYRANCH_",
        extra="ignore",
    )

    # Package root — contains runtime/, in a checkout or installed distribution.
    project_root: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parent.parent
    )

    # Claude Code executor
    claude_cli_path: str = "claude"
    permission_mode: str = "auto"

    # Codex executor
    codex_cli_path: str = "codex"
    codex_sandbox_mode: str = "workspace-write"

    # opencode executor
    opencode_cli_path: str = "opencode"

    # Pi executor
    pi_cli_path: str = "pi"

    # Exact per-built-in model exceptions for gateways, local deployments and
    # future native names. Extends shape admission only; effort rules still apply.
    # config.yaml or HAPPYRANCH_BUILTIN_MODEL_ALIASES (JSON object).
    builtin_model_aliases: dict[str, list[str]] = Field(default_factory=dict)

    # Retired setting retained for configuration/API compatibility. Only the old
    # default is accepted; custom source selection must never silently change.
    protocol_dir: str = "protocol"

    @field_validator("protocol_dir")
    @classmethod
    def _reject_protocol_override(cls, value: str) -> str:
        if value != "protocol":
            raise ValueError(
                "protocol_dir overrides are retired; migrate approved skill assets "
                "to runtime/skills/bundled in the release, then remove the "
                "protocol_dir/HAPPYRANCH_PROTOCOL_DIR override"
            )
        return value

    # Task constraints
    session_timeout_seconds: int = 1800  # 30 minutes

    # Legacy compatibility only: accepted from existing YAML/env configuration,
    # but no longer read by runtime admission or continuation logic.
    max_orchestration_steps: int = 50

    # Daemon
    daemon_bind_host: str = "127.0.0.1"
    daemon_port: int = 8765  # 0 = ephemeral (old behaviour)
    # Number of run_step worker slots (daemon-wide, shared across all orgs).
    # Each slot blocks on one agent subprocess for the whole session, so this
    # caps concurrent agent sessions. Must be positive.
    queue_workers: int = Field(default=6, gt=0)
    # Daemon-wide HostSessionSupervisor admission ceiling. This is paired
    # with the producer envelope at startup and is not hot-reloadable.
    host_global_session_cap: int = Field(default=13, gt=0)

    # Executor throttle (issue #85). A process-wide, per-provider gate inside
    # ``executors._run_command`` that caps concurrent provider subprocesses,
    # de-bursts launches, and absorbs transient 429s with backoff — shared
    # across the task run_step pool and the thread-reply pool. See
    # ``runtime/orchestrator/throttle.py`` and
    # ``docs/adr/0001-per-provider-executor-throttle.md``.
    #
    # Per-provider concurrency ceiling (BoundedSemaphore size). The queue_workers
    # and the range(4) thread pool stay as producers; this is the consumer-side
    # cap on how many provider subprocesses run at once for one provider.
    executor_ceiling_default: int = Field(default=8, gt=0)
    # Per-provider ceiling overrides (config.yaml only), e.g. {"codex": 12}.
    executor_ceiling_overrides: dict[str, int] = Field(default_factory=dict)
    # Minimum interval between same-provider launches (seconds) — de-bursts
    # simultaneous chain fan-out. 0 disables spacing. Cross-provider launches
    # are never spaced against each other.
    executor_launch_spacing_seconds: float = Field(default=1.5, ge=0)
    # Reactive 429 backoff schedule (seconds per retry). On a detected rate
    # limit the launch releases its slot, sleeps backoff[attempt], re-acquires,
    # and retries; after the schedule is exhausted the task is marked terminal
    # FAILED under normal failure handling. Empty list disables retries.
    executor_rate_limit_backoff_seconds: list[int] = Field(
        default_factory=lambda: [5, 15, 45]
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Priority order (earlier wins): init args > env vars > config.yaml > secrets.
        # Dropping dotenv_settings disables .env loading by design.
        if config_input.source_yaml is None:
            config = YamlConfigSettingsSource(settings_cls, yaml_file=_daemon_home() / "config.yaml")
        else:
            import yaml

            config = InitSettingsSource(settings_cls, yaml.safe_load(config_input.source_yaml.decode()) or {})
        return (
            init_settings,
            env_settings,
            config,
            file_secret_settings,
        )

    def get_bundled_skills_dir(self) -> Path:
        from runtime.skills.sources import bundled_skills_dir

        return bundled_skills_dir(self.project_root)

    @property
    def daemon_home(self) -> Path:
        return _daemon_home()


settings = Settings()
