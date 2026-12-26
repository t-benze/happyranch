/**
 * Composer — THR-376 thread-detail `.composer-box`: a 12px-radius (`rounded-md`)
 * input box with a 30px inline attach button, an auto-growing textarea, an
 * optional "Stop" button and a 32px SQUARE primary send button. Focus anywhere
 * in the box draws the accent border plus a 3px accent-soft ring. Used at the
 * foot of the threads detail pane.
 *
 * The broadcast copy lives in the PLACEHOLDER ("Message the thread · @ to
 * address an agent"); an optional `hint` line ("Every participant sees
 * messages in this thread.") sits under the box and hides when the composer
 * itself is narrower than the `@md` container size. A send error surfaces
 * below the box. The attach affordance keeps its "Attach files" label.
 *
 * Draft persistence: useThreadDraft stores partial messages in localStorage
 * keyed by (orgSlug, threadId) with a 300ms debounce. Drafts survive
 * navigation and are cleared on successful send.
 *
 * Auto-grow, @-mention autocomplete, Enter-to-send (Shift+Enter for new
 * line) live in MentionTextarea so the same typing experience is reused
 * by other surfaces (e.g. NewThreadDialog). The optional abort-reply control
 * sits INSIDE the input box next to the send button (THR-099 Phase A, founder
 * seq57): a 30px outlined danger button with a filled stop-square icon and
 * visible "Stop" text (THR-376 `.stop-btn`). It renders only while replies
 * are in flight and is owned entirely by props (the parent holds the
 * thread-level abort mutation).
 */
import { useEffect, useRef, useSyncExternalStore, type ReactNode } from 'react';
import { ArrowRight, Paperclip, Square, X } from 'lucide-react';
import {
  MAX_THREAD_ATTACHMENTS,
  REMOVE_ATTACHMENT_LABEL,
  createSelectionIdFactory,
  formatAttachmentSize,
} from '@/lib/threadAttachments';
import { MentionTextarea } from './MentionTextarea';
import type { AddressOption } from './MentionAutocomplete';

const DRAFT_CAP_CHARS = 65_536;
const DRAFT_DEBOUNCE_MS = 300;

export interface SubmittedDraft {
  revision: string;
  markUnknown: () => void;
}

/**
 * Optional product-copy overrides (THR-118 W3a). Every field defaults to the
 * historical English copy, so callers that omit `labels` render unchanged.
 * The pattern stays hook-free: the owning feature resolves translations.
 */
export interface ComposerLabels {
  /** Placeholder shown while the composer is disabled (thread closed). */
  closedPlaceholder?: string;
  /** Default placeholder when neither `placeholder` nor `helper` is given. */
  defaultPlaceholder?: string;
  attachFiles?: string;
  textareaAria?: string;
  send?: string;
  sendTitle?: string;
  deliveryUnknown?: string;
  /** Visible text on the abort-replies button (accessible name). */
  stop?: string;
  /** Tooltip on the abort-replies button. */
  abortReply?: string;
  aborting?: string;
  removeAttachment?: string;
  /** Label for the @-mention suggestion list. */
  mentionList?: string;
}

export interface PendingAttachment {
  id: string;
  file: File;
}

// Textarea values normalize CR to LF, so this header cannot be mistaken
// for a legacy plaintext draft. The existing key still contains one body.
const draftHeader = /^\rhr1:([0-9a-f-]{36}):([01])\n/;
const draftKey = (slug: string, thread: string) => `happyranch:draft:${slug}:${thread}`;
const drafts = new Map<string, { value: string; unsaved: boolean }>();
const timers = new Map<string, number>();
const listeners = new Set<() => void>();

// Page-only claims outlive the mounted view. The raw value includes the
// revision header, or the exact plaintext for a pre-header draft.
const pendingDrafts = new Set<{ key: string; value: string }>();

function subscribeDraft(listener: () => void) {
  listeners.add(listener);
  window.addEventListener('storage', listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener('storage', listener);
  };
}

function readDraft(key: string): string {
  const cached = drafts.get(key);
  if (cached?.unsaved) return cached.value;
  try {
    const value = localStorage.getItem(key) ?? '';
    if (!value) drafts.delete(key);
    else if (value !== cached?.value) drafts.set(key, { value, unsaved: false });
    return value;
  } catch { return cached?.value ?? ''; }
}

function decodeDraft(value: string) {
  const header = draftHeader.exec(value);
  return {
    text: header ? value.slice(header[0].length) : value,
    revision: header?.[1] ?? '',
    unknown: header?.[2] === '1',
  };
}

