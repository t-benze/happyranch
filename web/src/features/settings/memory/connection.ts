import { ApiError } from '@/lib/api';
import { BootstrapError } from '@/lib/auth';
import type { MessageKey } from '@/lib/i18n';

// Keep model IDs out of the Tailwind text utility namespace.
const prefix = 'text';
export const openAIModels = [`${prefix}-embedding-3-small`, `${prefix}-embedding-3-large`] as const;
export const qwenModel = `${prefix}-embedding-v4` as const;
const regions = {
  beijing: 'dashscope.aliyuncs.com',
  singapore: 'dashscope-intl.aliyuncs.com',
  'hong-kong': 'cn-hongkong.dashscope.aliyuncs.com',
} as const;

export type Selection =
  | { provider: 'openai'; model: typeof openAIModels[number] }
  | { provider: 'qwen'; model: typeof qwenModel; region: keyof typeof regions }
  | { provider: 'custom'; model: string; base_url: string };

export type Draft = Selection | { provider: 'qwen'; model: typeof qwenModel; region: '' };

export function initialDraft(provider: Draft['provider']): Draft {
  switch (provider) {
    case 'openai': return { provider, model: openAIModels[0] };
    case 'qwen': return { provider, model: qwenModel, region: '' };
    case 'custom': return { provider, model: '', base_url: '' };
  }
}

export function validKey(value: string): boolean {
  return /^[!-~]{1,4096}$/.test(value);
}

export function validModel(value: string): boolean {
  return /^[A-Za-z0-9._:/@+-]{1,256}$/.test(value);
}

// Reject non-public literals locally. DNS, address vetting and TLS remain
// authoritative on the server. Never use URL's normalised path for disclosure.
function publicHost(host: string): boolean {
  if (host.startsWith('[')) {
    let canonical: string;
    try {
      canonical = new URL(`https://${host}`).hostname;
    } catch {
      return false;
    }
    const [network, subnet] = canonical.slice(1, -1).split(':');
    const first = parseInt(network, 16);
    const second = parseInt(subnet || '0', 16);
    // Global unicast only, excluding transition and documentation ranges.
    return first >= 0x2000 && first < 0x4000 && first !== 0x2002 &&
      !(first === 0x2001 && (second < 0x200 || second === 0xdb8)) &&
      !(first === 0x3fff && second < 0x1000);
  }
  if (/^[\d.]+$/.test(host)) {
    const octets = host.split('.');
    if (octets.length !== 4 || !octets.every(n => /^(0|[1-9]\d{0,2})$/.test(n) && Number(n) <= 255)) return false;
    const [a, b, c, d] = octets.map(Number);
    if (a === 0 || a === 10 || a === 127 || a >= 224 || host === '168.63.129.16') return false;
    if (a === 100 && b >= 64 && b <= 127) return false;
    if (a === 169 && b === 254) return false;
    if (a === 172 && b >= 16 && b <= 31) return false;
    if (a === 192 && b === 0 && c === 0) return d === 9 || d === 10;
    if (a === 192 && (b === 168 || (b === 0 && c === 2))) return false;
    if (a === 198 && (b === 18 || b === 19 || (b === 51 && c === 100))) return false;
    return !(a === 203 && b === 0 && c === 113);
  }
  return host.length <= 253 && /\.[a-z][a-z0-9-]*$/.test(host) &&
    !/\.(?:local|localhost|internal)$/.test(host) &&
    host.split('.').every(label => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label));
}

function customEndpoint(base: string): string | null {
  if (base.length > 2048) return null;
  const match = /^https:\/\/(\[[a-fA-F0-9:]+\]|[A-Za-z0-9.-]+)(:[1-9]\d{0,4})?((?:\/[A-Za-z0-9._~-]+)*\/?)$/.exec(base);
  if (!match) return null;
  const [, name, port = '', path] = match;
  const host = name.toLowerCase();
  if (Number(port.slice(1)) > 65535 || !publicHost(host) ||
      path.split('/').some(part => part === '.' || part === '..')) return null;
  return `https://${host}${port}${path.replace(/\/$/, '')}/embeddings`;
}

export function endpoint(draft: Draft): string | null {
  switch (draft.provider) {
    case 'openai': return 'https://api.openai.com/v1/embeddings';
    case 'qwen': return draft.region ? `https://${regions[draft.region]}/compatible-mode/v1/embeddings` : null;
    case 'custom': return customEndpoint(draft.base_url);
  }
}

export function ready(draft: Draft): draft is Selection {
  return !!endpoint(draft) && validModel(draft.model);
}

export function validDimensions(draft: Selection, width: number): boolean {
  switch (draft.provider) {
    case 'openai': return width === (draft.model === openAIModels[0] ? 1536 : 3072);
    case 'qwen': return width === 1024;
    case 'custom': return Number.isInteger(width) && width > 0 && width <= 8192;
  }
}

export function failureMessage(error: unknown): MessageKey {
  // A screening refusal shares HTTP 409 with an unavailable organization.
  if (error instanceof ApiError && error.code === 'org_secret_content_refused') {
    return 'settings.memory.sensitive';
  }
  if ((error instanceof ApiError || error instanceof BootstrapError) &&
      [401, 403, 404, 409].includes(error.status)) return 'settings.memory.access';
  if (error instanceof ApiError) {
    switch (error.code) {
      case 'unauthorized': case 'not_found': case 'org_unavailable': case 'request_refused':
        return 'settings.memory.access';
      case 'invalid_request': case 'request_too_large': case 'unsafe_destination':
        return 'settings.memory.fields';
      case 'screening_unavailable': return 'settings.memory.screening';
      case 'invalid_key': return 'settings.memory.rejected';
      case 'quota': return 'settings.memory.quota';
      case 'incompatible_service': return 'settings.memory.incompatible';
      case 'tls_error': return 'settings.memory.tls';
      case 'timeout': return 'settings.memory.timeout';
    }
  }
  return 'settings.memory.network';
}

export function denied(error: unknown): boolean {
  if (error instanceof BootstrapError) return true;
  if (!(error instanceof ApiError)) return false;
  return [401, 403, 404].includes(error.status) ||
    ['unauthorized', 'not_found', 'org_unavailable', 'request_refused', 'target_changed'].includes(error.code ?? '');
}

export function recovery(error: unknown): MessageKey | null {
  if (denied(error)) return 'settings.memory.access';
  if (!(error instanceof ApiError)) return null;
  switch (error.code) {
    case 'stale_review': case 'stale_revision': return 'settings.memory.stale';
    case 'unknown_agent': case 'invalid_selection': return 'settings.memory.refused';
    case 'storage_unavailable': return 'settings.memory.storage';
    case 'history_unavailable': return 'settings.memory.legacy';
    case 'history_limit': case 'storage_limit': return 'settings.memory.inventory';
    case 'check_status': return 'settings.memory.uncertain';
    case 'fresh_key_required': return 'settings.memory.fresh';
    case 'request_too_large': return 'settings.memory.limit';
    default: return null;
  }
}

export function fitsRequest(body: unknown): boolean {
  return new TextEncoder().encode(JSON.stringify(body)).byteLength <= 16 * 1024;
}
