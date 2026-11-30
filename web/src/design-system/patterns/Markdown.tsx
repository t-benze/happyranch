/**
 * Markdown — render a markdown body inside `.gl-prose`.
 *
 * See spec §4.2 for the full pipeline rationale.
 */
import ReactMarkdown, { type Options as MarkdownOptions } from 'react-markdown';
import { scanMentions } from '@/lib/threadMentions';
import remarkGfm from 'remark-gfm';
import remarkBreaks from 'remark-breaks';
import rehypeHighlight from 'rehype-highlight';
import { Suspense, lazy, createContext, useContext, useEffect, useMemo, type ComponentProps } from 'react';
import { ExternalLink, ImageOff } from 'lucide-react';

const Mermaid = lazy(() => import('./Mermaid'));
// Only this Markdown instance's optional chrome copy crosses the stable renderer.
const MermaidLoadingLabel = createContext('Rendering diagram…');

function CodeOrMermaid(props: ComponentProps<'code'>): JSX.Element {
  const loadingLabel = useContext(MermaidLoadingLabel);
  const { className, children, ...rest } = props;
  const lang = /language-(\w+)/.exec(className ?? '')?.[1];
  if (lang === 'mermaid') {
    const source = String(children ?? '').replace(/\n$/, '');
    return (
      <Suspense fallback={<pre className="gl-prose-mermaid-loading">{loadingLabel}</pre>}>
        <Mermaid source={source} />
      </Suspense>
    );
  }
  return (
    <code className={className} {...rest}>
      {children}
    </code>
  );
}

// Only this Markdown instance's optional placeholder copy crosses the stable renderer.
const RemoteImageLabel = createContext('Remote image not loaded');
// True while rendering inside an authored link, so a placeholder never nests an <a> in an <a>.
const InsideLink = createContext(false);

/**
 * Privacy: an image loads only from this page's own origin (relative or
 * same scheme+host). Anything else (another host, protocol-relative
 * `//host/x`, unparsable) would make the visitor's browser contact a third
 * party, so it is not rendered as <img>. react-markdown's default
 * urlTransform already empties data:, blob: and other non-http(s) sources
 * before this runs, so they arrive as src="" (an <img> that fetches nothing);
 * the data:/blob: branch below is therefore not reached today.
 */
function isLoadableImageSrc(src: string, base: { href: string; protocol: string; host: string }): boolean {
  let url: URL;
  try {
    url = new URL(src, base.href);
  } catch {
    return false;
  }
  if (url.protocol === 'data:' || url.protocol === 'blob:') return true;
  return url.protocol === base.protocol && url.host === base.host;
}

function MarkdownLink(props: ComponentProps<'a'> & { node?: unknown }): JSX.Element {
  const { node: _node, children, ...rest } = props;
  return (
    <InsideLink.Provider value>
      <a {...rest}>{children}</a>
    </InsideLink.Provider>
  );
}

/** Phrasing content only: Markdown images render inside a <p> (and maybe an <a>). */
function MarkdownImage(props: ComponentProps<'img'> & { node?: unknown }): JSX.Element {
  const label = useContext(RemoteImageLabel);
  const insideLink = useContext(InsideLink);
  const { node: _node, ...rest } = props;
  const src = typeof rest.src === 'string' ? rest.src : '';
  if (!src || isLoadableImageSrc(src, window.location)) return <img {...rest} />;
  const alt = typeof rest.alt === 'string' ? rest.alt.trim() : '';
  return (
    <span className="gl-prose-remote-image" data-remote-image="blocked" title={rest.title}>
      <ImageOff aria-hidden="true" className="gl-prose-remote-image-icon" />
      <span className="gl-prose-remote-image-label">{label}</span>
      {alt && <span className="gl-prose-remote-image-alt">{alt}</span>}
      {insideLink
        ? <span className="gl-prose-remote-image-url">{src}</span>
        : <a className="gl-prose-remote-image-url" href={src} rel="noopener noreferrer">{src}</a>}
    </span>
  );
}