// The debounce belongs to the draft, not the mounted view. Settlement
// replaces any pending save synchronously, even after navigation.
function writeDraft(key: string, value: string, debounce = false) {
  window.clearTimeout(timers.get(key));
  const entry = { value, unsaved: true };
  drafts.set(key, entry);
  const persist = () => {
    timers.delete(key);
    try {
      if (!value) localStorage.removeItem(key);
      else if (decodeDraft(value).text.length <= DRAFT_CAP_CHARS) localStorage.setItem(key, value);
      else return;
      entry.unsaved = false;
      if (!value) drafts.delete(key);
    } catch { /* Keep this revision in memory if storage is unavailable. */ }
  };
  if (debounce) timers.set(key, window.setTimeout(persist, DRAFT_DEBOUNCE_MS));
  else persist();
  for (const notify of listeners) notify();
}

function useThreadDraft(orgSlug: string, threadId: string) {
  const key = draftKey(orgSlug, threadId);
  const read = () => readDraft(key);
  const value = useSyncExternalStore(subscribeDraft, read, read);
  const { text: draft, revision, unknown } = decodeDraft(value);
  const isPending = () => {
    for (const attempt of pendingDrafts) {
      if (attempt.key === key && attempt.value === value) return true;
    }
    return false;
  };
  const claimed = useSyncExternalStore(subscribeDraft, isPending, isPending);
  const claim = () => {
    if (read() !== value || unknown || isPending()) return null;
    const attempt = { key, value };
    pendingDrafts.add(attempt);
    for (const notify of listeners) notify();
    return () => {
      pendingDrafts.delete(attempt);
      for (const notify of listeners) notify();
    };
  };
  const setDraft = (next: string) => {
    if (next === draft) return;
    writeDraft(key, next ? `\rhr1:${crypto.randomUUID()}:0\n${next}` : '', true);
  };
  const markUnknown = () => {
    if (read() === value) writeDraft(key, `\rhr1:${revision || crypto.randomUUID()}:1\n${draft}`);
  };
  return { draft, setDraft, unknown, revision, markUnknown, claimed, claim, unchanged: () => read() === value };
}

/**
 * THR-413 P8 large-upload queue (capability on). When set, files go to the
 * caller's upload queue instead of local chips; `panel` renders the queue.
 * Absent → the existing small-file chip flow is unchanged.
 */
export interface ComposerUploads {
  panel: ReactNode;
  onFilesSelected: (files: File[], draft: string, isDraftCurrent: () => boolean) => void;
  /** At least one queued/ready file counts as message content. */
  hasFiles: boolean;
  /** Send AND Enter blocked (preparing, unresolved, sending/checking). */
  sendBlocked: boolean;
  /** Frozen send snapshot (U17/U19) or pending submission: attach and text edits disabled. */
  frozen: boolean;
}

/** Ready commits settle the shared draft before the mounted owner acknowledges them. */
export interface ComposerDraftSettlement {
  seq: number;
  threadKey: string;
}

export function clearStoredThreadDraftIfUnchanged(
  orgSlug: string, threadId: string, text: string, revision: string,
): void {
  const key = draftKey(orgSlug, threadId);
  const current = decodeDraft(readDraft(key));
  if (current.revision === revision && current.text === text) writeDraft(key, '');
}

interface ComposerProps {
  uploads?: ComposerUploads;
  /**
   * THR-413 R2-F1: Send AND Enter blocked by an outside owner (unresolved
   * upload/send custody), independent of `uploads`.
   */
  sendBlocked?: boolean;
  /** Rendered above the input (e.g. the unresolved-uploads panel), independent of `uploads`. */
  notice?: ReactNode;
  draftSettlement?: ComposerDraftSettlement | null;
  onDraftSettlementApplied?: (seq: number) => void;
  disabled?: boolean;
  pending?: boolean;
  /**
   * Optional error message (typically from a failed send). Rendered whenever it
   * is non-null/undefined — including the empty string (a raw diagnostic is
   * shown byte-for-byte). Pass `null`/omit to render no error slot.
   */
  errorMessage?: string | null;
  /**
   * Broadcast copy used as the placeholder when no explicit `placeholder` is
   * given (the historical name; it is not rendered as a separate line).
   */
  helper?: string;
  /**
   * Optional one-line hint rendered under the input box (THR-376
   * `.composer-hint`); hidden when the composer is narrower than `@md`.
   */
  hint?: string;
  /** Placeholder for the textarea. Defaults to a reasonable copy. */
  placeholder?: string;
  /**
   * Called with the markdown when the user presses Send or Enter (Shift+Enter
   * inserts a newline instead). May return a Promise; if it rejects (or a sync
   * impl throws), the draft is preserved so the user can retry without retyping.
   *
   * Broadcast model: the send is always delivered to all thread participants;
   * no per-message addressing is needed.
   */
  onSend: (markdown: string, attachments: PendingAttachment[], isDraftCurrent: () => boolean, submitted: SubmittedDraft) => unknown | Promise<unknown>;
  attachments?: PendingAttachment[];
  onAttachmentsChange?: (attachments: PendingAttachment[]) => void;

