import { useLayoutEffect, useRef } from 'react';

// The daemon emits this timing description only after verifying the exact
// bootstrap bytes. Match the browser's *iframe* entry, never a separate GET.
const DIGEST = '81d6d43b80ec5b1772aee0ed3450935201b5b8667a23128b3bad01bbafa284a3';

function directResponse(entry: PerformanceResourceTiming) {
  return entry.initiatorType === 'iframe' && entry.responseStatus === 200 &&
    entry.redirectStart === 0 && entry.decodedBodySize === 7644 &&
    entry.serverTiming?.some(metric => metric.name === 'viewer' && metric.description === DIGEST);
}

export interface HtmlAttempt {
  signal: AbortSignal;
  text: string | null;
  bytes?: number;
  reason?: 'htmlLarge' | 'empty' | 'notText';
}

interface Props {
  attempt: HtmlAttempt;
  title: string;
  visible: boolean;
  onResult: (isolated: boolean) => void;
  onEscape: (pressedAt: number) => void;
}

/** One mount per checked file. The parent owns the node, access lifetime and
 * controls. The child owns the only endpoint capable of receiving a file. */
export function AttachmentHtmlView({ attempt, title, visible, onResult, onEscape }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const callbacks = useRef({ onResult, onEscape });
  useLayoutEffect(() => { callbacks.current = { onResult, onEscape }; });

  useLayoutEffect(() => {
    const container = host.current;
    const { signal, text } = attempt;
    if (!container || signal.aborted) return;
    // Neither desktop Main (happyranch-app:) may even create a probe.
    if (!/^https?:$/.test(location.protocol) || !window.isSecureContext ||
        !window.PerformanceObserver || !window.MessageChannel) {
      callbacks.current.onResult(false);
      return;
    }
    const frame = document.createElement('iframe');
    const nonce = Array.from(crypto.getRandomValues(new Uint8Array(16)),
      value => value.toString(16).padStart(2, '0')).join('');
    const url = new URL('/thread-viewer-v1.html?' + nonce, location.origin);
    frame.sandbox.add('allow-scripts');
    frame.referrerPolicy = 'no-referrer';
    frame.allow = "fullscreen 'none'";
    frame.className = 'block size-full border-0';
    frame.src = url.href;
    let delivery: MessagePort | undefined;
    let controls: MessagePort | undefined;
    let phase: 'opening' | 'checking' | 'sent' | 'live' | 'closed' = 'opening';
    let loads = 0;
    let verified = false;
    // Observe before insertion, independent of any previous page resource buffer.
    const observer = new PerformanceObserver(list => {
      for (const entry of list.getEntriesByName(url.href)) {
        if (verified || !directResponse(entry as PerformanceResourceTiming)) return finish(false);
        verified = true;
        check();
      }
    });
    const deadline = window.setTimeout(() => finish(false), 3000);

    function dispose() {
      phase = 'closed';
      window.clearTimeout(deadline);
      observer.disconnect();
      delivery?.close();
      controls?.close();
      window.removeEventListener('message', offer);
      window.removeEventListener('pagehide', depart);
      signal.removeEventListener('abort', dispose);
      frame.remove();
    }
    function finish(isolated: boolean) {
      if (phase === 'closed') return;
      dispose();
      if (!signal.aborted) callbacks.current.onResult(isolated);
    }
    function depart() { finish(false); }
    function current() {
      return phase !== 'closed' && !signal.aborted && frame.isConnected &&
        frame.parentNode === container && frame.src === url.href && frame.getAttribute('sandbox') === 'allow-scripts';
    }
    function check() {
      if (phase !== 'opening' || !verified || loads !== 1 || !delivery) return;
      if (!current()) return finish(false);
      phase = 'checking';
      delivery.postMessage('check');
    }
    function offer(event: MessageEvent) {
      if (!current() || !event.isTrusted || event.source !== frame.contentWindow ||
          event.origin !== 'null' || event.data !== url.search || event.ports.length !== 1) return;
      window.removeEventListener('message', offer);
      const port = event.ports[0];
      delivery = port;
      port.onmessage = reply => {
        if (!current()) return finish(false);
        if (phase === 'checking' && loads === 1 && reply.data === 'ready') {
          // A permanent file error still needs the independent isolation
          // result for the paired explanation. It gets no delivery.
          if (!text || attempt.reason) return finish(true);
          phase = 'sent';
          port.postMessage({ html: text });
        } else if (phase === 'sent' && reply.data === 'rendering' && reply.ports.length === 1) {
          port.close();
          controls = reply.ports[0];
          phase = 'live';
          window.clearTimeout(deadline);
          controls.onmessage = ({ data }) => {
            if (!current() || phase !== 'live') return;
            if (data === 'retired') finish(false);
            else if (Number.isFinite(data?.escape) && document.activeElement === frame) {
              callbacks.current.onEscape(data.escape);
            }
          };
          callbacks.current.onResult(true);
        }
      };
      check();
    }
    frame.onload = () => {
      // Initial navigation and the original document's open/write/close.
      // Never challenge a second load or offer the payload again.
      ++loads;
      if (loads === 1) check();
      else if (loads > 2 || (phase !== 'sent' && phase !== 'live')) finish(false);
    };
    signal.addEventListener('abort', dispose);
    window.addEventListener('pagehide', depart);
    window.addEventListener('message', offer);
    observer.observe({ type: 'resource' });
    container.append(frame);
    return dispose;
  }, [attempt]);

  useLayoutEffect(() => {
    const frame = host.current?.querySelector('iframe');
    if (frame) frame.title = title;
  }, [attempt, title]);
  return <div ref={host} hidden={!visible} className="min-h-0 flex-1" />;
}
