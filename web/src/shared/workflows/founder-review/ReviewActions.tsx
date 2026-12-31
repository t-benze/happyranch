import { useId, useRef, useState } from 'react';
import { Ban, Check, CircleCheck, TriangleAlert, Undo2 } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogTitle, DialogTrigger } from '@/design-system/primitives/Dialog';
import { Textarea } from '@/design-system/primitives/Textarea';
import { useTranslation } from '@/hooks/i18n';
import type { ReviewCopy } from './copy';
import { reviewKey, type Choice, type FounderReviewProps, type Review } from './types';

function consequence(choice: Choice, review: Review, run: string, copy: ReviewCopy) {
  switch (choice.outcome) {
    case 'disabled': return `${copy.reason[choice.reason]} ${copy.disabled(choice.target)}`;
    case 'exhausted': return copy.hold(run);
    case 'complete': return copy.finish(run);
    case 'forward':
      if (review.current.length > 1) return review.paused ? copy.queueAll(choice.target) : copy.forwardAll(choice.target);
      return review.paused ? copy.queue(choice.target, review.identity.version) : copy.forward(choice.target, review.identity.version);
    case 'correction': return review.paused ? copy.queueCorrection(choice.target) : copy.correction(choice.target);
  }
}

function disclosure(choice: Choice, review: Review, note: string) {
  if (choice.outcome !== 'correction' || choice.preview === 'notReviewed') return 'none';
  const preview = choice.preview;
  if (!preview || preview.token !== choice.token || preview.note !== note ||
      reviewKey(preview.identity) !== reviewKey(review.identity)) return 'checking';
  return preview.omitted ? 'omitted' : 'none';
}

