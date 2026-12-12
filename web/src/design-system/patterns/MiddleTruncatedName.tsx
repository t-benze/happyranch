/**
 * THR-413 v2 middle truncation: the start of a long filename is ellipsised,
 * the suffix and extension stay visible. Visual only — callers keep the full
 * name in the accessible name (the whole string is still in the DOM, so
 * copy/paste and screen readers get the full name).
 */
import { splitNameForMiddleTruncation } from '@/lib/threadAttachments';
import { cn } from '@/lib/utils';

export function MiddleTruncatedName({ name, className }: { name: string; className?: string }): JSX.Element {
  const { head, tail } = splitNameForMiddleTruncation(name);
  return (
    <span className={cn('flex min-w-0 max-w-full', className)} title={name}>
      {head && <span className="min-w-0 truncate">{head}</span>}
      <span className="shrink-0 whitespace-pre">{tail}</span>
    </span>
  );
}
