/**
 * Thread attachment viewer (THR-413 Phase 1) — pure classification, budgets
 * and text bounding. No DOM, network or React: the viewer component owns
 * fetching and rendering; this module only decides *how* a file may be shown.
 *
 * Spec: attachments design v1.2 `spec.html` (D3 families, D4 states, preview
 * budgets). Every bound here is the exact proposed number from that spec.
 */
import { ApiError } from './api/client';

/** How an attachment is previewed. `html` is shown as source text, never rendered. */
export type PreviewFamily =
  | 'markdown'
  | 'text'
  | 'html'
  | 'image'
  | 'svg'
  | 'pdf'
  | 'audio'
  | 'video'
  | 'unsupported';

/** Exact preview budgets from the design spec (§ Preview budgets). */
export const PREVIEW_BUDGETS = {
  /** Text/source fetch: at most this many bytes are read. */
  textBytes: 1_048_576,
  /** Text display: whichever bound is reached first. */
  textCodePoints: 200_000,
  textLines: 10_000,
  /** Formatted Markdown; larger files are shown as text with the partial notice. */
  markdownBytes: 262_144,
  /** Raster images: encoded bytes and decoded pixels. */
  imageBytes: 20_971_520,
  imagePixels: 40_000_000,
  /** Static SVG (rendered only as <img> from a blob URL). */
  svgBytes: 1_048_576,
  /** PDF file size and rendered pixels per page. */
  pdfBytes: 52_428_800,
  pdfPagePixels: 16_000_000,
  /** Audio/video file size. */
  mediaBytes: 1_000_000_000,
} as const;

const MARKDOWN_EXT = new Set(['md', 'markdown', 'mdown', 'mkd']);
const TEXT_EXT = new Set([
  'txt', 'text', 'log', 'json', 'jsonl', 'ndjson', 'csv', 'tsv', 'yaml', 'yml', 'toml', 'ini', 'cfg', 'conf',
  'env', 'diff', 'patch', 'xml', 'py', 'js', 'mjs', 'cjs', 'ts', 'tsx', 'jsx', 'sh', 'bash', 'zsh', 'go', 'rs',
  'java', 'kt', 'swift', 'c', 'h', 'cc', 'cpp', 'hpp', 'cs', 'rb', 'php', 'pl', 'lua', 'sql', 'css', 'scss',
  'vue', 'svelte', 'r', 'scala', 'dart', 'gradle', 'properties', 'gitignore', 'dockerfile', 'makefile', 'rst', 'tex',
]);
const HTML_EXT = new Set(['html', 'htm', 'xhtml']);
const IMAGE_EXT = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp']);
const AUDIO_EXT = new Set(['mp3', 'wav']);
const VIDEO_EXT = new Set(['mp4', 'webm']);

const IMAGE_TYPES = new Set(['image/png', 'image/jpeg', 'image/gif', 'image/webp']);
const AUDIO_TYPES = new Set(['audio/mpeg', 'audio/mp3', 'audio/wav', 'audio/x-wav', 'audio/wave', 'audio/vnd.wave']);
const VIDEO_TYPES = new Set(['video/mp4', 'video/webm']);
const TEXT_TYPES = new Set([
  'application/json', 'application/x-ndjson', 'application/yaml', 'application/x-yaml', 'application/xml',
  'application/toml', 'application/x-sh', 'application/javascript', 'application/x-javascript', 'application/sql',
]);

function extensionOf(name: string): string {
  const base = name.split(/[\\/]/).pop() ?? '';
  const dot = base.lastIndexOf('.');
  if (dot < 0) return base.toLowerCase() === 'dockerfile' || base.toLowerCase() === 'makefile' ? base.toLowerCase() : '';
  return base.slice(dot + 1).toLowerCase();
}

function baseType(contentType: string | null | undefined): string {
  return (contentType ?? '').split(';')[0].trim().toLowerCase();
}

/**
 * Choose the preview family from the filename extension first (stored content
 * types are often `application/octet-stream`), then the declared type.
 */
export function previewFamily(name: string, contentType: string | null | undefined): PreviewFamily {
  const ext = extensionOf(name);
  if (MARKDOWN_EXT.has(ext)) return 'markdown';
  if (HTML_EXT.has(ext)) return 'html';
  if (ext === 'svg') return 'svg';
  if (IMAGE_EXT.has(ext)) return 'image';
  if (ext === 'pdf') return 'pdf';
  if (AUDIO_EXT.has(ext)) return 'audio';
  if (VIDEO_EXT.has(ext)) return 'video';
  if (TEXT_EXT.has(ext)) return 'text';

  const type = baseType(contentType);
  if (type === 'text/markdown' || type === 'text/x-markdown') return 'markdown';
  if (type === 'text/html' || type === 'application/xhtml+xml') return 'html';
  if (type === 'image/svg+xml') return 'svg';
  if (IMAGE_TYPES.has(type)) return 'image';
  if (type === 'application/pdf') return 'pdf';
  if (AUDIO_TYPES.has(type)) return 'audio';
  if (VIDEO_TYPES.has(type)) return 'video';
  if (type.startsWith('text/') || TEXT_TYPES.has(type)) return 'text';
  return 'unsupported';
}

