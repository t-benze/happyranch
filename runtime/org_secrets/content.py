"""Content admission shared by HTTP adapters and non-HTTP command owners."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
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
_COMMAND_TIME: ContextVar[datetime | None] = ContextVar('org_secret_admission_time', default=None)


@contextmanager
def command_scope():
    """One coherent snapshot per org, lazily read after the owner's auth gates."""
    if _COMMAND.get() is not None:
        yield
        return
    token = _COMMAND.set({})
    time_token = _COMMAND_TIME.set(datetime.now(timezone.utc))
    try:
        yield
    finally:
        _COMMAND.reset(token)
        _COMMAND_TIME.reset(time_token)


def command_time() -> datetime:
    """Keep derived memory previews/writes on one command clock."""
    return _COMMAND_TIME.get() or datetime.now(timezone.utc)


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
           *fields(definition, 'system_prompt', 'description', 'repos', 'model', 'model_provider', 'display_name', 'executor'))


# These trees name exact schema paths, not globally privileged spellings.
# Lists declare arrays, dicts declare objects (including '*' map members).
# A type mismatch loses all descendant exemptions. Projection never changes
# the original protocol bytes or performs the owner's schema validation.
_REFERENCE = object()
_INTEGER = object()
_PROTOCOL = object()
_INPUT = object()
_ATTACHMENT = {'storage_key': _REFERENCE}
_LEG = {'agent': _REFERENCE, 'attachments': [_ATTACHMENT]}
_CHILD = {**_LEG, 'revisit_of_task_id': _REFERENCE, 'then': [_LEG]}
_DECISION = {
    **_CHILD, 'action': _REFERENCE, 'children': [_CHILD],
    'workflow': _PROTOCOL, 'workflows': [_PROTOCOL],
    'run_ids': [_REFERENCE], 'consume_notifications': [_REFERENCE],
}
_DEFINITION_PIN = {**dict.fromkeys(('identity', 'definition_digest', 'source_digest',
    'compiler', 'validator', 'interpreter', 'capabilities'), _REFERENCE), 'version': _INTEGER}
_SETTINGS_PIN = {'generation': _INTEGER, 'snapshot_digest': _REFERENCE}
_BINDING = {'role': _REFERENCE, 'principal': _REFERENCE}
_OUTPUT_REF = {**dict.fromkeys(('slot', 'contract', 'producer_visit', 'task_id', 'session_id',
    'digest'), _REFERENCE), **dict.fromkeys(('epoch', 'version', 'result_id'), _INTEGER)}
_SEQUENTIAL_START = {
    'format': _REFERENCE, 'operation_key': _REFERENCE, 'definition': _DEFINITION_PIN,
    'settings': _SETTINGS_PIN, 'bindings': [_BINDING],
}
_RESULT = {
    'format': _REFERENCE, 'run_id': _REFERENCE, 'visit_id': _REFERENCE,
    'definition_digest': _REFERENCE, 'input_selection_digest': _REFERENCE,
    'outputs': [_OUTPUT_REF],
    'findings': [{'source_visit': _REFERENCE, 'source_result': _INTEGER}],
    'capability_receipts': [{'check': _REFERENCE, 'evidence_digest': _REFERENCE}],
}
_CODING_START = {
    'format': _REFERENCE, 'operation_key': _REFERENCE,
    'release': {'identity': _REFERENCE, 'version': _INTEGER, 'definition_digest': _REFERENCE},
    'mapping': {'id': _REFERENCE, 'generation': _INTEGER, 'digest': _REFERENCE},
    'settings': _SETTINGS_PIN,
    'implementer_override': dict.fromkeys(('principal', 'team'), _REFERENCE),
    'work': dict.fromkeys(('repository_id', 'object_format', 'base'), _REFERENCE),
}
_HANDOFF = {**dict.fromkeys(('format', 'operation_key', 'activation_id',
    'submission_digest'), _REFERENCE), 'expected_revision': _INTEGER}
