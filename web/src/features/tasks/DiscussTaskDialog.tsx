/**
 * THR-441 slice 4: the one shared "Discuss task" composer, opened from the
 * task detail header and from the empty Thread cell of the Tasks list.
 *
 * Contract (slice-3 API, PRD v0.2 FR2-FR5):
 *   - Preview is automatic and effect-free; send is one explicit click whose
 *     label names the destination ("Create thread and send" / "Link and send").
 *   - The exact command and its request key are stored (per desktop target,
 *     org, selected step and request key) before sending and kept until a
 *     receipt proves the outcome. A lost response is recovered by the receipt
 *     read (DiscussionRecovery), never by resending. Cancel performs no request.
 *   - The default subject is the task ID only: brief text is never copied
 *     into a thread subject the card itself would withhold.
 *   - A stale preview (409 preview_changed) needs a fresh preview and another
 *     explicit click; a refusal keeps the text and shows the reason. A 403 or
 *     409 refusal also keeps the unsent form as a separate draft (never a
 *     command) so a reload restores it; it is never sent without a fresh
 *     preview and another click, and can be discarded.
 *   - A preview showing an existing link, or a direct already_linked refusal,
 *     refreshes the task views and hides Discuss task for the steps it names.
 */
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, ExternalLink } from 'lucide-react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/design-system/primitives/Dialog';
import { Button } from '@/design-system/primitives/Button';
import { Input } from '@/design-system/primitives/Input';
import { SegmentedControl } from '@/design-system/primitives/SegmentedControl';
import { FormField } from '@/design-system/patterns/FormField';
import { IdBadge } from '@/design-system/patterns/IdBadge';
import { WorkflowTaskStatusBadge } from '@/shared/workflows/WorkflowRunSteps';
import { MentionTextarea } from '@/design-system/patterns/MentionTextarea';
import { RecipientsInput } from '@/design-system/patterns/RecipientsInput';
import { ApiError } from '@/lib/api';
import type { AgentSummary, DiscussionTaskCard, TaskRecord, ThreadRecord } from '@/lib/api/types';
import { useAgentsList } from '@/hooks/agents';
import { useIdentityOptions, useReadIdentities } from '@/hooks/identities';
import { useTaskDiscussion, type DiscussionDraftArgs, type DiscussionPreviewResult } from '@/hooks/tasks';
import { useThreadRoutes, useThreadsInfiniteList } from '@/hooks/threads';
import { useTranslation } from '@/hooks/i18n';
import { IdentityName } from '@/shared/identities/IdentityName';
import type { MessageKey, MessageParams } from '@/lib/i18n';
import { useOrgSlug } from '@/lib/orgSlug';
import { useTargetIdentity } from '@/lib/native/hooks';
import { currentTargetIdentity } from '@/lib/native/target';
import { DiscussionRecovery } from './DiscussionRecovery';
import {
  clearPendingDiscussion,
  clearRefusedDiscussionDraft,
  activeForm,
  markInFlight,
  newRequestKey,
  noteDiscussionWinner,
  readRefusedDiscussionDraft,
  usePendingDiscussions,
  writePendingDiscussion,
  convertRefusedDiscussion,
  removeSensitiveCopies,
  type DiscussionFormDraft,
  type DiscussionBodyText,
  type DiscussionScope,
  type PendingDiscussionSend,
  type RefusedDiscussionDraft,
} from './discussionStore';

interface Props {
  /** The selected task (any step of the tree). */
  task: TaskRecord;
  onClose: () => void;
  /** Called once with the destination after THIS dialog's own send committed. */
  onCommitted: (threadId: string) => void;
  /**
   * A proven-undelivered stored draft reopened for editing (fresh preview
   * required). Its record is kept until this dialog stores a new command.
   */
  editing?: PendingDiscussionSend;
  /**
   * The specific refused-send draft to restore (task detail's Edit). Without
   * it nothing is restored: a plain open starts its own new draft, so it can
   * never replace or remove another composer's draft.
   */
  draft?: RefusedDiscussionDraft;
  /**
   * The page's authoritative task or chain read is failing. The composer stays
   * open with its text (and `task` is the last snapshot of this step), but
   * nothing can be sent until both reads recover.
   */
  unavailable?: boolean;
}

type Notice =
  | { kind: 'message'; key: MessageKey; params?: MessageParams; threadId?: string }
  | { kind: 'raw'; text: string };

type Phase = 'edit' | 'sending';

/** Where the composer's text came from (its one saved copy), if anywhere. */
type RecoverySource =
  | { kind: 'draft'; id: string; form: DiscussionFormDraft }
  | { kind: 'pending'; record: PendingDiscussionSend };

const PREVIEW_DEBOUNCE_MS = 450;
/** Automatic re-previews of one unchanged draft before an explicit refresh is required. */
const MAX_AUTO_REFRESH = 3;

/** Preview refusals meaning the text itself was rejected as sensitive. */
const SENSITIVE_CODES = new Set(['org_secret_content_refused', 'reserved_content']);

