/**
 * Shared runtime-connect engine — the mint → copy-paste → live-poll state
 * machine and the copy-paste prompt builder, extracted verbatim from the
 * onboarding ConnectRuntimeStep (THR-088) so BOTH onboarding and Settings ▸
 * Executors consume ONE implementation with no logic/contract fork (THR-107).
 *
 * The remaining flow explicitly mints a purpose='binary' token and targets
 * register-binary. Registered custom adapters use useDirectConnect below.
 *
 * This module is CHROME-FREE: no step eyebrow, no wizard headings, no
 * Continue/Skip navigation. Consumers inject that chrome via ConnectFlow slots.
 */
import { useEffect, useId, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  directConnect,
  NotSentError,
  executorBinaries,
  health as healthApi,
  settings as settingsApi,
} from '@/lib/api';
import type { DirectConnectStatus, ForgetWrapperStatus } from '@/lib/api/directConnect';
import { currentTargetIdentity, verifiedRepin } from '@/lib/native/target';
import { translate, type Locale, type MessageKey } from '@/lib/i18n';

/** The built-in executor kinds, derived from the api client's canonical list. */
export const KINDS = executorBinaries.EXECUTOR_BINARY_KINDS;
export type Kind = (typeof KINDS)[number];

/** The four built-in adapters. */
export const BUILTINS = new Set<string>(KINDS);
/** Mirrors a sane executor-profile identifier: lowercase, starts alpha. */
export const NAME_RE = /^[a-z][a-z0-9-]{1,39}$/;

/** The four conformance checks BOTH flows drive — verbatim step ids from
 *  registration_token.DEFAULT_CONFORMANCE_STEPS. Shown as the sequence the CLI
 *  performs, NOT as live per-step status (prereqs can't report it). The `id`
 *  is a raw machine identifier and stays byte-for-byte untranslated; only the
 *  human-facing `labelKey` is resolved through the W1 catalog (THR-118 W2b). */
export const CONFORMANCE_STEPS: { id: string; labelKey: MessageKey }[] = [
  { id: 'workspace_access', labelKey: 'onboarding.connect.step.workspace_access' },
  { id: 'loopback_reachable', labelKey: 'onboarding.connect.step.loopback_reachable' },
  { id: 'cli_callback', labelKey: 'onboarding.connect.step.cli_callback' },
  { id: 'emit_envelope', labelKey: 'onboarding.connect.step.emit_envelope' },
];

/** Which flow produced the connection — drives the connected-card copy. */
export type ConnectMode = 'builtin' | 'custom';
/** A completed connection: display name + resolved path + originating flow. */
export interface Connected {
  name: string;
  path: string | null;
  via: ConnectMode;
}

/** Shared field styling — mirrors the Input primitive so the native <select>
 *  matches the design system exactly. Vertical padding is 0 (not py-2): the
 *  fixed h-9 already sets the height, and WebKitGTK (the Linux desktop app)
 *  adds its own internal menulist padding, so py-2 left too little room and
 *  pushed the text down and clipped it. Chromium/Safari centre the text either way. */
export const FIELD_CLASS =
  'flex h-9 w-full rounded-md border border-border-default bg-surface-raised px-3 py-0 text-sm text-text-primary focus:border-accent-default focus:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50';

/** Build the copy-paste prompt (no `/connect` link). `target` picks the
 *  register route + body while the conformance challenge stays identical:
 *  'binary' → register-binary (built-in path, kind carried by the token),
 *  'adapter' → unused legacy conformance-only branch; custom CLIs use buildDirectConnectPrompt. */
export type ConnectTarget = 'binary' | 'adapter';

/** Escape a string for safe single-quoted shell use (single quotes -> '\''). */
function shQuote(s: string): string {
  return `'${s.replace(/'/g, "'\\''")}'`;
}

