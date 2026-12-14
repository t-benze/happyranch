/**
 * Pure editor model for the Founder Workflows editor (THR-424 v4).
 *
 * The saved `org-workflow@1` document is the only wire shape. The editor adds
 * local path ids so a path keeps its row (and its error) across edits; node
 * keys are the document's stable 16-hex keys, so explicit destinations follow
 * a node through renames and moves. Validation mirrors the server's document
 * grammar so most mistakes are caught before a send; the server's own issues
 * (`issues[code,pointer,related_pointer]`) map back onto the same fields.
 */
import type { Destination, WorkflowDocument } from '@/lib/workflowDrafts';
import type { MessageKey } from '@/lib/i18n';

export const MAX_NODES = 16;
export const MAX_PATHS = 7;
const NAME_BYTES = 128;
const RESPONSIBILITY_BYTES = 4096;

export interface EditorPath { id: string; label: string; to: Destination | null; removed?: boolean }
export interface EditorNode { key: string; name: string; responsibilities: string; paths: EditorPath[] }
export interface EditorState { name: string; nodes: EditorNode[]; highWater: string }

let pathSeq = 0;
export const newPathId = (): string => `p${++pathSeq}`;

const hex16 = (n: bigint): string => n.toString(16).padStart(16, '0');
/** Keys are allocated above the high-water mark, even after a removal. */
export function allocateKey(state: EditorState): { key: string; highWater: string } {
  const top = state.nodes.reduce((max, n) => (BigInt('0x' + n.key) > max ? BigInt('0x' + n.key) : max), BigInt('0x' + state.highWater));
  const key = hex16(top + 1n);
  return { key, highWater: key };
}
export function canAllocate(state: EditorState): boolean {
  return state.nodes.reduce((max, n) => (n.key > max ? n.key : max), state.highWater) < 'ffffffffffffffff';
}

/** `done` is the localized default outcome label of a sole path (authored content once saved). */
export function blankNode(key: string, done: string): EditorNode {
  return { key, name: '', responsibilities: '', paths: [{ id: newPathId(), label: done, to: { kind: 'auto' } }] };
}
export function blankState(done: string): EditorState {
  const first = '0000000000000001';
  return { name: '', nodes: [blankNode(first, done)], highWater: first };
}

export function fromDocument(doc: WorkflowDocument, highWater: string): EditorState {
  return {
    name: doc.name,
    highWater,
    nodes: doc.nodes.map(n => ({ key: n.key, name: n.name, responsibilities: n.responsibilities,
      paths: n.paths.map(p => ({ id: newPathId(), label: p.label, to: p.to })) })),
  };
}

/** The submitted document. Blank destinations never reach a send (validation stops them first). */
export function toDocument(state: EditorState): WorkflowDocument {
  return {
    format: 'org-workflow@1', name: state.name,
    nodes: state.nodes.map(n => ({ key: n.key, name: n.name, responsibilities: n.responsibilities,
      paths: n.paths.map(p => ({ label: p.label, to: (p.to ?? null) as Destination })) })),
  };
}

export type Resolved = { kind: 'complete' } | { kind: 'node'; key: string; index: number } | { kind: 'missing' } | { kind: 'none' };
/** Auto follows the saved order: the next node, or Complete at the end. */
export function resolve(state: EditorState, index: number, to: Destination | null): Resolved {
  if (!to) return { kind: 'none' };
  if (to.kind === 'complete') return { kind: 'complete' };
  if (to.kind === 'auto') {
    const next = state.nodes[index + 1];
    return next ? { kind: 'node', key: next.key, index: index + 1 } : { kind: 'complete' };
  }
  const { key } = to as Extract<Destination, { kind: 'node' }>;
  const target = state.nodes.findIndex(n => n.key === key);
  return target < 0 ? { kind: 'missing' } : { kind: 'node', key, index: target };
}

/** A path to the same or an earlier node is a return; reordering changes this for future runs. */
export const isReturn = (from: number, r: Resolved): boolean => r.kind === 'node' && r.index <= from;

// ---- mutations (all immutable) -------------------------------------------

export function addNode(state: EditorState, done: string): { state: EditorState; key: string } | null {
  if (state.nodes.length >= MAX_NODES || !canAllocate(state)) return null;
  const { key, highWater } = allocateKey(state);
  return { state: { ...state, highWater, nodes: [...state.nodes, blankNode(key, done)] }, key };
}