const REFUSAL_KEYS: Record<string, MessageKey> = {
  preview_changed: 'tasks.discuss.error.previewChanged',
  already_linked: 'tasks.discuss.error.alreadyLinked',
  discussion_unavailable: 'tasks.discuss.error.unavailable',
  destination_unavailable: 'tasks.discuss.error.destinationUnavailable',
  request_key_conflict: 'tasks.discuss.error.keyConflict',
  human_only: 'tasks.discuss.error.humanOnly',
  reserved_content: 'tasks.discuss.error.reservedContent',
  invalid_body_mention: 'tasks.discuss.error.invalidMention',
  former_name: 'tasks.discuss.error.formerNameGeneric',
  naming_unavailable: 'tasks.discuss.error.namingUnavailable',
  org_secret_content_refused: 'tasks.discuss.error.secretContent',
  invalid_task_id: 'tasks.discuss.error.generic',
  invalid_request_key: 'tasks.discuss.error.generic',
};

/**
 * Guest seat states reuse the thread rail's catalog keys (features/threads
 * guestSeatState.ts; features may not import each other). Unknown codes stay
 * verbatim.
 */
const GUEST_STATE_KEYS: Record<string, MessageKey> = {
  invited: 'threads.page.guest.state.invited',
  joined: 'threads.page.guest.state.joined',
  listening: 'threads.page.guest.state.listening',
  ended: 'threads.page.guest.state.ended',
};

/**
 * Refusals whose unsent form is kept as a draft across reload: a 403, or a
 * 409 after a valid preview. A stored-secret refusal is never written.
 */
function keepsRefusedDraft(err: unknown): boolean {
  if (!(err instanceof ApiError)) return false;
  if (err.code === 'org_secret_content_refused') return false;
  return err.status === 403 || err.status === 409;
}

const INELIGIBLE_KEYS: Record<string, MessageKey> = {
  thread_archived: 'tasks.discuss.ineligible.archived',
  guest_audience: 'tasks.discuss.ineligible.guests',
  agent_unavailable: 'tasks.discuss.ineligible.agentUnavailable',
};

/** Committed tokens resolve to permanent IDs; any unknown token blocks the draft. */
function resolveAgentIds(raw: string, agents: { name: string; addressable_name?: string | null }[]): { ids: string[]; unknown: string[] } {
  const ids: string[] = [];
  const unknown: string[] = [];
  for (const token of raw.split(',').map((s) => s.trim().replace(/^@/, '')).filter(Boolean)) {
    const lower = token.toLowerCase();
    const match = agents.find((a) => a.name.toLowerCase() === lower || a.addressable_name?.toLowerCase() === lower);
    if (!match) unknown.push(token);
    else if (!ids.includes(match.name)) ids.push(match.name);
  }
  return { ids, unknown };
}

function draftBody(form: DiscussionFormDraft, agentIds: string[]): DiscussionDraftArgs | null {
  if (!form.question.trim()) return null;
  if (form.mode === 'new') {
    if (!form.subject.trim() || agentIds.length === 0) return null;
    return { question: form.question, new: { subject: form.subject, agent_ids: agentIds } };
  }
  return form.threadId ? { question: form.question, existing: { thread_id: form.threadId } } : null;
}

/** The destination text and question a preview or send body carries. */
function bodyText(body: DiscussionDraftArgs): DiscussionBodyText {
  return body.new
    ? { mode: 'new', subject: body.new.subject, threadId: null, question: body.question }
    : { mode: 'existing', subject: '', threadId: body.existing?.thread_id ?? null, question: body.question };
}

function errorCode(err: unknown): string | null {
  if (err instanceof ApiError) return err.code;
  const code = (err as { code?: unknown } | null)?.code;
  return typeof code === 'string' ? code : null;
}

function errorDetail(err: unknown): Record<string, unknown> {
  const detail = err instanceof ApiError ? err.detail : null;
  return detail && typeof detail === 'object' ? (detail as Record<string, unknown>) : {};
}

const text = (value: unknown): string => (typeof value === 'string' ? value.trim() : '');

/**
 * True only when the daemon (or the native pre-forward fence) definitively
 * answered without committing. Anything else may have committed and is
 * resolved through the receipt read.
 */
function isDefinitiveRefusal(err: unknown): boolean {
  if (!(err instanceof ApiError)) return false;
  if (err.status === 499 || err.status === 408) return false;
  if (err.status >= 400 && err.status < 500) return true;
  return err.status === 503 && err.code !== null && err.code !== '';
}

/** Discussion-owned copy: named details only when the server supplied them, else the localized fallback. */
function noticeFor(err: unknown): Notice {
  const code = errorCode(err);
  const detail = errorDetail(err);
  if (code === 'already_linked') {
    const threadId = text(detail.thread_id) || undefined;
    return { kind: 'message', key: 'tasks.discuss.error.alreadyLinked', params: { thread: threadId ?? '' }, threadId };
  }
  if (code === 'former_name') {
    const address = text(detail.address);
    const id = text(detail.canonical_id);
    const current = text(detail.current_name) || id;
    if (address && id) return { kind: 'message', key: 'tasks.discuss.error.formerName', params: { address, current, id } };
  }
  if (code === 'invalid_body_mention') {
    const address = text(detail.address);
    const suggestions = Array.isArray(detail.suggestions) ? detail.suggestions.filter((s): s is string => typeof s === 'string' && s.length > 0) : [];
    if (address && suggestions.length > 0) {
      return { kind: 'message', key: 'tasks.discuss.error.invalidMentionSuggest', params: { address, suggestions: suggestions.join(', ') } };
    }
    if (address) return { kind: 'message', key: 'tasks.discuss.error.invalidMentionNamed', params: { address } };
  }
  if (code && Object.prototype.hasOwnProperty.call(REFUSAL_KEYS, code)) return { kind: 'message', key: REFUSAL_KEYS[code] };
  if (code) return { kind: 'raw', text: code };
  return { kind: 'message', key: 'tasks.discuss.error.generic' };
}