export function buildConnectPrompt(
  name: string,
  token: string,
  apiBase: string,
  target: ConnectTarget,
  locale: Locale = 'en',
): string {
  // `apiBase` is the verified daemon API base (`…/api/v1`): the page origin in
  // browser mode, or native's app.status local.prompt_base_url on desktop.
  const base = apiBase;
  if (target === 'binary') {
    // THR-107 seq352: strictly sequential, copy-pasteable, failure-visible.
    // Every curl uses --fail-with-body -sS so HTTP errors abort the script
    // AND the server error detail is still printed for the operator.
    const TOKEN = shQuote(token);
    const BASE = shQuote(base);
    const BIN_NAME = shQuote(name);
    return [
      `# Connect the built-in ${BIN_NAME} CLI to HappyRanch.`,
      `# ${translate(locale, 'onboarding.connect.builtin.prompt.run')}`,
      `# The script stops immediately if any curl returns an HTTP error.`,
      ``,
      `set -e`,
      ``,
      `TOKEN=${TOKEN}`,
      `BASE=${BASE}`,
      ``,
      `# 1. Discover your own absolute binary path`,
      `BIN=$(command -v ${BIN_NAME} 2>/dev/null || which ${BIN_NAME} 2>/dev/null || true)`,
      `if [ -z "$BIN" ]; then`,
      `  echo "ERROR: cannot find executable ${name} on PATH — install it first" >&2`,
      `  exit 1`,
      `fi`,
      `if [ ! -x "$BIN" ]; then`,
      `  echo "ERROR: $BIN exists but is not executable" >&2`,
      `  exit 1`,
      `fi`,
      `echo "Found binary: $BIN"`,
      ``,
      `# 2. ${translate(locale, 'onboarding.connect.builtin.prompt.checkins')}`,
      `# ${translate(locale, 'onboarding.connect.builtin.prompt.rerun')}`,
      `echo "--- workspace_access ---"`,
      `curl --fail-with-body -sS -X POST "$BASE/executors/runtime/conformance-checkin" \\`,
      `  -H "Authorization: Bearer $TOKEN" \\`,
      `  -H "Content-Type: application/json" \\`,
      `  -d '{"step_id":"workspace_access"}'`,
      `echo ""`,
      ``,
      `echo "--- loopback_reachable ---"`,
      `curl --fail-with-body -sS -X POST "$BASE/executors/runtime/conformance-checkin" \\`,
      `  -H "Authorization: Bearer $TOKEN" \\`,
      `  -H "Content-Type: application/json" \\`,
      `  -d '{"step_id":"loopback_reachable"}'`,
      `echo ""`,
      ``,
      `echo "--- cli_callback ---"`,
      `curl --fail-with-body -sS -X POST "$BASE/executors/runtime/conformance-checkin" \\`,
      `  -H "Authorization: Bearer $TOKEN" \\`,
      `  -H "Content-Type: application/json" \\`,
      `  -d '{"step_id":"cli_callback"}'`,
      `echo ""`,
      ``,
      `echo "--- emit_envelope (fourth check-in) ---"`,
      `if ! RESP=$(curl --fail-with-body -sS -X POST "$BASE/executors/runtime/conformance-checkin" \\`,
      `  -H "Authorization: Bearer $TOKEN" \\`,
      `  -H "Content-Type: application/json" \\`,
      `  -d '{"step_id":"emit_envelope","envelope":{"envelope_version":1,"token_usage":{"input_tokens":1,"output_tokens":1,"model":"custom-cli"}}}'); then`,
      `  echo "$RESP"`,
      `  exit 1`,
      `fi`,
      `echo "$RESP"`,
      ``,
      `# 3. Gate: the fourth response MUST report all_complete:true`,
      `if ! echo "$RESP" | grep -q '"all_complete":true'; then`,
      `  echo "ERROR: conformance is not complete — see the emit_envelope response above" >&2`,
      `  echo "${translate(locale, 'onboarding.connect.builtin.prompt.incomplete')}" >&2`,
      `  echo "${translate(locale, 'onboarding.connect.builtin.prompt.rerun')}" >&2`,
      `  exit 1`,
      `fi`,
      ``,
      `# 4. Register the binary path (the kind is carried by the token)`,
      `echo "--- register-binary ---"`,
      `curl --fail-with-body -sS -X POST "$BASE/executors/runtime/register-binary" \\`,
      `  -H "Authorization: Bearer $TOKEN" \\`,
      `  -H "Content-Type: application/json" \\`,
      `  -d "{\\"path\\":\\"$BIN\\"}"`,
      `echo ""`,
    ].join('\n');
  }

  return [
    `# 2. Complete the conformance challenge — POST each step id to`,
    `#    ${base}/executors/runtime/conformance-checkin`,
    `#    body {"step_id":"<id>"} for each of:`,
    `#      workspace_access   loopback_reachable   cli_callback`,
    `#    then post emit_envelope with a sample envelope:`,
    `#    body {"step_id":"emit_envelope","envelope":{"envelope_version":1,"token_usage":{"input_tokens":1,"output_tokens":1,"model":"custom-cli"}}}`,
    ``,
    `# This token is valid for about 30 minutes. This screen updates live.`,
  ].join('\n');
}

