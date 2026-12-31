// A standalone mount. Tests supply display facts and collect actual callbacks.
// No reducer, remote responses, action handling or example decision service.
import { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';
import { I18nProvider, useI18n } from '@/hooks/i18n';
import { FounderReview } from '@/shared/workflows/founder-review/FounderReview';
import type { FounderReviewProps } from '@/shared/workflows/founder-review/types';
import '@/styles.css';

type Input = Pick<FounderReviewProps, 'target' | 'runLabel' | 'linkedWait' | 'view'>;
const events: unknown[][] = [];

function Fixture() {
  const { locale, setLocale } = useI18n();
  const [input, render] = useState<Input | null>(null);
  Object.assign(window, { fixture: { events, render: (next: Input | null) => flushSync(() => render(next)) } });
  return (
    <main className="text-text-primary bg-surface-raised min-h-screen py-4">
      <div className="mx-auto" style={{ width: 'calc(100% - 46px)', maxWidth: 724 }}>
        <button type="button" className="mb-4" onClick={() => setLocale(locale === 'en' ? 'zh-CN' : 'en')}>
          {locale === 'en' ? '简体中文' : 'English'}
        </button>
        {input && <FounderReview {...input}
          onRetry={target => events.push(['retry', target])}
          onPreview={(identity, note) => events.push(['preview', identity, note])}
          onDecide={intent => events.push(['decide', intent])}
          onCancel={identity => events.push(['cancel', identity])}
          onCheck={(identity, operation) => events.push(['check', identity, operation])} />}
      </div>
    </main>
  );
}

createRoot(document.getElementById('root')!).render(<I18nProvider mode="full"><Fixture /></I18nProvider>);
