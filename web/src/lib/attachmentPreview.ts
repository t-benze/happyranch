/**
 * Thread attachment viewer (THR-413 Phase 1) — pure classification, budgets,
 * text bounding and pre-decode admission (image headers, static-SVG
 * inspection). No network or React: the viewer component owns fetching and
 * rendering; this module only decides *how* a file may be shown. The only DOM
 * use is an inert `DOMParser` document for SVG inspection (never attached,
 * never rendered, scripts never run).
 *
 * Spec: attachments design v1.2 `spec.html` (D3 families, D4 states, preview
 * budgets). Every bound here is the exact proposed number from that spec.
 */
import { ApiError } from './api/client';

/** Only explicit .html and .htm names enter the HTML isolation checks. */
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
  /** Formatted Markdown: parsed/generated node cap (never a half-parsed view). */
  markdownNodes: 10_000,
  /** Syntax highlighting only for documents up to this many lines. */
  highlightLines: 2_000,
  /** Raster images: encoded bytes and decoded pixels (checked from the header, before decode). */
  imageBytes: 20_971_520,
  imagePixels: 40_000_000,
  /**
   * Animated raster bounds (frames, and frames × pixels). The spec names
   * "decoded/animated bounds" without numbers; these are this build's values.
   */
  imageFrames: 1_000,
  imageAnimatedPixels: 400_000_000,
  /** Static SVG (rendered only as <img> from a blob URL) and its element cap. */
  svgBytes: 1_048_576,
  svgElements: 10_000,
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
const HTML_EXT = new Set(['html', 'htm']);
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
  if (ext === 'xhtml') return 'text';
  if (ext === 'svg') return 'svg';
  if (IMAGE_EXT.has(ext)) return 'image';
  if (ext === 'pdf') return 'pdf';
  if (AUDIO_EXT.has(ext)) return 'audio';
  if (VIDEO_EXT.has(ext)) return 'video';
  if (TEXT_EXT.has(ext)) return 'text';

  const type = baseType(contentType);
  if (type === 'text/markdown' || type === 'text/x-markdown') return 'markdown';
  if (type === 'text/html' || type === 'application/xhtml+xml') return 'text';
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
export type PartialLimit = 'textBytes' | 'textCodePoints' | 'textLines' | 'markdownBytes' | 'markdownNodes';

export interface BoundedText {
  text: string;
  /** Number of lines shown. */
  lineCount: number;
  /** The first bound reached, or null when the whole text is shown. */
  limit: Exclude<PartialLimit, 'markdownBytes' | 'markdownNodes' | 'textBytes'> | null;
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

/** Number of lines in a text (a trailing newline does not start a new line). */
export function countLines(text: string): number {
  let lines = 1;
  for (let i = text.indexOf('\n'); i >= 0; i = text.indexOf('\n', i + 1)) lines += 1;
  return text.endsWith('\n') ? lines - 1 : lines;
}

/** Raster header facts read before any byte reaches the image decoder. */
export interface ImageHeader {
  format: 'png' | 'jpeg' | 'gif' | 'webp';
  width: number;
  height: number;
  /** Frame count (1 for still images). */
  frames: number;
  /** Largest single frame in pixels when a frame can exceed the canvas (GIF). */
  maxFramePixels?: number;
}

const u16be = (b: Uint8Array, o: number) => (b[o] << 8) | b[o + 1];
const u16le = (b: Uint8Array, o: number) => b[o] | (b[o + 1] << 8);
const u24le = (b: Uint8Array, o: number) => b[o] | (b[o + 1] << 8) | (b[o + 2] << 16);
const u32be = (b: Uint8Array, o: number) => ((b[o] << 24) >>> 0) + (b[o + 1] << 16) + (b[o + 2] << 8) + b[o + 3];
const u32le = (b: Uint8Array, o: number) => (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16)) + ((b[o + 3] << 24) >>> 0);
const ascii = (b: Uint8Array, o: number, n: number) => String.fromCharCode(...b.subarray(o, o + n));

function pngHeader(b: Uint8Array): ImageHeader | null {
  if (b.length < 33 || ascii(b, 12, 4) !== 'IHDR') return null;
  let frames = 1;
  // Walk chunks up to the first IDAT for an APNG acTL (num_frames).
  for (let o = 8; o + 12 <= b.length;) {
    const length = u32be(b, o);
    const type = ascii(b, o + 4, 4);
    if (type === 'IDAT' || type === 'IEND') break;
    if (type === 'acTL' && o + 12 <= b.length) frames = Math.max(1, u32be(b, o + 8));
    o += 12 + length;
  }
  return { format: 'png', width: u32be(b, 16), height: u32be(b, 20), frames };
}