/** Shared mint → copy-paste → live-poll state machine for BOTH flows. Mints a
 *  scoped runtime registration token (built-in adds purpose='binary'), then
 *  polls GET /health/prereqs until the name is registered. `requirePresent`
 *  gates the match on `p.present`: both built-in and custom profiles derive
 *  `present`/`path` from the machine-local binary registry (executors.json)
 *  keyed by the profile name (THR-107 seq155). */
export interface ConnectSettingsScope {
  label: string | null;
  generation: string | null;
  visit: number | null;
  blocked: boolean;
  canAct: () => boolean;
  nameDraft: string;
  setNameDraft: (name: string) => void;
  changeMode: (mode: ConnectMode, proceed: () => void) => void;
  run: <T>(action: (generation: string) => Promise<T>) => Promise<T>;
}

export function useRuntimeConnect({
  requirePresent,
  via,
  onConnected,
  settingsScope,
}: {
  requirePresent: boolean;
  via: ConnectMode;
  onConnected: (c: Connected) => void;
  settingsScope?: ConnectSettingsScope;
}) {
  const [state, setState] = useState<'form' | 'waiting'>('form');
  const [name, setName] = useState('');
  const [token, setToken] = useState('');
  const [expiresAt, setExpiresAt] = useState(0); // epoch seconds
  const [expired, setExpired] = useState(false);

  const mint = useMutation({
    mutationFn: (n: string) => {
      const mintToken = (generation?: string) => settingsApi.mintRuntimeRegistrationToken({ name: n, purpose: 'binary' }, generation);
      return settingsScope ? settingsScope.run(mintToken) : mintToken();
    },
    onSuccess: (resp, n) => {
      setName(n);
      setToken(resp.token);
      setExpiresAt(resp.expires_at);
      setExpired(false);
      setState('waiting');
    },
  });

  // Time-based expiry (the mint's only lapse signal — expires_at; there is no
  // conformance-status GET to poll for lapse).
  useEffect(() => {
    if (state !== 'waiting' || !expiresAt) return;
    const ms = expiresAt * 1000 - Date.now();
    if (ms <= 0) {
      setExpired(true);
      return;
    }
    const t = window.setTimeout(() => setExpired(true), ms);
    return () => window.clearTimeout(t);
  }, [state, expiresAt]);

  // Poll the EXISTING prereqs route while waiting; flip to connected the moment
  // the freshly-registered name is registered. When `requirePresent` is true
  // (built-in + BinaryStage), a `present:true` match is required.  When
  // `requirePresent` is false (ProfileStage), name-only appearance permits
  // advancing to the next stage.  The binary registry (executors.json) is the
  // sole availability source (THR-107 seq155).
  const pollGeneration = settingsScope?.generation;
  const polling = state === 'waiting' && !expired && (!settingsScope || !!settingsScope.label && !!pollGeneration);
  const poll = useQuery({
    queryKey: settingsScope ? ['health', 'prereqs', 'settings-connect', pollGeneration] : ['health', 'prereqs'],
    queryFn: ({ signal }) => pollGeneration ? healthApi.getPrereqsAtTarget(pollGeneration, signal) : healthApi.getPrereqs(),
    enabled: polling,
    refetchInterval: polling ? 2500 : false,
  });

  useEffect(() => {
    if (state !== 'waiting' || !polling) return;
    const hit = poll.data?.prereqs.find(
      (p) => p.tool === name && (!requirePresent || p.present),
    );
    if (hit) onConnected({ name, path: hit.path, via });
  }, [poll.data, state, name, requirePresent, via, onConnected, polling]);

  const start = (n: string): void => {
    if (n && !mint.isPending && !settingsScope?.blocked) mint.mutate(n);
  };
  const regenerate = (): void => {
    if (name && !mint.isPending && !settingsScope?.blocked) mint.mutate(name);
  };
  const back = (): void => {
    if (settingsScope?.blocked) return;
    setState('form');
    setToken('');
    setExpiresAt(0);
    setExpired(false);
    mint.reset();
  };

  return { state, name, token, expired, mint, start, regenerate, back };
}