  // Required
  agents: AddressOption[];
  namingDelivery?: boolean;
  onMentionSelected?: (agent: AddressOption) => void;
  threadId: string;
  /**
   * Active org slug — keys the localStorage draft alongside threadId. Passed
   * down from the rendering feature (patterns stay pure props-in/JSX-out and
   * must not call @/lib/orgSlug directly).
   */
  orgSlug: string;
  /**
   * Optional abort-reply trailing action rendered INSIDE the input box, to the
   * left of the send button (THR-099 Phase A) — a 30px outlined danger button
   * with a stop-square icon and visible text. It renders ONLY while `active`
   * (replies in flight); it is disabled and reads "Aborting…" while
   * `isPending`, otherwise "Stop" (tooltip "Abort reply").
   * `onAbort` aborts EVERY in-flight reply (the parent owns the thread-level
   * mutation — the pattern stays pure). Other Composer surfaces (NewThreadDialog,
   * the assistant dock) omit this prop.
   */
  abortReplies?: { active: boolean; isPending: boolean; onAbort: () => void };
  /** Optional localized product copy; omitted fields keep the English defaults. */
  labels?: ComposerLabels;
  /**
   * Locale for the attachment-chip file size (number formatting only, via the
   * shared `formatAttachmentSize`). Omitted → unlocalized digits.
   */
  locale?: string;
}

