import { useLayoutEffect, useMemo, useSyncExternalStore } from 'react';
import { useParams } from 'react-router-dom';
import { focusManager, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { admittedSequentialRead, observeSequentialRefusal } from '@/design-system/providers/_real-workflows';
import { isFetchLoss } from '@/lib/api/client';
import type { TaskRunSummary } from '@/lib/api/workflowSequential';
import { TaskBindingChanged, matchesPrefix, taskHistory, taskSummaries } from '@/lib/taskRunReads';

type Read<T> = { value?: T; at?: number; stale?: boolean; refused?: boolean; pending?: boolean };
type History = Awaited<ReturnType<typeof taskHistory>>;
type HistoryRead = Read<History> & { revision: string; rebind?: boolean };
interface Snapshot {
  list: Read<TaskRunSummary[]>;
  histories: Map<string, HistoryRead>;
}

/** A page owns its requests. Closing a row cancels its request and drops its bytes.
 * A refusal survives a retry, even an intervening successful list or transport loss. */
function taskPage(client: QueryClient, slug: string, task: string) {
  let state: Snapshot = { list: {}, histories: new Map() };
  const listeners = new Set<() => void>();
  const requests = new Map<string, AbortController>();
  const open = new Set<string>();
  const retries = new Set<string>();
  const rebind = new Set<string>();
  function publish(next: Snapshot) {
    state = next;
    listeners.forEach(listener => listener());
  }
  function cancel(key: string) {
    requests.get(key)?.abort();
    requests.delete(key);
  }
  function clear() {
    for (const key of requests.keys()) cancel(key);
  }
  function refuse() {
    clear();
    retries.clear();
    rebind.clear();
    const histories = new Map<string, HistoryRead>();
    for (const [id, read] of state.histories) histories.set(id, { revision: read.revision, refused: true });
    publish({ list: { refused: true }, histories });
  }
  function read<T>(key: string, load: (signal: AbortSignal) => Promise<T>, done: (value: T) => void, failed: (transport: boolean, error: unknown) => void) {
    cancel(key);
    const owner = new AbortController();
    requests.set(key, owner);
    const current = () => requests.get(key) === owner;
    void admittedSequentialRead(client, slug, () => false, async signal => {
      try { return await load(signal); }
      catch (error) {
        // An obsolete 403/404 cannot invalidate a newer selection.
        if (!current()) throw new Error('obsolete_task_read');
        throw error;
      }
    }, owner.signal).then(value => {
      if (!current()) return;
      requests.delete(key);
      done(value);
    }, error => {
      if (!current()) return;
      requests.delete(key);
      failed(isFetchLoss(error), error);
    });
  }
  function update(id: string, next: HistoryRead) {
    publish({ ...state, histories: new Map(state.histories).set(id, next) });
  }
  function history(id: string, retry = false) {
    const entry = state.list.value?.find(e => e.binding.run_id === id);
    if (!entry || !open.has(id) || requests.has(id)) return;
    const revision = entry.binding.revision;
    const old = state.histories.get(id);
    if (old?.refused && !retry) return;
    const previous = old?.revision === revision ? old : undefined;
    update(id, { ...previous, revision, pending: true });
    read(id, signal => taskHistory(slug, task, entry, signal),
      value => update(id, { revision, value, at: Date.now() }),
      (transport, error) => update(id, transport && previous?.value
        ? { ...previous, pending: false, stale: true } : { revision, refused: true, rebind: error instanceof TaskBindingChanged }));
  }
  function refresh() {
    if (!slug || !task) return;
    const prefix: TaskRunSummary[] = [];
    const prior = state.list;
    publish({ ...state, list: { ...prior, pending: true } });
    read('', signal => taskSummaries(slug, task, signal, prefix), value => {
      const histories = new Map<string, HistoryRead>();
      for (const { binding: { run_id: id, revision } } of value) {
        const old = state.histories.get(id);
        if (old?.revision === revision) histories.set(id, old);
        else {
          cancel(id);
          if (old?.refused) histories.set(id, { revision, refused: true });
        }
      }
      for (const id of state.histories.keys()) if (!histories.has(id)) cancel(id);
      for (const id of rebind) if (open.has(id) && histories.has(id)) retries.add(id);
      rebind.clear();
      publish({ list: { value, at: Date.now() }, histories });
    }, transport => {
      rebind.clear();
      if (transport && prior.value && matchesPrefix(prior.value, prefix)) {
        publish({ ...state, list: { ...prior, pending: false, stale: true } });
      } else refuse();
    });
  }
  return {
    snapshot: () => state,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener); }; },
    mount() {
      const stop = observeSequentialRefusal(client, org => { if (org === slug) refuse(); });
      const blur = focusManager.subscribe(focused => { if (focused) refresh(); });
      // Coalesce the development strict-mode setup/cleanup pair before dispatch.
      let live = true;
      queueMicrotask(() => { if (live) refresh(); });
      return () => { live = false; stop(); blur(); clear(); };
    },
    refresh,
    expand(id: string) {
      open.add(id);
      return () => {
        open.delete(id);
        retries.delete(id);
        rebind.delete(id);
        cancel(id);
        const previous = state.histories.get(id);
        if (!previous) return;
        const histories = new Map(state.histories);
        if (previous.refused) histories.set(id, { refused: true, revision: previous.revision, rebind: previous.rebind });
        else histories.delete(id);
        publish({ ...state, histories });
      };
    },
    load(id: string) { history(id, retries.delete(id)); },
    retry(id: string) {
      // A crossed response invalidates the binding. A fresh list must finish
      // before the still-open row can retry, with refusal visible throughout.
      if (state.histories.get(id)?.rebind) {
        rebind.add(id);
        refresh();
      } else if (open.has(id)) history(id, true);
      else retries.add(id);
    },
  };
}

export function useTaskRunGroups(task: string) {
  const { slug = '' } = useParams();
  const client = useQueryClient();
  const page = useMemo(() => taskPage(client, slug, task), [client, slug, task]);
  const snapshot = useSyncExternalStore(page.subscribe, page.snapshot);
  useLayoutEffect(() => page.mount(), [page]);
  return { ...snapshot, page };
}

export type TaskGroups = ReturnType<typeof useTaskRunGroups>;
export function useTaskHistory({ page, histories, list }: TaskGroups, entry: TaskRunSummary, open: boolean) {
  const { run_id: id, revision } = entry.binding;
  useLayoutEffect(() => open ? page.expand(id) : undefined, [page, id, open]);
  // Apply the new list's disclosure defaults before starting any history.
  useLayoutEffect(() => { if (open) page.load(id); }, [page, id, open, list.value]);
  const read = histories.get(id);
  return read?.revision === revision ? read : undefined;
}