/** The MIME type to stamp on a blob before handing it to <img>/<audio>/<video>. */
export function renderMimeType(name: string, contentType: string | null | undefined, family: PreviewFamily): string {
  const type = baseType(contentType);
  const ext = extensionOf(name);
  switch (family) {
    case 'svg':
      return 'image/svg+xml';
    case 'image':
      if (IMAGE_TYPES.has(type)) return type;
      return ext === 'jpg' ? 'image/jpeg' : `image/${ext || 'png'}`;
    case 'audio':
      if (AUDIO_TYPES.has(type)) return type;
      return ext === 'wav' ? 'audio/wav' : 'audio/mpeg';
    case 'video':
      if (VIDEO_TYPES.has(type)) return type;
      return ext === 'webm' ? 'video/webm' : 'video/mp4';
    case 'pdf':
      return 'application/pdf';
    default:
      return 'text/plain';
  }
}

/** Fetch byte budget for a family; `null` = no byte read (unsupported). */
export function fetchBudget(family: PreviewFamily): number | null {
  switch (family) {
    case 'markdown':
    case 'text':
    case 'html':
      return PREVIEW_BUDGETS.textBytes;
    case 'image':
      return PREVIEW_BUDGETS.imageBytes;
    case 'svg':
      return PREVIEW_BUDGETS.svgBytes;
    case 'pdf':
      return PREVIEW_BUDGETS.pdfBytes;
    case 'audio':
    case 'video':
      return PREVIEW_BUDGETS.mediaBytes;
    default:
      return null;
  }
}

/** Which reached bound a partial-text notice names. */
export type PartialLimit = 'textBytes' | 'textCodePoints' | 'textLines' | 'markdownBytes';

export interface BoundedText {
  text: string;
  /** Number of lines shown. */
  lineCount: number;
  /** The first bound reached, or null when the whole text is shown. */
  limit: Exclude<PartialLimit, 'markdownBytes' | 'textBytes'> | null;
}

/**
 * Bound decoded text to 200,000 code points / 10,000 lines (first bound wins),
 * keeping whole code points.
 */
export function boundText(text: string): BoundedText {
  let codePoints = 0;
  let lines = 1;
  let index = 0;
  while (index < text.length) {
    if (codePoints === PREVIEW_BUDGETS.textCodePoints) {
      return { text: text.slice(0, index), lineCount: lines, limit: 'textCodePoints' };
    }
    const code = text.codePointAt(index) ?? 0;
    if (code === 10) {
      if (lines === PREVIEW_BUDGETS.textLines) {
        return { text: text.slice(0, index), lineCount: lines, limit: 'textLines' };
      }
      lines += 1;
    }
    index += code > 0xffff ? 2 : 1;
    codePoints += 1;
  }
  const trailingNewline = text.endsWith('\n');
  return { text, lineCount: trailingNewline ? lines - 1 : lines, limit: null };
}

/**
 * Decode UTF-8 text. `null` = not valid UTF-8 or binary (contains NUL), i.e.
 * "can't be previewed as text". A byte-truncated read keeps whole code points:
 * an incomplete final sequence is dropped rather than reported as invalid.
 */
export function decodeText(bytes: Uint8Array, truncated: boolean): string | null {
  try {
    const decoder = new TextDecoder('utf-8', { fatal: true });
    const text = decoder.decode(bytes, { stream: truncated });
    if (text.includes('\u0000')) return null;
    return text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
  } catch {
    return null;
  }
}

/** Source-access outcomes, which take precedence over any renderer fallback. */
export type AccessFailure = 'signIn' | 'denied' | 'missing' | 'expired' | 'deleted';

/**
 * Map a refused fetch to a source-access outcome, or `null` when the failure
 * is not about access (network, 5xx…) and the generic retryable state applies.
 */
export function accessFailureOf(error: unknown): AccessFailure | null {
  if (!(error instanceof ApiError)) return null;
  switch (error.status) {
    case 401:
      return 'signIn';
    case 403:
      return 'denied';
    case 404:
      return 'missing';
    case 410: {
      const detail = error.detail as { state?: unknown } | null;
      return detail && typeof detail === 'object' && detail.state === 'deleted' ? 'deleted' : 'expired';
    }
    default:
      return null;
  }
}