export function moveNode(state: EditorState, key: string, dir: -1 | 1): EditorState {
  const i = state.nodes.findIndex(n => n.key === key);
  const j = i + dir;
  if (i < 0 || j < 0 || j >= state.nodes.length) return state;
  const nodes = [...state.nodes];
  [nodes[i], nodes[j]] = [nodes[j], nodes[i]];
  return { ...state, nodes };
}

/** Removing a node clears every explicit destination that pointed at it; nothing is redirected. */
export function removeNode(state: EditorState, key: string): EditorState {
  if (state.nodes.length <= 1) return state;
  return { ...state, nodes: state.nodes.filter(n => n.key !== key).map(n => ({ ...n,
    paths: n.paths.map(p => (p.to?.kind === 'node' && p.to.key === key ? { ...p, to: null, removed: true } : p)) })) };
}

export function updateNode(state: EditorState, key: string, patch: Partial<Pick<EditorNode, 'name' | 'responsibilities'>>): EditorState {
  return { ...state, nodes: state.nodes.map(n => (n.key === key ? { ...n, ...patch } : n)) };
}

export function updatePath(state: EditorState, key: string, pathId: string, patch: Partial<Pick<EditorPath, 'label' | 'to'>>): EditorState {
  return { ...state, nodes: state.nodes.map(n => (n.key !== key ? n : { ...n,
    paths: n.paths.map(p => (p.id !== pathId ? p : { ...p, ...patch, removed: patch.to ? false : p.removed })) })) };
}

/** Add path freezes Auto to the destination it resolves to now, then adds a blank row. */
export function addPath(state: EditorState, key: string): EditorState {
  const index = state.nodes.findIndex(n => n.key === key);
  const node = state.nodes[index];
  if (!node || node.paths.length >= MAX_PATHS) return state;
  const paths = node.paths.map(p => {
    if (p.to?.kind !== 'auto') return p;
    const r = resolve(state, index, p.to);
    return { ...p, to: r.kind === 'node' ? { kind: 'node' as const, key: r.key } : { kind: 'complete' as const } };
  });
  return { ...state, nodes: state.nodes.map(n => (n.key === key ? { ...n, paths: [...paths, { id: newPathId(), label: '', to: null }] } : n)) };
}

/** The last path can't be removed; removing a path keeps the remaining destination. */
export function removePath(state: EditorState, key: string, pathId: string, done: string): EditorState {
  return { ...state, nodes: state.nodes.map(n => {
    if (n.key !== key || n.paths.length <= 1) return n;
    const paths = n.paths.filter(p => p.id !== pathId);
    // A sole path's outcome isn't edited (the assignee never chooses), so it needs a label.
    return { ...n, paths: paths.length === 1 && !paths[0].label.trim() ? [{ ...paths[0], label: done }] : paths };
  }) };
}

// ---- validation -----------------------------------------------------------

/** Field ids double as DOM ids so an issue can focus its control. */
export const fieldId = {
  name: () => 'wf-name',
  nodeName: (key: string) => `wf-node-name-${key}`,
  responsibilities: (key: string) => `wf-resp-${key}`,
  paths: (key: string) => `wf-paths-${key}`,
  label: (key: string, pathId: string) => `wf-label-${key}-${pathId}`,
  destination: (key: string, pathId: string) => `wf-dest-${key}-${pathId}`,
};

export interface Issue {
  field: string;
  /** The node to select before focusing; null for the workflow name. */
  node: string | null;
  message: MessageKey;
  params?: Record<string, string | number>;
}

const bytes = (s: string): number => new TextEncoder().encode(s).length;
/**
 * Python `str.strip()` with no arguments: it strips exactly the characters `str.isspace()`
 * accepts. JS `trim()` differs: it also strips U+FEFF (which Python keeps) and keeps
 * U+001C–U+001F and U+0085 (which Python strips). Validation uses this so a name the
 * server accepts (such as U+FEFF + "Complete") is never refused here.
 */
const PY_SPACE = '[\\t\\n\\v\\f\\r\\u001c-\\u0020\\u0085\\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]';
const PY_STRIP = new RegExp(`^${PY_SPACE}+|${PY_SPACE}+$`, 'g');
export const serverStrip = (s: string): string => s.replace(PY_STRIP, '');
/**
 * Display-name comparison key. The server compares stripped `str.casefold()` with no
 * compatibility normalization, so full-width or other compatibility forms stay distinct.
 * Plain lowercasing is the stricter comparison: it equates only names that case folding
 * also equates, and the extra pairs full folding equates (such as ß and ss) are left to the
 * server's 422.
 */