function jpegHeader(b: Uint8Array): ImageHeader | null {
  let o = 2;
  while (o + 4 <= b.length) {
    if (b[o] !== 0xff) return null;
    const marker = b[o + 1];
    if (marker === 0xff) { o += 1; continue; }
    if (marker === 0xd8 || marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) { o += 2; continue; }
    if (marker === 0xd9 || marker === 0xda) return null; // EOI / scan data before any frame header
    const length = u16be(b, o + 2);
    const sof = marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc;
    if (sof) {
      if (o + 9 > b.length) return null;
      return { format: 'jpeg', height: u16be(b, o + 5), width: u16be(b, o + 7), frames: 1 };
    }
    o += 2 + length;
  }
  return null;
}

function gifHeader(b: Uint8Array): ImageHeader | null {
  if (b.length < 13) return null;
  const width = u16le(b, 6);
  const height = u16le(b, 8);
  let o = 13;
  if (b[10] & 0x80) o += 3 * (1 << ((b[10] & 7) + 1));
  let frames = 0;
  let maxFramePixels = 0;
  const skipSubBlocks = () => {
    while (o < b.length && b[o] !== 0) o += b[o] + 1;
    o += 1;
  };
  // Linear, bounded walk of the block structure (the fetch is already capped).
  while (o < b.length) {
    const block = b[o];
    if (block === 0x3b) break; // trailer
    if (block === 0x21) { o += 2; skipSubBlocks(); continue; }
    if (block !== 0x2c || o + 10 > b.length) break;
    frames += 1;
    maxFramePixels = Math.max(maxFramePixels, u16le(b, o + 5) * u16le(b, o + 7));
    const packed = b[o + 9];
    o += 10;
    if (packed & 0x80) o += 3 * (1 << ((packed & 7) + 1));
    o += 1; // LZW minimum code size
    skipSubBlocks();
  }
  if (frames === 0) return null;
  // A frame larger than the logical screen still costs its own pixels.
  return { format: 'gif', width, height, frames, maxFramePixels };
}

function webpHeader(b: Uint8Array): ImageHeader | null {
  if (b.length < 30) return null;
  const chunk = ascii(b, 12, 4);
  if (chunk === 'VP8 ') {
    if (b[23] !== 0x9d || b[24] !== 0x01 || b[25] !== 0x2a) return null;
    return { format: 'webp', width: u16le(b, 26) & 0x3fff, height: u16le(b, 28) & 0x3fff, frames: 1 };
  }
  if (chunk === 'VP8L') {
    if (b[20] !== 0x2f) return null;
    const bits = u32le(b, 21);
    return { format: 'webp', width: (bits & 0x3fff) + 1, height: ((bits >>> 14) & 0x3fff) + 1, frames: 1 };
  }
  if (chunk === 'VP8X') {
    const width = u24le(b, 24) + 1;
    const height = u24le(b, 27) + 1;
    let frames = 0;
    if (b[20] & 0x02) {
      for (let o = 12; o + 8 <= b.length;) {
        const size = u32le(b, o + 4);
        if (ascii(b, o, 4) === 'ANMF') frames += 1;
        o += 8 + size + (size & 1);
      }
    }
    return { format: 'webp', width, height, frames: Math.max(1, frames) };
  }
  return null;
}

/**
 * Read width/height/frame count from PNG, JPEG, GIF or WebP header bytes,
 * without decoding. `null` = not one of those formats or a malformed header.
 */
export function readImageHeader(bytes: Uint8Array): ImageHeader | null {
  const b = bytes;
  if (b.length >= 8 && b[0] === 0x89 && ascii(b, 1, 3) === 'PNG') return pngHeader(b);
  if (b.length >= 4 && b[0] === 0xff && b[1] === 0xd8) return jpegHeader(b);
  if (b.length >= 6 && (ascii(b, 0, 6) === 'GIF87a' || ascii(b, 0, 6) === 'GIF89a')) return gifHeader(b);
  if (b.length >= 12 && ascii(b, 0, 4) === 'RIFF' && ascii(b, 8, 4) === 'WEBP') return webpHeader(b);
  return null;
}

/** Pre-decode raster admission: 'ok', 'tooComplex' (V07) or 'malformed' (V10). */
export function admitImage(header: ImageHeader | null): 'ok' | 'tooComplex' | 'malformed' {
  if (!header || header.width <= 0 || header.height <= 0) return 'malformed';
  const pixels = Math.max(header.width * header.height, header.maxFramePixels ?? 0);
  if (pixels > PREVIEW_BUDGETS.imagePixels) return 'tooComplex';
  if (header.frames > PREVIEW_BUDGETS.imageFrames) return 'tooComplex';
  if (header.frames * pixels > PREVIEW_BUDGETS.imageAnimatedPixels) return 'tooComplex';
  return 'ok';
}

const SVG_UNSAFE_ELEMENTS = new Set([
  'script', 'foreignobject', 'iframe', 'embed', 'object', 'audio', 'video', 'canvas', 'handler', 'listener',
  'animate', 'animatemotion', 'animatetransform', 'animatecolor', 'set', 'discard',
]);