/* ------------------------------------------------------------------ */
/*  DIRECT CONNECT — instant, no founder-approval step (THR-107 slice 3) */
/*  mint (name + workspace_adapter_id) -> wrapper path from status ->   */
/*  candidate CLI POSTs /connect itself -> poll status -> commit ->     */
/*  Connected. Replaces the deleted adapter-submit/PENDING/approve flow */
/*  and the deleted durable-recovery hook — this is the only custom-    */
/*  adapter connect path in the normal UI now.                          */
/* ------------------------------------------------------------------ */

/** The four first-party workspace-bootstrap conventions a direct-connect
 *  wrapper declares one of at /connect time (never chosen by the founder) —
 *  mirrors the daemon's FIRST_PARTY_WORKSPACE_ADAPTER_IDS. */
export const WORKSPACE_ADAPTER_IDS = ['claude', 'codex', 'opencode', 'pi'] as const;
export type WorkspaceAdapterId = (typeof WORKSPACE_ADAPTER_IDS)[number];

/** Build the direct-connect prompt (THR-107 slice 3). Unlike the legacy
 *  adapter-submit prompt, there is no separate conformance-checkin dance
 *  and no PENDING/approval wait. `/connect` is receipt-only; trusted daemon
 *  projection later performs the bounded behavioral probe before connecting.
 *  `wrapperDestination` is the
 *  LITERAL server-returned path from GET /runtime/custom-cli/status —
 *  do NOT derive, fallback, or guess this path client-side.
 *
 *  The wrapper itself declares `workspace_adapter_id` in the manifest body
 *  — every convention creates a regular `AGENTS.md` plus raw relative
 *  `CLAUDE.md -> AGENTS.md`; the selector retains only provider-specific
 *  ancillary bootstrap/settings distinctions. The founder never picks this;
 *  only the wrapper author knows which convention their CLI expects. */