export const fold = (s: string): string => serverStrip(s).toLowerCase();
// Exactly the server's reserved labels (ASCII apostrophe only).
const RESERVED_LABELS = ['complete', 'block', "can't proceed"];
const CONTROL = /[\u0000-\u001f\u007f]/;

export function nodeTitle(state: EditorState, index: number): string {
  return state.nodes[index]?.name.trim() ?? '';
}

export function validate(state: EditorState): Issue[] {
  const issues: Issue[] = [];
  const taken = new Set<string>();
  const add = (issue: Issue) => { if (!taken.has(issue.field)) { taken.add(issue.field); issues.push(issue); } };
  if (!serverStrip(state.name)) add({ field: fieldId.name(), node: null, message: 'wfa.err.nameRequired' });
  else if (bytes(state.name) > NAME_BYTES || CONTROL.test(state.name)) add({ field: fieldId.name(), node: null, message: 'wfa.err.textTooLong', params: { max: NAME_BYTES } });
  const names = new Map<string, number>();
  state.nodes.forEach((n, i) => {
    const nm = fold(n.name);
    if (!nm) add({ field: fieldId.nodeName(n.key), node: n.key, message: 'wfa.err.nodeNameRequired' });
    else if (bytes(n.name) > NAME_BYTES || CONTROL.test(n.name)) add({ field: fieldId.nodeName(n.key), node: n.key, message: 'wfa.err.textTooLong', params: { max: NAME_BYTES } });
    else if (nm === 'complete') add({ field: fieldId.nodeName(n.key), node: n.key, message: 'wfa.err.reservedName' });
    else if (names.has(nm)) add({ field: fieldId.nodeName(n.key), node: n.key, message: 'wfa.err.duplicateNodeName', params: { name: n.name.trim() } });
    else names.set(nm, i);
    if (!serverStrip(n.responsibilities)) add({ field: fieldId.responsibilities(n.key), node: n.key, message: 'wfa.err.responsibilitiesRequired' });
    else if (bytes(n.responsibilities) > RESPONSIBILITY_BYTES) add({ field: fieldId.responsibilities(n.key), node: n.key, message: 'wfa.err.textTooLong', params: { max: RESPONSIBILITY_BYTES } });
    const labels = new Set<string>();
    n.paths.forEach(p => {
      const lid = fieldId.label(n.key, p.id), did = fieldId.destination(n.key, p.id);
      const l = fold(p.label);
      if (!l) add({ field: lid, node: n.key, message: 'wfa.err.labelRequired' });
      else if (bytes(p.label) > NAME_BYTES || CONTROL.test(p.label)) add({ field: lid, node: n.key, message: 'wfa.err.textTooLong', params: { max: NAME_BYTES } });
      else if (RESERVED_LABELS.includes(l)) add({ field: lid, node: n.key, message: 'wfa.err.reservedLabel', params: { label: p.label.trim() } });
      else if (labels.has(l)) add({ field: lid, node: n.key, message: 'wfa.err.duplicateLabel', params: { label: p.label.trim() } });
      else labels.add(l);
      const r = resolve(state, i, p.to);
      if (r.kind === 'none') add({ field: did, node: n.key, message: p.removed ? 'wfa.err.destinationRemoved' : 'wfa.err.destinationRequired' });
      else if (r.kind === 'missing') add({ field: did, node: n.key, message: 'wfa.err.destinationRemoved' });
      else if (p.to?.kind === 'node' && p.to.key === n.key) add({ field: did, node: n.key, message: 'wfa.err.selfDestination' });
      else if (p.to?.kind === 'auto' && n.paths.length > 1) add({ field: did, node: n.key, message: 'wfa.err.destinationRequired' });
    });
  });
  graphIssues(state).forEach(add);
  return issues;
}

