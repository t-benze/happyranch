import { useIdentityOptions, useKnownAgentIds, useNamingDeliveryOptions, usePreflightAddresses, usePreflightNamingDelivery, NamingDeliveryError, namingAddressError } from '@/hooks/identities';
import { needsNamingDelivery } from '@/lib/threadMentions';
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Paperclip, X } from 'lucide-react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/design-system/primitives/Dialog';
import { Button } from '@/design-system/primitives/Button';
import { FormField } from '@/design-system/patterns/FormField';
import { MentionTextarea } from '@/design-system/patterns/MentionTextarea';
import { RecipientsInput } from '@/design-system/patterns/RecipientsInput';
import { artifacts as artifactsApi } from '@/lib/api';
import { useOrgSlug } from '@/lib/orgSlug';
import {
  MAX_THREAD_ATTACHMENTS,
  allocateArtifactName,
  attachmentContentType,
  createSelectionIdFactory,
} from '@/lib/threadAttachments';
import { useComposeThread } from '@/hooks/threads';
import { useTranslation } from '@/hooks/i18n';
import { classifyThreadError, renderThreadError, type ThreadErrorView } from '@/lib/threadErrors';
import type { AgentSummary } from '@/lib/api/types';
import type { PendingAttachment } from '@/design-system/patterns/Composer';
import type { ThreadAttachmentRef } from '@/lib/api/types';
import {
  custodyBlocksSendNow,
  ThreadUploadQueue,
  UnresolvedUploadsPanel,
  useCustodyBlocksSend,
  useLargeUploadsEnabled,
  useThreadUploadController,
} from './ThreadUploadQueue';
import { sameDestination, type UploadDestination } from './threadUploadController';
import { draftSettlement, useDraftSettlements } from './threadDraftSettlement';

interface Prefill {
  subject?: string;
  recipients?: string[];
  body?: string;
}

interface ReflectionTrigger {
  /** If present and the dialog represents a single-agent recipient start, show a Reflection button. */
  recipients: string[];
}

interface Props {
  open: boolean;
  onClose: () => void;
  prefill?: Prefill;
  /** Called with the new thread_id on success. */
  onCreated: (threadId: string) => void;
  /** Agents list used for @-mention autocomplete in the body. */
  agents?: AgentSummary[];
  /** When set, show a Reflection quick-start button for single-recipient starts. */
  reflection?: ReflectionTrigger;
}