export function buildDirectConnectPrompt(
  name: string,
  token: string,
  apiBase: string,
  wrapperDestination: string,
  locale: Locale = 'en',
): string {
  const base = apiBase;
  const TOKEN = shQuote(token);
  const BASE = shQuote(base);
  const WRAPPER = shQuote(wrapperDestination);
  const adapterId = wrapperDestination.slice(wrapperDestination.lastIndexOf('/') + 1);
  const guidance = (key: MessageKey): string =>
    translate(locale, key, { id: '{id}', adapterId }).split('\n').map((line) => `# ${line}`).join('\n');
  return [
    `# Connect "${name}" to HappyRanch directly — no approval step.`,
    `# Do all of this in one run, then stop.`,
    ``,
    `set -e`,
    `TOKEN=${TOKEN}`,
    `BASE=${BASE}`,
    `WRAPPER=${WRAPPER}`,
    ``,
    guidance('onboarding.connect.adapter.prompt.discovery'),
    guidance('onboarding.connect.adapter.prompt.directLimit'),
    ``,
    `# 1. Create a v1 adapter wrapper executable at exactly:`,
    `#      ${wrapperDestination}`,
    `#    This is the LITERAL daemon-issued path — no other location,`,
    `#    symlink, or alternate filename is accepted. Exact I/O contract:`,
    `#    - Read exactly one v1 AdapterInput JSON object from stdin`,
    `#    - Forward the ENTIRE AdapterInput.prompt (the normal v1 input) through one real`,
    `#      provider invocation, with truthful workspace and timeout context`,
    `#      from the input (the server prepares the workspace dir), and obtain`,
    `#      a genuine terminal provider response`,
    `#    - Write exactly one v1 AdapterOutput JSON object to stdout,`,
    `#      nothing else on stdout — diagnostics go to stderr`,
    `#    - The wrapper, not the provider, constructs the AdapterOutput.`,
    guidance('onboarding.connect.adapter.prompt.providerResult'),
    guidance('onboarding.connect.adapter.prompt.outputIdentity'),
    `#    - Exit after writing the output (single-invocation wrapper)`,
    `#    - Before /connect, locally send your wrapper a fresh opaque canary in`,
    `#      AdapterInput.prompt and prove the real terminal provider response`,
    `#      returns the complete opaque canary in AdapterOutput.result.text.`,
    `#      Do not use optional tools or explore the workspace during this short`,
    `#      probe; normal task behavior is unchanged.`,
    `chmod +x "$WRAPPER"`,
    ``,
    guidance('onboarding.connect.adapter.prompt.children'),
    `CHILD=/absolute/path/to/your-cli`,
    `WRAPPER_SHA=$(shasum -a 256 "$WRAPPER" | cut -d' ' -f1)`,
    ``,
    `# 3. Pick the workspace-bootstrap convention agents on this CLI should`,
    `#    use. This is about YOUR CLI's expectations, not HappyRanch's —`,
    `#    pick whichever bootstrap file format your CLI actually reads:`,
    `#      claude    -> .claude/settings.json + CLAUDE.md`,
    `#      codex     -> AGENTS.md`,
    `#      opencode  -> AGENTS.md + opencode.json`,
    `#      pi        -> AGENTS.md`,
    `#    If your CLI has no opinion, "pi" is a safe default (AGENTS.md).`,
    `WORKSPACE_ADAPTER_ID=pi`,
    ``,
    `# 4. POST the manifest — this receipt-only call validates wrapper`,
    `#    integrity and creates the connection record; it starts no subprocess.`,
    `curl --fail-with-body -sS -X POST "$BASE/runtime/custom-cli/connect" \\`,
    `  -H "Authorization: Bearer $TOKEN" \\`,
    `  -H "Content-Type: application/json" \\`,
    `  -d "{\\"metadata\\":{},\\"manifest\\":{\\"manifest_version\\":2,\\"wrapper_sha256\\":\\"$WRAPPER_SHA\\",\\"workspace_adapter_id\\":\\"$WORKSPACE_ADAPTER_ID\\",\\"upgradeable_children\\":[{\\"slot\\":\\"cli\\",\\"executable\\":\\"$CHILD\\",\\"version_probe_argv\\":[\\"$CHILD\\",\\"--version\\"]}]}}"`,
    `echo ""`,
    ``,
    `# This token is valid for about 30 minutes. This screen updates live —`,
    `# trusted daemon commit/projection then runs one bounded behavioral probe`,
    `# and finishes connecting automatically. No founder-approval step.`,
    ``,
    guidance('onboarding.connect.adapter.prompt.v2'),
    `# {"model":{"model_id":"selected-model","model_arg_template":["--VERIFIED-MODEL-FLAG","{model}"]},`,
    `#  "reasoning_effort":{"reasoning_effort":"selected-effort","effort_arg_template":["--VERIFIED-EFFORT-FLAG","{effort}"]}}`,
    guidance('onboarding.connect.adapter.prompt.forwarding'),
    guidance('onboarding.connect.adapter.prompt.cases'),
    ``,
    guidance('onboarding.connect.adapter.prompt.update'),
  ].join('\n');
}

/** Direct-connect state machine.
 *
 * The server ``state`` field is authoritative; ``profile_state`` is legacy.
 * ``failed_retryable`` is a first conformance-probe failure that admits exactly
 * one corrected-artifact retry by rerunning the existing prompt. ``failed``
 * covers terminal nonretryable, expired, and exhausted states.
 */
export type DirectConnectState =
  | { stage: 'form' }
  | { stage: 'waiting'; name: string; token: string; expired: boolean; wrapperDestination: string }
  | { stage: 'committing'; name: string; wrapperDestination: string }
  | { stage: 'connected'; name: string; wrapperDestination: string }
  | {
      stage: 'failed_retryable';
      name: string;
      token: string;
      wrapperDestination: string;
      operationId: string;
      reason: string;
    }
  | {
      stage: 'failed';
      name: string;
      wrapperDestination: string;
      operationId: string;
      reason: string;
      category: 'nonretryable' | 'expired' | 'exhausted';
    }
  | { stage: 'cleared'; name: string; wrapperStatus: ForgetWrapperStatus };