/** Reachability from node 1 and a route to Complete from every node (loops need an exit). */
function graphIssues(state: EditorState): Issue[] {
  if (!state.nodes.length) return [];
  const edges = state.nodes.map((n, i) => n.paths.map(p => resolve(state, i, p.to))
    .filter(r => r.kind === 'complete' || (r.kind === 'node' && r.index !== i)));
  const reach = new Set<number>([0]);
  const queue = [0];
  while (queue.length) {
    const c = queue.shift()!;
    for (const r of edges[c]) if (r.kind === 'node' && !reach.has(r.index)) { reach.add(r.index); queue.push(r.index); }
  }
  const finishes = new Set<number>();
  for (let changed = true; changed;) {
    changed = false;
    edges.forEach((list, i) => {
      if (!finishes.has(i) && list.some(r => r.kind === 'complete' || (r.kind === 'node' && finishes.has(r.index)))) { finishes.add(i); changed = true; }
    });
  }
  const out: Issue[] = [];
  const stuck: number[] = [];
  state.nodes.forEach((n, i) => {
    if (!reach.has(i)) out.push({ field: fieldId.paths(n.key), node: n.key, message: 'wfa.err.unreachable' });
    // A node with an unfinished destination already carries that field error.
    else if (!finishes.has(i) && n.paths.every(p => resolve(state, i, p.to).kind !== 'none')) stuck.push(i);
  });
  if (stuck.length) {
    // One message per loop without an exit, on the last node in it (where the exit usually belongs).
    const li = stuck[stuck.length - 1];
    const ln = state.nodes[li];
    const targets = [...new Set(edges[li].map(r => (r.kind === 'node' ? r.index : -1)))];
    const node = ln.name.trim() || String(li + 1);
    if (targets.length === 1 && targets[0] >= 0) {
      const dest = state.nodes[targets[0]].name.trim() || String(targets[0] + 1);
      const count = ln.paths.length;
      out.push({ field: fieldId.paths(ln.key), node: ln.key,
        message: count === 1 ? 'wfa.err.loopOne' : count === 2 ? 'wfa.err.loopBoth' : 'wfa.err.loopAll', params: { node, dest, count } });
    } else {
      out.push({ field: fieldId.paths(ln.key), node: ln.key, message: 'wfa.err.loopNoExit', params: { node } });
    }
  }
  return out;
}

// ---- server issues --------------------------------------------------------

export interface ServerIssue { code: string; pointer: string; related_pointer?: string }

const SERVER_MESSAGES: Record<string, MessageKey> = {
  workflow_name_required: 'wfa.err.nameRequired', node_name_required: 'wfa.err.nodeNameRequired',
  reserved_name: 'wfa.err.reservedName', duplicate_node_name: 'wfa.err.duplicateNodeNameServer',
  responsibilities_required: 'wfa.err.responsibilitiesRequired', label_required: 'wfa.err.labelRequired',
  duplicate_label: 'wfa.err.duplicateLabelServer', reserved_label: 'wfa.err.reservedLabelServer',
  destination_required: 'wfa.err.destinationRequired', destination_missing: 'wfa.err.destinationRemoved',
  self_destination: 'wfa.err.selfDestination', auto_requires_single_path: 'wfa.err.destinationRequired',
  unreachable_node: 'wfa.err.unreachable', no_complete_path: 'wfa.err.loopNoExitServer',
  node_count: 'wfa.err.nodeCount', path_count: 'wfa.err.pathCount', text_too_long: 'wfa.err.textTooLongServer',
};

/**
 * Maps the server's zero-based submitted indices onto the editor's current fields
 * through the submitted snapshot, so a later edit (or reorder) still focuses the
 * node and path that was actually refused.
 */
export function mapServerIssues(submitted: EditorState, issues: ServerIssue[]): Issue[] {
  const out: Issue[] = [];
  const seen = new Set<string>();
  for (const issue of issues) {
    const m = /^\/document(?:\/(name|nodes)(?:\/(\d+)(?:\/(key|name|responsibilities|paths)(?:\/(\d+)(?:\/(label|to))?)?)?)?)?$/.exec(issue.pointer);
    const message = SERVER_MESSAGES[issue.code] ?? 'wfa.err.server';
    const params = { code: issue.code };
    let field = fieldId.name();
    let node: string | null = null;
    if (m && m[1] === 'nodes' && m[2] !== undefined) {
      const n = submitted.nodes[Number(m[2])];
      if (n) {
        node = n.key;
        const p = m[4] !== undefined ? n.paths[Number(m[4])] : undefined;
        if (m[3] === 'name' || m[3] === 'key') field = fieldId.nodeName(n.key);
        else if (m[3] === 'responsibilities') field = fieldId.responsibilities(n.key);
        else if (m[3] === 'paths' && p && m[5] === 'label') field = fieldId.label(n.key, p.id);
        else if (m[3] === 'paths' && p && m[5] === 'to') field = fieldId.destination(n.key, p.id);
        else field = fieldId.paths(n.key);
      }
    }
    if (seen.has(field)) continue;
    seen.add(field);
    out.push({ field, node, message, params });
  }
  return out;
}

/** Single-line summary for list rows: name, node count and whether any node has several paths. */
export function summaryOf(nodeCount: number, pathCount: number): 'one' | 'several' {
  return pathCount > nodeCount ? 'several' : 'one';
}