_AUTHORITY_PIN = {'namespace': _REFERENCE, 'generation': _INTEGER, 'snapshot_digest': _REFERENCE}
_ROLE_BINDING = dict.fromkeys(('kind', 'principal', 'team'), _REFERENCE)
_ACTIVATION = {
    'format': _REFERENCE, 'operation_key': _REFERENCE, 'instance_id': _REFERENCE,
    'expected_activation_revision': _INTEGER,
    'template': {'identity_id': _REFERENCE, 'version': _INTEGER, 'definition_digest': _REFERENCE},
    'authority': _AUTHORITY_PIN, 'bindings': {'*': _ROLE_BINDING},
    'eligible_replacements': {'*': [_ROLE_BINDING]},
    'inputs': [_INPUT],
}
_EVALUATION = {**dict.fromkeys(('activation_id', 'contract_digest', 'contract_id', 'contract_version',
    'executor_kind', 'manager_session_id', 'model_id', 'policy_digest', 'provider_id', 'release_id',
    'root_task_id', 'policy_version'), _REFERENCE), 'activation_epoch': _INTEGER}
# The native v1 proof uses a string policy_version; v2 declares an integer.
_EVALUATION_V2 = {**_EVALUATION, 'policy_version': _INTEGER}
_PROTOCOLS = {
    'workflow-sequential-start@1': _SEQUENTIAL_START,
    'workflow-sequential-start@2': {**{key: rule for key, rule in _SEQUENTIAL_START.items() if key != 'bindings'},
                                    'role_overrides': [_BINDING]},
    'workflow-sequential-result@1': {**_RESULT, 'outputs': [{key: rule for key, rule in _OUTPUT_REF.items() if key != 'version'}]},
    'workflow-sequential-result@2': {**{key: rule for key, rule in _RESULT.items() if key != 'capability_receipts'},
                                     'outputs': [{key: rule for key, rule in _OUTPUT_REF.items() if key != 'epoch'}]},
    'workflow-sequential-callback@2': {'format': _REFERENCE},
    'workflow-sequential-control@2': {**dict.fromkeys(('format', 'run_id', 'operation_key',
        'expected_held_event_id', 'action', 'target_agent_id'), _REFERENCE), 'expected_cas': _INTEGER},
    'workflow-coding-start@1': {key: rule for key, rule in _CODING_START.items() if key != 'settings'},
    'workflow-coding-start@2': _CODING_START,
    'workflow-author-handoff-command@1': _HANDOFF,
    'workflow-author-handoff-command@2': _HANDOFF,
    **{f'workflow-activation-request@{version}': _ACTIVATION for version in (2, 3, 4)},
    'workflow-document-revision-command@1': {**dict.fromkeys(('format', 'operation_key', 'instance_id',
        'activation_id', 'predecessor_submission_id', 'predecessor_submission_digest',
        'predecessor_round_id'), _REFERENCE), 'authority': _AUTHORITY_PIN, 'expected_revision': _INTEGER},
    'workflow-author-revision-command@1': {**dict.fromkeys(('format', 'operation_key',
        'revision_operation_id', 'submission_digest'), _REFERENCE), 'expected_revision': _INTEGER},
}


def _control_shape(value: object) -> dict:
    if not isinstance(value, dict) or not isinstance(value.get('format'), str):
        return {}
    return _PROTOCOLS.get(value['format'], {})


def _decision_shape(value: object) -> dict:
    if not isinstance(value, dict):
        return {}
    action = value.get('action')
    if action == 'delegate':
        return {key: _DECISION[key] for key in ('action', 'agent', 'attachments', 'then', 'revisit_of_task_id')}
    if action in ('fanout', 'parallel'):
        return {key: _DECISION[key] for key in ('action', 'children')}
    if action in ('done', 'escalate', 'supersede'):
        return {'action': _REFERENCE}
    if action == 'workflow_start':
        return {key: _DECISION[key] for key in ('action', 'workflow', 'workflows', 'consume_notifications')}
    if action == 'workflow_control':
        return {key: _DECISION[key] for key in ('action', 'workflow', 'consume_notifications')}
    if action == 'workflow_wait':
        return {key: _DECISION[key] for key in ('action', 'run_ids', 'consume_notifications')}
    return {}


