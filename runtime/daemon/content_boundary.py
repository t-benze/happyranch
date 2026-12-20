"""Input-free REST errors and bounded, memory-only upload staging.

Authority remains in the original dependencies and command owners. This
adapter does not inspect credentials, decide permissions or scan content.
"""
from __future__ import annotations

from json import JSONDecodeError
from fastapi.exceptions import HTTPException, RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute, request_response
from pydantic import ValidationError
from starlette.formparsers import MultiPartException, MultiPartParser

from runtime.daemon.roots_diagnostics import log_roots_refusal
from runtime.org_secrets.content import REFUSAL_CODE, REFUSAL_MESSAGE, command_scope
from runtime.org_secrets.names import SecretError

_FILE_BYTES = 10 * 1024 * 1024

# These request-only routes authenticate before reading and own their strict
# parser/error protocol. Never feed them to the legacy multipart/422 wrapper.
_UPLOAD_OPERATIONS = frozenset({
    'begin_thread_file', 'check_thread_file', 'checked_thread_file',
    'store_thread_file', 'finalize_thread_file', 'status_thread_file',
    'cancel_thread_file', 'thread_file_capabilities',
})

_GUARDED_OPERATIONS = frozenset({
    'activate_workflow',
    'add_kb',
    'kb_import_apply',
    'kb_import_plan',
    'kb_restore',
    'kb_cleanup_apply',
    'kb_cleanup_plan',
    'add_learning',
    'add_version',
    'agent_create',
    'append_learning',
    'approve_registered_adapter',
    'archive_definition',
    'archive_thread_endpoint',
    'attest_abort_predecessor_endpoint',
    'bind_adapter_profile',
    'cancel_task',
    'commit',
    'commit_task_discussion',
    'compact_memory',
    'complete_dream',
    'compose_thread',
    'compose_thread_as_agent',
    'connect',
    'create_and_activate_team_escalation_policy_v2',
    'create_definition',
    'create_human',
    'create_schedule',
    'create_skill_agent',
    'create_team_escalation_policy_release',
    'decline_thread_endpoint',
    'delete_kb',
    'dispatch_from_thread_endpoint',
    'distill',
    'edit_schedule',
    'founder_create_agent',
    'import_retry',
    'init_agents',
    'init_org',
    'instill',
    'manage_agent',
    'manage_repo',
    'patch_lifecycle',
    'patch_metadata',
    'post_thread_as_agent',
    'preview_task_discussion',
    'promote_learning',
    'publish_template',
    'put_artifact',
    'put_coding_settings',
    'put_daemon_capacity',
    'put_eligibility',
    'put_org_settings',
    'put_teams',
    'reconcile_portability',
    'register_adapter',
    'register_binary',
    'register_runtime',
    'reindex_kb',
    'reindex_learnings',
    'reject_job',
    'reject_pending_adapter',
    'remove_adapter_entry',
    'remove_runtime_executor_profile',
    'rename_agent_identity',
    'rename_founder_identity',
    'rename_thread_endpoint',
    'renew_artifact',
    'reply_thread_endpoint',
    'repository_bind',
    'repository_resolve',
    'resolve_escalation',
    'resolve_escalation_from_thread',
    'restore_artifact',
    'retire',
    'retry',
    'revisit_task',
    'runtime_register_binary',
    'save_attributes',
    'send_thread_endpoint',
    'set_agent_executor',
    'set_agent_model',
    'set_agent_system_prompt',
    'spawn_schedule',
    'spawn_work_hour',
    'stage_handoff',
    'stage_revision',
    'start_revision',
    'submit_adapter',
    'submit_completion',
    'submit_job',
    'submit_progress',
    'submit_task',
    'update_definition',
    'update_kb',
    'update_learning',
    'upload_task_attachment',
    'upload_thread_attachment',
    'use_runtime',
})


