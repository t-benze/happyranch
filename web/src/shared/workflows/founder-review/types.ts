// Display inputs only. The owner authenticates the live read, ordered membership,
// content and receipts, and keeps in-flight operations across panel remounts.
export type Run = { org: string; source: string; run: string };
export type ReviewIdentity = Run & {
  wait: string;
  cas: number;
  subject: string;
  version: number;
};

export interface Output {
  id: string;
  title: string;
  producer: string;
  task: string;
  slot: string;
  version: number;
  text: string | null; // null means unavailable. An empty authorized value is valid.
}

type Limit = 'result' | 'visit' | 'capacity' | 'revision';
export type Choice = { token: string; label: string } & (
  | { outcome: 'forward'; target: string }
  | { outcome: 'complete' }
  | { outcome: 'disabled'; target: string; reason: Limit }
  | { outcome: 'exhausted'; target: string; reason: Limit }
  | { outcome: 'correction'; target: string; preview: 'notReviewed' | null | {
      identity: ReviewIdentity; token: string; note: string; omitted: boolean;
    } }
);

export interface Decision {
  identity: ReviewIdentity;
  choice: string;
  note: string;
}

export type Original = Decision & { operation: string };
// Publish submitting/checkingOriginal while the callback is outstanding, then
// a new state for its result. An absent or mismatched receipt stays locked.
export type Action =
  | { state: 'ready' | 'refused' | 'noRoom' }
  | { state: 'submitting' | 'uncertain' | 'checkingOriginal' | 'noReceipt' | 'unconfirmed'; original: Original };

export interface Review {
  state: 'verified';
  identity: ReviewIdentity;
  round: number;
  title: string;
  question: string;
  current: readonly Output[];
  previous: readonly Output[] | null;
  priorNote?: string;
  paused: boolean;
  choices: readonly Choice[];
  action: Action;
}

export type View = Review
  | { state: 'checking' | 'failed' | 'denied' | 'missing' | 'history' | 'budget' | 'authority' | 'stale' }
  | { state: 'completed' | 'cancelled' | 'cancelling' | 'confirmed' | 'queued'; run: Run }
  | { state: 'cancelOnly'; identity: ReviewIdentity };

export interface FounderReviewProps {
  target: Run;
  runLabel: string;
  linkedWait?: string;
  view: View;
  onRetry: (target: Run) => void;
  onDecide: (decision: Decision) => void;
  onCancel: (identity: ReviewIdentity) => void;
  onCheck: (identity: ReviewIdentity, operation: string) => void;
  onPreview: (identity: ReviewIdentity, note: string) => void;
}

// Compare every pin, even when the output bytes and visible labels are identical.
export function reviewKey({ org, source, run, wait, cas, version, subject }: ReviewIdentity) {
  return JSON.stringify([org, source, run, wait, cas, version, subject]);
}