/** A url(...) or @import inside CSS that points anywhere but a same-document fragment. */
function cssHasExternalRef(css: string): boolean {
  if (/@import/i.test(css)) return true;
  for (const match of css.matchAll(/url\(\s*(['"]?)([^'")]*)\1\s*\)/gi)) {
    if (!match[2].trim().startsWith('#')) return true;
  }
  return false;
}

/**
 * CSS animation (`@keyframes`, `animation`/`animation-*`) in a <style> body or
 * a style attribute. Comments are dropped and CSS escapes decoded first, so
 * escaped (`anim\\61tion`) or comment-split names still count; this errs
 * toward refusal. Transitions are not matched: an <img> SVG gets no
 * hover/focus/script state change to fire them.
 */
function cssHasAnimation(css: string): boolean {
  const plain = css
    .replace(/\/\*[\s\S]*?(\*\/|$)/g, '')
    .replace(/\\([0-9a-f]{1,6})\s?/gi, (_m, hex: string) => {
      const code = Number.parseInt(hex, 16);
      return code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : '\ufffd';
    })
    .replace(/\\([^\n0-9a-f])/gi, '$1')
    .toLowerCase();
  if (/@(-[a-z]+-)?keyframes/.test(plain)) return true;
  return /(^|[\s;{])(-[a-z]+-)?animation(-[a-z-]+)?\s*:/.test(plain);
}

/**
 * Bounded static-SVG inspection before the bytes reach <img>: 'ok',
 * 'unsafe' (V08: script, event handlers, foreign content, SMIL or CSS animation, entity
 * declarations, or any non-fragment reference), 'tooComplex' (V07: element
 * cap) or 'malformed' (V10: not well-formed SVG). Unsafe constructs are
 * reported, never silently stripped.
 */
export function inspectSvg(text: string): 'ok' | 'unsafe' | 'tooComplex' | 'malformed' {
  if (/<!DOCTYPE|<!ENTITY/i.test(text)) return 'unsafe';
  let doc: Document;
  try {
    doc = new DOMParser().parseFromString(text, 'image/svg+xml');
  } catch {
    return 'malformed';
  }
  const root = doc.documentElement;
  if (!root || root.localName !== 'svg' || doc.getElementsByTagName('parsererror').length > 0) return 'malformed';
  const elements = doc.getElementsByTagName('*');
  if (elements.length > PREVIEW_BUDGETS.svgElements) return 'tooComplex';
  for (let i = 0; i < elements.length; i += 1) {
    const element = elements[i];
    const name = element.localName.toLowerCase();
    if (SVG_UNSAFE_ELEMENTS.has(name)) return 'unsafe';
    if (name === 'style' && (cssHasExternalRef(element.textContent ?? '') || cssHasAnimation(element.textContent ?? ''))) return 'unsafe';
    for (const attribute of Array.from(element.attributes)) {
      const attr = attribute.localName.toLowerCase();
      const value = attribute.value.trim();
      if (attr.startsWith('on')) return 'unsafe';
      if ((attr === 'href' || attr === 'src') && !value.startsWith('#')) return 'unsafe';
      if (cssHasExternalRef(value)) return 'unsafe';
      if (attr === 'style' && cssHasAnimation(value)) return 'unsafe';
    }
  }
  return 'ok';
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

/**
 * Files above this size (the pre-feature 10 MiB attachment limit) play and
 * download through the attachment transport (THR-413 P9): bounded Range reads,
 * never a whole-file Blob. Files at or below it keep the Phase 1 paths.
 */
export const STREAM_THRESHOLD_BYTES = 10_485_760;

/** True when a file must use the attachment transport instead of a Blob. */
export function usesStreamTransport(sizeBytes: number | null | undefined): boolean {
  return typeof sizeBytes === 'number' && sizeBytes > STREAM_THRESHOLD_BYTES;
}

/** Which copy explains a transport failure. `retired` (the user left) shows nothing. */
export type StreamReason =
  | 'insecureOrigin' | 'unavailable' | 'reload' | 'busy' | 'tooLarge' | 'accessDenied' | 'notFound'
  | 'changed' | 'destinationFailed' | 'connection';

/** Map an attachment transport error code (P7 key table) to its copy. */
export function streamReasonOf(code: string | null): StreamReason {
  switch (code) {
    case 'insecure_origin':
      return 'insecureOrigin';
    case 'worker_unsupported':
    case 'worker_failed':
    case 'worker_not_controlling':
    case 'native_adapter_missing':
      return 'unavailable';
    case 'worker_version':
    case 'worker_updating':
      return 'reload';
    case 'busy':
    case 'attachment_reads_busy':
      return 'busy';
    case 'attachment_response_too_large':
      return 'tooLarge';
    case 'unauthorized':
    case 'access_denied':
      return 'accessDenied';
    case 'not_found':
      return 'notFound';
    case 'source_changed':
      return 'changed';
    case 'destination_failed':
      return 'destinationFailed';
    default:
      return 'connection';
  }
}

/** Reasons where an immediate Try again cannot help (no retry button). */
export function streamReasonRetryable(reason: StreamReason): boolean {
  return reason !== 'insecureOrigin' && reason !== 'unavailable' && reason !== 'tooLarge' && reason !== 'reload';
}