def authored_control(value: object, *, shape: dict | None = None):
    """Scan every key/leaf except exact declared routing/proof locations.

    Arbitrary maps do not inherit protocol exemptions from their member names
    or a nested discriminator. Container rules only apply at declared paths.
    """
    if not isinstance(value, (dict, list)):
        return value
    result = {} if isinstance(value, dict) else []
    pending = [(value, result, _control_shape(value) if shape is None else shape)]
    while pending:
        source, target, shape = pending.pop()
        if not ((isinstance(source, dict) and isinstance(shape, dict))
                or (isinstance(source, list) and isinstance(shape, list))):
            shape = {}
        pairs = source.items() if isinstance(source, dict) else enumerate(source)
        for key, item in pairs:
            rule = (shape.get(key, shape.get('*', {})) if isinstance(source, dict)
                    else shape[0] if isinstance(shape, list) else {})
            if rule is _PROTOCOL:
                rule = _control_shape(item)
            elif rule is _INPUT:
                kind = item.get('kind') if isinstance(item, dict) else None
                names = {'task-attachment': ('kind', 'task_id', 'storage_key', 'sha256'),
                         'thread-attachment': ('kind', 'thread_id', 'attachment_id', 'sha256')}
                rule = dict.fromkeys(names.get(kind, ()) if isinstance(kind, str) else (), _REFERENCE)
                if rule:
                    rule['recipients'] = [_REFERENCE]
            if (rule is _REFERENCE and isinstance(item, str)) or (rule is _INTEGER and type(item) is int):
                continue
            if isinstance(item, (dict, list)):
                child = {} if isinstance(item, dict) else []
                pending.append((item, child, rule if isinstance(rule, (dict, list)) else {}))
            else:
                child = item
            if isinstance(target, dict):
                target[key] = child
            else:
                target.append(child)
    return result


def workflow_content(root: Path, value: object, *, decision: bool = False) -> None:
    """Check accepted workflow prose and documented decoded content carriers.

    Never rewrite canonical bytes or digests. Malformed carriers keep the
    existing owner's validation error; this helper grants no parsing authority.
    """
    import base64
    import json

    snapshot = snapshot_for(root)
    refuse(snapshot, authored_control(value, shape=_decision_shape(value) if decision else None))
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
                elif isinstance(child, (dict, list)):
                    pending.append(child)


def completion_content(root: Path, body: object, *, workflow: bool = False) -> None:
    import json

    admit(root, *fields(body, 'output_summary', 'risks_flagged', 'dependencies',
                       'suggested_reviewer_focus', 'verdict', 'output_dir'))
    evaluation = getattr(body, 'manager_self_evaluation', None)
    evaluation_shape = (_EVALUATION_V2 if isinstance(evaluation, dict)
                        and evaluation.get('contract_id') == 'authority_policy_v2' else _EVALUATION)
    refuse(snapshot_for(root), authored_control(evaluation, shape=evaluation_shape))
    decision = getattr(body, 'decision', None)
    workflow_content(root, decision.model_dump(mode='json') if hasattr(decision, 'model_dump') else decision, decision=True)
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

    def plain(value):
        if hasattr(value, 'model_dump'):
            return value.model_dump(mode='json')
        return asdict(value) if is_dataclass(value) else value

    # DependencyRecord declares this proof at dependencies[].sha256 only.
    # input_options and undeclared dependency members remain fully scanned.
    dependencies = plain(fields(entry, 'dependencies')[0])
    if isinstance(dependencies, list):
        dependencies = [{key: value for key, value in plain(item).items()
                         if key != 'sha256' or isinstance(value, (dict, list))}
                        if isinstance(plain(item), dict) else item for item in dependencies]
    return (*[plain(item) for item in fields(entry, 'name', 'executable', 'version',
              'intended_profile_name', 'input_options')], dependencies)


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