class MemoryMultipartParser(MultiPartParser):
    # Never reach the rollover threshold. File bytes are capped in callbacks,
    # before Starlette's queued writes; at most five files are staged in RAM.
    spool_max_size = _FILE_BYTES + 1

    def on_part_begin(self) -> None:
        super().on_part_begin()
        self._content_bytes = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        if self._current_part.file is not None:
            self._content_bytes += end - start
            if self._content_bytes > _FILE_BYTES:
                raise MultiPartException('attachment_too_large')
        super().on_part_data(data, start, end)


def _closed(code: str, status: int, message: str | None = None) -> JSONResponse:
    return JSONResponse({'detail': {'code': code, 'message': message or code}},
                        status_code=status, headers={'Cache-Control': 'no-store'})


def _boundary(handler, *, owns_media: bool = False, authoring: bool = False, setup_read: bool = False):
    async def guarded(request):
        with command_scope():
            try:
                if not authoring and not owns_media and request.headers.get('content-type', '').startswith('multipart/form-data'):
                    parser = MemoryMultipartParser(request.headers, request.stream(), max_files=5)
                    request._form = await parser.parse()
                return await handler(request)
            except HTTPException as exc:
                log_roots_refusal(request, exc.status_code, exc.detail, exc.__cause__ or exc)
                if authoring or setup_read:
                    return JSONResponse({'detail': exc.detail}, status_code=exc.status_code,
                                        headers={**(exc.headers or {}), 'Cache-Control': 'no-store'})
                raise
            except SecretError as exc:
                log_roots_refusal(request, exc.status, exc.code, exc)
                return _closed(exc.code, exc.status,
                               REFUSAL_MESSAGE if exc.code == REFUSAL_CODE else None)
            except (RequestValidationError, ValidationError, JSONDecodeError, UnicodeError) as exc:
                log_roots_refusal(request, 422, 'invalid_request', exc)
                # Neither Pydantic's input/ctx/loc nor JSON parser previews are
                # safe diagnostics. Handwritten owner errors retain their status.
                return _closed('invalid_request', 422)
            except MultiPartException as exc:
                if exc.message.startswith('Too many files.'):
                    log_roots_refusal(request, 422, 'too_many_attachments', exc)
                    return _closed('too_many_attachments', 422)
                code, status = (('attachment_too_large', 413) if exc.message == 'attachment_too_large'
                                else ('invalid_request', 400))
                log_roots_refusal(request, status, code, exc)
                return _closed(code, status)
            finally:
                await request.close()
    return guarded


def install_content_boundaries(app) -> None:
    for route in app.routes:
        if isinstance(route, APIRoute) and 'org-secrets' not in route.tags:
            if route.name in _GUARDED_OPERATIONS | _UPLOAD_OPERATIONS:
                refusal = route.responses.setdefault(409, {})
                prior = refusal.get('description', '')
                refusal['description'] = (prior + '; ' if prior else '') + 'org_secret_content_refused: whole-command content refusal; no-store'
                refusal.setdefault('content', {}).setdefault('application/json', {})['example'] = {
                    'detail': {'code': REFUSAL_CODE, 'message': REFUSAL_MESSAGE}}
                unavailable = route.responses.setdefault(503, {})
                unavailable.setdefault('description', 'Closed org-secret store_unavailable; no-store')
                unavailable.setdefault('content', {}).setdefault('application/json', {})['example'] = {
                    'detail': ({'code': 'store_unavailable', 'max_bytes': None, 'retryable': False}
                               if route.name in _UPLOAD_OPERATIONS else
                               {'code': 'store_unavailable', 'message': 'store_unavailable'})}
            # Guest MCP has its own JSON-RPC protocol, explicitly out of scope.
            if 'guests' not in route.tags and route.name not in _UPLOAD_OPERATIONS:
                route.app = request_response(_boundary(
                    route.get_route_handler(), authoring='workflow-authoring' in route.tags,
                    # Registration rejects multipart before reading any bytes.
                    owns_media=bool({'external', 'external-agents'}.intersection(route.tags)),
                    setup_read=route.name in {
                        'setup_definition', 'setup_settings', 'setup_definitions',
                        'preview_task_discussion', 'commit_task_discussion', 'task_discussion_receipt',
                    }))
