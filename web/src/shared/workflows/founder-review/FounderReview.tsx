import { useId, useState } from 'react';
import { Clock } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { useLocale } from '@/hooks/i18n';
import { reviewCopy, type ReviewCopy } from './copy';
import { CancelRun, ReviewActions } from './ReviewActions';
import { ReviewOutputs } from './ReviewOutputs';
import { reviewKey, type FounderReviewProps, type Review, type ReviewIdentity, type Run } from './types';

function matches(target: Run, live: Run) {
  return target.org && target.source && target.run &&
    target.org === live.org && target.source === live.source && target.run === live.run;
}

function verified(target: Run, identity: ReviewIdentity) {
  return matches(target, identity) && identity.wait && identity.subject &&
    Number.isSafeInteger(identity.cas) && identity.cas >= 0 &&
    Number.isSafeInteger(identity.version) && identity.version > 0;
}

function consistent(review: Review) {
  const { identity, current, choices, action } = review;
  if (current.length && !current.some(output => output.version === identity.version)) return false;
  if (new Set(current.map(output => output.id)).size !== current.length ||
      (review.previous && new Set(review.previous.map(output => output.id)).size !== review.previous.length) ||
      new Set(choices.map(choice => choice.token)).size !== choices.length) return false;
  if ('original' in action) {
    const { original } = action;
    return original.operation && reviewKey(original.identity) === reviewKey(identity) &&
      choices.some(choice => choice.token === original.choice);
  }
  return true;
}

function VerifiedReview({ view, copy, ...props }: FounderReviewProps & { view: Review; copy: ReviewCopy }) {
  const heading = useId();
  const { identity, round, question, title, action } = view;
  const [draft, setDraft] = useState(() => 'original' in action ? action.original.note : '');
  const uncertain = 'original' in action && action.state !== 'submitting';
  return (
    <div className="text-body-sm min-w-0 wrap-anywhere">
      <div className="text-text-secondary mb-3 flex flex-wrap items-center gap-x-2">
        <span className="bg-accent-soft text-accent-text rounded-pill px-2 py-0.5 font-semibold">{uncertain ? copy.uncertain : copy.waiting}</span>
        <span className="inline-flex items-center gap-1 text-xs"><Clock size={14} aria-hidden="true" />{copy.scope}</span>
      </div>
      {props.linkedWait !== undefined && props.linkedWait !== identity.wait &&
        <p role="status" className="bg-info-soft mb-2 rounded-md p-3">{copy.replaced}</p>}
      <section aria-labelledby={heading} className="bg-accent-soft/10 border-accent-default/30 rounded-md border p-3 sm:p-4">
        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-x-1.5">
          <h2 id={heading} tabIndex={-1} className="font-display text-xl leading-6.5 font-medium">
            {title} v{identity.version}
          </h2>
          <span className="text-text-secondary text-xs">{props.runLabel} · {copy.round(round)}</span>
        </div>
        <p className="text-text-secondary whitespace-pre-wrap">{question}</p>
        <ReviewOutputs review={view} copy={copy} retry={() => props.onRetry(props.target)} />
        {view.paused && <p role="status" className="bg-attention-soft my-2.5 rounded-md p-3">{copy.paused}</p>}
        <ReviewActions key={action.state} {...props} review={view} copy={copy} draft={draft} setDraft={setDraft} />
      </section>
    </div>
  );
}

export function FounderReview(props: FounderReviewProps) {
  const { target, view, runLabel, onRetry, onCancel } = props;
  const copy = reviewCopy(useLocale());
  if (view.state === 'verified' && verified(target, view.identity) && consistent(view)) {
    // The pointer is explanatory only. Never key by the label, locale or bytes.
    return <VerifiedReview key={reviewKey(view.identity)} {...props} view={view} copy={copy} />;
  }
  if (view.state === 'cancelOnly' && verified(target, view.identity)) {
    return (
      <>
        <p role="status">{runLabel} · {copy.cancelOnly}</p>
        <CancelRun key={reviewKey(view.identity)} run={runLabel} copy={copy} disabled={false} onConfirm={() => onCancel(view.identity)} />
      </>
    );
  }
  if ('run' in view && matches(target, view.run)) {
    return <p role="status" className="text-body-sm wrap-anywhere">{runLabel} · {copy[view.state]}</p>;
  }
  const state = 'identity' in view || 'run' in view ? 'failed' : view.state;
  const checking = state === 'checking';
  return (
    <div role={checking ? 'status' : 'alert'}
      className={`text-body-sm rounded-md p-3 wrap-anywhere ${checking ? 'bg-info-soft' : 'bg-attention-soft'}`}>
      {copy[state]}{' '}
      {!checking && state !== 'denied' && state !== 'missing' && (
        <Button type="button" size="sm" variant="outline" className="min-h-11 min-w-11" onClick={() => onRetry(target)}>
          {state === 'stale' ? copy.reopen : copy.retry}
        </Button>
      )}
    </div>
  );
}
