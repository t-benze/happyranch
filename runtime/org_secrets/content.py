"""Content admission shared by HTTP adapters and non-HTTP command owners."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import asyncio

from runtime.org_secrets.matching import Snapshot, text_leaves, utf8_chunks
from runtime.org_secrets.names import SecretError
from runtime.org_secrets.store import store_for

REFUSAL_CODE = 'org_secret_content_refused'
REFUSAL_MESSAGE = ('This content may contain an org secret. Remove sensitive content before posting. '
                   'Short secret values can match ordinary text. Replace the value in Settings > Secrets.')
REFUSAL_MESSAGE_ZH = '此内容可能包含组织密钥。请移除敏感内容后再发布。较短的密钥值也可能匹配普通文本。请在“设置 > 密钥”中替换该值。'
_COMMAND: ContextVar[dict[Path, Snapshot] | None] = ContextVar('org_secret_admission', default=None)


@contextmanager
def command_scope():
    """One coherent snapshot per org, lazily read after the owner's auth gates."""
    if _COMMAND.get() is not None:
        yield
        return
    token = _COMMAND.set({})
    try:
        yield
    finally:
        _COMMAND.reset(token)


def snapshot_for(root: Path) -> Snapshot:
    root = root.resolve()
    command = _COMMAND.get()
    if command is None:
        return store_for(root).content_snapshot()
    if root not in command:
        command[root] = store_for(root).content_snapshot()
    return command[root]


def refuse(snapshot: Snapshot, *content: object) -> None:
    for item in text_leaves(content):
        chunks = utf8_chunks(item) if isinstance(item, str) else (item,)
        if snapshot.contains(chunks):
            raise SecretError(REFUSAL_CODE, 409)


def admit(root: Path, *content: object) -> Snapshot:
    snapshot = snapshot_for(root)
    refuse(snapshot, *content)
    return snapshot


def fields(body: object, *names: str) -> tuple[object, ...]:
    """Select authored fields without inspecting sibling identity/proof fields."""
    return tuple(body.get(name) if isinstance(body, dict) else getattr(body, name, None)
                 for name in names)


async def admit_async(root: Path, *content: object) -> Snapshot:
    """Keep bounded synchronous store reads/scans off the HTTP event loop."""
    return await asyncio.to_thread(admit, root, *content)


def admit_attached(state, *content: object) -> Snapshot:
    """Orgless commands see only orgs already attached to this runtime."""
    snapshots = [snapshot_for(org.root) for _, org in sorted(state.orgs_snapshot().items())]
    snapshot = Snapshot(0, 'available', tuple(value for item in snapshots for value in item.values))
    refuse(snapshot, *content)
    return snapshot


def retained_adapter_content(snapshot: Snapshot, artifacts) -> None:
    """Receipt prose only; fingerprints, hashes and authority refs stay exact."""
    refuse(snapshot, str(artifacts.wrapper_path), artifacts.intended_profile_name,
           [(child.get('executable'), child.get('slot')) for child in artifacts.children])


def probe_content(snapshot: Snapshot, output):
    """Validate canonical fields, then mask non-compared probe free text.

    Call inside the owner's existing probe-failure boundary. Never change a
    provenance comparison or let this post-probe validation escape its owner.
    """
    from runtime.org_secrets.matching import replace_spans

    refuse(snapshot, output.adapter_metadata.adapter,
           output.adapter_metadata.adapter_version, output.session_id,
           output.agent_session_id)
    changes = {key: replace_spans(value, snapshot)
               for key in ('stdout_tail', 'stderr_tail', 'error')
               if isinstance(value := getattr(output, key), str)}
    if output.result is not None and output.result.text is not None:
        changes['result'] = output.result.model_copy(update={
            'text': replace_spans(output.result.text, snapshot)})
    return output.model_copy(update=changes)


def agent_definition(root: Path, definition: object, *, snapshot: Snapshot | None = None) -> None:
    """Only authored definition text; permissions and authority refs stay exact.

    Streaming owners carry their admitted snapshot beyond the HTTP handler.
    """
    refuse(snapshot if snapshot is not None else snapshot_for(root),
           *fields(definition, 'system_prompt', 'description', 'repos', 'model', 'display_name', 'executor'))


_CONTROL_FIELDS = frozenset({
    'action', 'format', 'kind', 'type', 'schema_version', 'agent', 'agent_name',
    'principal', 'principal_id', 'actor', 'actor_id', 'owner', 'team', 'team_slug',
    'target_agent', 'assigned_agent', 'session_id', 'task_id', 'operation_key',
    'id', 'proof', 'authority', 'capability_claims', 'bindings', 'eligible_replacements',
    'local_ci', 'waiting_on_job_ids', 'attachments', 'checks', 'contract_version',
    'expected_revision', 'expected_current_version', 'expected_version',
    'model_source', 'override_source', 'reasoning_effort', 'outcome', 'token',
})