export function Composer({
  disabled,
  pending,
  errorMessage,
  helper,
  hint,
  placeholder,
  onSend,
  attachments = [],
  onAttachmentsChange,
  agents = [],
  namingDelivery,
  onMentionSelected,
  threadId = '',
  orgSlug,
  abortReplies,
  labels,
  locale,
  uploads,
  sendBlocked,
  notice,
  draftSettlement,
  onDraftSettlementApplied,
}: ComposerProps): JSX.Element {
  const L = {
    closedPlaceholder: labels?.closedPlaceholder ?? 'Thread is closed.',
    defaultPlaceholder: labels?.defaultPlaceholder ?? 'Write a message…',
    attachFiles: labels?.attachFiles ?? 'Attach files',
    textareaAria: labels?.textareaAria ?? 'Compose follow-up',
    send: labels?.send ?? 'Send',
    sendTitle: labels?.sendTitle ?? 'Send (Enter)',
    stop: labels?.stop ?? 'Stop',
    abortReply: labels?.abortReply ?? 'Abort reply',
    aborting: labels?.aborting ?? 'Aborting…',
    removeAttachment: labels?.removeAttachment ?? REMOVE_ATTACHMENT_LABEL,
  };
  const { draft, setDraft, unknown, revision, markUnknown, claimed, claim, unchanged } = useThreadDraft(orgSlug, threadId);
  const canSend = !claimed && !unknown && Boolean(draft.trim() || (uploads ? uploads.hasFiles : attachments.length))
    && !uploads?.sendBlocked && !sendBlocked;
  const frozen = Boolean(uploads?.frozen);
  const draftEdits = useRef(0);
  useEffect(() => {
    if (draftSettlement?.threadKey === `${orgSlug}:${threadId}`) {
      onDraftSettlementApplied?.(draftSettlement.seq);
    }
  }, [draftSettlement, onDraftSettlementApplied, orgSlug, threadId]);

  // Synchronous in-flight latch — blocks a second same-tick submit (double
  // click, Enter+Send race) before the async `onSend` can set a re-render
  // driven `pending` prop. Mirrors NewThreadDialog's submittingRef.
  const submittingRef = useRef(false);
  // The destination generation that currently owns the latch (null = none).
  const submittingGenRef = useRef<number | null>(null);
  // Monotonic destination generation. It advances on EVERY thread/org change —
  // including A -> B -> A — so a submission started against a departed view can
  // never look current again merely because the destination string repeats.
  const destGenRef = useRef(0);
  const threadKey = `${orgSlug}:${threadId}`;
  const threadKeyRef = useRef(threadKey);
  if (threadKeyRef.current !== threadKey) {
    threadKeyRef.current = threadKey;
    destGenRef.current += 1;
    // A submission from the previous destination must not block this view's
    // first submit while it is still in flight. Its own `finally` is keyed to
    // its captured generation, so it cannot clear this view's newer latch.
    submittingRef.current = false;
    submittingGenRef.current = null;
  }
  // Stable, non-metadata chip identity (two identical Files stay distinct).
  const selectionIdFactory = useRef<(() => string) | null>(null);
  if (selectionIdFactory.current === null) {
    selectionIdFactory.current = createSelectionIdFactory();
  }
  const nextSelectionId = selectionIdFactory.current;

  // A full unmount is also a destination departure: invalidate any in-flight
  // submission's generation so its late success cannot clear a draft the user
  // retyped after remounting the same thread/org.
  useEffect(() => () => { destGenRef.current += 1; }, []);

  const removeAttachment = (id: string) => {
    onAttachmentsChange?.(attachments.filter((item) => item.id !== id));
  };

  const submit = async () => {
    if (!canSend || disabled || pending || submittingRef.current) return;
    const release = claim();
    if (!release) return;
    submittingRef.current = true;
    const submitGen = destGenRef.current;
    const edit = draftEdits.current;
    const isDraftCurrent = () => destGenRef.current === submitGen && draftEdits.current === edit && unchanged();
    submittingGenRef.current = submitGen;
    try {
      await onSend(draft, attachments, isDraftCurrent, { revision, markUnknown });
      const stillMounted = isDraftCurrent();
      clearStoredThreadDraftIfUnchanged(orgSlug, threadId, draft, revision);
      if (stillMounted) {
        onAttachmentsChange?.([]);
      }
    } catch {
      // Composition surfaces via errorMessage; draft is preserved for retry.
    } finally {
      // A lost final has already marked its matching revision unknown.
      release();
      if (submittingGenRef.current === submitGen) {
        submittingRef.current = false;
        submittingGenRef.current = null;
      }
    }
  };

  const feedback = unknown ? labels?.deliveryUnknown : errorMessage;

  // Broadcast copy rides in the placeholder (a-thread-detail): the helper prop
  // is used as the placeholder when the caller gave no explicit one, so the
  // compact input carries the broadcast semantics without a separate line.
  const composerPlaceholder =
    placeholder ??
    (disabled ? L.closedPlaceholder : (helper ?? L.defaultPlaceholder));

  return (
    // `@container` lets the hint line respond to the composer's own width (the
    // detail column can be narrow at md while both side rails are visible).
    <div className="@container flex flex-col gap-2">
      {/* Pending attachment chips — THR-376 `.attach-row` / `.achip`, above the
          box so the input stays compact. Chip: --radius-sm (rounded-sm 8px),
          border-2 (border-strong), surface (surface-raised), 12px text on an
          18px line, padding 5/8/5/10, gap 7, max-width 240px → 30px tall.
          Name truncates; the File's size (already held client-side) follows in
          ink-2. Remove: 2px padding, 12px X, danger-soft/danger on hover. */}
      {notice}
      {!uploads && attachments.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {attachments.map((item) => {
            const size = formatAttachmentSize(item.file.size, locale);
            return (
              <span
                key={item.id}
                className="border-border-strong bg-surface-raised text-caption inline-flex max-w-60 min-w-0 items-center gap-1.75 rounded-sm border py-1.25 pr-2 pl-2.5 leading-4.5"
              >
                <span className="min-w-0 truncate">{item.file.name}</span>
                {size !== null && (
                  <span className="text-text-secondary shrink-0">{size}</span>
                )}
                <button
                  type="button"
                  className="text-text-secondary hover:bg-danger-soft hover:text-danger inline-flex shrink-0 rounded-sm p-0.5 transition-colors"
                  aria-label={L.removeAttachment}
                  onClick={() => removeAttachment(item.id)}
                  disabled={disabled || pending}
                >
                  <X className="h-3 w-3" aria-hidden="true" />
                </button>
              </span>
            );
          })}
        </div>
      )}

      {/* THR-376 .composer-box: border-2 (border-strong), --radius (rounded-md
          12px), padding 9/10/9/6, gap 8; focus-within → accent border + 3px
          accent-soft ring. Controls bottom-align so a Shift+Enter multi-line
          draft grows upward while attach/stop/send stay on the last line.
          Below the `@2xs` container size (the md column with both rails is
          ~200px wide) the textarea takes its own full-width first row and the
          controls wrap to a row beneath it, so the input never collapses to a
          few characters wide. */}
      {/* THR-413 v2: the upload queue, the input and its controls are ONE
          group — queue rows sit directly above the text, separated by
          hairlines; an empty queue takes no space. */}
      <div className="border-border-strong bg-surface-raised focus-within:border-accent-default focus-within:ring-accent-soft flex flex-col overflow-hidden rounded-md border transition-colors focus-within:ring-3">
      {uploads && (
        <div className="border-border-default border-b has-[>[data-testid=upload-queue]:empty]:hidden">
          {uploads.panel}
        </div>
      )}
      <div className="flex flex-wrap items-end gap-2 py-2.25 pr-2.5 pl-1.5">
        <label
          className="text-text-secondary hover:text-text-primary hover:bg-surface-hover mb-0.25 inline-flex h-7.5 w-7.5 shrink-0 cursor-pointer items-center justify-center rounded-sm transition-colors"
          title={L.attachFiles}
        >
          <Paperclip className="h-4.5 w-4.5" aria-hidden="true" />
          <input
            aria-label={L.attachFiles}
            type="file"
            multiple
            className="sr-only"
            disabled={disabled || pending || frozen}
            onChange={(event) => {
              if (uploads) {
                // The queue enforces the five-ref limit itself (U09).
                const edit = draftEdits.current;
                const generation = destGenRef.current;
                uploads.onFilesSelected(
                  Array.from(event.currentTarget.files ?? []), draft,
                  () => generation === destGenRef.current && edit === draftEdits.current,
                );
                event.currentTarget.value = '';
                return;
              }
              const files = Array.from(event.currentTarget.files ?? []).slice(
                0,
                MAX_THREAD_ATTACHMENTS,
              );
              onAttachmentsChange?.([
                ...attachments,
                ...files.map((file) => ({
                  id: nextSelectionId(),
                  file,
                })),
              ].slice(0, MAX_THREAD_ATTACHMENTS));
              event.currentTarget.value = '';
            }}
          />
        </label>
        <MentionTextarea
          value={draft}
          onChange={(next) => { draftEdits.current += 1; setDraft(next); }}
          agents={agents}
          namingDelivery={namingDelivery}
          onMentionSelected={onMentionSelected}
          onSubmit={() => { submit(); }}
          disabled={disabled || pending || frozen}
          rows={1}
          placeholder={composerPlaceholder}
          ariaLabel={L.textareaAria}
          mentionListLabel={labels?.mentionList}
          className="text-body text-text-primary placeholder:text-text-secondary order-first min-w-0 flex-1 basis-full resize-none @2xs:order-none @2xs:basis-0 bg-transparent py-1.25 focus:outline-none disabled:opacity-50"
        />
        {/* Stop — THR-376 .stop-btn: 30px outlined danger button with a filled
            stop-square and visible "Stop" text, left of send. Renders only while
            replies are in flight; one click still aborts EVERY in-flight reply
            (the parent owns the thread-level mutation). */}
        <div className="ml-auto flex items-end gap-2">
          {abortReplies?.active && (
            <button
              type="button"
              onClick={abortReplies.onAbort}
              disabled={abortReplies.isPending}
              title={abortReplies.isPending ? L.aborting : L.abortReply}
              className="border-border-strong bg-surface-raised text-feedback-danger hover:border-feedback-danger hover:bg-danger-soft text-label mb-0.25 inline-flex h-7.5 shrink-0 items-center gap-1.5 rounded-sm border px-2.5 font-semibold whitespace-nowrap transition-colors disabled:opacity-50"
            >
              <Square className="h-3 w-3" fill="currentColor" aria-hidden="true" />
              {abortReplies.isPending ? L.aborting : L.stop}
            </button>
          )}
          {/* Send — THR-376 .btn.btn-primary.btn-icon: 32px square, --radius-sm. */}
          <button
            type="button"
            onClick={submit}
            disabled={disabled || !canSend || pending}
            aria-label={L.send}
            title={L.sendTitle}
            className="bg-accent-default text-text-inverse hover:bg-accent-hover disabled:bg-surface-hover disabled:text-text-muted inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-sm transition-colors"
          >
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </div>
      </div>

      {/* Send error surfaces below the box; the broadcast copy is the placeholder.
          Rendered whenever an error is SET (non-null), not by text truthiness,
          so a raw diagnostic that is the empty string still owns its slot.
          `wrap-anywhere` lets long unbroken tokens (e.g. a raw quota JSON body)
          wrap inside the composer width instead of widening the thread pane. */}
      {feedback != null && (
        <span className="text-caption text-feedback-danger wrap-anywhere">{feedback}</span>
      )}
      {/* THR-376 .composer-hint (11.5px ink-2 → text-caption text-secondary);
          the mockup hides it on narrow layouts. */}
      {hint && (
        <p className="text-caption text-text-secondary hidden @md:block">{hint}</p>
      )}
    </div>
  );
}
