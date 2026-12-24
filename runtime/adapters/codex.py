"""First-party adapter for Codex CLI (THR-107 Phase 1 / D2).

Private implementation detail of the adapter runtime boundary — not a
plugin surface. This adapter encapsulates Codex-specific argv construction
behind :meth:`build_argv`.
"""

from __future__ import annotations


class CodexAdapter:
    """First-party adapter for Codex CLI's ``exec`` subcommand.

    Encapsulates argv construction: binary, exec subcommand, optional model
    flag, sandbox configuration, json flag, and stdin prompt indicator.
    Every element and order is pinned to the Phase-0 cmd-baseline contract.
    """

    def child_stdio_argv(self, *, cli_path: str, sandbox_mode: str) -> tuple[str, ...]:
        """Direct app-server only. Model and effort belong to the later RPCs."""
        if sandbox_mode not in ("workspace-write", "read-only", "danger-full-access"):
            raise ValueError("unsupported child sandbox mode")
        return (
            cli_path, "-c", f'sandbox_mode="{sandbox_mode}"',
            "-c", "sandbox_workspace_write.network_access=true",
            "app-server", "--stdio",
        )

    def build_argv(
        self,
        cli_path: str,
        sandbox_mode: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        model_arg: list[str] | None = None,
        resume_session_id: str | None = None,
        model_provider: str | None = None,
    ) -> list[str]:
        """Build the argv list for a Codex subprocess launch.

        Args:
            cli_path: Resolved absolute path to the ``codex`` binary.
            sandbox_mode: ``--sandbox`` value from Settings.
            model: Agent model id to inject, or None for CLI default.
            model_arg: Model arg template ``[flag, placeholder]`` or None.
            resume_session_id: Conversation/session id (UUID) to resume via
                ``codex exec resume <id>`` (verified live on codex-cli
                0.148.0: the same ``thread.started.thread_id`` is re-emitted
                after continuation and the prompt is read from stdin ``-``).

        Fresh launches use ``exec --sandbox <mode>``; the resume subcommand
        has NO ``--sandbox`` flag (verified in its help), so the same
        workspace-write sandbox + localhost network posture is carried as
        ``-c`` config overrides. Either way the prompt travels via stdin
        (``input_text``), never argv (THR-200).
        """
        if resume_session_id:
            cmd: list[str] = [cli_path, "exec", "resume", resume_session_id]
            from runtime.adapters import model_effort_args
            cmd += model_effort_args("codex", model, model_arg, reasoning_effort, model_provider)
            cmd += [
                "-c",
                f'sandbox_mode="{sandbox_mode}"',
                "-c",
                "sandbox_workspace_write.network_access=true",
                "--skip-git-repo-check",
                "--json",
                "-",
            ]
            return cmd
        cmd = [cli_path, "exec"]
        from runtime.adapters import model_effort_args
        cmd += model_effort_args("codex", model, model_arg, reasoning_effort, model_provider)
        cmd += [
            "--sandbox",
            sandbox_mode,
            "-c",
            "sandbox_workspace_write.network_access=true",
            "--skip-git-repo-check",
            "--json",
            "-",
        ]
        return cmd