/** Mint-time value for the RuntimeRegistrationTokenMintRequest's
 *  workspace_adapter_id field — this ONLY activates the daemon's Slice-1A
 *  direct-authority mint path; it is never read for real bootstrap
 *  behavior. The wrapper's own /connect manifest carries the value that
 *  actually matters (see buildDirectConnectPrompt). Any of the four IDs
 *  works here since it's discarded downstream — kept as a named constant
 *  so the "this is a trigger, not a real choice" intent is explicit at
 *  the call site rather than a bare magic string. */
const MINT_ACTIVATION_TRIGGER: WorkspaceAdapterId = 'pi';

/** Shared hook for the direct-connect custom-CLI flow (THR-107 slice 3).
 *  Mints an adapter-purpose token (workspace_adapter_id is a fixed
 *  internal trigger here, not founder-chosen — see
 *  MINT_ACTIVATION_TRIGGER) → immediately reads GET .../status for the
 *  deterministic wrapper destination → the candidate CLI POSTs /connect
 *  itself, declaring its OWN workspace_adapter_id in the manifest
 *  (server-side, invisible to this hook — it only polls) → the daemon
 *  projects the received operation independently → this hook observes the
 *  terminal committed or failed status and updates the UI. */
export function useDirectConnect({
  onConnected,
  settingsScope,
}: {
  onConnected: (c: Connected) => void;
  settingsScope?: ConnectSettingsScope;
}) {
  const [state, setState] = useState<DirectConnectState>({ stage: 'form' });
  const [expiresAt, setExpiresAt] = useState(0);
  // Preserve the originally minted registration token across committing,
  // failed_retryable polls, and Back so the retryable prompt always reruns
  // the same existing prompt.
  const originalTokenRef = useRef('');
  const queryClient = useQueryClient();
  const directCommitPending = useRef(false);

  const observerId = useId();
  const issued = useRef<{ target: string; priorOperation: string | null; revision: number } | null>(null);
  const revision = useRef(0);
  const starting = useRef(false);

  const issue = async (name: string, generation?: string) => {
    const target = generation ? currentTargetIdentity() : null;
    let preflight: DirectConnectStatus | undefined;
    if (generation) {
      if (!target || verifiedRepin(target) !== generation) throw new NotSentError();
      try {
        preflight = await directConnect.getStatus(name, generation);
      } catch {
        throw new NotSentError();
      }
      if (settingsScope?.canAct() === false) throw new NotSentError();
    }
    const resp = await settingsApi.mintRuntimeRegistrationToken({
      name,
      purpose: 'adapter',
      intended_profile_name: name,
      workspace_adapter_id: MINT_ACTIVATION_TRIGGER,
    }, generation);
    if (target && preflight && (typeof resp?.token !== 'string' || !resp.token || !Number.isFinite(resp.expires_at))) {
      throw new Error('Unconfirmed registration prompt issuance');
    }
    originalTokenRef.current = resp.token;
    setExpiresAt(resp.expires_at);
    if (target && preflight) {
      // The successful mint response settles issuance. The preflight supplies
      // only the wrapper path and context for the separate shared observation.
      issued.current = { target, priorOperation: preflight.operation_id, revision: ++revision.current };
      setState({ stage: 'waiting', name, token: resp.token, expired: resp.expires_at * 1000 <= Date.now(),
        wrapperDestination: preflight.wrapper_destination });
    } else {
      queryClient.removeQueries({ queryKey: ['direct-connect', 'status', name] });
      const status = await directConnect.getStatus(name);
      queryClient.removeQueries({ queryKey: ['direct-connect', 'status', name] });
      setState({ stage: 'waiting', name, token: resp.token, expired: false, wrapperDestination: status.wrapper_destination });
    }
  };
  const mint = useMutation({
    mutationFn: ({ name, operation }: { name: string; operation?: Promise<void> }) => operation ?? issue(name),
    onSettled: () => { starting.current = false; },
  });

  // Time-based expiry
  useEffect(() => {
    if (state.stage !== 'waiting' || state.expired || !expiresAt) return;
    const ms = expiresAt * 1000 - Date.now();
    if (ms <= 0) {
      setState((s) => (s.stage === 'waiting' ? { ...s, expired: true } : s));
      return;
    }
    const t = window.setTimeout(() => {
      setState((s) => (s.stage === 'waiting' ? { ...s, expired: true } : s));
    }, ms);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.stage, expiresAt]);

  const pollName =
    (state.stage === 'waiting' && !state.expired) ||
    state.stage === 'committing' ||
    state.stage === 'failed_retryable'
      ? state.name
      : '';
  const original = issued.current;
  const pollGeneration = settingsScope?.generation ?? undefined;
  const admittedObservation = !!settingsScope?.label && !!original && !!pollGeneration
    && verifiedRepin(original.target) === pollGeneration;
  const observationName = settingsScope && state.stage === 'waiting' ? state.name : pollName;
  const polling = pollName !== '' && (!settingsScope || admittedObservation);
  const isTerminal = (data: DirectConnectStatus | undefined) => !!data?.operation_id
    && data.operation_id !== original?.priorOperation
    && (data.state === 'connected' || data.state === 'expired' || data.state === 'exhausted'
      || data.state === 'failed_nonretryable');
  const status = useQuery({
    queryKey: settingsScope
      ? ['direct-connect', 'settings-status', observerId, original?.revision, observationName, pollGeneration, settingsScope.visit]
      : ['direct-connect', 'status', pollName],
    queryFn: ({ signal }) => directConnect.getStatus(observationName, pollGeneration, signal),
    enabled: polling,
    refetchInterval: (query) => polling &&
      (!settingsScope || (query.state.status !== 'error' && !isTerminal(query.state.data))) ? 2500 : false,
    retry: settingsScope ? false : undefined,
    refetchOnWindowFocus: settingsScope ? false : undefined,
    refetchOnReconnect: settingsScope ? false : undefined,
  });
  const sharedStatus = admittedObservation && status.isSuccess && status.isFetchedAfterMount ? status.data : undefined;

  const retryMutation = useMutation({
    mutationFn: (operationId: string) => directConnect.retry(operationId),
  });
  const forgetMutation = useMutation({
    mutationFn: (operationId: string) => directConnect.forget(operationId),
  });

  // Observe the server-authoritative lifecycle state. The daemon owns
  // projection and retry eligibility; this hook never computes retryability.
  useEffect(() => {
    const statusData = status.isSuccess && polling ? status.data : undefined;
    if (settingsScope || !statusData || state.stage === 'form' || state.stage === 'cleared') return;
    const { name } = state;
    const { wrapperDestination } = state;

    if (!statusData.operation_id) return;

    const transitionToConnected = (): void => {
      setState({ stage: 'connected', name, wrapperDestination });
      onConnected({ name, path: wrapperDestination, via: 'custom' });
    };

    if (statusData.state === 'connected') {
      transitionToConnected();
      return;
    }

    if (statusData.state === 'failed_retryable' && statusData.retry_eligible) {
      if (state.stage === 'failed_retryable') return;
      setState({
        stage: 'failed_retryable',
        name,
        token: originalTokenRef.current,
        wrapperDestination,
        operationId: statusData.operation_id,
        reason: statusData.reason ?? 'The connection could not be completed.',
      });
      return;
    }

    if (
      statusData.state === 'failed_nonretryable' ||
      statusData.state === 'expired' ||
      statusData.state === 'exhausted'
    ) {
      if (state.stage === 'failed') return;
      const category: 'nonretryable' | 'expired' | 'exhausted' =
        statusData.state === 'expired' ? 'expired' : statusData.state === 'exhausted' ? 'exhausted' : 'nonretryable';
      setState({
        stage: 'failed',
        name,
        wrapperDestination,
        operationId: statusData.operation_id,
        reason: statusData.reason ?? 'The connection could not be completed.',
        category,
      });
      return;
    }

    // The server reports ``active`` (projection or retry probe in flight) or
    // ``waiting`` (receipt received, no projection row yet). The UI shows a
    // single "finishing connection" committing state for both.
    if (statusData.state === 'active' || statusData.state === 'waiting') {
      if (state.stage === 'committing') return;
      setState({ stage: 'committing', name, wrapperDestination });
    }
  }, [onConnected, state, status.isSuccess, status.data, polling, settingsScope]);

  const start = (name: string): void => {
    if (!name || starting.current || mint.isPending || settingsScope?.blocked) return;
    starting.current = true;
    // Open the Settings owner before yielding to the mutation observer.
    const operation = settingsScope?.run(generation => issue(name, generation));
    mint.mutate({ name, operation });
  };
  const regenerate = (): void => {
    if (state.stage === 'waiting' && state.expired) start(state.name);
  };
  /** The historical immutable-snapshot validation path. Only available from a
   *  terminal nonretryable failed state; textually distinct from the
   *  corrected-artifact retry path. */
  const retryValidation = (): void => {
    if (state.stage !== 'failed' || settingsScope || directCommitPending.current) return;
    const { name, wrapperDestination, operationId } = state;
    directCommitPending.current = true;
    setState({ stage: 'committing', name, wrapperDestination });
    retryMutation.mutate(operationId, {
      onSuccess: (resp) => {
        if (resp.profile_state === 'committed') {
          directCommitPending.current = false;
          setState({ stage: 'connected', name, wrapperDestination });
          onConnected({ name, path: wrapperDestination, via: 'custom' });
        } else if (resp.profile_state === 'planned') {
          // The durable winner is still projecting; the status observer owns
          // the terminal UI transition.
          void queryClient.cancelQueries({ queryKey: ['direct-connect', 'status', name] }).then(() => {
            queryClient.setQueryData<DirectConnectStatus>(
              ['direct-connect', 'status', name],
              {
                wrapper_destination: wrapperDestination,
                operation_id: operationId,
                profile_state: 'planned',
                reason: null,
                state: 'active',
                retry_eligible: false,
              },
            );
            void queryClient.invalidateQueries({ queryKey: ['direct-connect', 'status', name] });
            directCommitPending.current = false;
          });
        } else {
          directCommitPending.current = false;
          setState({
            stage: 'failed', name, wrapperDestination, operationId,
            reason: resp.reason ?? 'The connection could not be completed.',
            category: 'nonretryable',
          });
        }
      },
      onError: () => {
        directCommitPending.current = false;
        setState({
          stage: 'failed', name, wrapperDestination, operationId,
          reason: 'Could not reach the daemon to finish connecting.',
          category: 'nonretryable',
        });
      },
    });
  };
  /** Corrected-artifact retry: keep the original token and prompt, return to
   *  the committing/waiting poll so the user's rerun of the existing prompt is
   *  observed. Never calls /retry, /forget, or mints a token. */
  const rerunExistingPrompt = (): void => {
    if (state.stage !== 'failed_retryable') return;
    const { name, wrapperDestination } = state;
    setState({ stage: 'committing', name, wrapperDestination });
  };
  const clearFailed = (): void => {
    if ((state.stage !== 'failed' && state.stage !== 'failed_retryable') || forgetMutation.isPending || settingsScope) return;
    const { name, operationId } = state;
    forgetMutation.mutate(operationId, {
      onSuccess: (resp) => setState({ stage: 'cleared', name, wrapperStatus: resp.wrapper_status }),
    });
  };
  const back = (): void => {
    if (settingsScope?.blocked || settingsScope && starting.current) return;
    issued.current = null;
    originalTokenRef.current = '';
    setState({ stage: 'form' });
    setExpiresAt(0);
    mint.reset();
  };

  return {
    state, mint, start, regenerate, retryValidation, rerunExistingPrompt, back, clearFailed,
    isNameLocked: () => !!settingsScope && (starting.current || settingsScope.blocked),
    sharedStatus, sharedTerminal: isTerminal(sharedStatus),
    statusFailed: admittedObservation && status.isError,
    checkStatus: () => { if (admittedObservation && settingsScope?.canAct()) void status.refetch(); },
    forgetError: forgetMutation.error, isClearing: forgetMutation.isPending,
  };
}