def authored_control(value: object):
    """Project accepted command prose, leaving typed references/proofs alone.

    Arbitrary attributes/rule/document JSON is passed directly to refuse by its
    owner; only protocol-shaped controls use this projection.
    """
    if not isinstance(value, (dict, list)):
        return value
    result = {} if isinstance(value, dict) else []
    pending = [(value, result)]
    while pending:
        source, target = pending.pop()
        pairs = source.items() if isinstance(source, dict) else enumerate(source)
        for key, item in pairs:
            if isinstance(source, dict) and (key in _CONTROL_FIELDS
                    or key.endswith(('_id', '_digest', '_sha256', '_base64'))):
                continue
            if isinstance(source, dict) and key in {'attributes', 'manager_self_evaluation'}:
                child = item  # Arbitrary authored maps keep their own keys.
            elif isinstance(item, (dict, list)):
                child = {} if isinstance(item, dict) else []
                pending.append((item, child))
            else:
                child = item
            if isinstance(target, dict):
                target[key] = child
            else:
                target.append(child)
    return result


def workflow_content(root: Path, value: object) -> None:
    """Check accepted workflow prose and documented decoded content carriers.

    Never rewrite canonical bytes or digests. Malformed carriers keep the
    existing owner's validation error; this helper grants no parsing authority.
    """
    import base64
    import json

    snapshot = snapshot_for(root)
    refuse(snapshot, authored_control(value))
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, list):
            pending.extend(item)
        elif isinstance(item, dict):
            for key, child in item.items():
                if key in {'content_base64', 'submission_bytes_base64', 'bytes_base64'} and isinstance(child, str):
                    try:
                        raw = base64.b64decode(child, validate=True)
                    except ValueError:
                        continue  # Original strict parser retains its refusal.
                    refuse(snapshot, raw)
                    try:
                        decoded = json.loads(raw.decode('utf8'))
                    except (ValueError, UnicodeError):
                        continue
                    refuse(snapshot, decoded)
                elif isinstance(child, (dict, list)) and key not in _CONTROL_FIELDS:
                    pending.append(child)


def completion_content(root: Path, body: object, *, workflow: bool = False) -> None:
    import json

    admit(root, *fields(body, 'output_summary', 'risks_flagged', 'dependencies',
                       'suggested_reviewer_focus', 'verdict', 'output_dir'))
    decision = getattr(body, 'decision', None)
    workflow_content(root, decision.model_dump(mode='json') if hasattr(decision, 'model_dump') else decision)
    if workflow:
        try:
            carrier = json.loads(body.output_summary)
        except (ValueError, TypeError):
            return
        if isinstance(carrier, dict) and carrier.get('format') in {
                'workflow-sequential-callback@1', 'workflow-sequential-result@1',
                'workflow-sequential-result@2', 'workflow-role-report@1'}:
            workflow_content(root, carrier)


def adapter_fields(entry: object) -> tuple[object, ...]:
    from dataclasses import asdict, is_dataclass

    def authored(value):
        if hasattr(value, 'model_dump'):
            value = value.model_dump(mode='json')
        elif is_dataclass(value):
            value = asdict(value)
        if isinstance(value, list):
            return [authored(item) for item in value]
        if isinstance(value, dict):
            return {key: authored(item) for key, item in value.items()
                    if key not in {'sha256', 'executable_hash', 'identity_hash', 'fingerprint'}
                    and not key.endswith(('_digest', '_sha256'))}
        return value
    return tuple(authored(item) for item in fields(entry, 'name', 'executable', 'version',
        'intended_profile_name', 'input_options', 'dependencies'))


def decision_attachments(root: Path, db: object, decision: object) -> None:
    """Read only natively admissible referenced bytes before a result/child write."""
    from runtime.infrastructure.task_attachment_store import TaskAttachmentStore, validate_task_attachment_refs
    from runtime.models import TaskAttachmentRef
    from pydantic import ValidationError

    store = TaskAttachmentStore(root / 'task-attachments')
    pending = [decision]
    while pending:
        item = pending.pop()
        if isinstance(item, list):
            pending.extend(item)
        elif isinstance(item, dict):
            for key, value in item.items():
                if key == 'attachments' and isinstance(value, list):
                    admit(root, [fields(ref, 'display_name') for ref in value])
                    try:
                        refs = [TaskAttachmentRef.model_validate(ref) for ref in value]
                        selected = validate_task_attachment_refs(store=store, db=db, refs=refs)
                    except (ValueError, ValidationError, AttributeError):
                        continue  # Original owner retains exact reference feedback.
                    for ref in selected:
                        admit(root, ref['display_name'], ref['content_type'], store.read(ref['storage_key']))
                elif isinstance(value, (list, dict)):
                    pending.append(value)


def callback_content(root: Path, payload: dict) -> None:
    import json

    admit(root, *fields(payload, 'output_summary', 'risks_flagged', 'dependencies',
                        'suggested_reviewer_focus', 'output_dir', 'verdict'))
    try:
        value = json.loads(payload['output_summary'])
    except (ValueError, TypeError):
        return
    workflow_content(root, value)