interface SourceNode {
  type: string;
  value?: string;
  lang?: string | null;
  meta?: string | null;
  tagName?: string;
  children?: SourceNode[];
  properties?: Record<string, unknown>;
  position?: { start: { offset?: number }; end: { offset?: number } };
}

/**
 * Local recovery convention: the parser accepts an info string starting with
 * `<` as lang/meta, but here it is treated as markup typed on the opening line
 * (```<a href…>…</a>). Show that raw source line, minus fence and leading
 * whitespace (trailing spaces/tabs kept), as the first code line. Text, never HTML.
 */
function remarkOpeningLineMarkup() {
  return (tree: SourceNode, file: { value: unknown }) => {
    const source = String(file.value);
    const visit = (node: SourceNode) => {
      if (node.type === 'code' && node.lang?.startsWith('<')) {
        const start = node.position?.start.offset;
        const line = start === undefined ? undefined : source.slice(start).split(/\r\n|\r|\n/, 1)[0];
        const info = line?.replace(/^[ \t]*(`{3,}|~{3,})[ \t]*/, '') ?? [node.lang, node.meta].filter(Boolean).join(' ');
        node.value = node.value ? `${info}\n${node.value}` : info;
        node.lang = null;
        node.meta = null;
      }
      node.children?.forEach(visit);
    };
    visit(tree);
  };
}

/** Syntax only: decorate proven raw intervals, never decoded text or identities. */
function sourceMentions(body: string) {
  const ranges = scanMentions(body).filter(range => range.query);
  return () => (tree: SourceNode) => {
    const visit = (parent: SourceNode) => {
      if (parent.tagName === 'code' || parent.tagName === 'pre' || !parent.children) return;
      parent.children = parent.children.flatMap(child => {
        if (child.type !== 'text') { visit(child); return [child]; }
        const start = child.position?.start.offset;
        const end = child.position?.end.offset;
        if (start === undefined || end === undefined || body.slice(start, end) !== child.value) return [child];
        const selected = ranges.filter(range => range.tokenStart >= start && range.end <= end);
        if (!selected.length) return [child];
        const result: SourceNode[] = [];
        let cursor = start;
        for (const range of selected) {
          if (cursor < range.tokenStart) result.push({ type: 'text', value: body.slice(cursor, range.tokenStart) });
          result.push({ type: 'element', tagName: 'span', properties: { className: ['font-medium', 'text-accent-default'], 'data-thread-mention': 'syntax' },
            children: [{ type: 'text', value: body.slice(range.tokenStart, range.end) }] });
          cursor = range.end;
        }
        if (cursor < end) result.push({ type: 'text', value: body.slice(cursor, end) });
        return result;
      });
    };
    visit(tree);
  };
}

/**
 * Attachment-document mode (THR-413 viewer). The Markdown is an untrusted file,
 * not a thread message, so the rules are stricter than {@link MarkdownLink} /
 * {@link MarkdownImage}:
 *   - no image ever loads (remote, relative or same-origin): alt text plus the
 *     "Remote image not loaded" label, with no load control;
 *   - only an absolute http(s) link is a link. It is visibly external and opens
 *     only on deliberate activation, in a new browsing context with no opener
 *     or referrer (the app's existing `target="_blank" rel="noopener
 *     noreferrer"` path; the native shells hand such a link to the system
 *     browser). Every other href (javascript:, data:, file:, relative,
 *     fragment, mailto…) renders as inert text;
 *   - no Mermaid/diagram execution; raw HTML is never rendered (react-markdown
 *     without rehype-raw drops it).
 */
interface DocumentLabels {
  remoteImage: string;
  externalLink: string;
}
const DocumentLabelsContext = createContext<DocumentLabels>({
  remoteImage: 'Remote image not loaded',
  externalLink: 'External link — opens outside HappyRanch',
});

function isExternalHttp(href: string): boolean {
  if (!/^https?:\/\//i.test(href.trim())) return false;
  try {
    const url = new URL(href);
    return url.protocol === 'http:' || url.protocol === 'https:';
  } catch {
    return false;
  }
}

function DocumentLink(props: ComponentProps<'a'> & { node?: unknown }): JSX.Element {
  const labels = useContext(DocumentLabelsContext);
  const { node: _node, children, href, title } = props;
  if (typeof href === 'string' && isExternalHttp(href)) {
    return (
      <InsideLink.Provider value>
        <a href={href} title={title} target="_blank" rel="noopener noreferrer" data-external-link="">
          {children}
          <ExternalLink aria-hidden="true" className="gl-prose-external-icon" />
          <span className="sr-only"> ({labels.externalLink})</span>
        </a>
      </InsideLink.Provider>
    );
  }
  return <span className="gl-prose-inert-link" data-inert-link="">{children}</span>;
}

function DocumentImage(props: ComponentProps<'img'> & { node?: unknown }): JSX.Element {
  const labels = useContext(DocumentLabelsContext);
  const alt = typeof props.alt === 'string' ? props.alt.trim() : '';
  return (
    <span className="gl-prose-remote-image" data-remote-image="blocked">
      <ImageOff aria-hidden="true" className="gl-prose-remote-image-icon" />
      {alt && <span className="gl-prose-remote-image-alt">{alt}</span>}
      <span className="gl-prose-remote-image-label">{labels.remoteImage}</span>
    </span>
  );
}

function DocumentCode(props: ComponentProps<'code'> & { node?: unknown }): JSX.Element {
  const { node: _node, children, className, ...rest } = props;
  return <code className={className} {...rest}>{children}</code>;
}

// Wide tables and code blocks scroll horizontally inside their own focusable
// region, so keyboard readers can reach and scroll them (spec D8 / § Reading).
function DocumentTable(props: ComponentProps<'table'> & { node?: unknown }): JSX.Element {
  const { node: _node, ...rest } = props;
  return <table tabIndex={0} {...rest} />;
}

function DocumentPre(props: ComponentProps<'pre'> & { node?: unknown }): JSX.Element {
  const { node: _node, ...rest } = props;
  return <pre tabIndex={0} {...rest} />;
}

/**
 * Work budget for an attachment document: the parsed tree (mdast) and the
 * generated tree (hast) may each hold at most `max` nodes; the hast check
 * runs before highlighting and again on the final tree after it. Over budget, the
 * tree is replaced by an empty root (never a half-parsed formatted view) and
 * `exceeded` is set so the caller can fall back to bounded plain text.
 */
interface NodeBudget {
  max: number;
  exceeded: boolean;
  /** The document this verdict belongs to. */
  source?: string;
}

function overNodeBudget(tree: unknown, max: number): boolean {
  const stack: unknown[] = [tree];
  let count = 0;
  while (stack.length > 0) {
    const node = stack.pop() as { children?: unknown[] };
    count += 1;
    if (count > max) return true;
    if (Array.isArray(node.children)) for (const child of node.children) stack.push(child);
  }
  return false;
}

function nodeBudgetTransform(budget: NodeBudget) {
  return (tree: unknown) => {
    if (budget.exceeded || overNodeBudget(tree, budget.max)) {
      budget.exceeded = true;
      return { type: 'root', children: [] };
    }
    return undefined;
  };
}

// One attacher per pipeline stage. react-markdown runs remark and rehype in a
// single unified processor, and unified keeps only the FIRST position of a
// plugin function that is used twice, so each stage needs its own function.
const parsedNodeBudget = (budget: NodeBudget) => nodeBudgetTransform(budget);
const generatedNodeBudget = (budget: NodeBudget) => nodeBudgetTransform(budget);
const finalNodeBudget = (budget: NodeBudget) => nodeBudgetTransform(budget);

function AttachmentDocument({
  body,
  remoteImageLabel,
  externalLinkLabel,
  maxNodes,
  highlight,
  onBudgetExceeded,
}: {
  body: string;
  remoteImageLabel: string;
  externalLinkLabel: string;
  maxNodes: number;
  highlight: boolean;
  onBudgetExceeded?: () => void;
}): JSX.Element {
  // One budget per document; a redraw (e.g. locale change) keeps its verdict.
  const budget = useMemo<NodeBudget>(() => ({ max: maxNodes, exceeded: false, source: body }), [body, maxNodes]);
  useEffect(() => {
    if (budget.exceeded) onBudgetExceeded?.();
  });
  const rehypePlugins: MarkdownOptions['rehypePlugins'] = [[generatedNodeBudget, budget]];
  // Highlighting is skipped past the line guard: escaped plain code instead.
  // The cap is enforced again on the FINAL generated tree, after every
  // expanding transform (highlight spans included): the early check only
  // saves work, the last one is the limit.
  if (highlight) rehypePlugins.push([rehypeHighlight, { ignoreMissing: true, detect: false }], [finalNodeBudget, budget]);
  return (
    <div className="gl-prose gl-prose-document">
      <DocumentLabelsContext.Provider value={{ remoteImage: remoteImageLabel, externalLink: externalLinkLabel }}>
        <ReactMarkdown
          remarkPlugins={[remarkGfm, [parsedNodeBudget, budget]]}
          rehypePlugins={rehypePlugins}
          components={{ code: DocumentCode, a: DocumentLink, img: DocumentImage, table: DocumentTable, pre: DocumentPre }}
        >
          {body}
        </ReactMarkdown>
      </DocumentLabelsContext.Provider>
    </div>
  );
}

export function Markdown({
  body,
  threadMentions = false,
  mermaidLoadingLabel = 'Rendering diagram…',
  remoteImageLabel = 'Remote image not loaded',
  attachmentDocument = false,
  externalLinkLabel = 'External link — opens outside HappyRanch',
  maxNodes = 10_000,
  highlight = true,
  onBudgetExceeded,
}: {
  body: string;
  threadMentions?: boolean;
  /** App-owned loading chrome only; authored Markdown stays verbatim. */
  mermaidLoadingLabel?: string;
  /** App-owned placeholder label for a blocked third-party image. */
  remoteImageLabel?: string;
  /**
   * Render an untrusted attachment file (THR-413 viewer) under the stricter
   * document rules above instead of the thread-message rules.
   */
  attachmentDocument?: boolean;
  /** App-owned accessible suffix for an external link in attachment-document mode. */
  externalLinkLabel?: string;
  /** Attachment-document mode: parsed/generated node cap (default 10,000). */
  maxNodes?: number;
  /** Attachment-document mode: run syntax highlighting (callers pass false past 2,000 lines). */
  highlight?: boolean;
  /** Attachment-document mode: the node cap was reached; nothing was rendered. */
  onBudgetExceeded?: () => void;
}): JSX.Element {
  if (attachmentDocument) {
    return (
      <AttachmentDocument
        body={body}
        remoteImageLabel={remoteImageLabel}
        externalLinkLabel={externalLinkLabel}
        maxNodes={maxNodes}
        highlight={highlight}
        onBudgetExceeded={onBudgetExceeded}
      />
    );
  }
  return (
    <div className="gl-prose">
      <MermaidLoadingLabel.Provider value={mermaidLoadingLabel}>
        <RemoteImageLabel.Provider value={remoteImageLabel}>
          <ReactMarkdown
            remarkPlugins={[remarkGfm, remarkBreaks, remarkOpeningLineMarkup]}
            rehypePlugins={[...(threadMentions ? [sourceMentions(body)] : []), [rehypeHighlight, { ignoreMissing: true, detect: true }]]}
            components={{ code: CodeOrMermaid, a: MarkdownLink, img: MarkdownImage }}
          >
            {body}
          </ReactMarkdown>
        </RemoteImageLabel.Provider>
      </MermaidLoadingLabel.Provider>
    </div>
  );
}
