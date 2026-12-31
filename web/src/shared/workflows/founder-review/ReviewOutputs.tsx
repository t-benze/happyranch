import { FileText } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from '@/design-system/primitives/Dialog';
import { useTranslation } from '@/hooks/i18n';
import type { ReviewCopy } from './copy';
import type { Output, Review } from './types';

function ViewOutput({ output, copy, previous = false }: {
  output: Output; copy: ReviewCopy; previous?: boolean;
}) {
  const { t } = useTranslation();
  const version = `v${output.version}`;
  const which = previous ? copy.previous : copy.current;
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button type="button" variant="link" className={`text-brand-foreground min-h-11 min-w-11 shrink-0 border-0 px-0! py-0! ${previous ? '' : 'sm:-my-1'}`}
          aria-label={`${copy.view} ${version} · ${which} · ${output.producer} · ${output.id}`}>
          {copy.view} {version}
        </Button>
      </DialogTrigger>
      <DialogContent closeLabel={t('common.close')} className="text-text-primary max-w-2xl wrap-anywhere [&>button:last-child]:-m-2 [&>button:last-child]:p-3.5">
        <DialogTitle className="pr-6">{which} · {output.title} {version}</DialogTitle>
        <DialogDescription>{output.producer} · {output.slot} · {output.task} · {output.id}</DialogDescription>
        <pre tabIndex={0} aria-label={output.id} className="bg-surface-raised max-h-96 min-w-0 overflow-auto rounded-sm p-3 font-mono text-sm whitespace-pre-wrap wrap-anywhere">
          {output.text}
        </pre>
      </DialogContent>
    </Dialog>
  );
}

export function ReviewOutputs({ review, copy, retry }: {
  review: Review; copy: ReviewCopy; retry: () => void;
}) {
  const { current, previous, priorNote, round } = review;
  const missing = !current.length || current.some(output => output.text === null);
  const missingPrior = !previous?.length || previous.some(output => output.text === null);
  return (
    <>
      {missing ? (
        <div role="alert" className="bg-attention-soft my-2 rounded-md p-3">
          {copy.unavailable} <Button type="button" variant="outline" size="sm" className="min-h-11 min-w-11" onClick={retry}>{copy.retry}</Button>
        </div>
      ) : (
        <ul aria-label={copy.current} className="my-2.25 space-y-2 sm:my-3">
          {current.map(output => (
            <li key={output.id} className="bg-surface-raised border-border-default flex items-center gap-1.5 rounded-sm border px-2.5 py-2 sm:gap-2.5 sm:px-3 sm:py-2.5">
              <span className="bg-accent-soft text-accent-text hidden h-9 w-8 shrink-0 items-center justify-center rounded-sm sm:flex">
                <FileText aria-hidden="true" size={18} />
              </span>
              <div className="min-w-0 grow">
                <strong className="font-semibold sm:text-sm">{output.title} v{output.version}</strong>
                <p className="text-text-secondary text-xs leading-4.5">
                  {output.producer}<span className="hidden sm:inline"> · </span>
                  <span className="block font-mono text-mono-sm sm:inline">{output.task} · {output.id}</span>
                </p>
              </div>
              <ViewOutput output={output} copy={copy} />
            </li>
          ))}
        </ul>
      )}
      {round > 1 && (
        <>
          <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
            <strong className="font-semibold">{previous?.length === 1 ? copy.since(previous[0].version) : copy.previous}</strong>
            <span className="text-text-secondary">{copy.summary}</span>
            {previous?.map(output => output.text !== null && (
              <span key={output.id} className={`inline-flex min-w-0 flex-wrap items-center gap-1 ${previous.length === 1 ? '-mt-1 sm:-mt-2' : ''}`}>
                {previous.length > 1 && <span>{output.producer} · {output.id}</span>}
                <ViewOutput output={output} copy={copy} previous />
              </span>
            ))}
          </div>
          {missingPrior && <p role="alert">{copy.priorUnavailable} <Button type="button" size="sm" variant="outline" className="min-h-11 min-w-11" onClick={retry}>{copy.retry}</Button></p>}
          {priorNote !== undefined && (
            <div>
              <strong className="font-semibold">{copy.priorNote}</strong>
              <blockquote tabIndex={0} className="border-border-strong my-0.5 max-h-32 sm:my-1.5 overflow-auto border-l-2 px-2.5 py-1 whitespace-pre-wrap">{priorNote}</blockquote>
            </div>
          )}
        </>
      )}
    </>
  );
}