export function CancelRun({ run, copy, disabled, onConfirm }: {
  run: string; copy: ReviewCopy; disabled: boolean; onConfirm: () => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const confirmed = useRef(false);
  const [cancelling, setCancelling] = useState(false);
  return (
    <div className="border-border-default mt-1.75 flex flex-wrap items-center justify-end gap-2 border-t pt-0.25 sm:mt-3 sm:pt-1.25">
      {cancelling && <p role="status">{copy.cancelling}</p>}
      <Dialog open={open && !disabled && !cancelling} onOpenChange={setOpen}>
        <DialogTrigger asChild>
          <Button type="button" variant="ghost" className="text-danger -mb-1 min-h-11 px-2! py-1! sm:-my-1.5" disabled={disabled || cancelling}>
            <Ban aria-hidden="true" />{copy.cancel}
          </Button>
        </DialogTrigger>
        <DialogContent closeLabel={t('common.close')} className="text-text-primary wrap-anywhere [&>button:last-child]:-m-2 [&>button:last-child]:p-3.5">
          <DialogTitle className="pr-6">{copy.confirm(run)}</DialogTitle>
          <DialogDescription>{copy.discard(run)}</DialogDescription>
          <DialogFooter className="flex-wrap">
            <DialogClose asChild><Button type="button" variant="outline" className="min-h-11">{copy.keep}</Button></DialogClose>
            <Button type="button" variant="destructive" className="min-h-11" disabled={disabled || !open}
              onClick={() => {
                if (confirmed.current) return;
                confirmed.current = true;
                setOpen(false);
                setCancelling(true);
                onConfirm();
              }}>{copy.cancel}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

const limit = 2000;
const encoder = new TextEncoder();

type Props = Pick<FounderReviewProps, 'runLabel' | 'onCheck' | 'onPreview' | 'onDecide' | 'onCancel'> & {
  review: Review; copy: ReviewCopy; draft: string; setDraft: (note: string) => void;
};

export function ReviewActions({ review, runLabel, copy, draft, setDraft, onDecide, onCancel, onCheck, onPreview }: Props) {
  const id = useId();
  const { t } = useTranslation();
  const { choices, identity, action } = review;
  // Close the interval before the owner publishes a new action state. Only a
  // change of that state or review identity remounts this gate, never locale.
  const sent = useRef(false);
  const [refusedDraft] = useState(action.state === 'refused' ? draft : null);
  const refused = draft === refusedDraft;
  const [pending, setPending] = useState<'submitting' | 'cancelling' | 'checkingOriginal'>();
  const [selected, setSelected] = useState<string>();
  const original = 'original' in action ? action.original : null;
  const note = original?.note ?? draft;
  const bytes = encoder.encode(note).length;
  const invalid = bytes > limit;
  const missing = !review.current.length || review.current.some(output => output.text === null);
  const locked = !!pending || !!original;
  const checking = action.state === 'checkingOriginal' || pending === 'checkingOriginal';
  const selectedChoice = choices.find(c => c.token === (original?.choice ?? selected));
  const submitting = action.state === 'submitting' || pending === 'submitting';

  function send(state: NonNullable<typeof pending>, emit: () => void) {
    if (sent.current) return;
    sent.current = true;
    setPending(state);
    emit();
  }

  return (
    <>
      <div className="my-2 sm:mt-2.5 sm:mb-3">
        <div className="flex flex-wrap items-center justify-between gap-1">
          <label htmlFor={id}><strong className="font-semibold">{copy.note}</strong> <span className="text-text-secondary">{copy.optional}</span></label>
          <span id={`${id}-count`} className={invalid ? 'text-danger text-xs' : 'text-text-secondary text-xs'}>
            {bytes} / {limit} {copy.bytes}
          </span>
        </div>
        <Textarea id={id} rows={2} className="mt-1.25 min-h-12 px-2.5 py-1.5 text-base leading-5.25 sm:text-body-sm sm:leading-4.5"
          aria-invalid={invalid} aria-describedby={`${id}-count ${id}-error`} placeholder={copy.placeholder}
          value={note} readOnly={locked || missing} onChange={event => {
            const value = event.currentTarget.value;
            setDraft(value);
            if (value !== refusedDraft && choices.some(c => c.outcome === 'correction' && c.preview !== 'notReviewed') && encoder.encode(value).length <= limit) {
              onPreview(identity, value);
            }
          }} />
        <p id={`${id}-error`} role="alert" className="text-danger">
          {invalid ? copy.tooLong : refused ? t('common.orgSecretContentRefused') : action.state === 'noRoom' ? copy.noRoom : null}
        </p>
      </div>
      {choices.map(choice => {
        if (choice.outcome !== 'exhausted' && choice.outcome !== 'correction') return null;
        const preview = disclosure(choice, review, note);
        if (choice.outcome !== 'exhausted' && (preview === 'none' || invalid || locked || missing)) return null;
        return (
          <div role="status" key={choice.token} id={`${id}-warning-${choice.token}`}
            className="bg-attention-soft my-2.5 flex items-start gap-2 rounded-md p-2.5 sm:p-3">
            <TriangleAlert size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
            <p><strong>{choice.label} · {choice.target}</strong>{' '}
              {choice.outcome === 'exhausted' ? `${copy.reason[choice.reason]} ${copy.exhausted}`
                : preview === 'omitted' ? copy.omitted : copy.preview}</p>
          </div>
        );
      })}
      {locked && pending !== 'cancelling' && (
        <div role="status" className={`my-2.5 flex items-start gap-2 rounded-md p-3 ${checking || submitting || !original ? 'bg-info-soft' : 'bg-attention-soft'}`}>
          {!submitting && !checking && <TriangleAlert size={16} className="mt-0.5 shrink-0" aria-hidden="true" />}
          <div>
            <strong>{submitting ? copy.submitting : checking ? copy.checkingOriginal : copy.uncertain}</strong>
            {selectedChoice && <span> · {selectedChoice.label} · v{identity.version}</span>}
            {original && !checking && !submitting && (
              <>
                <p>{action.state === 'noReceipt' ? copy.noReceipt : action.state === 'unconfirmed' ? copy.unconfirmed : copy.lost}</p>
                <Button type="button" variant="outline" className="mt-2 min-h-11"
                  onClick={() => send('checkingOriginal', () => onCheck(original.identity, original.operation))}>{copy.check}</Button>
              </>
            )}
          </div>
        </div>
      )}
      <div className="grid min-w-0 grid-cols-1 gap-2.5 sm:grid-cols-2 sm:gap-4">
        {choices.map((choice, i) => {
          const preview = disclosure(choice, review, note);
          const disabled = locked || refused || invalid || missing || choice.outcome === 'disabled' || preview === 'checking';
          const forward = choice.outcome === 'forward';
          const Icon = forward ? Check : choice.outcome === 'complete' ? CircleCheck : choice.outcome === 'disabled' ? null : Undo2;
          const description = `${id}-outcome-${i}`;
          const warning = choice.outcome === 'exhausted' || (preview !== 'none' && !invalid && !locked && !missing);
          return (
            <div key={choice.token} className="flex min-w-0 flex-col gap-1.25 sm:gap-1.5">
              <Button type="button" variant={forward ? 'default' : 'outline'} disabled={disabled}
                className={`min-h-11 w-full text-sm whitespace-pre-wrap sm:text-body-sm sm:leading-4.75 ${forward ? '' : 'bg-surface-raised'}`}
                aria-describedby={warning ? `${description} ${id}-warning-${choice.token}` : description}
                onClick={() => {
                  if (!disabled) send('submitting', () => {
                    setSelected(choice.token);
                    onDecide({ identity, choice: choice.token, note });
                  });
                }}>
                {Icon && <Icon aria-hidden="true" />}<span className="min-w-0 wrap-anywhere">{choice.label}</span>
                <span className={`shrink-0 rounded-sm px-1 text-xs ${forward ? 'bg-primary-foreground/5 leading-4.75' : 'bg-surface-sunken border-border-default border leading-4.25'}`}>v{identity.version}</span>
              </Button>
              <p id={description} className="text-text-secondary leading-4.5 sm:min-h-5">{consequence(choice, review, runLabel, copy)}</p>
            </div>
          );
        })}
      </div>
      <CancelRun run={runLabel} copy={copy} disabled={locked} onConfirm={() => send('cancelling', () => {
        setDraft('');
        onCancel(identity);
      })} />
    </>
  );
}