function emptyForm(task: TaskRecord, agents: AgentSummary[], subject: string): DiscussionFormDraft {
  const owner = task.assigned_agent && agents.some((a) => a.name === task.assigned_agent) ? task.assigned_agent : '';
  return { mode: 'new', subject, agents: owner, threadId: null, question: '' };
}

export function DiscussTaskDialog({ task, onClose, onCommitted, editing, draft, unavailable = false }: Props): JSX.Element {
  const { t, render } = useTranslation();
  const slug = useOrgSlug() ?? '';
  const taskId = task.task_id;
  const target = useTargetIdentity();
  const actions = useTaskDiscussion(taskId);
  const readIdentities = useReadIdentities();
  const threadRoutes = useThreadRoutes();
  const agentsQuery = useAgentsList();
  const agents = useMemo(() => agentsQuery.data?.agents ?? [], [agentsQuery.data]);
  const agentOptions = useIdentityOptions(agents);
  const idBase = useId();
  // The refused-send draft task detail asked to edit is restored once (read
  // again by its own identity, so a discarded draft is not revived). It is
  // never sent from here without a fresh preview and an explicit click.
  const [initialDraft] = useState(() => (
    !editing && draft && target ? readRefusedDiscussionDraft({ target, slug, taskId }, draft.id) : null
  ));
  // The composer's ONE recovery source: the saved copy its text came from (a
  // refused-send draft or a proven-undelivered stored command), or none. It
  // stays stored until a new command replaces it. Switching to another source
  // releases this one without deleting it.
  const [source, setSource] = useState<RecoverySource | null>(() => (
    editing ? { kind: 'pending', record: editing } : initialDraft ? { kind: 'draft', id: initialDraft.id, form: initialDraft.form } : null
  ));
  const sourceKey = source?.kind === 'pending' ? source.record.command.request_key : null;
  const allRecords = usePendingDiscussions(target, slug, taskId);
  const records = useMemo(() => allRecords.filter((r) => r.command.request_key !== sourceKey), [allRecords, sourceKey]);
  // An earlier command for this step is still unresolved: no second send until its receipt is known.
  const blocked = records.some((r) => !r.undelivered);

  // This composer's own draft is its draft source (restored, or written by
  // its own refused send, always under a new draft ID). A later send, Discard
  // or sensitive preview removes only that draft, and only while its stored
  // copy is still the version this composer knows; never another tab's,
  // composer's or source's draft for the same step.
  const [restored, setRestored] = useState(initialDraft !== null);
  const [form, setForm] = useState<DiscussionFormDraft | null>(editing?.form ?? initialDraft?.form ?? null);
  // Bumped on every source switch: a preview from before it never confirms a
  // send, even for an identical body.
  const [sourceEpoch, setSourceEpoch] = useState(0);
  const [phase, setPhase] = useState<Phase>('edit');
  const [notice, setNotice] = useState<Notice | null>(null);
  const [search, setSearch] = useState('');
  const [preview, setPreview] = useState<{ key: string; value: DiscussionPreviewResult } | null>(null);
  const [previewError, setPreviewError] = useState<Notice | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [clock, setClock] = useState<'ok' | 'skewed' | 'expired'>('ok');
  // The eligible preview that expired after the automatic renewals: it cannot
  // confirm a send; only a newer preview (from Refresh) can.
  const [expiredPreview, setExpiredPreview] = useState<DiscussionPreviewResult | null>(null);
  // The dialog's Retry is re-reading the task and chain. Send stays closed
  // until the LATEST Retry proves both reads current (a failure keeps it closed
  // and Retry offered); an older overlapping Retry can never clear it.
  const [recovering, setRecovering] = useState(false);
  const recoveringRef = useRef(false);
  const recoveryRun = useRef(0);
  const autoRefreshes = useRef(0);
  const submittingRef = useRef(false);
  const aliveRef = useRef(true);
  // The request key of the command this mounted composer sent and still owns.
  const ownedKeyRef = useRef<string | null>(null);
  useEffect(() => () => { aliveRef.current = false; }, []);

  const defaultSubject = t('tasks.discuss.defaultSubject', { task: taskId });
  // Preselect the assignee once the roster is known (never over a restored draft).
  useEffect(() => {
    if (form === null && !agentsQuery.isLoading) setForm(emptyForm(task, agents, defaultSubject));
  }, [form, agentsQuery.isLoading, task, agents, defaultSubject]);
  const current = form ?? emptyForm(task, agents, defaultSubject);
  const update = (patch: Partial<DiscussionFormDraft>) => {
    setNotice(null);
    setForm({ ...current, ...patch });
  };

  const resolved = resolveAgentIds(current.agents, agentOptions);
  const body = draftBody(current, resolved.unknown.length ? [] : resolved.ids);
  const bodyKey = body ? JSON.stringify(body) : null;
  const locked = phase !== 'edit';
  // The saved copy's own body: a preview of exactly this body (whatever was
  // clicked or retyped on the way) is that saved copy's preview.
  const sourceForm = source ? (source.kind === 'pending' ? source.record.form : source.form) : null;
  const sourceAgents = sourceForm ? resolveAgentIds(sourceForm.agents, agentOptions) : null;
  const sourceBody = sourceForm && sourceAgents ? draftBody(activeForm(sourceForm), sourceAgents.unknown.length ? [] : sourceAgents.ids) : null;
  const sourceBodyKey = sourceBody ? JSON.stringify(sourceBody) : null;
  // Read by the preview callback, which must not restart on these changes.
  const savedRef = useRef({ source, sourceBodyKey });
  savedRef.current = { source, sourceBodyKey };

  // The server named the tree's destination: refresh the task views through
  // the existing invalidation path (once per winner per tab) and hide Discuss
  // task for these steps. Never navigates, resends or marks this text sent.
  const knowWinner = useCallback((threadId: string, rootId: string) => {
    if (!target || !threadId) return;
    if (noteDiscussionWinner(target, slug, [taskId, rootId], threadId)) void actions.settled(threadId).catch(() => undefined);
  }, [target, slug, taskId, actions]);

  const discardRestored = () => {
    if (target && source?.kind === 'draft') void clearRefusedDiscussionDraft({ scope: { target, slug, taskId }, id: source.id, form: source.form });
    setSource(null);
    setRestored(false);
    setNotice(null);
    setForm(emptyForm(task, agents, defaultSubject));
  };

  const handleError = useCallback((err: unknown): Notice => {
    // A former name means our identity data is stale: refresh it (read-only).
    if (errorCode(err) === 'former_name' && slug) void readIdentities.mutateAsync({ slug }).catch(() => undefined);
    return noticeFor(err);
  }, [readIdentities, slug]);

  // Every edit starts a new automatic-refresh budget.
  useEffect(() => { autoRefreshes.current = 0; }, [bodyKey]);

  // Effect-free preview, debounced and aborted on every draft change.
  useEffect(() => {
    if (locked || bodyKey === null) {
      setPreviewLoading(false);
      return;
    }
    const controller = new AbortController();
    setPreviewLoading(true);
    setPreviewError(null);
    const timer = window.setTimeout(() => {
      const previewKey = `${sourceEpoch}:${bodyKey}`;
      actions.preview(JSON.parse(bodyKey) as DiscussionDraftArgs, controller.signal).then(
        (value) => {
          if (controller.signal.aborted) return;
          if (!('audience' in value)) knowWinner(value.thread_id, value.root_id);
          setPreview({ key: previewKey, value });
          setPreviewLoading(false);
        },
        (err: unknown) => {
          if (controller.signal.aborted) return;
          // The previewed content was rejected as sensitive: every stored
          // copy of exactly this body (command or draft, in any tab) is
          // removed under the lock; the text stays only in this dialog.
          // Matched by the previewed body, never by which controls were clicked.
          if (target && SENSITIVE_CODES.has(errorCode(err) ?? '')) {
            void removeSensitiveCopies(target, slug, bodyText(JSON.parse(bodyKey) as DiscussionDraftArgs));
            const saved = savedRef.current;
            if (saved.source && saved.sourceBodyKey === bodyKey) {
              setRestored(false);
              setSource(null);
            }
          }
          setPreview(null);
          setPreviewError(handleError(err));
          setPreviewLoading(false);
        },
      );
    }, PREVIEW_DEBOUNCE_MS);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [actions, bodyKey, locked, refresh, sourceEpoch]);

  const shown = preview && preview.key === `${sourceEpoch}:${bodyKey}` ? preview.value : null;
  const eligible = shown && shown.eligible ? shown : null;

  // Expiry is enforced by the server. Locally an expiring preview is refreshed
  // a bounded number of times; a preview already "expired" on arrival means
  // this device's clock is ahead, so nothing auto-refreshes (no loop) and the
  // Founder gets an explicit refresh action instead.
  useEffect(() => {
    if (!eligible) {
      setClock('ok');
      return;
    }
    const ms = eligible.expires_at * 1000 - Date.now();
    if (ms <= 0) {
      setClock('skewed');
      return;
    }
    setClock('ok');
    const timer = window.setTimeout(() => {
      if (autoRefreshes.current >= MAX_AUTO_REFRESH) {
        setExpiredPreview(eligible);
        setClock('expired');
        return;
      }
      autoRefreshes.current += 1;
      setRefresh((n) => n + 1);
    }, ms);
    return () => window.clearTimeout(timer);
  }, [eligible]);

  const refreshPreview = () => {
    autoRefreshes.current = 0;
    setClock('ok');
    setRefresh((n) => n + 1);
  };

  const retryReads = () => {
    const run = recoveryRun.current + 1;
    recoveryRun.current = run;
    recoveringRef.current = true;
    setRecovering(true);
    void actions.refresh().then((current) => current, () => false).then((current) => {
      // Only the latest Retry decides; a failed or still-fetching read keeps Send closed.
      if (!aliveRef.current || run !== recoveryRun.current || !current) return;
      recoveringRef.current = false;
      setRecovering(false);
    });
  };

  // An expired preview (after the automatic renewals) no longer confirms a send.
  const confirmable = eligible && eligible !== expiredPreview ? eligible : null;

  const send = async () => {
    if (submittingRef.current || recoveringRef.current || !confirmable || !body || blocked || unavailable || !target) return;
    submittingRef.current = true;
    const scope: DiscussionScope = { target, slug, taskId };
    const sent: PendingDiscussionSend = {
      scope,
      // Only the reviewed destination's fields: never hidden text from the other one.
      form: activeForm(current),
      command: { ...body, preview_digest: confirmable.preview_digest, request_key: newRequestKey(confirmable.expires_at) },
      savedAt: Date.now(),
    };
    const key = sent.command.request_key;
    markInFlight(key, true);
    try {
      // The new stored command now holds this text: in the same lock hold the
      // source it was edited from (only that one, and only while its stored
      // copy is still the version this composer knows) is removed.
      await writePendingDiscussion(sent, source?.kind === 'pending'
        ? { pending: source.record }
        : source?.kind === 'draft' ? { draft: { scope, id: source.id, form: source.form } } : {});
    } catch {
      markInFlight(key, false);
      if (aliveRef.current) setNotice({ kind: 'message', key: 'tasks.discuss.error.storage' });
      submittingRef.current = false;
      return;
    }
    // This mounted composer owns exactly this unresolved command until it unmounts.
    ownedKeyRef.current = key;
    setSource(null);
    setRestored(false);
    setNotice(null);
    setPhase('sending');
    const onTarget = () => currentTargetIdentity() === target;
    try {
      const receipt = await actions.commit(sent.command);
      // Fence: a completion after a target switch belongs to the original target's record.
      if (!onTarget()) return;
      await clearPendingDiscussion(sent);
      await actions.settled(receipt.thread_id).catch(() => undefined);
      // Only this still-open composer, on its original target, closes and navigates.
      if (aliveRef.current && onTarget()) onCommitted(receipt.thread_id);
    } catch (err) {
      if (!onTarget()) return;
      if (isDefinitiveRefusal(err)) {
        if (errorCode(err) === 'org_secret_content_refused') {
          // Refused as sensitive: no copy of this body is kept anywhere.
          await removeSensitiveCopies(target, slug, bodyText(sent.command));
        } else if (keepsRefusedDraft(err)) {
          // The unsent form survives reload as a draft (never as a command)
          // only if, under the lock, this composer is still mounted and still
          // owns this exact unresolved command. A late refusal (composer
          // closed, or the command removed or resolved in another tab) writes
          // nothing durable: an open composer keeps the text in memory only.
          const draft = await convertRefusedDiscussion(sent, errorCode(err), () => aliveRef.current && ownedKeyRef.current === key);
          if (draft && aliveRef.current) {
            // That draft is now this composer's draft and source: if the fresh
            // preview below rejects the same body as sensitive, it is removed again.
            setSource({ kind: 'draft', id: draft.id, form: draft.form });
          }
        } else {
          await clearPendingDiscussion(sent);
        }
        if (errorCode(err) === 'already_linked') {
          const detail = errorDetail(err);
          knowWinner(text(detail.thread_id), text(detail.root_id));
        }
        if (!aliveRef.current) return;
        setPreview(null);
        setNotice(handleError(err));
        refreshPreview();
      }
      // Otherwise the stored command is resolved by its receipt in DiscussionRecovery.
    } finally {
      markInFlight(key, false);
      submittingRef.current = false;
      if (aliveRef.current) setPhase('edit');
    }
  };

  // ---- existing-thread search (open, same-org list; eligibility via preview)
  const threadsQuery = useThreadsInfiniteList('open');
  const threads = useMemo(() => {
    const all = threadsQuery.data?.pages.flatMap((p) => p.threads) ?? [];
    const q = search.trim().toLowerCase();
    return q ? all.filter((th) => th.thread_id.toLowerCase().includes(q) || th.subject.toLowerCase().includes(q)) : all;
  }, [threadsQuery.data, search]);

  const renderNotice = (n: Notice) => {
    if (n.kind === 'raw') return n.text;
    if (n.threadId) {
      return render(n.key, {
        ...n.params,
        thread: <Link className="underline" to={threadRoutes.detail(n.threadId)}>{n.threadId}</Link>,
      });
    }
    return t(n.key, n.params);
  };

  const submitLabel = current.mode === 'new' ? t('tasks.discuss.submitNew') : t('tasks.discuss.submitExisting');
  const subjectId = `${idBase}-subject`;
  const agentsId = `${idBase}-agents`;
  const searchId = `${idBase}-search`;
  const questionId = `${idBase}-question`;

  return (
    <Dialog open onOpenChange={(open) => { if (!open && phase !== 'sending') onClose(); }}>
      <DialogContent closeLabel={t('common.close')} className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t('tasks.discuss.title')}</DialogTitle>
          <DialogDescription>
            {render('tasks.discuss.description', { task: <span className="text-id-task font-mono">{taskId}</span> })}
          </DialogDescription>
        </DialogHeader>

        <div className="flex min-w-0 flex-col gap-3">
          {target && (
            <DiscussionRecovery
              scope={{ target, slug, taskId }}
              records={records}
              latest={unavailable ? null : { discussion: task.discussion }}
              onEdit={(record) => {
                if (locked) return;
                // Switch to this one source: the previous one (a restored or
                // just-written draft) is released, NOT deleted. Any preview is invalidated, so
                // a fresh preview and an explicit click are required.
                setNotice(null);
                setForm(record.form);
                setSource({ kind: 'pending', record });
                setRestored(false);
                setPreview(null);
                setExpiredPreview(null);
                autoRefreshes.current = 0;
                setSourceEpoch((n) => n + 1);
              }}
            />
          )}
          {blocked && <p className="text-text-secondary text-xs">{t('tasks.discuss.recovery.blocksSend')}</p>}
          {restored && (
            <div role="status" className="border-border-default bg-surface-raised flex min-w-0 flex-wrap items-center gap-2 rounded-md border p-2.5">
              <p className="text-text-secondary min-w-0 flex-1 text-xs break-words">{t('tasks.discuss.draft.restored')}</p>
              <Button type="button" size="sm" variant="ghost" onClick={discardRestored} disabled={locked}>{t('tasks.discuss.recovery.discard')}</Button>
            </div>
          )}
          {/* The page's own Retry sits behind this modal: re-read the task and chain here, keeping the draft. */}
          {(unavailable || recovering) && (
            <div className="flex flex-wrap items-center gap-2">
              <p role="status" className="text-text-secondary min-w-0 flex-1 text-xs">{t('tasks.discuss.viewUnavailable')}</p>
              <Button size="sm" variant="outline" onClick={retryReads}>{t('common.retry')}</Button>
            </div>
          )}

          <fieldset className="flex min-w-0 flex-col gap-2">
            <legend className="text-text-secondary mb-1 text-xs font-semibold tracking-wider uppercase">
              {t('tasks.discuss.destination')}
            </legend>
            <SegmentedControl
              aria-label={t('tasks.discuss.destination')}
              value={current.mode}
              onValueChange={(mode) => update({ mode })}
              options={[
                { value: 'new' as const, label: t('tasks.discuss.modeNew'), disabled: locked },
                { value: 'existing' as const, label: t('tasks.discuss.modeExisting'), disabled: locked },
              ]}
            />
          </fieldset>

          {current.mode === 'new' ? (
            <>
              <FormField label={t('tasks.discuss.subject')} htmlFor={subjectId}>
                <Input id={subjectId} value={current.subject} onChange={(e) => update({ subject: e.target.value })} disabled={locked} />
              </FormField>
              <FormField label={t('tasks.discuss.agents')} htmlFor={agentsId}>
                <RecipientsInput
                  id={agentsId}
                  value={current.agents}
                  onChange={(agentsValue) => update({ agents: agentsValue })}
                  agents={agentOptions}
                  restrictToOptions
                  disabled={locked}
                  ariaDescribedBy={`${agentsId}-hint`}
                  mentionListLabel={t('threads.newThread.mentionList')}
                />
                <p id={`${agentsId}-hint`} className="text-text-muted text-xs">
                  {resolved.unknown.length > 0
                    ? t('tasks.discuss.agentsUnknown', { names: resolved.unknown.join(', ') })
                    : task.assigned_agent && !agents.some((a) => a.name === task.assigned_agent) && !agentsQuery.isLoading
                      ? t('tasks.discuss.ownerUnavailable', { agent: task.assigned_agent })
                      : t('tasks.discuss.agentsHint')}
                </p>
              </FormField>
            </>
          ) : (
            <ThreadPicker
              id={searchId}
              search={search}
              onSearch={setSearch}
              threads={threads}
              selected={current.threadId}
              onSelect={(threadId) => update({ threadId })}
              loading={threadsQuery.isLoading}
              error={threadsQuery.isError}
              onRetry={() => void threadsQuery.retry()}
              hasMore={threadsQuery.hasNextPage}
              loadingMore={threadsQuery.isFetchingNextPage}
              onMore={() => void threadsQuery.fetchNextPage()}
              disabled={locked}
            />
          )}

          <FormField label={t('tasks.discuss.question')} htmlFor={questionId}>
            <MentionTextarea
              id={questionId}
              value={current.question}
              onChange={(question) => update({ question })}
              agents={agentOptions}
              placeholder={t('tasks.discuss.questionPlaceholder')}
              mentionListLabel={t('threads.newThread.mentionList')}
              disabled={locked}
              rows={3}
            />
          </FormField>

          <PreviewPanel
            preview={shown}
            loading={previewLoading}
            incomplete={bodyKey === null}
            error={previewError ? renderNotice(previewError) : null}
            clock={clock}
            onRefresh={refreshPreview}
          />
        </div>

        {notice && (
          <p role="alert" className="text-feedback-danger text-sm break-words">{renderNotice(notice)}</p>
        )}

        <DialogFooter>
          <Button variant="ghost" onClick={onClose} disabled={phase === 'sending'}>{t('common.cancel')}</Button>
          <Button onClick={() => void send()} disabled={!confirmable || previewLoading || locked || blocked || unavailable || recovering || !target} loading={phase === 'sending'}>
            {phase === 'sending' ? t('tasks.discuss.sending') : submitLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function ThreadPicker(props: {
  id: string;
  search: string;
  onSearch: (value: string) => void;
  threads: ThreadRecord[];
  selected: string | null;
  onSelect: (threadId: string) => void;
  loading: boolean;
  error: boolean;
  onRetry: () => void;
  hasMore: boolean;
  loadingMore: boolean;
  onMore: () => void;
  disabled: boolean;
}): JSX.Element {
  const { t } = useTranslation();
  return (
    <FormField label={t('tasks.discuss.search')} htmlFor={props.id}>
      <Input
        id={props.id}
        type="search"
        value={props.search}
        onChange={(e) => props.onSearch(e.target.value)}
        placeholder={t('tasks.discuss.searchPlaceholder')}
        disabled={props.disabled}
      />
      {props.loading ? (
        <p className="text-text-muted text-xs">{t('tasks.discuss.threadsLoading')}</p>
      ) : props.threads.length === 0 ? (
        // A failed read shows only its Retry below, not "no match".
        props.error ? null : <p className="text-text-muted text-xs">{t('tasks.discuss.noThreads')}</p>
      ) : (
        <ul role="radiogroup" aria-label={t('tasks.discuss.threadList')} className="border-border-default flex max-h-48 flex-col overflow-y-auto rounded-md border">
          {props.threads.map((th) => {
            const checked = props.selected === th.thread_id;
            return (
              <li key={th.thread_id} className="border-border-default border-b last:border-b-0">
                <button
                  type="button"
                  role="radio"
                  aria-checked={checked}
                  disabled={props.disabled}
                  onClick={() => props.onSelect(th.thread_id)}
                  className={`focus-visible:ring-ring flex w-full min-w-0 flex-col items-start gap-0.5 px-3 py-2 text-left text-sm focus-visible:ring-2 focus-visible:outline-none ${checked ? 'bg-accent-soft' : 'hover:bg-surface-hover'}`}
                >
                  <span className="flex w-full min-w-0 items-center gap-2">
                    <IdBadge id={th.thread_id} kind="thread" />
                    <span className="text-text-primary min-w-0 truncate font-medium">{th.subject}</span>
                  </span>
                  {th.participants.length > 0 && (
                    <span className="text-text-muted w-full truncate text-xs">
                      {th.participants.join(', ')}
                    </span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {/* A failed first page or Load more keeps loaded rows, search, selection and the question; Retry repeats the failed read. */}
      {props.error && !props.loading && (
        <div role="alert" className="flex min-w-0 flex-wrap items-center gap-2">
          <p className="text-feedback-danger min-w-0 flex-1 text-xs">{t('tasks.discuss.threadsError')}</p>
          <Button type="button" size="sm" variant="outline" onClick={props.onRetry} disabled={props.disabled}>{t('common.retry')}</Button>
        </div>
      )}
      {props.hasMore && !props.loading && (
        <Button type="button" size="sm" variant="ghost" className="self-start" onClick={props.onMore} loading={props.loadingMore} disabled={props.disabled || props.error}>
          {t('tasks.discuss.loadMore')}
        </Button>
      )}
    </FormField>
  );
}

function TaskLine({ label, card, link }: { label: string; card: DiscussionTaskCard; link?: boolean }): JSX.Element {
  const { t } = useTranslation();
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <dt className="text-text-muted text-xs">{label}</dt>
      <dd className="flex min-w-0 flex-wrap items-center gap-2">
        {link ? (
          // The server-provided step link opens in a new tab so the draft here is kept.
          <Link
            to={card.href}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={t('tasks.discuss.preview.openStep', { task: card.task_id })}
            className="focus-visible:ring-ring inline-flex min-w-0 items-center gap-1 rounded-sm hover:underline focus-visible:ring-2 focus-visible:outline-none"
          >
            <IdBadge id={card.task_id} kind="task" />
            <ExternalLink className="text-text-muted size-3 shrink-0" aria-hidden />
          </Link>
        ) : (
          <IdBadge id={card.task_id} kind="task" />
        )}
        <WorkflowTaskStatusBadge status={card.status} />
        {card.label !== card.task_id && <span className="text-text-primary min-w-0 break-words">{card.label}</span>}
      </dd>
    </div>
  );
}

function PreviewPanel(props: {
  preview: DiscussionPreviewResult | null;
  loading: boolean;
  incomplete: boolean;
  error: React.ReactNode;
  clock: 'ok' | 'skewed' | 'expired';
  onRefresh: () => void;
}): JSX.Element {
  const { t, render } = useTranslation();
  const threadRoutes = useThreadRoutes();
  const box = 'border-border-default bg-surface-raised flex min-w-0 flex-col gap-3 rounded-md border p-3 text-sm';
  const heading = <h3 className="text-text-secondary text-xs font-semibold tracking-wider uppercase">{t('tasks.discuss.preview.heading')}</h3>;
  if (props.incomplete) {
    return <section className={box}>{heading}<p className="text-text-muted">{t('tasks.discuss.preview.incomplete')}</p></section>;
  }
  if (props.error) {
    return (
      <section className={box}>
        {heading}
        <p className="text-feedback-danger break-words">{props.error}</p>
        <Button type="button" size="sm" variant="outline" className="self-start" onClick={props.onRefresh}>{t('common.retry')}</Button>
      </section>
    );
  }
  const p = props.preview;
  if (!p) {
    return <section className={box} aria-busy>{heading}<p className="text-text-muted">{t('tasks.discuss.preview.loading')}</p></section>;
  }
  if (!('audience' in p)) {
    // Ineligible: the tree already has a destination.
    return (
      <section className={box}>
        {heading}
        <p className="text-feedback-danger">
          {render('tasks.discuss.ineligible.alreadyLinked', {
            root: <span className="font-mono">{p.root_id}</span>,
            thread: <Link className="underline" to={threadRoutes.detail(p.thread_id)}>{p.thread_id}</Link>,
          })}
        </p>
      </section>
    );
  }
  const destination = p.destination.kind === 'new'
    ? t('tasks.discuss.preview.newThread', { subject: p.destination.subject })
    : t('tasks.discuss.preview.existingThread', { thread: p.destination.thread_id ?? '', subject: p.destination.subject });
  const outcome = p.outcome;
  const guestState = (state: string) => (Object.prototype.hasOwnProperty.call(GUEST_STATE_KEYS, state) ? t(GUEST_STATE_KEYS[state]) : state);
  const currentGuests = p.audience.guests.filter((g) => g.state !== 'ended');
  const endedGuests = p.audience.guests.filter((g) => g.state === 'ended');
  return (
    <section className={box} aria-busy={props.loading}>
      {heading}
      {p.eligible && props.clock !== 'ok' && (
        <div className="border-border-default flex min-w-0 flex-wrap items-center gap-2 rounded-md border p-2">
          <p className="text-text-secondary min-w-0 flex-1 text-xs break-words">
            {props.clock === 'skewed' ? t('tasks.discuss.preview.clockSkew') : t('tasks.discuss.preview.expired')}
          </p>
          <Button type="button" size="sm" variant="outline" onClick={props.onRefresh} loading={props.loading}>
            {t('tasks.discuss.preview.refresh')}
          </Button>
        </div>
      )}
      {!p.eligible && (
        <p role="alert" className="text-feedback-danger break-words">
          {Object.prototype.hasOwnProperty.call(INELIGIBLE_KEYS, p.reason) ? t(INELIGIBLE_KEYS[p.reason]) : p.reason}
        </p>
      )}
      <dl className="grid min-w-0 gap-3 sm:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-1">
          <dt className="text-text-muted text-xs">{t('tasks.discuss.preview.destination')}</dt>
          <dd className="text-text-primary min-w-0 break-words">{destination}</dd>
        </div>
        <div className="flex min-w-0 flex-col gap-1">
          <dt className="text-text-muted text-xs">{t('tasks.discuss.preview.readers')}</dt>
          <dd className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-text-primary">{t('tasks.discuss.preview.founder')}</span>
            {p.audience.agents.map((agent) => (
              <span key={agent} className="text-text-primary min-w-0 font-mono text-xs break-words">
                <IdentityName canonicalId={agent} />
                {p.audience.inactive_agents?.includes(agent) && <> {t('tasks.discuss.preview.inactive')}</>}
              </span>
            ))}
            {currentGuests.map((g) => (
              <span key={g.guest_id} className="text-attention-text text-xs">{t('tasks.discuss.preview.guest', { guest: g.guest_id, state: guestState(g.state) })}</span>
            ))}
          </dd>
        </div>
        {/* Ended seats no longer read the thread: shown apart from current readers. */}
        {endedGuests.length > 0 && (
          <div className="flex min-w-0 flex-col gap-1 sm:col-span-2">
            <dt className="text-text-muted text-xs">{t('tasks.discuss.preview.endedGuests')}</dt>
            <dd className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
              {endedGuests.map((g) => (
                <span key={g.guest_id} className="text-text-secondary text-xs">{t('tasks.discuss.preview.guest', { guest: g.guest_id, state: guestState(g.state) })}</span>
              ))}
            </dd>
          </div>
        )}
        <TaskLine label={t('tasks.discuss.preview.selected')} card={p.selected} link />
        <TaskLine label={t('tasks.discuss.preview.root')} card={p.root} />
      </dl>
      {p.owner_absent && p.owner_id && (
        <p className="text-attention-text text-xs">
          {render('tasks.discuss.preview.ownerAbsent', { agent: <IdentityName canonicalId={p.owner_id} /> })}
        </p>
      )}
      <div className="border-attention-soft bg-attention-soft flex min-w-0 gap-2 rounded-md border p-2.5">
        <AlertTriangle className="text-attention-text mt-0.5 size-4 shrink-0" aria-hidden />
        <div className="min-w-0 space-y-1">
          <p className="text-text-primary font-semibold">{t('tasks.discuss.warning.title')}</p>
          <p className="text-text-primary break-words">
            {render('tasks.discuss.warning.body', {
              root: <span className="font-mono">{p.warning.root_id}</span>,
              thread: p.destination.kind === 'new'
                ? t('tasks.discuss.warning.newThread', { subject: p.destination.subject })
                : <span className="font-mono">{p.destination.thread_id}</span>,
            })}
          </p>
          <p className="text-text-secondary text-xs">{t('tasks.discuss.warning.history')}</p>
        </div>
      </div>
      {outcome.kind === 'inline' ? (
        <div className="flex min-w-0 flex-col gap-1">
          <h4 className="text-text-muted text-xs">{t('tasks.discuss.outcome.finishedHeading')}</h4>
          <p className="flex flex-wrap items-center gap-2">
            <IdBadge id={p.root.task_id} kind="task" />
            <WorkflowTaskStatusBadge status={p.root.status} />
          </p>
          {outcome.summary !== null ? (
            <p className="text-text-primary bg-surface-sunken max-h-40 overflow-y-auto rounded-sm p-2 break-words whitespace-pre-wrap">{outcome.summary}</p>
          ) : (
            <p className="text-text-muted">{t('tasks.discuss.outcome.summaryUnavailable')}</p>
          )}
        </div>
      ) : (
        <div className="flex min-w-0 flex-col gap-1">
          <h4 className="text-text-muted text-xs">{t('tasks.discuss.outcome.delayedHeading')}</h4>
          <p className="text-text-primary break-words">
            {render('tasks.discuss.outcome.delayed', { root: <span className="font-mono">{p.root.task_id}</span> })}
          </p>
        </div>
      )}
    </section>
  );
}
