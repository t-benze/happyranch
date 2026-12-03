// Test-side composition of real dialog/providers, with synthetic native IO only.
import React, { useEffect, useRef, useState } from 'react';
import { I18nProvider, useI18n } from '@/hooks/i18n';
import { OwnerGateProvider } from '@/shared/owners';
import { ConnectionDialogBody } from '@/features/connection/ConnectionDialogBody';
import { Dialog, DialogContent } from '@/design-system/primitives/Dialog';
import { __setNativeBridgeForTests } from '@/lib/native/target';

const input = JSON.parse(new URLSearchParams(location.search).get('case') ?? '{}');
const listeners = new Map<string, Set<(raw: string) => void>>();
const base = { setup: 'ready', runtime: 'available', observation: 'known', devices: [],
  pending: null, selected: null, inviteState: 'none', expiresAt: null };
const device = { label: 'Approved laptop', comparisonPhrase: null };
const snapshot = { ...base, ...input.snapshot };
if (input.devices) { snapshot.devices = [device]; snapshot.selected = device; }
if (input.pendingDevice) snapshot.pending = { label: 'Requesting laptop', comparisonPhrase: null };
const api = (globalThis as any).hostActionCase = {
  calls: [], reads: [], requests: [], snapshot, sequence: 0, serial: 0,
  holdReads: input.initial === 'loading', unsupported: input.initial === 'unsupported',
  readFailure: input.initial === 'no-current', forbiddenNetwork: 0,
  setPorts(kind: string) {
    delete this.snapshot.firewallPorts;
    if (kind === 'valid') this.snapshot.firewallPorts = { '28443/tcp': 'added', '23478/udp': 'added' };
    if (kind === 'malformed') this.snapshot.firewallPorts = { '28443/tcp': 'added', '23478/udp': 'wrong' };
  },
  status(overrides: object, offset = 1000) {
    const frame = { version: 1, sequence: ++this.sequence, observedAt: new Date(Date.now() + offset).toISOString(),
      snapshot: { ...this.snapshot, ...overrides } };
    for (const receive of listeners.get('host.stateChanged') ?? []) receive(JSON.stringify(frame));
  },
  settle(kind: string, category?: string) {
    const request = this.requests.shift();
    if (!request) throw Error('No original pending request');
    this.calls.push({ boundary: 'terminal', serial: request.serial, kind, category });
    if (kind === 'completed') {
      const codes = { 'host.cancelInvite': 'cancelInviteCompleted', 'host.retryPolicyRenewal': 'policyRenewalCompleted',
        'host.recoverInvite': 'recoverInviteCompleted', 'host.replaceFailed': 'replaceFailedCompleted', 'host.refreshHomeAddress': 'refreshHomeAddressCompleted' };
      request.resolve(JSON.stringify({ schema: 2, command: request.command, code: codes[request.command], effect: 'unknown', recovery: 'refresh' }));
    } else if (kind === 'malformed') request.resolve('{"schema":true,"secret":"SYNTHETIC_PRIVATE_CANARY"}');
    else request.reject(JSON.stringify(kind === 'lifecycleFailed'
      ? { code: kind, category, effect: 'unknown', recovery: 'nativeRecovery' }
      : kind === 'hostStateUnrecognized'
        ? { code: kind, category, effect: 'none', recovery: 'refresh' }
        : { code: kind, effect: kind === 'outcomeUnknown' ? 'unknown' : 'none',
          recovery: kind === 'permissionDenied' ? 'nativePermission' : kind === 'outcomeUnknown' ? 'nativeRecovery' : 'refresh' }));
  },
  releaseRead(index = 0, value = this.snapshot) {
    const request = this.reads.splice(index, 1)[0];
    if (!request) throw Error('No held read');
    request.resolve(typeof value === 'string' ? value : JSON.stringify(value));
  },
};
api.setPorts(input.ports);
// No runtime HTTP provider, system bus, credential store or helper fallback.
globalThis.fetch = async () => {
  api.forbiddenNetwork++;
  throw Error('The isolated host-action fixture forbids runtime HTTP');
};
__setNativeBridgeForTests(input.initial === 'absent' ? null : {
  async call(command, data) {
    api.calls.push({ command, data });
    if (command === 'app.status') return JSON.stringify({ schema: 2, generation: 'g1',
      target: { kind: 'local', id: 'local', name: 'This computer' }, state: 'ready', incompatible: null,
      local: { supported: true, mode: 'service', running: 'running', prompt_base_url: null },
      candidate: null, access_unsaved: false, locale: { current: input.locale ?? 'en', persisted: true } });
    if (command === 'app.ownersChanged') return '{}';
    if (command === 'client.savedComputers') return JSON.stringify({ computers: [], savedAccess: 'none', observation: 'known' });
    if (command === 'client.status') return JSON.stringify({ stage: 'idle', runtime: 'unknown', savedAccess: 'none',
      route: 'unknown', observedAt: null, observation: 'known', computers: [], activeComputerRef: null,
      expiresAt: null, comparisonPhrase: null });
    if (command === 'host.status') {
      if (api.unsupported) throw JSON.stringify({ code: 'unsupportedCommand', effect: 'none', recovery: 'refresh' });
      if (api.holdReads) return new Promise((resolve, reject) => api.reads.push({ resolve, reject }));
      if (api.readFailure) throw 'synthetic read loss';
      return JSON.stringify(api.snapshot);
    }
    if (['host.cancelInvite', 'host.retryPolicyRenewal', 'host.recoverInvite', 'host.replaceFailed', 'host.refreshHomeAddress'].includes(command)) {
      if (data !== '{}') throw Error('Unexpected nonempty host arguments');
      return new Promise((resolve, reject) => api.requests.push({ command, serial: ++api.serial, resolve, reject }));
    }
    if (command === 'host.createInvite') {
      if (api.createRefused) throw JSON.stringify({ code: 'hostStateUnrecognized', category: 'invite_rate_limited', effect: 'none', recovery: 'refresh' });
      return JSON.stringify({ effect: 'confirmed', hostDenial: 'notApplicable', hostCleanup: 'notApplicable',
        localCleanup: 'notApplicable', networkCleanup: 'notApplicable', inviteState: 'issued',
        expiresAt: '2099-01-01T00:00:00Z', host: null, client: null });
    }
    throw JSON.stringify({ code: 'unsupportedCommand', effect: 'none', recovery: 'refresh' });
  },
  on(event, receive) {
    if (!listeners.has(event)) listeners.set(event, new Set());
    listeners.get(event)!.add(receive);
    return () => { listeners.get(event)?.delete(receive); };
  },
});
function Mounted() {
  const ref = useRef(null), [open, setOpen] = useState(true), { setLocale } = useI18n();
  useEffect(() => { api.close = () => setOpen(false); api.open = () => setOpen(true); api.locale = setLocale; }, [setLocale]);
  return <Dialog open={open} onOpenChange={setOpen}><DialogContent className="max-h-[90vh] overflow-auto">
    <ConnectionDialogBody headingRef={ref} onOpenSettings={() => setOpen(false)} />
  </DialogContent></Dialog>;
}
export function HostActionCases() {
  return <I18nProvider initialResolution={{ locale: input.locale === 'zh-CN' ? 'zh-CN' : 'en', source: 'saved' }}>
    <OwnerGateProvider><Mounted /></OwnerGateProvider>
  </I18nProvider>;
}