export function NewThreadDialog({ open, onClose, prefill, onCreated, agents = [], reflection }: Props): JSX.Element {
  const { t, locale } = useTranslation();
  const slug = useOrgSlug();
  const compose = useComposeThread();
  const recipientIdentityOptions = useIdentityOptions(agents, true);
  const preflight = usePreflightAddresses();
  const namingPreflight = usePreflightNamingDelivery();
  const knownAgentIds = useKnownAgentIds(agents);
  const [subject, setSubject] = useState('');
  const [recipientsRaw, setRecipientsRaw] = useState('');
  const selectedAddresses = new Set(recipientsRaw.split(',').map(a => a.trim().replace(/^@/, '').toLowerCase()));
  const selectedIds = new Set(recipientIdentityOptions.filter(option => option.kind === 'agent'
    && (selectedAddresses.has(option.name.toLowerCase()) || selectedAddresses.has((option.addressable_name ?? option.name).toLowerCase()))).map(option => option.name));
  const bodyPicker = useNamingDeliveryOptions(agents.filter(agent => selectedIds.has(agent.name)), open, slug ?? '');
  const unknownText = useRef<string | null>(null);

  const [body, setBody] = useState('');
  const [pendingAttachments, setPendingAttachments] = useState<PendingAttachment[]>([]);
  // Locale-neutral error descriptor (key/params or raw diagnostic), rendered
  // through `t` at render time — a locale switch re-translates it in place and
  // never resubmits. `t` is deliberately NOT a dependency of any callback/effect.
  const [errorView, setErrorView] = useState<ThreadErrorView | null>(null);
  // True during the upload phase, so attach/send/remove disable from the first
  // click (compose.isPending only flips after the uploads finish).
  const [uploading, setUploading] = useState(false);

  // Synchronous in-flight latch — prevents duplicate submits before
  // React Query's isPending state propagates (double-click, Enter+Send).
  const submittingRef = useRef(false);

  // Stable, non-metadata chip identity (two identical Files stay distinct).
  const selectionIdFactory = useRef<(() => string) | null>(null);
  if (selectionIdFactory.current === null) {
    selectionIdFactory.current = createSelectionIdFactory('nsel');
  }
  const nextSelectionId = selectionIdFactory.current;

  // Retained per-selection upload results/names so a failed attempt re-uploads
  // only the selections without a ref, and never regenerates a retained name.
  const attachmentRefsRef = useRef<Map<string, ThreadAttachmentRef>>(new Map());
  const attachmentNamesRef = useRef<Map<string, string>>(new Map());
  const allocatedNamesRef = useRef<Set<string>>(new Set());
  // Dialog generation: a completion from a closed/reopened dialog must not
  // close, navigate, clear or consume the reopened dialog's state.
  const dialogGenRef = useRef(0);
  const draftEdits = useRef(Symbol());

  // THR-413 P8: the large-upload queue replaces local chips only when the
  // server reports large uploads enabled with capacity configured. Each open
  // is a new composer instance; closing disposes it (late results ignored).
  // Closing disposes it: anything uncertain moves to the unresolved custody
  // (F2) and is shown again here and on the Threads page.
  // F5: one flow per draft — the queue takes over only while this open's
  // draft has no legacy selection; otherwise the legacy flow is kept.
  const [openCount, setOpenCount] = useState(0);
  const largeUploads = useLargeUploadsEnabled(slug);
  const [queueOpen, setQueueOpen] = useState<number | null>(null);
  useEffect(() => {
    if (!open || largeUploads !== true) {
      setQueueOpen(null);
      return;
    }
    if (pendingAttachments.length === 0 && !uploading) setQueueOpen(openCount);
  }, [open, largeUploads, pendingAttachments.length, uploading, openCount]);
  const { controller: uploadController, state: uploadState } = useThreadUploadController(
    slug, `new:${slug ?? ''}:${openCount}`, 'new', open && largeUploads === true && queueOpen === openCount,
  );
  const custodyBlocksSend = useCustodyBlocksSend(slug, 'new');
  // THR-413 v2: names of files released for reselection (null = no notice).
  const [uploadNotice, setUploadNotice] = useState<string[] | null>(null);

  const idBase = useId();
  const subjectId = `${idBase}-subject`;
  const recipientsId = `${idBase}-recipients`;
  const bodyId = `${idBase}-body`;

  useEffect(() => {
    // Every open/close/prefill/org transition invalidates in-flight work. Bumping
    // BEFORE the `!open` early return means a close that is never reopened also
    // abandons the submission, so a late completion cannot close, navigate,
    // reset or consume a departed dialog's state. Org (`slug`) is part of the
    // ownership key: an org switch during an upload must invalidate the
    // captured submission even when `open`/`prefill` are unchanged, so a late
    // alpha success cannot navigate the beta view back to alpha.
    dialogGenRef.current += 1;
    draftEdits.current = Symbol();
    submittingRef.current = false;
    setUploading(false);
    if (!open) return;
    setOpenCount((n) => n + 1);
    setUploadNotice(null);
    attachmentRefsRef.current.clear();
    attachmentNamesRef.current.clear();
    setSubject(prefill?.subject ?? '');
    setRecipientsRaw(prefill?.recipients?.join(', ') ?? '');
    setBody(prefill?.body ?? '');
    setPendingAttachments([]);
    setErrorView(null);
  }, [open, prefill, slug]);

  // Full unmount must also abandon any in-flight submission.
  useEffect(() => () => { dialogGenRef.current += 1; }, []);

  // R2-F2: settle committed New thread sends against this dialog's draft.
  // While open, clear subject/body only if both still equal the submitted
  // ones (later edits kept); `draftOpen` waits for this open's reset. A
  // closed dialog holds no draft (the next open starts fresh): acknowledge.
  const settlements = useDraftSettlements(slug, 'new');
  const [draftOpen, setDraftOpen] = useState(0);
  useEffect(() => { if (open) setDraftOpen(dialogGenRef.current); }, [open, prefill, slug]);
  const lastSettlement = settlements.length > 0 ? settlements[settlements.length - 1].seq : null;
  useEffect(() => {
    if (!slug || lastSettlement === null) return;
    if (open && draftOpen !== dialogGenRef.current) return;
    if (open && settlements.some((x) => x.subject === subject && x.body === body
        && (x.dialogRevision === undefined || x.dialogRevision === draftEdits.current))) {
      setSubject('');
      setBody('');
    }
    draftSettlement.ack(slug, 'new', lastSettlement);
    // One application per settlement sequence / loaded open.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lastSettlement, open, draftOpen, slug]);

  const removeAttachment = useCallback((id: string) => {
    attachmentRefsRef.current.delete(id);
    attachmentNamesRef.current.delete(id);
    setPendingAttachments((current) => current.filter((attachment) => attachment.id !== id));
  }, []);

  const submit = useCallback(async () => {
    // Guard against double-submit (double-click, Enter+Send race).
    // The ref is synchronous — no React render needed to block re-entry.
    if (submittingRef.current) return;
    // R2-F1: refuse at the submission boundary (legacy path included) while
    // unresolved New thread custody or a pending settlement blocks it.
    if (custodyBlocksSendNow(slug, 'new')) return;
    submittingRef.current = true;
    const generation = dialogGenRef.current;
    const isCurrent = () => dialogGenRef.current === generation;

    setErrorView(null);
    const recipients = recipientsRaw
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    const hasFiles = !!uploadController?.readyRows().length || pendingAttachments.length > 0;
    if (!subject.trim() || !recipients.length || (!body.trim() && !hasFiles)) {
      setErrorView({ detail: { kind: 'mapped', key: 'threads.newThread.required' } });
      submittingRef.current = false;
      return;
    }
    const capturedSlug = slug;
    const attempt = JSON.stringify([capturedSlug, subject, recipients, body]);
    const compatible = needsNamingDelivery(body, recipients);
    const draftEdit = draftEdits.current;
    if (unknownText.current === attempt) {
      setErrorView({ detail: namingAddressError(new NamingDeliveryError('unknown'))! });
      submittingRef.current = false;
      return;
    }
    // F7: only a message with Ready files uses file_commit/send_id custody;
    // a text-only message keeps the existing legacy path below.
    if (uploadController && uploadController.readyRows().length > 0) {
      const controller = uploadController;
      // F4: freeze every submitted field (subject/recipients/body/Ready rows)
      // from the first async boundary.
      if (!controller.freeze()) {
        submittingRef.current = false;
        return;
      }
      setUploading(true);
      const frozenSubject = subject;
      const frozenBody = body;
      try {
        const ready = controller.readyRows();
        const privateAttempt = compatible || ready.some(row => row.naming) ? controller.readyNamingAttempt() : undefined;
        const receiver = privateAttempt ? await namingPreflight.mutateAsync({
          slug: capturedSlug, body: frozenBody, recipients, selection: bodyPicker.selectionFor(frozenBody),
          privateFiles: { subject: frozenSubject, draftId: controller.draftId, ...privateAttempt },
        }) : undefined;
        const naming = receiver?.comparison ? { ...receiver, comparison: receiver.comparison } : undefined;
        if (privateAttempt && (!naming || naming.pinnedTarget !== controller.targetGeneration)) {
          throw new NamingDeliveryError('notSent');
        }
        const resolved = receiver?.recipients ?? (await preflight.mutateAsync({
          slug: capturedSlug, context: 'thread_recipient', recipients, body: frozenBody,
          canonicalAgentIds: knownAgentIds, allowFounder: true,
        })).recipients;
        if (!isCurrent() || draftEdit !== draftEdits.current) {
          controller.unfreeze();
          return;
        }
        const destination: UploadDestination = { kind: 'compose', draft_id: controller.draftId, recipients: resolved };
        // Audience changed since the files were prepared: never transplant
        // them — release (confirmed) and ask for reselection.
        const staleNames = controller.readyRows().filter((r) => !sameDestination(r.destination, destination)).map((r) => r.name);
        if (staleNames.length > 0) {
          controller.unfreeze();
          if (naming) throw new NamingDeliveryError('notSent');
          await controller.releaseForDestination(destination);
          if (isCurrent()) setUploadNotice(staleNames);
          return;
        }
        // R2-F3: the captured generation rides through the mutation into the
        // request fence. R2-F2: the commit settles this draft via the channel.
        const outcome = await controller.send({
          destination,
          sendId: privateAttempt?.commit.send_id,
          payload: {
            kind: 'compose', slug: capturedSlug, subject: frozenSubject,
            recipients: naming ? recipients : resolved, body_markdown: frozenBody, naming,
            dialogRevision: naming ? draftEdit : undefined,
          },
          perform: async (payload, fileCommit, pinnedTarget) => {
            if (payload.kind !== 'compose') throw new Error('invalid_payload');
            return compose.mutateAsync({
              subject: payload.subject,
              recipients: [...payload.recipients],
              body_markdown: payload.body_markdown,
              file_commit: fileCommit,
              destination: { slug: capturedSlug },
              pinnedTarget,
              namingGeneration: payload.naming?.generation,
              namingComparison: payload.naming?.comparison,
            } as Parameters<typeof compose.mutateAsync>[0]);
          },
          // F1: the same continuation for a direct receipt and a recovered
          // commit — only while this dialog open still owns the submission.
          onCommitted: (receipt) => {
            if (!isCurrent() || (naming && draftEdit !== draftEdits.current)) return;
            onCreated(receipt.threadId);
            onClose();
          },
        });
        if (outcome.outcome === 'failed' && isCurrent()) {
          setErrorView({ detail: namingAddressError(outcome.error) ?? classifyThreadError(outcome.error) });
        }
      } catch (err) {
        controller.unfreeze();
        if (isCurrent()) setErrorView({ detail: namingAddressError(err) ?? classifyThreadError(err) });
      } finally {
        if (isCurrent()) {
          setUploading(false);
          submittingRef.current = false;
        }
      }
      return;
    }
    // The generation includes the captured org and open. Equal field values
    // block a retry, but cannot give a departed submission a replacement draft.
    const ownsDraft = () => isCurrent() && draftEdits.current === draftEdit;
    // Capture retained selections before preflight yields to a replacement view.
    const runRefs = new Map(attachmentRefsRef.current);
    const runNames = new Map(attachmentNamesRef.current);
    const reserved = new Set(runNames.values());
    setUploading(true);
    let failedUpload: PendingAttachment | null = null;
    try {
      const receiver = compatible
        ? await namingPreflight.mutateAsync({
          slug: capturedSlug, body, recipients, selection: bodyPicker.selectionFor(body),
          references: hasFiles ? {
            subject: subject.trim(),
            attachments: pendingAttachments.flatMap(a => runRefs.has(a.id) ? [runRefs.get(a.id)!] : []),
            upload: pendingAttachments.some(a => !runRefs.has(a.id)),
          } : { subject: subject.trim(), attachments: [], upload: false, requireText: true },
        })
        : undefined;
      const resolved = receiver ? { recipients }
        : await preflight.mutateAsync({ slug: capturedSlug, context: 'thread_recipient', recipients, body, canonicalAgentIds: knownAgentIds, allowFounder: true });
      if (receiver && !ownsDraft()) throw new NamingDeliveryError('notSent');
      const refs: ThreadAttachmentRef[] = [];
      // Run-owned snapshot; every read below uses this copy. Selection ids
      // restart on a fresh dialog (`nsel-1`), so reading the shared maps after
      // an await could substitute a reopened dialog's selection (mirrors the
      // ThreadsPage repair).
      for (const pending of pendingAttachments) {
        failedUpload = pending;
        let ref = runRefs.get(pending.id);
        if (!ref) {
          let artifactName = runNames.get(pending.id);
          if (!artifactName) {
            artifactName = allocateArtifactName(
              'thread-draft',
              pending.file,
              reserved,
              allocatedNamesRef.current,
            );
          }
          runNames.set(pending.id, artifactName);
          if (ownsDraft()) attachmentNamesRef.current.set(pending.id, artifactName);
          // Reserve every upload name across opens, including in-flight uploads.
          allocatedNamesRef.current.add(artifactName);
          const uploaded = await artifactsApi.uploadArtifact(capturedSlug, {
            file: pending.file,
            name: artifactName,
            agent: 'founder',
            naming: receiver?.comparison ? { ...receiver, comparison: receiver.comparison } : undefined,
          });
          ref = {
            artifact_name: uploaded.name,
            generation: uploaded.generation,
            display_name: pending.file.name,
            content_type: attachmentContentType(pending.file),
          };
          runRefs.set(pending.id, ref);
          if (ownsDraft()) attachmentRefsRef.current.set(pending.id, ref);
          reserved.add(uploaded.name);
        }
        refs.push(ref);
      }
      failedUpload = null;
      if (receiver && !ownsDraft()) throw new NamingDeliveryError('notSent');
      const result = await compose.mutateAsync({
        subject: subject.trim(),
        recipients: resolved.recipients,
        body_markdown: body,
        ...(receiver ? { namingGeneration: receiver.generation, namingComparison: receiver.comparison, pinnedTarget: receiver.pinnedTarget } : {}),
        ...(refs.length ? { attachments: refs } : {}),
        // Capture the destination org so an org switch during the upload cannot
        // retarget the compose to the new org (stripped before the request body).
        destination: { slug: capturedSlug },
      } as Parameters<typeof compose.mutateAsync>[0]);
      if (!ownsDraft()) return;
      attachmentRefsRef.current.clear();
      attachmentNamesRef.current.clear();
      onCreated(result.thread_id);
      setPendingAttachments([]);
      onClose();
      // submittingRef remains true — dialog closes on success, so no
      // further re-entry is possible.
    } catch (err) {
      if (ownsDraft()) {
        // Publish uncertainty before releasing this draft's synchronous latch.
        if (err instanceof NamingDeliveryError && err.outcome === 'unknown') unknownText.current = attempt;
        // The file name is data (params), the "<name>: " prefix is product copy.
        setErrorView({
          ...(failedUpload
            ? { label: { key: 'threads.newThread.uploadFailedFor', params: { name: failedUpload.file.name } } }
            : {}),
          detail: namingAddressError(err) ?? classifyThreadError(err),
        });
        submittingRef.current = false;
      }
    } finally {
      if (ownsDraft()) setUploading(false);
    }
  }, [subject, recipientsRaw, body, pendingAttachments, compose, slug, onCreated, onClose, preflight, namingPreflight, knownAgentIds, uploadController, bodyPicker]);

  /** Queue selected files under the CURRENT resolved recipients (frozen per row). */
  const addQueuedFiles = useCallback(async (files: File[]) => {
    const controller = uploadController;
    if (!controller || files.length === 0) return;
    const generation = dialogGenRef.current;
    const edit = draftEdits.current;
    const recipients = recipientsRaw.split(',').map((s) => s.trim()).filter(Boolean);
    if (!recipients.length) {
      setErrorView({ detail: { kind: 'mapped', key: 'threads.newThread.required' } });
      return;
    }
    setErrorView(null);
    try {
      const receiver = needsNamingDelivery(body, recipients) ? await namingPreflight.mutateAsync({
        slug, body, recipients, selection: bodyPicker.selectionFor(body), privateFiles: { subject, draftId: controller.draftId },
      }) : undefined;
      const naming = receiver?.comparison ? { ...receiver, comparison: receiver.comparison } : undefined;
      if (receiver && (!naming || naming.pinnedTarget !== controller.targetGeneration)) throw new NamingDeliveryError('notSent');
      const resolved = receiver?.recipients ?? (await preflight.mutateAsync({
        slug, context: 'thread_recipient', recipients, canonicalAgentIds: knownAgentIds, allowFounder: true,
      })).recipients;
      if (dialogGenRef.current !== generation || draftEdits.current !== edit) return;
      setUploadNotice(null);
      controller.addFiles(files, { kind: 'compose', draft_id: controller.draftId, recipients: resolved }, naming);
    } catch (err) {
      if (dialogGenRef.current === generation) setErrorView({ detail: namingAddressError(err) ?? classifyThreadError(err) });
    }
  }, [uploadController, recipientsRaw, preflight, namingPreflight, slug, knownAgentIds, body, bodyPicker, subject]);

  const handleReflection = useCallback(async () => {
    if (submittingRef.current) return;
    submittingRef.current = true;
    const generation = dialogGenRef.current;
    const isCurrent = () => dialogGenRef.current === generation;
    setErrorView(null);

    const agentName = reflection?.recipients?.[0];
    if (!agentName) {
      setErrorView({ detail: { kind: 'mapped', key: 'threads.newThread.reflectionRequired' } });
      submittingRef.current = false;
      return;
    }
    const capturedSlug = slug;

    setUploading(true);
    try {
      const resolved = await preflight.mutateAsync({ slug: capturedSlug, context: 'thread_recipient', recipients: [agentName], canonicalAgentIds: knownAgentIds });
      if (!isCurrent()) return;
      const result = await compose.mutateAsync({
        subject: `Reflection - ${agentName}`,
        recipients: resolved.recipients,
        body_markdown:
          `Run self-reflection (hr:reflection) on your recent work and post your opening reflection report.`,
        destination: { slug: capturedSlug },
      } as Parameters<typeof compose.mutateAsync>[0]);
      if (!isCurrent()) return;
      onCreated(result.thread_id);
      setPendingAttachments([]);
      onClose();
    } catch (err) {
      if (isCurrent()) {
        setErrorView({ detail: namingAddressError(err) ?? classifyThreadError(err) });
        submittingRef.current = false;
      }
    } finally {
      if (isCurrent()) setUploading(false);
    }
  }, [reflection, compose, onCreated, onClose, slug, preflight, knownAgentIds]);

  // The dialog's OWN run state owns pending presentation for the whole
  // upload+compose (and Reflection) lifecycle. The surviving mutation
  // observer's `compose.isPending` would leak a closed/reopened dialog's
  // pending state into the replacement dialog.
  const inFlight = uploading;
  const queueFrozen = Boolean(uploadController?.mutationsLocked());
  const recipientsLocked = Boolean(uploadState && uploadController?.recipientsLocked());
  const sendBlocked = custodyBlocksSend || Boolean(uploadState && uploadController && !uploadController.canSend());
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent closeLabel={t('common.close')}>
        <DialogHeader>
          <DialogTitle>
            {t('threads.newThread.title')}
          </DialogTitle>
          <DialogDescription className="sr-only">
            {t('threads.newThread.description')}
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-3">
          <FormField label={t('threads.newThread.subjectLabel')} htmlFor={subjectId}>
            <input
              id={subjectId}
              type="text"
              value={subject}
              onChange={(e) => { draftEdits.current = Symbol(); setSubject(e.target.value); }}
              className="input"
              disabled={inFlight || queueFrozen}
              autoFocus
            />
          </FormField>
          <FormField
            label={t('threads.newThread.recipientsLabel')}
            htmlFor={recipientsId}
          >
            <RecipientsInput
              id={recipientsId}
              value={recipientsRaw}
              onChange={(next) => { draftEdits.current = Symbol(); setRecipientsRaw(next); }}
              agents={recipientIdentityOptions}
              disabled={inFlight || recipientsLocked}
              placeholder="agent_a, agent_b"
              mentionListLabel={t('threads.newThread.mentionList')}
            />
            {recipientsLocked && (
              <p className="text-caption text-text-secondary" data-testid="recipients-locked">
                {t('threads.uploadQueue.recipientsLocked')}
              </p>
            )}
          </FormField>
          <FormField label={t('threads.newThread.bodyLabel')} htmlFor={bodyId}>
            <MentionTextarea
              id={bodyId}
              value={body}
              onChange={(next) => { draftEdits.current = Symbol(); setBody(next); }}
              agents={bodyPicker.options}
              namingDelivery={!!bodyPicker.generation}
              onMentionSelected={bodyPicker.select}
              mentionListLabel={t('threads.newThread.mentionList')}
              onSubmit={() => { if (!submittingRef.current && !sendBlocked) submit(); }}
              disabled={inFlight || queueFrozen}
              rows={6}
            />
          </FormField>
          <FormField label={t('threads.newThread.attachmentsLabel')} htmlFor={`${idBase}-attachments`}>
            <label className="border-border-subtle bg-surface-raised text-caption hover:bg-surface-hover inline-flex w-fit cursor-pointer items-center gap-2 rounded-md border px-2 py-1">
              <Paperclip className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t('threads.newThread.attachFiles')}</span>
              <input
                id={`${idBase}-attachments`}
                aria-label={t('threads.newThread.attachFiles')}
                type="file"
                multiple
                className="sr-only"
                disabled={inFlight || queueFrozen}
                onChange={(event) => {
                  if (uploadController) {
                    void addQueuedFiles(Array.from(event.currentTarget.files ?? []));
                    event.currentTarget.value = '';
                    return;
                  }
                  const files = Array.from(event.currentTarget.files ?? []).slice(
                    0,
                    MAX_THREAD_ATTACHMENTS,
                  );
                  setPendingAttachments((current) => [
                    ...current,
                    ...files.map((file) => ({
                      id: nextSelectionId(),
                      file,
                    })),
                  ].slice(0, MAX_THREAD_ATTACHMENTS));
                  event.currentTarget.value = '';
                }}
              />
            </label>
          </FormField>
          <UnresolvedUploadsPanel slug={slug} scopes={['new']} exclude={uploadController} locale={locale} />
          {custodyBlocksSend && (
            <p className="text-caption text-attention-text font-semibold" role="status">
              {t('threads.uploadQueue.custody.blocked')}
            </p>
          )}
          {uploadController && uploadState && (
            <>
              {uploadNotice && (
                <p className="text-caption text-attention-text font-semibold" role="status">
                  {t('threads.uploadQueue.reselect', { names: uploadNotice.join(', ') })}
                </p>
              )}
              {/* THR-413 v2: same hairline rows as the reply composer, in one
                  group; an empty queue takes no space. */}
              <div className="border-border-strong bg-surface-raised overflow-hidden rounded-md border has-[>[data-testid=upload-queue]:empty]:hidden">
                <ThreadUploadQueue controller={uploadController} state={uploadState} locale={locale} />
              </div>
            </>
          )}
          {!uploadController && pendingAttachments.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {pendingAttachments.map((item) => (
                <span
                  key={item.id}
                  className="border-border-subtle bg-surface-raised text-caption inline-flex max-w-full items-center gap-2 rounded-md border px-2 py-1"
                >
                  <span className="max-w-64 truncate">{item.file.name}</span>
                  <button
                    type="button"
                    className="text-text-muted hover:text-text-primary"
                    aria-label={t('threads.newThread.removeAttachment')}
                    onClick={() => removeAttachment(item.id)}
                    disabled={inFlight}
                  >
                    <X className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </span>
              ))}
            </div>
          )}
          {errorView !== null && (
            <p role="alert" className="text-feedback-danger text-xs">{renderThreadError(errorView, t)}</p>
          )}
        </div>
        <DialogFooter>
          {reflection ? (
            <Button
              variant="secondary"
              onClick={handleReflection}
              disabled={inFlight}
            >
              {inFlight ? t('threads.newThread.sending') : t('threads.newThread.reflection')}
            </Button>
          ) : null}
          <Button variant="ghost" onClick={onClose}>{t('common.cancel')}</Button>
          <Button onClick={submit} disabled={inFlight || sendBlocked}>
            {inFlight ? t('threads.newThread.sending') : t('threads.newThread.send')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
