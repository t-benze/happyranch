# Managed Remote Access — Normative Contract

> Test-policy amendment (THR-291 seq40): Python unit source and gates cited below
> are retired. Product invariants and acceptance obligations remain unchanged;
> replacement E2E coverage is PENDING. See [the coverage gap record](../operations/python-test-reset.md).

> **Status:** current
> **Date:** 2026-08-26
> **Original merge unit:** A — normative contracts and threat fixtures only (TASK-5771)
> **Current Linux delivery:** THR-327 seq187 simplified managed remote access, ordinary brief-scoped delivery under seq227; bounded M1 **PASSED** on main `455c9c5b689fa25f625e2df8cae1b551c2a1de86` ([hosted run 42978877282](https://github.com/t-benze/happyranch/actions/runs/42978877282)). See §19 for the shipped lifecycle and exact acceptance boundary.
> **Governing design:** `output/TASK-5724/managed-remote-access-architecture.md` (TASK-5724)
> **Founder authority:** THR-097 seq59 (operate Headscale + DERP ourselves), seq82 approval of seq78 items 1–3 as clarified at seq80, and seq360 (N0 no-external-Tailscale managed-topology contract only)
> **Machine-readable retained inputs:** the four JSON fixtures read by `labs/tenant_isolation/harness/contract.py`. The Python validator and unused topology/lifecycle fixture copies are retired; the product requirements below remain normative.
> **Original scope fence:** merge unit A specified *required behavior* without changing production behavior. Subsequent shipped slices and their limits are recorded in §2.1, §16 and §19; this maintained contract does not authorize provisioning, deployment or defaults changes.

## 1. Purpose

This is the normative contract for the HappyRanch-managed remote-access lane: the supervised portable home connector, the one-Headscale-cell-per-customer tenant boundary, the shared ciphertext-only DERP fleet, the loopback-only daemon boundary, the credential taxonomy, and the hostile threat matrix that later implementation merge units must satisfy. It corrects known weaknesses in the legacy Swift `HomeConnector`/`SurfaceAllowList` implementation rather than canonizing them (see §11).

The shipped product policy at `runtime/remote_access/route_policy.json` and three retained fixtures under `tests/contract/managed_remote_access/` encode the decision order, allow-list, forbidden classes, credential classes, failure/audit categories and threat cases consumed by the hostile lab. The former unit-validator coverage is absent; deletion does not validate completeness or product compatibility.

## 2. Fixed invariants (load-bearing — do not bend)

1. **One Headscale cell per customer** is the primary hostile-tenant boundary. Hostile customers are never placed in one shared Headscale tailnet with ACL-only separation.
2. **The shared DERP fleet observes/relays network metadata and WireGuard ciphertext only.** It never grants reachability beyond what cell policy authorizes, and it never sees daemon plaintext or credentials.
3. **The home connector is a supervised portable Python companion process** (Linux/macOS/Windows), never an in-process daemon listener and never a blind TCP port forward.
4. **The daemon remains bound to loopback.** No tailnet, LAN, wildcard, public, or Services bind is permitted.
5. **The daemon bearer is obtained and injected solely by the connector on the final connector→127.0.0.1 hop.** It must never appear in remote input, the client, Services, Headscale, DERP, network, fixture secrets, logs, errors, or audit.
6. **The connector enforces an explicit remote-surface allow-list, current paired/current-device identity, and current policy/revocation epoch, failing closed** on missing/invalid identity, stale policy, unavailable registry, unreadable credential, ambiguous tenant, state corruption, or bind mismatch.
7. **Revocation denies new sessions and closes live ones before or atomically with network-node removal; never success early.**
8. **Managed and DIY are explicit provider lanes.** Local and DIY functionality never depends on Services entitlement or availability.
9. **No Headscale admin/API credential is stored on a client or home endpoint.**
10. **The managed transport is `embedded`.** Neither endpoint requires system Tailscale, and managed operation has no wildcard, LAN/plaintext concrete-address, public-Tailscale, or public-DERP fallback. Direct LAN plaintext is forbidden even for same-Wi-Fi acceptance.

### 2.1 Managed embedded-network topology (N0 contract; N1 core build/test implemented)

The Mac uses the packaged embedded `tsnet`/userspace-WireGuard engine. The HappyRanch-packaged Linux embedded-network sidecar **core** is implemented for N1 build/test in `app/linux/tsnet-sidecar/`; it owns only its encrypted tailnet listener and proxies **raw TCP only** to the N2 Python connector's explicit `managed` ingress bound to literal `127.0.0.1` on a port other than the daemon port. The managed adapter reuses the existing pairing and locked gateway pipeline rather than adding an authorization path. The connector remains the sole application-credential, application-identity, epoch, allow-list/route-policy, and revocation authority. The sidecar receives no daemon bearer, parses no HappyRanch route, and targets no daemon: only the connector injects the bearer on the final literal-loopback hop. For managed Linux system mode, THR-327 seq425/428 replaces the fixed target with the random release port read from `<data_home>/daemon.port` by the root verifier. Every upstream connection, including readiness, resolves afresh and confirms the actual established connection belongs to the release unit's MainPID before HTTP or bearer bytes are sent. Port 8765, configured excluded ports, or failed ownership evidence refuse with no fixed-port fallback. macOS, DIY and lab lanes retain their configured fixed targets.

The shipping supervisor serializes provider start and READY publication with listener stop, persisted-revocation reconciliation, and shutdown under one re-entrant lifecycle boundary. In both deterministic start-versus-stop/revocation orderings, provider start either finishes before admission-first cleanup or observes completed stop/revocation. Shutdown stops the observable listener, closes registered active flows, and drops cached registry/pairing runtime state exactly once; repeated shutdown forbids late restart and is residue-free. Before READY, a partial provider start is stopped and drops cached provider/registry/pairing runtime state before retry within `TimeoutStartSec`. After READY, readiness or listener loss closes admission and exits nonzero; the process never re-arms with a second READY. This lifecycle boundary changes no identity, credential, epoch, policy, revocation, or bearer semantics.

The sidecar configuration boundary is a private HTTPS control URL, role-scoped identity, one-use credential-file input, expected peer and tailnet listener, one fixed loopback connector target, owner-only state directory, and pinned build identity. Enrollment input is an owner-only, short-lived, single-use file: never argv or logs, deleted after durable redemption. Durable transport state is owner-only. Diagnostics and failures expose categories only.

Readiness is conjunctive: valid configuration, encrypted engine started, private control-plane join, expected peer/map visible, tailnet listener active, and loopback connector reachable must all hold. Readiness loss removes the tailnet listener first; early readiness and degraded listener retention are forbidden. Headscale/DERP may observe operational metadata and WireGuard ciphertext only—never HTTP, SSE, or WebSocket plaintext, nor HappyRanch secrets.

N1 pins `tailscale.com v1.78.0` and the exact 66-module `GOOS=linux`, `GOARCH=amd64`, `CGO_ENABLED=0` build graph. `tools/generate_inventory.py` reconciles actual `go list -deps`, `go mod graph`, module sums, and source license files into deterministic `third_party/dependency-inventory.json` and `third_party/THIRD_PARTY_NOTICES.md`. THR-097 seq370/seq374 permits factual dependency references for the direct module and the 24 other checksum-pinned BSD-3-Clause-style modules, forbids using any copyright-holder or contributor name to imply endorsement or promotion, and requires a later binary distribution to reproduce every applicable copyright notice, condition, and disclaimer through the generated notices. The remaining inputs are permissive Apache-2.0, MIT, BSD-2-Clause, or BSD-3-Clause; N1 adds no top-level dependency outside the pinned Tailscale graph. This is a build/test conclusion, not a distribution claim.

The future acceptance matrix has five required rows: same-Wi-Fi direct; same-Wi-Fi forced private DERP; separate-network direct when possible; separate-network forced private DERP; and failure/recovery across both topologies. Every row requires no system Tailscale on either endpoint, loopback-only daemon and connector, ciphertext-only control/relay, and no public or LAN fallback. Same Wi-Fi is only an underlay; direct LAN plaintext binding is not an acceptance substitute.

#### M4 public-cell procedure (THR-327 goal C; native post-merge dispatch)

[`docs/operations/ci-m4-tailnet.md`](../operations/ci-m4-tailnet.md)
owns the procedure. Main-only `managed-m4.yml` uses a GitHub-hosted macOS runner,
workflow_dispatch only, contents:read, pinned actions and always-cleanup. It
builds the unchanged shipped Go C archive natively and drives the existing C ABI
headlessly against the dedicated HK VM's trusted443 Headscale/private DERP999
and3478 STUN, shipping Linux sidecar/connector and real loopback daemon. It
asserts paired200, absent/never-paired403, revoked403 with unaffected200, six
forbidden-route403 cases, actual private DERP evidence and controlled public
exposure. It is not a required check and does not change daily E2E or PR triggers.

The host coordinates VM prepare/teardown through existing Cloud Assistant.
M4 retains each original InvokeId and requires positive terminal observation for
the instance before ownership probing or subsequent cleanup. Ownership markers
alone cannot settle a writer. Unproved settlement within60 additional seconds of
read-only polling yields FAIL/UNCERTAIN with no further remote command or
clean-state clearance, including when the marker is absent; mutations never replay.
Run-scoped immutable public-key artifacts and RSA-OAEP/SHA256 ciphertext on
PR1449 comments carry the handoff, bound to operator ID/run/attempt/SHA/key/phase
and expiry. One-use enrollment<=10min and pairing<=5min plaintext stays in runner
memory/private pipes. No runner cloud/admin/daemon credential, new GitHub
secret/setting/scope, inbound port or product seam. Public API rate limits and
account compromise remain explicit risks. Existing redacted node/device commands
coordinate join and the positive-control pairing marker before targeted revoke.
Headscale `null` and `[]` both mean empty membership during the bounded join
wait; other invalid JSON/schema shapes and unexpected members still refuse.
The premerge VM-half also asserts empty membership through the shipped nodes phase.
Public client evidence separates handoff-fetch, decrypt, native-process-start,
join-call/C-init, native-start/C-start and join-wait, with timings, native/worker/
runner return codes, allowlisted exception classes and the existing fixed-label
join diagnostic projection retained before scratch deletion. Actions receives the
same safe fields, never private text/argv/credentials. Host summaries retain which
control wait failed, its safe assertion label, observation count and elapsed time.
`control_waits` is always a list: VM-only premerge and Linux diagnose-only use
`[]` because no hosted wait occurred; runner runs retain genuine wait entries.
`failure_label` (null on success), `observations` and `elapsed_seconds` belong
to those entries; an empty list explicitly represents no per-wait evidence.
Unrecognized diagnostic/exception labels become Unknown. Native attempts1–3 remain
failed/spent; attempt3's original join cause is unresolved. This evidence repair
does not authorize another dispatch, join or certificate issuance.

Attempt4 (TASK-15753/run43310355906/JOB-6656 exit1) reached C init0 then
immediate C start-2, without reaching address wait, and remains failed/spent.
The never-created-target hypothesis is refuted: the prior Bridge created its
target before worker start. The actual cause remains unresolved. The harness
now creates the0700 target exclusively inside private0700 scratch before the
Darwin link; Bridge verifies literal directory type, owner and0700 mode before
spawning. Existing/foreign/dangling/legacy state still refuses; only the exact
owned link is removed, and scratch deletion removes state. Nonzero C init/start
exports `bridge_error_class` through the unchanged shipped last-error accessor:
`state-dir`, `log-dir`, `executable`, `control-url`, `already-started`,
`not-initialised` or `unknown` (null when no C error was observed). Unknown
patterns/labels map to `unknown`; raw native text, paths, keys and URLs remain
private. Log config/filch files share the pinned tsnet state root. This is
classification evidence, not native acceptance or authorization for another run.

M4 host correction after attempt5 (TASK-15766/run43320896544/JOB-6663): the
failed/spent init0/start-2 `executable` observation means Go1.23.12 Darwin's
captured executable path was empty. The exact failed-run vector mutation remains
inferred; static product linkage has no demonstrated equivalent app failure,
and Darwin/Swift execution and app immunity remain PROOF NOT RUN. Pinned tsnet
calls os.Executable before checking Dir, so explicit Dir alone is insufficient.
The harness now statically links the unchanged archive into `m4-tsnet-host`,
waits for Go initialization through an existing C export, then loads the
driver's existing shared Python runtime for the same private JSON protocol.
ABI lookup resolves from the main executable; no Go dylib/foreign Python host.
Darwin state/legacy links use tsnet-m4-tsnet-host/tslib-m4-tsnet-host with the
same exclusive0700 target, foreign-state refusal and exact-owned removal.
Before recipient generation/publication, that same host must reach a deliberate
malformed-log-config JSON error (init0/start-2, closed log-dir) with synthetic
input. It stops before NewLogger/netmon/engine without a join, then reaps and
removes the exact target/link before acceptance uses fresh state. Failure
publishes only native-precondition plus the existing class/null, never a request
or raw error. This proves executable/state/log access, not later logger/engine
success. Product code/C ABI/Go/dependencies/workflow and acceptance assertions/
deadlines are unchanged; no new native attempt or certificate is authorized.

Attempt6 (TASK-15774/run43330485188/JOB-6668) remains failed/spent at derp-proof;
post-proof200 and exposure were not reached. Source diagnosis proves v1.78.0's
filch filenames, JSON `text`, backend logger tee and both regexes are correct.
The fixture omits logtail.enabled; Headscale v0.25.1 defaults false and sends
DisableLogTail. Tailscale processes it before netmap publication, discarding later
logtail writes, including DERP-connected evidence; nil embedder Logf supplies no
backend stderr copy. The initial drain can also consume startup UDP logs despite
24h delay. This proves an unavailable evidence channel in that source
configuration, while the exact native6 assertion remains unproved without its
private logs/control response. That source delivery took diagnostics-only path(c).
Its closed `derp_diagnostics` remains corroboration (fixed labels and bounded
integer counts/region IDs; unknown labels reproject to unknown, no raw text).
The current M4 acceptance gate uses home UDP enforcement, as specified in the
TASK-15886 amendment below. The authenticated singleton999 identity, exact
real-daemon200 and ordering before post-proof200/exposure remain jointly required.
Missing filch diagnostics are non-gating; contradictory regions still veto.
All historical failures and spent budgets remain unchanged.

**Execution boundary:** JOB-6610 and JOB-6615 both failed at Linux outside join;
JOB-6615 classified tcp-connect without endpoint attribution. JOB-6618, the ONE
report-only syscall diagnostic, also exited1 and yielded no attributable parsed
connect endpoints/client DNS answers. The TUN-bypass hypothesis remains unproven;
no host fix or further host acceptance is allowed. Historical failures remain
in the PR. Linux mode is diagnostic only. Native macOS transport, real GitHub
handoff and route/DERP acceptance are **NOT RUN premerge**. Premerge static checks
and the single VM prepare/test-public-key encryption/logs/purge/teardown/clean-state
pass have separate scoped receipts; they do not close native acceptance.

The retained root-only0700/0600 ACME cache must be usable with ledger3 of5 and
>24h certificate validity before prepare; **zero new issuance** is allowed.
The fixture loads the cached PEM as static TLS with ACME disabled.
Transient cell/product/CA/socket state is removed and the VM stays Running.
An exact native workflow success plus host cleanup/clean-state receipt is required
for M4 PASS. Signed Mac.app/Swift/GUI on founder hardware remains a separate
founder-assisted step; today's development environment-key enrollment conflicts
with §7 and requires a separately authorized secure product path. Do not simulate
it. The other normative topology/failure rows remain open; goal C does not waive
the five-row matrix or any fixed invariant.

TASK-6298/TASK-6289 remains truthful **Supported-DIY** for users who voluntarily install Tailscale or use customer-owned Headscale. It is unchanged, non-executable for founder acceptance, and not the managed path. Unit 4B-2 is already delivered and independent, but it neither provisions this network nor supplies acceptance evidence. The original N1 slice supplied the embedded Linux sidecar core and build/license evidence; N2 supplied explicit literal-loopback Python connector ingress. THR-327 seq187 subsequently shipped the managed Linux foreground sidecar, composite systemd supervision, bounded installer/enrollment handoff and manual M1 lifecycle in §19. M1 PASSED at the main head recorded there. Tailnet transport (M2), full-daemon acceptance, restart/reboot recovery, physical acceptance and deployment remain **UNEXECUTED** and outside M1; the broader provisioning/distribution and N3–N6 obligations are not closed by that result.

## 3. Trust boundaries

```text
User/OIDC provider
      | authenticated account session (PKCE; device-bound where supported)
      v
HappyRanch Services API ---- durable account/home/device/enrollment registry
      | one-time job capability                 | signed connector trust update
      v                                         v
Provisioning worker --> tenant Headscale     Home connector companion
      |                       ^                 | final loopback hop + bearer
      | one-time auth key     | WG control      v
macOS tsnet node ===== direct or DERP WG ===== 127.0.0.1 daemon
                           ciphertext only
```

- Services and Headscale are trusted for membership and metadata, **not** daemon content.
- DERP is trusted for availability and bounded routing metadata only.
- The home connector is the **final remote authorization point**; the daemon retains its existing local bearer boundary.
- The connector's local store is authoritative for whether a request may reach this home when Services is unavailable; reconciliation compares Services registry, Headscale state, and connector state and **fail-closes on conflict**.

## 4. Tenant model: one Headscale cell per customer

- Immutable `tenant_id` maps to exactly one active `cell_id`; neither is derived from user-supplied names.
- Each cell owns its Headscale instance/database/keyset and a **deny-by-default policy**. Cells may share host-level infrastructure only when compute identity, network policy, storage credentials, backups, encryption keys, and operator authorization remain tenant-scoped.
- Generated policy begins with `grants: []`. Only `client:<device_id> -> home:<home_id>:connector_port` is granted. Home-to-client, client-to-client, home-to-home, SSH, exit-node, subnet-route, funnel, and arbitrary ports are denied unless separately designed and founder-approved.
- Tags are compiler output, never client-asserted authority. Route advertisement and exit-node use are disabled for this product; any advertised route is quarantined and alerts — never auto-approved.
- Cell creation is transactional: status remains `provisioning` until Headscale health, deny-default policy checksum, cell identity, and hostile probes pass. Failure leaves no usable credential.
- Tenant deletion is staged: revoke devices, expire nodes/keys, stop enrollment, retain only policy-approved tombstone/audit data, then cryptographically erase cell secrets and backups per retention policy.

### Hostile proof required (fixture-backed)

With tenant A and B in separate cells, prove: A's account token cannot request enrollment for B's `home_id`/`device_id`; A's one-use enrollment credential cannot be redeemed at B's cell; an A node receives no B peer/map/IP data and cannot open B's connector port via direct path or forced DERP; forged tags, B hostnames/IPs/cell URLs, and route advertisements do not cross the boundary; a provisioning capability for A cannot list/mutate B; empty/malformed/missing/stale policy denies traffic (never Headscale's allow-all fallback); restoring A's backup into a clean cell cannot expose B data or keys. These are encoded as `CROSS-*`, `TOPO-*`, `POLICY-*` cases in `threat-cases.json`.

## 5. DERP fleet semantics

- The shared regional DERP fleet relays WireGuard ciphertext for authorized sessions and meters by tenant/device identity. It is not an authorization authority: **a DERP relay must never create reachability that Headscale/cell policy denies** (`derp_cannot_bypass_headscale_policy`).
- DERP sees source/destination node identity or routing metadata, timestamps, sizes, and ciphertext only. No packet payload capture in routine logging; emergency capture is incident-ticketed, time-bounded, least-privileged, and still ciphertext-only.
- A DERP outage degrades only sessions requiring that region; clients retry boundedly and surface relay unavailable. Never bypass through a public DERP or a less restrictive network.
- DERP admission accepts only currently enrolled managed nodes where supported; otherwise network/identity controls apply and the exact upstream behavior must be validated before launch.
- Rate limits, connection/bandwidth quotas, and per-IP/account/enrollment limits protect the fleet; tenant throttling, circuit breakers, egress-budget alerts, region evacuation, and abuse suspension/appeal procedures precede production.

## 6. Home connector contract (supervised Python companion)

The connector is a companion process supervised by the platform service manager (systemd/launchd/Windows Service later). It owns tailnet-only binding, pairing/revocation enforcement, the remote allow-list, and final loopback token injection. Connector readiness requires: daemon loopback reachable, valid local credential permissions, valid current policy, valid bind identity, non-corrupt trust state — otherwise **no listener**.

### 6.1 Locked request decision order

Every new request/stream runs these steps **in this exact order** (encoded as `decision_order` in `runtime/remote_access/route_policy.json`; the validator rejects any reordering, and the connector-core consumer rejects reversed/missing/duplicated order, altered defaults, and every security-relevant nested value that deviates from the canonical Unit-A semantics — including contradictory non-empty prose and altered allowed-template lists — fail closed at load):

1. `authenticate` — establish authenticated connector/device context (device proof valid, connector identity established).
2. `bind` — verify tenant/home/device/cell binding and current pairing.
3. `proof` — validate non-expired/non-replayed client proof (fresh nonce/timestamp window).
4. `policy` — require present, well-formed, **current** policy/revocation state (see §10).
5. `normalize` — parse and normalize method/path **exactly once**; deny ambiguity (§6.2).
6. `allowlist` — match the normalized method+path against the **explicit** remote allow-list; deny unclassified (§6.4).
7. `strip` — strip all remote auth/forwarding/hop-by-hop/host/cookie/proxy credentials (§6.3).
8. `bearer` — **only now** read the local daemon bearer and forward to `127.0.0.1`.
9. `redact` — record the outcome as a stable category; never raw exception text or credentials (§9).

### 6.2 Normalization rules (exactly once, deny ambiguity)

- Percent-encoding: decode once with strict validation; reject invalid/overlong octets and double-encoding that changes the decoded segment set.
- Dot segments: resolve dot/dot-dot after decoding; deny any result that escapes the daemon path root or changes the matched template.
- Duplicate slashes: collapse deterministically and re-evaluate; deny when collapsing changes the template match outcome.
- Query separation: split at the first `?`; query strings never participate in route identity.
- Unicode/control bytes: reject control bytes, NUL, CR/LF injection, and overlong UTF-8 forms in method, path, or headers.
- Absolute-form/authority ambiguity: reject absolute-form request targets (`scheme://authority/path`) and any host/authority ambiguity.
- **Ambiguity is denied.** The connector parses and reconstructs requests; it is never a blind TCP port forward.

### 6.3 Header stripping and bearer injection

- Strip all incoming `Authorization`, forwarding (`X-Forwarded-*`, `Forwarded`), hop-by-hop (`Connection`, `Keep-Alive`, `Transfer-Encoding`, `TE`, `Upgrade` per hop rules, `Proxy-*`), `Host`, `Cookie`, and proxy headers.
- Reject duplicate critical headers and conflicting `Content-Length`/`Transfer-Encoding` framing (smuggling).
- The connector injects the locally read daemon bearer **only** into the reconstructed loopback request to `127.0.0.1` — never into any network-facing frame.

### 6.4 Allow-list semantics

- Remote policy is **explicit allow-by-method+normalized-template** and deny-unclassified. The allow-list is the browser-consumed daemon surface expressed as explicit `{method, path_template}` entries, **minus** routes this contract forbids remotely even though the local SPA consumes them (auth bootstrap/registration and the five THR-327 R1 v1 exclusions below).
- `route-classification.json` `included` (web coverage) is **not** equivalent to remotely allowed; it is an input from which the explicit allow-list is derived and audited. The Swift deny-list approach is evidence of a weakness, not authority (§11).
- Forbidden classes (each with example templates in `runtime/remote_access/route_policy.json`, validated to never overlap the allow-list):

  | Class | Meaning |
  |---|---|
  | `auth_bootstrap_registration` | auth bootstrap + registration-token minting — local-only |
  | `agent_callbacks` | completion/progress, jobs submit, thread reply/decline/dispatch/escalation/compose/post-as-agent, dreams complete, work-hours/schedules spawn, agents manage |
  | `management` | set-executor, agent repos, enrollment administration, runtime switching, org deletion (only explicitly listed SPA settings routes are allowed) |
  | `founder_as_founder` | founder-only + `/as-founder` surfaces, portability reconciliation |
  | `memory_learning_writes` | memory/learning POST/PUT/PATCH/compact/promote/reindex/lifecycle |
  | `artifact_upload_agent_only` | agent-facing artifact upload/list/download, thread attachments |
  | `adapter_administration` | adapter register/submit/approve/reject/bind-profile/delete, custom-cli connect/commit |
  | `executor_registration` | executor/conformance/binary registration |
  | `portability_reconciliation` | org-portability preflight + reconcile |
  | `coding_release_import_cli_only` | fixed coding release import and saved receipt — Founder CLI-only |
  | `unclassified_default_deny` | any route not in `allow`, including all future routes — deny by default |

- THR-327 seq187 R1 v1 remote exclusions: `POST /api/v1/executor-binaries/register`, `POST /api/v1/runtime/custom-cli/{operation_id}/commit`, `POST /api/v1/runtime/use`, `DELETE /api/v1/runtime/adapters/{adapter_id}`, and `DELETE /api/v1/orgs/{slug}` are absent from `allow` (118 entries) and all allowed upgrade templates. Forbidden examples label denials only after an allow miss; they do not override an allow entry. Local access is unchanged.

- Method-awareness: an allowed template permits only its listed method(s); unsupported methods on an allowed path are denied (`method_denied`).

### 6.5 Upgrade semantics (HTTP + SSE/WebSocket)

- HTTP is the baseline surface. SSE and WebSocket are allowed only via explicitly listed GET templates (`upgrade_semantics.sse.allowed_templates` / `.websocket.allowed_templates` in `runtime/remote_access/route_policy.json`); every upgrade template must also be on the allow-list (validator-enforced).
- Unsupported upgrades, unsupported bodies on upgrade surfaces, and non-GET upgrade methods are denied.
- WebSocket: currently **no** daemon WebSocket surface is remotely allowed (`websocket.allowed_templates: []`); any future WS surface must be deliberately added and reviewed.
- Revocation cancels open HTTP/SSE/WebSocket streams immediately (§10).

## 7. Credential taxonomy

Seven distinct credential classes (encoded in `credential-taxonomy.json`; the validator requires all seven with complete fields and obvious non-secret `PLACEHOLDER_*` examples):

| Class | Issuer | Storage/custodian | Single-use/replay | Forbidden exposure |
|---|---|---|---|---|
| `account_session` | Services auth (PKCE) | macOS Keychain on client | short-lived; refresh rotation with reuse detection | logs, connector, Headscale/DERP, home host, fixtures, audit, plaintext network transport, exposure beyond the authenticated Services audience |
| `one_use_enrollment` | Services provisioning worker, cell-scoped | memory/transient; returned once | single-use, ≤10 min; redeemed/expired/revoked → same category as absent | disk config/env, reuse, admin scope, logs, fixtures, plaintext network transport, exposure beyond the authenticated TLS delivery to the intended device |
| `node_device` | client-generated | client Keychain/tsnet state | persistent; re-enroll to rotate; proofs single-use per challenge | Services plaintext, logs, network transmission of the private key material, fixtures, exposure of derived proofs beyond the authenticated audience |
| `connector_device_proof` | connector-generated | connector encrypted local store | persistent; epoch-based; nonce-windowed proofs | Headscale/DERP, Services plaintext, fixtures, daemon-bearer derivation, plaintext network transport, exposure beyond the authenticated Services audience |
| `pairing_authorization` | home-owner approval via Services | connector encrypted store + Services desired state | epoch-bound; lower-epoch replays rejected as rollback | fixtures, logs, audit, daemon bearer, plaintext network transport, exposure beyond the authenticated paired-connector/Services audience |
| `policy_revocation_material` | Services policy compiler/revocation | connector store + cell-pinned artifact | epoch/revision/checksum-bound; stale/future/rollback denied | fixtures, client, logs, audit, daemon bearer, plaintext policy details, exposure beyond the authenticated connector audience |
| `local_daemon_bearer` | daemon runtime on home host (existing token file) | home-only protected file | persistent; connector reads it only for the final loopback hop | network, Headscale, DERP, Services, client, logs, errors, audit, fixtures, remote input, support exports, diagnostics |

**Network transport rule:** remotely presented credentials (account/session, one-use enrollment, node/device proofs, connector device proof, pairing authorization, policy/revocation material) travel **only over encrypted transport (HTTPS/TLS/WireGuard) to their exact authenticated audience** — never in plaintext and never beyond that audience (each class's `network_presentation` in `credential-taxonomy.json` states this). The **local daemon bearer is the only class with an absolute network prohibition**: it never traverses any network in any form and is read/injected by the connector only on the final loopback hop to `127.0.0.1`.

Distinguish: account/session credentials, one-use enrollment credentials, node/device keys, connector device proofs, pairing authorization, policy/revocation material, and the local daemon bearer. **No class is interchangeable with another**; the daemon bearer is never an enrollment, pairing, network, support, or client credential. Fixtures, docs, examples, and tests use only obvious non-secret placeholders (`PLACEHOLDER_*`); sentinel credential shapes (`hrpair_`, `hrreg_`, `Bearer <token>`, PEM private keys, etc.) must never occur in serialized fixtures, validation errors, expected audit fields, or failure details (validator-enforced).

## 8. Failure/audit category taxonomy

Deny/failure categories (encoded in `failure-categories.json`): `identity`, `enrollment`, `cell`, `policy`, `map`, `peer`, `pairing`, `current_device`, `revocation`, `replay`, `expiry`, `route`, `method`, `normalization`, `relay`, `direct`, `transport`, `local_daemon`, `internal`, `unknown`.

Audit categories are a fixed enumerated set of stable lowercase snake_case identifiers (`enrollment_denied`, `revocation_stream_closed`, `normalization_denied`, …). Rules:

- **No cross-tenant existence oracle.** Paired cases (target exists vs target absent) must produce identical deny and audit categories **and identical externally visible failure detail**; a denied request never reveals whether a tenant/cell/home exists. This extends to credentials: an absent credential and a consumed/replayed one are externally indistinguishable (see the `CRED-003`/`CRED-003b` pair).
- **Redaction.** Audit fields, failure details, error responses, and logs contain category-level prose only: no raw exception text, no tracebacks, no file/line references, no request paths/bodies, no cookies, no authorization headers, no credential material, no full IPs unless an approved retention policy requires them.
- **Internal/unknown failures** are redacted to category and treated as deny.

## 9. Revocation ordering

- Revocation is a saga with a monotonic `revocation_epoch`. Services denies new sessions/enrollment; Headscale expires/deletes the node; the **connector durably denies and closes live streams**; the client clears local provider/session state.
- Ordering: connector deny/close happens **first or atomically with** durable desired-state application, and **before** network-node removal. **Never report success before required acknowledgements.** Timeout means `revocation_pending` and remote access remains connector-denied.
- The connector core applies revocation through **one authoritative transaction** (`RevocationCoordinator.revoke` in `runtime/remote_access/revocation.py`): the epoch must advance (rollback rejected before any side effect), then every open HTTP/SSE/WebSocket handle is closed through the stream registry **fail closed** — the registry seals every externally retained wrapper FIRST, so even a raising transport `close()` leaves the retained handle irrevocably rejecting receive/send (never readable, writable, or untracked; the failed stream ids are surfaced as `RevocationIncomplete` outcome evidence without claiming physical closure) — then trust-state revocation is applied atomically. `TrustState._apply_revocation` is private and reachable only through this transaction; the old public `apply_revocation` bypass is removed. If a handle close fails, the revocation is still applied (the deny side is the safe side) and surfaced as `RevocationIncomplete` carrying the applied epoch — state is never left ambiguously advanced.
- **Concurrent revocations are serialized and the complete cleanup terminal result is shared/persisted** (TASK-5867): the stream registry runs the transport cleanup exactly once and persists the failed stream ids; every concurrent waiter observes the same terminal result (no lock is held while waiting, and transport-close callbacks never run under a lock, so a callback that re-enters the transaction on the same thread fails closed rather than deadlocking). **No caller may return success while an in-flight or completed cleanup failure relevant to the sealed generation is unreported**: a racing higher-epoch revoke can never treat an in-flight closure as a successful idempotent no-op, and every later revoke that would otherwise succeed re-surfaces the persisted failed ids as `RevocationIncomplete`. Seal-first fail-closed byte safety, monotonic epochs, rollback-before-side-effects, idempotency, and deterministic outcomes are preserved.
- **Admission and every ownership/membership mutation share ONE atomic lifecycle boundary** (TASK-5874, extended by the THR-097 Unit-C fresh lifecycle redesign): the stream registry's single lifecycle lock guards BOTH the sealed flag and registry membership. Every public membership mutation (`open` admission, duplicate-id replacement, `close(stream_id)` single close, the retained-wrapper public `close`, and `close_all` revocation) performs its membership transition AND the seal of every affected public wrapper in ONE critical section — **the seal of the affected wrapper(s) is atomic with the membership transition, before membership/ownership can escape** — and runs physical transport close/open callbacks OUTSIDE the lock but **inside the revocation acknowledgement barrier**. An admission is **successful only if it is fully registered before the seal**; any admission not fully registered before the seal **fails closed and never returns a usable wrapper** — even when transport allocation or callbacks raced. A pre-seal registration (and a pre-seal single-close or replacement whose wrapper was sealed under the boundary) is included in the revocation acknowledgement: its wrapper is irrevocably sealed and its required physical-cleanup outcome is **terminal and acknowledged before `close_all` success**. Once a handle is passed to `open` the registry owns its cleanup; the fail-closed admission closes the unregistered allocated transport itself (never leaked, never returned), and the gateway never double-closes a handle the registry owns. Transport open/close and duplicate-replacement callbacks **never execute under the lifecycle lock** (no lock-across-callback deadlock or re-entrancy hazard), and failure mapping stays stable and redacted. **Same-thread re-entrant `close_all` invoked from an unfinished transport cleanup callback MUST return fail-closed non-success** (founder ruling THR-097 seq140): the re-entrant call is rejected with the public API's existing non-success representation (a `RuntimeError`, mirroring the coordinator's same-thread re-entrancy rejection) BEFORE any seal, membership transition, or acknowledgement publish — it may not exclude its own in-flight cleanup and publish success, may not mark `_cleanup_done` with an incomplete failed-id set, and may not erase a callback failure that becomes terminal after the re-entrant call. The caller retries `close_all` from a normal context once its callback's transport close is terminal (no wait on the thread's own stack frame, so there is no self-deadlock). A transport-close callback re-entering `close_all` while ANOTHER caller's cleanup is in progress is likewise rejected with non-success — it must never wait on the shared completion event (that would self-deadlock the acknowledgement barrier). Barrier-tracked explicit-close failures are **persisted on the registry** and folded into the terminal failed-id set before publish, so a callback failure that becomes terminal after a re-entrant rejection is re-surfaced by every later `close_all`/`revoke` — never erased behind a rejected re-entry (REV-007/REV-008).
  - **Linearization points and permitted outcomes (both orderings).** For every membership mutation the ordering is total because seal and membership transition are one critical section. (1) **Mutation linearizes first**: the mutation's seal+membership transition completes before the revocation seal — the affected wrapper is irrevocably sealed/unusable before the seal can observe it; where the mutation removes membership, its outside-lock transport close remains **inside the revocation acknowledgement barrier**, so `close_all` cannot publish success until that transport close is terminal (success or recorded failure) and acknowledged by the mutation's caller; where the mutation adds membership, the registration is included in the revocation snapshot and revoked with it. (2) **Revocation seal linearizes first**: the mutation observes the sealed registry — an admission fails closed and never returns usable; a single close / retained-wrapper close is an idempotent no-op that never double-closes the transport (the revocation snapshot owns the transport close); a duplicate replacement fails closed without touching the sealed registry. `close_all`'s success additionally requires every snapshot transport close to be terminal and acknowledged and every in-flight outside-lock close that linearized before the seal to be terminal — **revocation never reports success early**. Permitted observations are encoded machine-readably in threat cases **REV-004** (admission vs seal), **REV-005** (single-close vs seal — close linearizes first; transport close acknowledged before revocation success), **REV-006** (single-close vs seal — seal linearizes first; close is an idempotent no-op, no double close), **REV-007** (same-thread re-entrant `close_all` from an unfinished transport cleanup callback fails closed with non-success — never success) and **REV-008** (a callback failure that becomes terminal after the re-entrant rejection is persisted and re-surfaced — never erased), and the complete implementer-owned matrix (every discovered ownership/membership mutation × both orderings × success/failure) is the machine-readable fixture `tests/contract/managed_remote_access/lifecycle-matrix.json` validated by the contract suite.
- Policy/revocation state must be present, well-formed, and current before any request is authorized. Empty, malformed, stale, future, rollback, compiler-failed, and apply-failed states fail closed; the last valid non-expired policy is not a substitute for a missing current one beyond a separately founder-approved bounded grace, and otherwise the connector stops listening.

## 10. Direct path and forced-DERP semantics

- Nodes receive only the peer/map data their cell policy grants. NAT traversal attempts direct UDP first; if direct fails, the transport uses a HappyRanch DERP region.
- Acceptance must prove both paths. **Forced relay must be deterministic** (lab firewall/netcheck controls plus client evidence showing the selected DERP region), never inferred from success.
- Direct-path denial and deterministic forced-DERP denial are distinct fixtures (`direct_path_denied`, `forced_derp_denied`); DERP cannot bypass Headscale/cell policy (`derp_no_bypass`).

## 11. Observed-vs-required behavior (Swift legacy)

- **Observed today:** `app/mac/Sources/HappyRanchSupervisor/SurfaceAllowList.swift` is a **deny-list** gate (deny known-bad routes, allow the rest), mirroring `tests/contract/route-classification.json` via its drift-guard test. `HomeConnector` (Swift) injects the daemon bearer on loopback and enforces pairing via `RealPairingStore`. The Swift implementation is legacy evidence of the *intent* (remote SPA surface, bearer on final hop, pairing/allow enforcement), not authority for the *form*.
- **Required:** explicit allow-by-method+normalized-template with deny-unclassified; ambiguity-denying normalization; header stripping + bearer injection on the final hop only; current-device/policy/revocation-epoch enforcement; fail-closed on every policy/identity/daemon anomaly. A new daemon route is **never** remotely reachable merely by being browser-consumed locally.
- **Known Swift weaknesses this contract corrects (not canonizes):** deny-list orientation (new routes allowed by default); `contains`-based segment patterns that can over-match; auth bootstrap not structurally excluded from the remote surface; legacy unprefixed forms retained for defense-in-depth rather than normalization-exactly-once; no normative credential taxonomy separating the daemon bearer from enrollment/pairing material; no normative failure/audit category taxonomy.

## 12. DIY lane

Supported DIY remains an additional provider lane terminating at the **same connector contract** and allow-list, without Services entitlement or infrastructure. Provider state is namespaced; switching requires explicit user confirmation, fresh enrollment/pairing, cleanup proof; managed credentials never become DIY configuration or vice versa. Managed is not a limit imposed on DIY; DIY is never silently migrated into Services.

The Supported-DIY product adapter (THR-097 Unit 3A) is **IMPLEMENTED** — see §20 for the customer-owned-network adapter contract (explicit local pairing/re-pairing ceremony, customer-network configuration, digest-only credential storage/removal, revocation/lost-device/recovery flows, truthful lifecycle states, and the real-network acceptance with its honest residual gaps).

## 13. State/persistence requirements (schema-agnostic)

This contract deliberately does **not** select a persistence schema (that is a founder-gated schema decision). Required properties only:

- Connector identity/private key in OS credential storage where practical; non-secret registry in a versioned store under the runtime root with owner-only permissions.
- Atomic replace/fsync, corruption detection, rollback-safe migrations, and crash-safe application of trust updates. The local non-normative recovery aid additionally binds the snapshot to a companion monotonic generation/digest anchor (`<state>.anchor`) so replayed older snapshots are rejected across restart; see §19 for the exact crash-consistency/rollback contract and its honest limit (a determined actor able to replace both local files is a Units 4-5 control-plane matter).
- Never co-mingle connector state with daemon token contents or mutable Services caches.
- Connector state is recoverable by re-enrollment; it is not silently reconstructed from Headscale alone.

## 14. Versioning

- The wire contract and the route-policy artifact are **versioned independently** from the daemon API. First frame carries protocol version, tenant/home/device IDs, authorization epoch, client nonce, timestamp window, requested stream type, and proof — never the daemon bearer.
- The route-policy artifact is generated from the daemon route inventory and pinned with a version + signature/hash; startup validates compatibility. Unknown routes/methods are denied; policy update failure keeps the last valid non-expired policy only within the separately approved bounded grace, otherwise the connector stops listening.
- Fixtures carry `version` + `status: normative-contract`; changes to the contract update fixtures and this document together in one PR.

## 15. Swift retirement/conformance expectations

- Freeze the Swift home connector as legacy; accept only security fixes.
- Conformance of future implementations is judged against **this contract and its fixtures**, not against Swift behavior. Differential tests may compare intended parity, but Swift is not the authority.
- Do not run both listeners simultaneously; validate macOS-home with the Python companion while Swift remains rollback-only.
- Removal of Swift `HomeConnector`/`RealPairingStore` and obsolete tests happens in a dedicated retirement PR after conformance, migration/re-pairing evidence, and rollback evidence.
- Never copy raw legacy `hrpair_` values into the managed verifier store by default; explicit re-pairing is safer unless a reviewed migration proves binding and revocation semantics.

## 16. Implementation status and out-of-scope merge units

This contract PR covered **merge unit A** (normative contracts, threat fixtures, validator tests, doc parity). Subsequent implementation status (tranche lettering per TASK-5766; phase-unit numbering per TASK-5724 §18):

- **Portable connector core (TASK-5724 phase unit 2 = tranche merge unit C) — IMPLEMENTED** by merge unit C (TASK-5842): `runtime/remote_access/` (strict parser/normalization, versioned route-policy consumer with schema/digest/version/staleness fail-closed drift **and the locked nine-step decision order, default behavior, every security-relevant nested normalization/header-stripping/upgrade value by exact canonical equality (contradictory non-empty prose and altered allowed-template lists rejected at load), forbidden classes, and operational state validated at load — unknown states never treated as active**, connector identity + device-proof verifier seam, current authorization/revocation with live-stream closure **through one authoritative `RevocationCoordinator` transaction that seals the stream registry fail closed before applying trust-state revocation, serializes concurrent revocations, and shares/persists the complete cleanup terminal result — no caller returns success while an in-flight or completed cleanup failure relevant to the sealed generation is unreported (TASK-5867); admission and revocation share one atomic ownership boundary — the sealed-flag check and registration are one critical section, the seal (the linearization point) precedes the live-stream snapshot, any admission not fully registered before the seal fails closed and never returns a usable wrapper, and transport open/close and duplicate-replacement callbacks never run under the lifecycle lock (TASK-5874)**, allow-list enforcement, remote-auth/hop-by-hop stripping, daemon-credential-provider seam, and a loopback-only forwarding abstraction **whose boundary normalizes every forward/open/stream failure — including connection refusal, timeouts, and hostile exception text — into stable Unit-A deny categories and deterministically closes partial resources**) plus `tests/remote_access/` (focused, adversarial, and checked-in mutation tests consuming the Unit-A fixtures; loopback-only test harness; in-memory persistence abstraction only). It adds **no** tailnet or externally reachable bind, **no** Headscale/DERP/Services integration, **no** durable persistence schema/migration, and **no** packaging/service installation.
- **Hostile tenant-isolation runtime harness (tranche merge unit B)** — IMPLEMENTED at `labs/tenant_isolation/` (see §18); it consumes the same fixtures and shares the fail-closed contract.
- **Linux supervised connector packaging (TASK-5724 phase unit 3)** — IMPLEMENTED (TASK-5972, fix-forward TASK-5992/TASK-5999, second fix-forward TASK-6006): systemd lifecycle + permissions + local diagnostics + upgrade/recovery + a LAB-ONLY provider adapter, in `runtime/remote_access/` (`state_store.py`, `readiness.py`, `systemd_unit.py`, `service_manager.py`, `lab_provider.py`, `supervisor.py`, `cli.py`; additive `SystemdCredentialProvider` in `credentials.py`), with tests at `tests/remote_access/` (deterministic fail-closed unit battery + real user-systemd conformance under `-m integration` gated on an operational probe with explicit skip reasons). The reviewer fix-forward added the founder-approved non-database companion monotonic generation/digest anchor (THR-097 seq163) that rejects replayed older snapshots across restart, made `READY=1` conditional on a proven listener start, made the hardened system-mode lifecycle coherent (managed-directory install + automatic `CREDENTIALS_DIRECTORY` consumption), and added real-supervisor conformance that launches the actual rendered `ConnectorSupervisor`. The second fix-forward (TASK-6006) made the managed snapshot+anchor pair authoritative across install/reinstall (source is only an initial seed; stale/conflicting source pairs are refused, never rolled back) and made provider-less `run` configurations fail closed at startup (never `READY=1`). See §19 for the Linux packaging contract.
- **Supported-DIY customer-owned-network adapter (TASK-5724 phase unit 3A)** — IMPLEMENTED (TASK-6032): the production customer-owned-network (DIY) provider adapter and bounded DIY product path, in `runtime/remote_access/` (`pairing.py`, `diy_provider.py`, `network.py`, shared serving in `httpd.py`; additive optional `credential_digest`/`pending_pairings` envelope fields; `ConnectorConfig.diy`; CLI ceremony commands `pair`/`list-devices`/`revoke`/`remove-device`/`pairing-status`/`recovery` and `run --diy`). See §20 for the full contract.
- **Simplified managed Linux lifecycle (THR-327 seq187/227)** — SHIPPED in PRs #1362, #1364, #1369, #1376, #1381, #1383, #1386, #1390 and #1394: foreground notify/watchdog supervision; three-state consumed-credential restart admission and ambient tsnet-auth refusal; single-use `LoadCredential=` enrollment handoff; bounded installer/drift/uninstall; the exact `/var/log` syslog-gid ancestor exception; shared-lock trust-state reads and safe lock validation; post-READY loss diagnostics; blocking service stops before uninstall reload; and the manual M1 workflow/driver. M1 **PASSED** on main `455c9c5b689fa25f625e2df8cae1b551c2a1de86` ([run 42978877282](https://github.com/t-benze/happyranch/actions/runs/42978877282)); §19 records the bounded evidence and unexecuted acceptance.
- **Lab capacity spike (phase unit 4 / tranche unit D)** — deferred by founder THR-097 seq108; its retained PR #733 is closed-unmerged and its partial CI-runner artifacts support no capacity, SLA, DERP-share, economics, or pricing claim.
- Services domain/API design + additive schema, tenant-cell orchestrator, macOS managed enrollment, managed trust sync, DERP operations slice, signed end-to-end beta, macOS-home/Windows-home conformance, Swift retirement, production readiness.

No production provisioning, deployment, dependency, schema, auth, or permission change is authorized by this contract or by the connector-core skeleton.

## 17. Fixture inventory and validation

| Fixture | Contents |
|---|---|
| `runtime/remote_access/route_policy.json` | locked decision order; normalization/header/upgrade semantics; forbidden classes with examples; explicit allow-list (118 method+template entries (123 before the five R1 removals) derived from the browser-consumed daemon surface minus remote-forbidden auth bootstrap and the five THR-327 R1 v1 routes) |
| `tests/contract/managed_remote_access/credential-taxonomy.json` | the seven credential classes with issuer/subject/storage/lifetime/single-use/replay/rotation/revocation/forbidden-exposure fields and `PLACEHOLDER_*` examples |
| `tests/contract/managed_remote_access/failure-categories.json` | deny + audit category taxonomies and the existence-guard rule |
| `tests/contract/managed_remote_access/threat-cases.json` | 61 cases: 3 positive controls + 58 hostile negatives covering every mandated scenario class, with existence-guard pairs (including the absent-vs-consumed credential pair `CRED-003`/`CRED-003b`) and the lifecycle ownership boundary races (`REV-004` admission-vs-seal; `REV-005` single-close-vs-seal, close first; `REV-006` single-close-vs-seal, seal first; `REV-007` same-thread re-entrant `close_all` from an unfinished transport cleanup callback fails closed with non-success, never success; `REV-008` a callback failure that becomes terminal after the re-entrant rejection is persisted and re-surfaced, never erased) |
| `tests/contract/managed_remote_access/lifecycle-matrix.json` | the exhaustive lifecycle ownership matrix: every discovered public membership mutation (`open` admission; post-seal admission rejection; duplicate-id replacement; explicit `close(stream_id)`; retained-wrapper public close; missing/idempotent close; bulk `close_all`; transport-driven self-close/EOF/error; re-entrant callback close/open/close_all; concurrent `close_all` waiters; `RevocationCoordinator.revoke`) crossed with revocation in both deterministic orderings (mutation linearizes first vs revocation seal linearizes first) and transport-close success/failure, stating the exact linearization point, the atomic seal+membership transition, callback scope (outside locks, inside the revocation acknowledgement barrier), and the permitted/denied outcome for every cell — including the THR-097 seq140 founder ruling that same-thread re-entrant `close_all` from an unfinished transport cleanup callback MUST return fail-closed non-success (never success, never an incomplete failed-id publish) with the callback failure that becomes terminal after the rejection persisted and re-surfaced |
| `tests/contract/test_managed_remote_access_contract.py` | semantic validator (stdlib + pytest): schema exactness, decision-order lock, allow-list well-formedness/uniqueness/daemon-snapshot consistency/forbidden-overlap rejection, credential-class completeness, placeholder hygiene, encrypted-transport-to-audience transport rules, category-taxonomy membership, hostile⇒denied + positive-control⇒allowed enforcement with a checked-in hostile→allowed mutation proof, threat-matrix coverage completeness, redaction checks, sentinel-credential scan (fixtures + validator error messages), existence-pair identity including identical visible failure detail |

`scripts/check_remote_access_policy.py` is a stdlib-only static check in the required **Source Boundary Lint** job. It parses the independent locked forbidden-class set in `policy.py` with `ast` (without importing runtime), checks equality with the shipped policy, rejects the five R1 pairs in HTTP/SSE/WebSocket allow lists, rejects a second tracked policy copy, and checks the labs manifest SHA-256 pin. The runtime lock still rejects altered forbidden-class sets at load. The former Python validator listed above is retired.

Validators are semantic, not tautological snapshots: the normative invariants are hard-coded in the test module and the fixtures must encode them. They reject missing/unknown required fields, duplicate/ambiguous cases, malformed methods/paths/ordering, secret-bearing examples, and incomplete hostile matrices.

## 18. Parity pointers

- `docs/agent-guides/contracts/remote-access-and-remote-jobs.md` — maintained managed/Supported-DIY contracts, shipped Linux lifecycle and bounded M1 receipt; linked from `AGENTS.md` and its `CLAUDE.md` compatibility symlink.
- `docs/specs/README.md` — this spec is indexed as `current`.
- Connector core implementation: `runtime/remote_access/` (portable supervised Python connector skeleton + Linux supervised connector packaging, loopback-only harness + LAB-ONLY conformance adapter) with `tests/remote_access/`.
- Hostile tenant-isolation runtime harness: `labs/tenant_isolation/`.
- The web OpenAPI coverage test (`web/src/test/openapi-coverage.test.ts`), the Swift drift-guard, and `tests/contract/route-classification.json` are **unchanged** consumers/inputs; this contract reads them but does not modify them.

## 19. Linux supervised connector packaging contract (phase unit 3 — implemented)

### Scope and status

The original phase unit 3 (TASK-5972) shipped the supervised Linux packaging for the connector core: systemd-managed lifecycle with a least-privilege service user/filesystem posture, the five-gate readiness contract, secure local credential-provider and trust-state-store implementations through the already-approved protocols, local diagnostics, upgrade/rollback, and a clearly LAB-ONLY provider adapter sufficient for Mac-client → Linux-home conformance. That original slice included no tailnet/Headscale/DERP/Services integration, managed enrollment, tsnet flip, telemetry, new top-level dependency, permission-model change or production provisioning. The later THR-327 managed Linux lifecycle and enrollment handoff are documented below; broader managed acceptance remains bounded by M1. **The lab provider adapter is not a product or Supported-DIY lane and does not close THR-034** (its static lab device proof, explicit lab bind address, and `lab_only` gating are conformance vehicles only).

### Fixed invariants preserved

- The daemon stays loopback-only; the connector forwards to **literal `127.0.0.1`** only and injects the daemon bearer on the final hop (existing `HttpLoopbackForwarder` contract; managed Linux system-mode readiness uses the per-connection root-verifier resolve/connect/confirm sequence below, and all lanes refuse any other host).
- **No listener unless ALL five readiness gates pass**: daemon loopback reachability, credential permissions (0600 owner-only file or systemd `LoadCredential=` injection), current policy (`RoutePolicyConsumer.require_current`), bind identity (configured vs trust-state identity exact match), and non-corrupt trust state. Any failure = no listener; readiness loss after READY = immediate listener stop and nonzero process exit for systemd recovery (fail closed).
- The connector owns the allow-list and atomic fail-closed revocation (existing `ConnectorGateway`/`RevocationCoordinator`); revocation persists across restarts through the local trust-state store.
- No daemon plaintext at Headscale/DERP (unchanged; control-plane units are outside this unit).

### Least-privilege systemd posture

System-mode unit renders: dedicated unprivileged service user/group, empty `CapabilityBoundingSet=`/`AmbientCapabilities=`, `NoNewPrivileges=yes`, `ProtectSystem=strict` with explicit `StateDirectory=`/`RuntimeDirectory=`/`LogsDirectory=`, `ProtectHome=yes`, `PrivateTmp=yes`, `PrivateDevices=yes`, `ProtectKernelTunables=yes`, `ProtectKernelModules=yes`, `ProtectControlGroups=yes`, `RestrictSUIDSGID=yes`, `RestrictRealtime=yes`, `LockPersonality=yes`, `MemoryDenyWriteExecute=yes`, `RestrictAddressFamilies=`, `SystemCallArchitectures=native`, `UMask=0077`, `Type=notify` + `WatchdogSec=` + `Restart=on-failure`, with daemon credential custody selected by the lane (the token VALUE is never rendered in the unit). Managed Linux system mode preserves main's service-owned 0600 `/etc/happyranch/daemon.token` copy, read by `FileDaemonCredentialProvider`; its connector unit has no daemon `LoadCredential`. Root provisioning copies the validated input, default `<data_home>/daemon.token`, into that `/etc` file, so the service user never reads the release data home. Other systemd lanes retain their existing optional `LoadCredential=daemon.token:<daemon_token_path>` injection; the sidecar's enrollment `LoadCredential` remains separate and unchanged. User-mode renders omit the directives the user manager cannot apply (`PrivateDevices=`, `ProtectKernelModules=`, capability directives) — verified on real systemd (Ubuntu 26.04) that user units carrying them fail to start.

The managed Linux root verifier is separate from the network-facing connector and reads no bearer. Its existing `PrivateTmp=yes`, `PrivateDevices=yes`, kernel protections, `ProtectSystem=strict` and `ProtectHome=read-only` remain. Provisioning and install reject data homes hidden or made inaccessible by that rendered namespace: `/tmp`, `/var/tmp`, `/dev`, `/usr/lib/modules`, `/proc/kallsyms`, `/proc/kcore`, `/proc/kmsg`, `/dev/kmsg`, and their descendants. The renderer and installer consume one directive/hidden-path table, so the rejection set follows the rendered hardening. Diagnostics name the path and directive. The existing absolute no-symlink traversal precedes comparison, and target-owner checks remain; symlinked parents are refused, never resolved into an allowed alias. Existing DEV-home, `/etc` and `/var` exclusions still apply. Read-only `/home` remains supported; no data-home bind mounts or hardening exceptions are added.

### Local trust-state store (schema-agnostic)

`AtomicFileTrustStateStore` satisfies the already-approved `TrustStateStore` protocol with a versioned non-normative envelope: atomic replace + fsync (temp file, rename, directory fsync), owner-only file `0600` + directory `0700`, sha256 corruption detection, strict payload validation (unknown keys, bool/string epochs, naive datetimes, device-key mismatches, identity drift, symlinked/directory paths all fail closed), missing = first-run default (fresh deny-all), and present-but-corrupt = fail closed (corruption could erase a revocation). It is NOT the founder-gated managed persistent schema: no database, no migration machinery, no cross-version schema contract — it is the local recovery aid contract §13 permits, replaceable by the future founder-gated store. Revocation persists across restarts (a revoked device is still denied after a fresh process re-loads the store).

**Companion monotonic generation/digest anchor (founder approval THR-097 seq163).** Since the reviewer-flagged fix-forward (TASK-5992/TASK-5999), the snapshot is bound to a companion anchor at `<state>.anchor` — owner-only, atomic, schema-agnostic/non-normative, and OUTSIDE the replaceable snapshot. `load()` accepts a snapshot only when (a) the envelope `generation` equals the anchor's generation and (b) the anchor's `snapshot_digest` (sha256 over the exact snapshot bytes) matches. A previously valid OLDER snapshot replayed after a newer revocation/generation — including across a new store/process instance — is deterministically rejected. Missing/mismatched/corrupt/stale anchors, partial snapshot/anchor pairs (one file missing), symlinked anchors, and loose anchor permissions all fail closed.

**Crash-consistency / rollback contract.** Each file (snapshot, anchor) is written atomically; the pair is updated snapshot-first then anchor, so a crash between the two writes leaves a mismatched pair that `load()` rejects — never a silently-accepted stale state. Recovery is an explicit operator action: restore a consistent (snapshot + anchor) pair from backup, or delete BOTH files to factory-reset to the first-run deny-all default (partial deletion of one file fails closed). `save()` never writes a generation at or below the anchored one. **Honest limit:** a local companion anchor detects accidental or partial local rollback (backup restore, half-copied state directory, botched upgrade) and rejects naive replay across restart; it does NOT resist a determined actor who can replace BOTH local files — authoritative rollback protection for the managed lane is a Units 4-5 control-plane responsibility (the control plane already knows the revocation epoch) and is out of scope for this Unit-3 local mechanism.

**Read/publication synchronization (THR-327 seq187/227).** `load()` acquires `LOCK_SH` on the existing stable owner-only `<state>.lock`; `transaction()` and `save()` retain `LOCK_EX` for the entire snapshot-first/anchor-second publication. Acquisition uses a no-follow, nonblocking open and validates the descriptor as a regular, single-link, current-owner, owner-only inode distinct from both the snapshot and configured anchor. Unsafe lock inputs refuse with `StateStoreError`, without repairing lock metadata or changing pair-file metadata. Readers cannot sample that in-progress interval. A load on the same store by its exclusive owner thread reuses that lock without reacquisition; other threads and processes acquire their own shared lock. The existing bounded acquire applies to readers too: timeout raises `StateStoreError`, never a silent default or empty state. All stable-pair validation remains, including symlink/permission checks, partial/corrupt/torn/replayed refusal and generation/digest binding; a lock alias cannot turn a loose-permission pair into an accepted pair. A crashed writer's genuinely mismatched pair still refuses after lock release; no pairing, bearer, access-check or failed-client-request retry semantics change.

### Readiness gates (no listener unless all pass)

1. `daemon_loopback` — in managed Linux system mode, ask the socket-activated root verifier to resolve the current random release port from `<data_home>/daemon.port`, connect to literal `127.0.0.1`, then confirm the established connection's exact four-tuple is owned by the active release unit's MainPID. Fresh unit identity, uid/start-time and socket ownership evidence is required per connection, including every readiness probe and later HTTP/stream connection; no successful result is cached. Port 8765, configured excluded ports, missing/unsafe metadata or failed ownership evidence refuse without a fixed fallback. macOS, DIY and lab lanes retain the configured fixed-target TCP probe; every lane refuses non-loopback upstream hosts.
2. `credential_permissions` — the configured credential provider reads a non-empty bearer (missing/unreadable/loose-permission/symlinked fails closed).
3. `current_policy` — the route-policy consumer is present and `require_current` passes (empty/malformed/stale/future/rollback/compiler/apply-failed all fail closed). Missing or unreadable policy files, invalid JSON, schema-invalid envelopes, and consumer validation failures are expected local policy-load failures: `run`, `readiness`, and `diagnose` normalize them to the stable secret-free `policy_malformed` gate denial, expose no listener, and keep the pre-READY loop alive for recovery within `TimeoutStartSec`; after READY they stop admission and exit nonzero for systemd recovery. They never emit raw exception text, traceback, file/line references, paths, or policy values. Unexpected programming defects still propagate.
4. `bind_identity` — configured connector identity present and exactly matching the loaded trust-state identity.
5. `trust_state` — the store loads a non-corrupt state (present-but-corrupt/loose/unreadable fails closed).

The supervisor runs these before binding and continuously. `READY=1` is emitted once, only after the listener is bound and its serving thread is alive. Before READY, expected operational bind failures report STATUS and retry within the rendered `TimeoutStartSec=120`; systemd terminates a startup that never becomes ready. After READY, readiness or listener/thread loss stops admission, sends `STOPPING=1`, and exits nonzero. Both post-READY loss exits emit only failing gate names and provider/listener/thread booleans to the journal and STATUS alongside the fixed loss reason; exception text, paths, state values and credentials are excluded. systemd owns restart; there is no STOPPING-then-READY loop. Healthy persisted-revocation rotation remains serialized with start, notification and shutdown, and retains the one-shot registry semantics. A provider-less run is still rejected at startup (`ConnectorConfigError`, CLI exit 1); unexpected defects propagate.

The Linux sidecar foreground command is `happyranch-tsnet-sidecar --config /absolute/config.json`. It uses the existing sdnotify dependency, emits READY only after the bounded `Server.Up` wait and all existing sidecar startup gates, sends watchdogs at `WATCHDOG_USEC/2` when `WATCHDOG_PID` selects this process, emits STOPPING and calls Stop on SIGTERM/SIGINT, and exits nonzero on startup/serving failure. New config reads use nonblocking/no-follow opens and require a regular file. It contains no supervisor/restart layer.

Both rendered services are `Type=notify`, with `Restart=on-failure`, `RestartSec=1` and `WatchdogSec=30`. The sidecar and legacy/other connector renderings retain `StartLimitIntervalSec=300`/`StartLimitBurst=5`. The fixed managed-identity connector uses `StartLimitIntervalSec=0` (no start-rate limit), with `StartLimitBurst=5` still rendered; see [THR-327 renewal unit upgrade](../agent-guides/contracts/remote-access-and-remote-jobs.md#thr-327-renewal-unit-upgrade-task-19228) for its retry and existing-host upgrade behavior. For the limited system-mode connector, crashes after READY get the full five starts in 300 seconds; when that connector fails before READY, the `Upholds`/`BindsTo` pair adds start-limit checks, so restarts can be refused after as few as three real starts. That limited unit stays failed until the same explicit `reset-failed`/start recovery; a refused unit may report `Result=signal`, and its journal’s `Start request repeated too quickly` line identifies the refusal. The prior 30/60/120s backoff (3/600s) belonged to the removed Go supervisor and is superseded; systemd is the only supervisor. The connector starts first: the sidecar has `After=` plus `BindsTo=happyranch-connector.service`; the system-mode connector adds `Upholds=happyranch-tsnet-sidecar.service` (systemd >= 249) to bring the bound sidecar back after connector recovery. Both have `PartOf=happyranch-managed.target`; the target Wants both, and intentionally stopping it stops the connector and its Upholds relationship. Every existing hardening directive is retained. The sidecar alone adds `AF_NETLINK` because tsnet Linux netmon subscribes to route/interface changes; the connector retains AF_INET/AF_INET6/AF_UNIX only.

Same-boot recovery acceptance is defined by `.github/workflows/managed-m3.yml` and `scripts/ci/m3_recovery.sh` and remains **UNEXECUTED** until that main-only manual workflow passes. Its M2 config selects the legacy connector rendering, so its finite-limit assertions do not describe the current managed-identity connector; see [THR-327 renewal unit upgrade](../agent-guides/contracts/remote-access-and-remote-jobs.md#thr-327-renewal-unit-upgrade-task-19228). It reuses M2 provisioning and real-daemon tailnet requests and observes, in order, connector SIGKILL, sidecar SIGKILL with saved node identity/no new enrollment, connector watchdog timeout after SIGSTOP, intentional stop/start, the shipped start-limit exhaustion and explicit reset/start, daemon-fixture restart without reinstall, and uninstall/purge residue. Each recovery requires both services notify-READY and a paired real-daemon tailnet HTTP 200; unit properties and journals are retained per step. Step 5 crashes the running (READY) connector exactly five times and proves start-limit refusal from the connector journal. Only steps 4 and 5 explicitly start product services after a fault; a sidecar left stopped by `BindsTo=` fails acceptance without a harness workaround. Start-rate accounting is reset on both units at the beginning of fault steps 1–4 and 6 so previous starts do not consume another fault’s budget. VM reboot acceptance is separately defined by `scripts/ci/m3_reboot.sh` and the host-side Cloud Assistant runner `scripts/ci/m3_reboot_aliyun.py`. It remains **UNEXECUTED** until the exact published head completes two passes on an explicitly authorized disposable Ubuntu 24.04 VM. Each pass installs/pairs, observes both notify services automatically READY after a changed boot ID without issuing a product start, reuses the saved pairing credential for a real-daemon tailnet 200, and compares Headscale node keys/IDs/IPs/count plus consumed enrollment metadata and marker. It then disables/stops the managed target, reboots again, samples both services inactive/dead with zero restarts for at least 30 seconds, explicitly re-enables/starts the target, and purges with M2 residue checks. Only test fixture units (Headscale, daemon, peer tailscaled) are enabled for boot; state and phase logs live under `/var/lib/happyranch-m3`, not temporary storage. Product units and recovery limits are unchanged. Previous/current boot journals and properties accompany each pass; this driver adds no GitHub trigger or required check. See [the VM runbook](../operations/ci-m3-reboot.md) for invocation, failure handling and evidence.

The shipped managed installer below provides fresh-host installation, post-start drift observation, uninstall and the enrollment credential handoff. Consumed-credential restart admission (THR-327 seq187/227) is implemented after the existing no-symlink and owner-directory gates: (1) a valid marker plus exact credential ENOENT starts with an empty auth key to reuse tsnet state, without re-running consumption or rewriting/recreating the marker; (2) marker plus any present credential entry (including a dangling symlink) refuses without reading the credential; (3) marker ENOENT preserves one-time validation, reading, redemption, durable consumption commit and credential deletion. Other marker/credential lookup errors fail closed. A trusted marker must be regular, current-user-owned, mode `0600`, and contain exactly the existing SHA-256 digest of `RoleIdentity + NUL + ControlURL` followed by a newline; marker reads use `O_NOFOLLOW|O_NONBLOCK` and verify the opened regular file. The production tsnet adapter refuses enrollment and restart before tsnet construction if `TS_AUTHKEY`, `TS_AUTH_KEY`, `TSNET_FORCE_LOGIN` or `TS_DEBUGSYSPOLICY_AUTH_KEY` is set, including empty values; its error names the variable and asks that it be unset without exposing its value. Only the explicitly passed credential may supply an auth key; restart reuses the configured persistent node state. Restart retains engine-start and all receipt gates (including durable state and expected-peer visibility), followed by connector probe and listener success. M1 below passed initial systemd notify startup and the bounded install/request/uninstall lifecycle. Tailnet transport (M2), full-daemon acceptance and real restart/reboot recovery remain **UNEXECUTED** and outside M1.

### Managed fresh-host installer and post-start drift (THR-327 seq187/195/207)

`python -m runtime.remote_access.installer install --enrollment-key-file /absolute/input.key` is an explicit root operator command for an already prepared host. It creates/validates the non-root dedicated `happyranch:happyranch` account (nologin shell, `/nonexistent` home), root-owned `0755` `/opt/happyranch`, its `bin` directory and `/etc/happyranch`, plus service-owned state/log/runtime directories created with the rendered systemd modes: `0755`, except `/var/lib/happyranch-tsnet-sidecar` at `0700`. The installer creates `/var/lib/happyranch-connector` at `0755` and accepts existing `0755` or the owner-only `0700` set by `AtomicFileTrustStateStore` saves. The installer's own validation and writes never chmod existing directories or widen their permissions; managed-directory mode requirements remain exact, and group/other-writable directories are refused except for the exact unmanaged `/var/log` ancestor described below. Before any account-creation or systemctl command, install and uninstall inspect all existing destinations for safe modes, types, no-follow traversal and validated ownership. If the service account is absent, an existing service state/log/runtime directory is refused because its required owner cannot be validated; a fresh install can create the account only when those service destinations are absent. Binaries, the Python environment and validated configuration are provisioned separately; the enrollment handoff below is transient.

The only unmanaged-ancestor exception is the exact path `var/log` relative to the installation root (`/var/log` on a live host): uid `0`, gid resolved from the local `syslog` group, and no world write; group write is permitted for that ancestor only, including stock Ubuntu 24.04 `root:syslog 0775`. The existing root:root, non-group/other-writable case remains valid. No other gid (including `adm`) is added, and a missing `syslog` group grants no exception. Members of `syslog` are trusted to manipulate log-directory entries, including moving or replacing service log directories; this is not a concurrent-entry-mutation fence. Every managed directory, including `/var/log/happyranch-connector` and `/var/log/happyranch-tsnet-sidecar`, and every other ancestor retain their existing ownership/mode rules. Literal descriptor-relative no-follow traversal remains mandatory. Ubuntu's [Noble rsyslog configuration](https://raw.githubusercontent.com/rsyslog/rsyslog-pkg-ubuntu/master/rsyslog/noble/v8-stable/debian/00rsyslog.conf) defines this distribution-owned ancestor.

The unchanged connector unit declares `StateDirectory=happyranch-connector` without `StateDirectoryMode=`. TASK-15125's review cites systemd v259's [0755 default](https://github.com/systemd/systemd/blob/v259/src/core/execute.c#L655) and [mode application](https://github.com/systemd/systemd/blob/v259/src/core/exec-invoke.c#L3184): systemd's `StateDirectory=` handling may reset an existing `0700` directory to `0755` at service start. The shipped renderer retains that handling; the installer itself does not chmod existing directories. Restart-time mode-reset behavior remains **UNEXECUTED** and outside M1; the passing initial install/request/uninstall run does not test that transition. Fake-command mode-retention evidence covers only installer-owned operations.

The installer writes exactly the shared renderer's connector/sidecar/target bytes to `/etc/systemd/system`, root-owned `0644`. Directory descriptors, literal no-follow traversal and exclusive creation refuse unsafe existing paths, symlinks, hardlinked/special unit files, wrong owners/modes and different existing unit content. An identical safe unit is reusable. There is no journal, transactional upgrade/rollback or interrupted-recovery mechanism; partial files and enablement may remain after failure and require explicit operator inspection. Units rendered before the Upholds change differ from current rendering, so current-code install/check-drift/uninstall refuse them; uninstall such a host with the release that installed it, then install fresh.

After `daemon-reload`, target enablement and blocking start, each unit must have the expected on-disk SHA-256 and exact written `FragmentPath`, empty `DropInPaths`, `NeedDaemonReload=no` and `ActiveState=active`. Both services are rendered Type=notify, so their completed start/active state follows READY; the grouping target has no READY notification. This post-start check replaces the exact pre-start loaded-property contract. Start/drift failure requests target stop and reports any stop failure. Standalone `check-drift` observes the same conditions without stopping services. This filesystem/systemctl observation alone establishes no connector health endpoint or network acceptance; the separate hosted M1 evidence is recorded below.

`uninstall` stops the target, then explicitly waits for the sidecar and connector service stops before disabling the target, removing the three matching safe units and reloading systemd. A target-only stop can finish while its `PartOf=` services are still stopping; removing their unit files and reloading early discards the runtime-directory cleanup configuration. The blocking service stops keep that configuration loaded through shutdown for orderly stopping and systemd removal of `/run/happyranch-connector`. The sidecar's `RuntimeDirectoryPreserve=yes` preserves `/run/happyranch-tsnet-sidecar` and its `health.json` diagnostics (THR-327) across stop; the directory is cleared at reboot and is not explicitly removed by uninstall. Stop failure aborts before unit removal, reload or state purge. State is retained unless `--purge` explicitly removes the two service state directories, refusing linked/special or foreign-owned contents. Payload, configuration and the service account remain. The bounded enrollment lifecycle and passing hosted M1 receipt, produced with the earlier renderer that removed both runtime directories on stop, are recorded below. Fake-systemctl and static verify evidence remain distinct from that real initial notify-startup/uninstall result and do not establish tailnet connectivity, reboot or recovery behavior.

### Managed Linux enrollment credential handoff (THR-327 seq187/227)

The THR-327 slice 3b-1 token-reader sub-part hardens the separate daemon-token
input used by provisioning, install admission and drift checks. Its opened
inode must match the validated release UID, exact 0600, regular type, one link,
nonempty UTF-8 and the 64 KiB limit. Every parent and leaf is opened no-follow
relative to a pinned directory descriptor, with named/opened device and inode
comparison. After the bounded read, parent identities and file identity, owner,
group, mode, links, size, mtime and ctime must still match. Only bytes read from
that FD can be staged; unsafe or changed inputs refuse before publication or
service effects. Rotation still requires explicit reprovisioning and is not
automatically accepted. Replacement/disable transactions and
the fixed helper's installation wiring remain pending; the reader sub-part adds no
helper input or home-transport selection. H2 still requires the future helper's
token path to be derived from the authenticated/recorded release home.

The 3b-1b writer sub-part now publishes each of the existing six provisioning
files through one fresh-install owner: connector/sidecar/policy JSON (root:hr
0640), release-daemon JSON (root:root 0644), daemon token (hr:hr 0600), and
provision JSON (root:root 0600). Every literal parent stays descriptor-pinned;
its identity/owner/mode is rechecked before descriptor-relative rename. Only an
exclusive 0600 pending inode is written, bounded to 64 KiB, assigned its exact
final owner/mode, and fsynced before Linux `renameat2(RENAME_NOREPLACE)` and
parent fsync. Missing libc/kernel support refuses without fallback. A target
arriving at rename cannot be overwritten. Existing final or
pending entries always refuse without repair; preflight checks all six names
before any file publication. Normalized configs are also size-checked together
before staging. A failed write removes only its own pending inode,
never a substituted entry. Interrupted process death can leave pending residue
that requires inspection. This is per-file atomic publication, not a multi-file
transaction: later I/O failures can leave earlier complete files. No
repair/replacement/helper method is enabled here. The
legacy provenance schema, config validators and unit bytes remain unchanged.

The 3b-1b-2 records-first sub-part extends only that writer's fixed map with
`install-transaction.json`, root:root 0600. New version-1 records have exactly
`version`, `layout`, `digests` and `phase`. Layout must match `source` or `deb`;
digests are lowercase SHA-256 for exactly connector/sidecar/policy JSON,
release-daemon JSON and daemon.token. Transaction records additionally bind
provision.json. The sole provision phase is `provisioned`, and the sole
fresh-publication transaction phase is `prepared`; the replacement-only
stopped/quarantine phases are described below. Extra/duplicate fields, other versions/phases,
arbitrary digest paths, secret fields and non-digest values refuse before publication. The existing
unversioned operator `provision` output and its reader remain unchanged.
Any final or pending transaction entry blocks provision/install/uninstall and
drift before file publication or service calls, without parsing or recovering
it. These inert records provide no transaction update, resume, replacement,
disable recovery or helper operation; those remain 3b-1c/3b-1d. Per-file atomicity
still supplies no multi-file rollback. Home transport remains 3b-2.

Slice 3b-1b-3 adds an **inert staged bundle** through the Python
`ManagedInstaller.provision(release_user=..., data_home=...)` API when all three
config inputs are omitted. The CLI still requires its original operator inputs;
no helper method or package activation selects generation yet. Generation creates
fresh tenant/home/connector/control-plane IDs, the explicit
`managed.profile="linux-managed-identity-v1"`, fixed Unix-ingress profile settings,
and a current one-hour envelope around the exact shipped deny-default policy.
The sidecar has no `ExpectedPeer`, `ConnectorAddr`, `ControlURL` or `control_tls`.
There is no control binding, placeholder URL, CA or home-transport selection.
The token source is fixed to the validated release home's `daemon.token`;
generation refuses an explicit alternate source. The existing atomic writer
publishes all six files with their existing exact owner/mode contracts. The new
v1 `provision.json` binds their actual SHA-256 bytes with phase `provisioned`
(files staged, not installed); it contains no secret or path. Generation writes
no install transaction and consumes/recovers none.

Install/uninstall (including purge) admission, unit publication, check-drift and
the alternate connector supervisor install/uninstall/start/stop/restart/enable/
disable/upgrade/rollback/foreground-run entries refuse the modern
profile with `home control binding not provisioned; requires slice 3b-2`, before
unit writes, backup creation/restoration or service calls. Inventory remains
unchanged on refusal. Legacy omitted/empty profiles retain upgrade/rollback
behavior; read-only service status and diagnostics remain available. Modern
service admission stays unavailable even if a URL is supplied; a complete
protected home binding belongs to 3b-2. `managed_units(connector_config=...)`
can render the generated profile for inspection: its connector differs from the
legacy bytes only by the existing `RuntimeDirectoryMode=0700` line. The sidecar
and other units remain byte-identical, with `home_transport=False`; installed-unit
proof awaits 3b-2. Legacy/omitted-profile operator configs, provenance and existing
installs retain their existing behavior. Recovery/rotation (3b-1c), helper/package
H2 wiring (3b-1d) and home URL/local-CA/Headscale/DERP/LAN generation (3b-2) remain
unavailable. No renderer, provider admission or Go sidecar change follows.

Slice 3b-1c's first Python-only sub-part adds `ManagedInstaller.inventory()` and
`stop_and_confirm()`. Inventory classifies clean, modern staged-inert/recorded,
known failed/partial, intact manual (explicit migration required), or
`manual-install-conflict`. It inspects only fixed installer config/state/runtime
destinations, the exact five unit fragments, their fixed systemd override
locations and enable links. Config/unit reads are bounded to 64 KiB; managed
directories are shallow and bounded to 64 entries. Unknown entries, unsafe
ownership/types/links/modes, digest drift, loaded-fragment/drop-in uncertainty
and final/pending transactions refuse with paths only. Known opaque state leaves
are checked by metadata, never executed or replayed. An intact manual install,
with or without legacy provenance, is never inferred failed just because stopped.
Safe unrecorded config subsets, including interrupted generated writer prefixes,
are known failed/partial after independent validation of each present artifact.
Complete unrecorded legacy configs accept 0600/0640/0644; recorded provisioning
retains exact 0640. Owner, no-follow, regular-file, single-link and refusal of
group/world-write remain unchanged.
Inventory never reads the release-home token or grants deletion authority.
The connector runtime directory accepts both the legacy 0755 and identity
profile's stricter 0700 mode, with the same validated service ownership.

The stop API refuses conflicts and intact manual installs before service effects.
For recognized installations it stops target, connector, sidecar, verifier socket
and verifier service, then requires inactive/failed dead states, no queued jobs
and zero main/control PIDs with no service cgroup. It inventories again before
returning. Stop/proof failure preserves all files and reports unconfirmed
quiescence, never Off. This is a sampled prerequisite, not a cached mutation
permit or a concurrent-root-writer fence. Existing CLI/helper/supervisor activation
and transaction refusals remain unchanged. Disable cleanup
and authenticated token rotation/repair remain undelivered and fail-closed;
journaled replacement closure is described below;
helper/package selection remains 3b-1d. TODO (3b-2): implement owned local
Headscale stop/cleanup; this sub-part provides no callable seam for it.

The 3b-1c Python-only replacement consumer implements **stop/intent, config
quarantine, fixed state/enrollment, quarantined config and owned unit removal,
fresh inert staging and transaction closure** into ordinary modern staged-inert
inventory. The v1
record still has exactly `version`, `layout`, `digests` and `phase`, with the six
original fixed-file digests (including provision.json) unchanged through unit
removal. Staging replaces only each current new file's digest; the record format
and version do not change.
Ordinary transaction publication still accepts only `prepared`. Only this
consumer advances the closed linear sequence:

`prepared` → `replacement-stopped` → `replacement-quarantine-connector` →
`replacement-quarantine-sidecar` → `replacement-quarantine-policy` →
`replacement-quarantined` → `replacement-remove-trust-state` →
`replacement-remove-trust-anchor` → `replacement-remove-trust-lock` →
`replacement-remove-tsnet-state` → `replacement-remove-consumed` →
`replacement-remove-tsnet-log-config` → `replacement-remove-tsnet-log1` →
`replacement-remove-tsnet-log2` → `replacement-remove-enrollment` →
`replacement-remove-enrollment-link` → `replacement-state-removed` →
`replacement-remove-config-connector` → `replacement-remove-config-sidecar` →
`replacement-remove-config-policy` → `replacement-configs-removed` →
`replacement-remove-target-link` → `replacement-remove-verifier-link` →
`replacement-remove-unit-connector` → `replacement-remove-unit-sidecar` →
`replacement-remove-unit-target` → `replacement-remove-unit-verifier-socket` →
`replacement-remove-unit-verifier-service` → `replacement-remove-dropins-connector` →
`replacement-remove-dropins-sidecar` → `replacement-remove-dropins-target` →
`replacement-remove-dropins-verifier-socket` → `replacement-remove-dropins-verifier-service` →
`replacement-remove-target-wants` → `replacement-units-removed`.

Root:root 0600 journal metadata and exact bytes are checked repeatedly. All
replacement phases require exact generated canonical bytes; `journal_generation`
hashes those bytes. Except for exact current/completed removal and staging intents,
missing files refuse. Unknown/malformed/mismatched records, wrong placements
and unrecognized pending entries refuse before mutation (the exact own-intent
exception is described below). Clean, modern recorded and intact
manual installs still refuse. Journal-free modern staged-inert inventory also
refuses exactly `replacement refused: modern:` without effects; an unjournaled
failed/partial candidate remains unavailable without effects.

For a proven journal-bearing failed/partial candidate, `replace_failed()`
revalidates the recorded release home and reads only its fixed daemon.token
through the merged same-FD source-UID reader before any mutating manager call.
It re-inventories, calls the existing `stop_and_confirm()` owner, and requires
dead inactive/failed states, no jobs, zero service PIDs and no cgroups before
file changes. Stop/proof failure preserves the remaining files; a validated own-journal
pending file may already have been discarded before the later stop under the
recovery rule below. A prepared candidate
still fsyncs only the `replacement-stopped` intent and raises the existing stop
boundary diagnostic. Interruption before that publication can leave `prepared`;
if stopping erased the failed indication, the next call refuses rather than
inventing failure provenance.

A later call resumes the published stopped intent through config quarantine.
Before each rename the existing atomic writer publishes and fsyncs its exact
fixed-path intent, preserving all six digests. Only that intent's source may
be in its original 0640 root:hr state or partially tightened 0600 root:hr/root:root
state. Each previous config must already be quarantined and each later config
must still be at its original path. Exactly one location per config is required.
The consumer tightens the descriptor to root:root 0600, fsyncs it, rechecks the
journal, all digests and pinned parents, then uses atomic no-replace rename to
`/etc/happyranch/.replacement-connector.json`, `.replacement-sidecar.json` or
`.replacement-policy.json` and fsyncs the parent. No old config is executed,
restored or used to select argv/control settings. Only these three original
fixed paths move; unknown files, custom units/drop-ins, the release daemon and
package are untouched. No recursive removal occurs.

After all three renames it publishes `replacement-quarantined` and raises
`replacement paused after config quarantine; removal and fresh staging unavailable`.
A subsequent call consumes that published quarantine boundary to remove only:
`/var/lib/happyranch-connector/{trust-state.json,trust-state.json.anchor,trust-state.json.lock}`,
`/var/lib/happyranch-tsnet-sidecar/{tailscaled.state,credential.consumed,tailscaled.log.conf,tailscaled.log1.txt,tailscaled.log2.txt}`,
`/etc/happyranch/enrollment.key`, then the exact-target reserved
`/etc/credstore/happyranch-tsnet-enrollment` symlink, in the phase order above.
Each fixed-path unlink has its own preceding atomically published/fsynced intent
with the exact six original digests. The existing bounded full inventory, exact
journal/digests and literal parent identities are rechecked before unlink.
Only service-owned single-link regular 0600 state files, the root-owned 0600
enrollment source and the root-owned exact-target enrollment link are removed.
Opaque state is never read, interpreted, copied or restored. This state-removal group removes no directory,
unit, package, release-daemon file or quarantined config.

Interruption after any new intent, unlink or parent fsync leaves services off;
a new instance checks the exact on-disk generation and resumes the current
path if still present, fsyncs its parent if absent, then advances. Earlier
completed removals must remain absent; a reappearing entry refuses. State and
enrollment were optional in the admitted failed installation; their absence
alone does not authenticate a historical journal phase. The protected journal
writer remains the authority, not a filesystem absence inference. Unknown,
malformed, mismatched or placement-inconsistent downgraded records refuse.
These sampled checks assume the existing single protected root writer; they
are not a concurrent-root-writer fence. Pending or uncertain entries are never
automatically repaired or replayed.

At `replacement-state-removed`, the consumer raises exactly
`replacement paused after state removal; config/unit removal and fresh staging unavailable`.
A subsequent call rechecks the source token and stop/quiescence proof, then
removes only the three root-only `.replacement-{connector,sidecar,policy}.json`
copies, in that order. Each unlink has its own published/fsynced exact-generation
intent through the same atomic writer. Descriptor-relative no-follow parent
pinning, single-link regular root:root 0600 metadata, journal and every remaining
fixed-file digest are rechecked before each effect; the removal parent is fsynced.
Only the exact current intent may have its copy present or absent. Later copies
must remain digest-bound; completed copies and all completed state/enrollment
paths must stay absent, including original config locations. All six original
digests remain unchanged in the journal. Once the connector copy is absent,
validated provision provenance selects only the existing exact legacy/identity
unit-byte profile; no old configuration, ID, key, trust or control binding is
reconstructed or executed. Fresh-instance resume handles every intent/unlink/
parent-fsync boundary; unrecognized pending or mismatched records still refuse
safely. Exact own journal-pending intents use the recovery rule below.

At `replacement-configs-removed`, the consumer raises exactly
`replacement paused after config removal; unit removal and fresh staging unavailable`.
A subsequent call consumes this boundary to remove the two reserved enablement
links (`multi-user.target.wants/happyranch-managed.target`, then
`happyranch-managed.target.wants/happyranch-release-verifier.socket`), the five
exact remote unit files in their existing order, their five empty `.d`
directories, then the empty `happyranch-managed.target.wants` directory. Each
fixed removal has its own preceding atomically published/fsynced exact-generation
intent. The shared systemd and `multi-user.target.wants` directories remain.
Unknown drop-ins/target wants, changed unit bytes/metadata or foreign links refuse;
there is no recursive deletion. Config/state absence from completed intents,
all remaining digests, the source-UID/same-FD release token, full bounded inventory,
stop/quiescence and pinned no-follow parents/leaf metadata are checked before
effects. Each removal fsyncs its parent. A fresh instance resumes every new
intent, unlink/rmdir and publication boundary. Only the exact current/completed
unit intent can recognize an absent unit with systemd's cached own fragment,
empty drop-ins and inactive/failed state; quiescence still requires no job,
zero PIDs and no cgroup. No cached foreign fragment or ordinary lifecycle is admitted.

At `replacement-units-removed`, unit removal still raises exactly
`replacement paused after unit removal; fresh staging and transaction closure unavailable`.
A subsequent call stages fresh inert files through `replacement-discard-token` →
`replacement-discard-provision` → `replacement-stage-connector` →
`replacement-stage-sidecar` → `replacement-stage-policy` → `replacement-stage-token` →
`replacement-stage-provision` → `replacement-staged`. The old managed token copy
and provisioning record are individually unlinked/fsynced behind their own intents.
The validated release record remains fixed. The existing `_generated_configs`
generator supplies fresh random UUIDs and the bundled deny-default policy; the
new sidecar identity refers only to the newly staged connector. No original-ID
comparison is required or possible from v1's six whole-file digests. No old config,
quarantined bytes, keys, trust or control settings are read or reused. Enrollment
stays absent: later enrollment requires a fresh single-use key and re-pairing.

Each fresh file uses the existing exclusive-pending atomic writer, its exact mode
and its own preceding fsynced journal digest intent. Only the current destination's
digest may be rebound, and only while that destination and its pending entry are
absent. This permits fresh generation after loss of unpublished UUID bytes; it
never overwrites or regenerates a published file. Completed files must remain
present and byte-bound; future destinations must remain absent. All other digest
slots remain unchanged. The final modern `provision.json` binds the five actual
staged files and the retained journal binds all six. Custody through the same-FD
source-UID reader, full bounded inventory, retired-state/unit/enrollment absence,
quiescence and pinned no-follow parents are rechecked before intent publication
and file effects, including after the pending-file fsync. Replacement recovery
also recognizes the fixed `.install-transaction.json.pending` leaf as interrupted
writer intent only under a pinned no-follow parent: regular single-link file,
exact writer owner/0600 mode, at most 64 KiB, strict canonical v1 bytes. A next-phase
intent must equal exactly the committed generation with only its immediate phase
advance. A same-phase staging rebind may differ only in that phase's current
destination digest, with both destination and its payload-pending leaf absent.
After fresh custody, quiescence, full inventory, digest, parent and leaf rechecks,
recovery discards only this validated journal pending inode and fsyncs its parent;
the normal writer republishes intent and regenerates unpublished content. It never
rolls forward a digest rebind or reconstructs lost UUID/policy bytes. Other pending
content, metadata, generations, phases, digest differences and unknown entries
refuse and remain byte-exact. Payload-pending leaves retain their separate refusal
surface. Fork/real-fsync/os._exit cases cover every replacement journal transition
and all five rebinds; existing SystemExit coverage remains. Machine-power-loss
durability and racing root writers are not claimed.

Inert inventory and journaled replacement recovery validate the full policy
schema/artifact and every recorded file digest without requiring a current
policy. Elapsed time after policy publication, the token intent or
`replacement-staged` cannot strand an otherwise exact generation. Published
policy bytes and their 3600-second lifetime remain unchanged. Read-only partial
inventory before provenance publication also remains classifiable after expiry;
this grants no unjournaled replacement authority. Provisioning admission,
install/start/enable paths and runtime readiness/request admission still require
current policy or refuse activation. An expired staged policy must be re-issued
through a future authorized flow before activation; this slice neither re-issues
it nor implements activation.

Fresh staging pauses at `replacement-staged` with
`replacement paused after fresh staging; retry ReplaceFailed to close transaction`.
The next authenticated call resumes this retained v1 generation through
`replacement-reload` → `replacement-retire-journal`. Each new intent is atomically
published and fsynced with the same six digests before its effect. The existing
quarantine/config removal intents have already destroyed the root-only old
configs/secrets, and the staging intent has already published the final modern
`provision.json` exactly as clean-host generation does. Closure never regenerates
or rewrites those files, IDs or an expired policy.

The reload intent rechecks custody, full fixed inventory, quiescence and pinned
no-follow parents before daemon-reload. It may repeat after interruption. The
retirement intent additionally requires the ordinary no-unit manager shape;
cached own fragments no longer qualify. Immediately before descriptor-relative
journal unlink, closure repeats exact journal/leaf metadata, source-UID/same-FD
token custody, full bounded inventory, quiescence and pinned-parent checks. It
fsyncs the journal's parent last. Unknown, unsafe, unrecognized pending, quarantined or changed
residue refuses with non-secret fixed paths and remains untouched. There is no
unjournaled recovery or restoration of revoked credentials/trust.

While a recognized replacement journal remains, a fresh instance resumes each
exact closure intent or completed effect and converges to retirement without
duplicate effects. After durable retirement, ordinary inventory returns `modern` /
`staged-inert`, with no transaction journal or quarantine residue. A fresh-instance
ReplaceFailed retry then refuses exactly `replacement refused: modern:` with zero
filesystem, journal or service effects, just like clean-host staging. No completion
marker or new durable provenance distinguishes these states. V1's existing phases
and record shape remain readable; policy currentness is not required for closure.
Own journal-pending-intent recovery is covered as above; unsafe or partial pending
residue remains refusal-only. Racing root writers and actual machine-power-loss
durability remain unverified. Until journal retirement,
ordinary inventory/stop/provision/install/uninstall/drift and all ten fixed legacy
system supervisor lifecycle entries retain their final/pending transaction
refusals. Modern activation still refuses exactly `home control binding not provisioned; requires slice 3b-2`.
No CLI/helper/D-Bus/package caller is added. Disable/account cleanup, token
rotation/repair, 3b-1d and 3b-2 remain outside this sub-part. All five unit strings
in both layouts/profiles and `SidecarUnitSpec.home_transport=False` are unchanged.

The root operator supplies `install --enrollment-key-file /absolute/input.key`; the input must be a root:root, single-link regular `0600` file, nonempty and at most 64 KiB. Literal no-follow parent traversal and nonblocking/no-follow file opens refuse symlinks and special files. Every install, including reinstall, requires explicit input; this command does not infer a keyless reinstall from persisted state. Use ordinary service restart for an enrolled host; installing a new key over a consumed marker still refuses at the existing marker-plus-input gate. The customer cell issues the single-use, short-expiry key; the installer does not provision it. The original operator input remains the operator's responsibility to remove promptly.

The installer first creates and fsyncs the root-owned link `/etc/credstore/happyranch-tsnet-enrollment` pointing only to `/etc/happyranch/enrollment.key`, then exclusively stages that fixed source as root:root `0600` and fsyncs it and its directory. Cleanup unlinks and fsyncs the source before removing the link, so interrupted staging/cleanup preserves lookup for any surviving source. `/etc/credstore` is created root-owned `0700`; existing safe `0700` or `0755` is retained. The credential name is reserved to this installation: no inherited or other credstore credential may use it. The sidecar renders `LoadCredential=enrollment-key:happyranch-tsnet-enrollment` and `--credential-file ${CREDENTIALS_DIRECTORY}/enrollment-key`, overriding the JSON credential path before validation. Only the path enters argv; the key never enters argv or environment. Credential-name lookup, unlike an absolute missing source, is nonfatal when absent in both [systemd 255](https://www.freedesktop.org/software/systemd/man/255/systemd.exec.html#LoadCredential=) and this host's systemd 259. After source/link deletion, systemd may also remove the empty per-unit credential directory while still exporting its path in `CREDENTIALS_DIRECTORY` ([v255 directory removal](https://github.com/systemd/systemd/blob/v255/src/core/exec-credential.c#L927-L932), [environment export](https://github.com/systemd/systemd/blob/v255/src/core/exec-invoke.c#L1881-L1891)). The sidecar handles that absent-directory state without creating a directory or an empty credential file. A remaining source/link yields a present copy, which the existing consumed-marker gate refuses.

Only an exact `CredentialFile == $CREDENTIALS_DIRECTORY/enrollment-key`, with an absolute, clean, non-root credentials directory, selects systemd input semantics. The copy must be regular, single-link, read-only `0400` (or `0440` for systemd's ACL read mask), owned by root or the service user; path no-symlink checks and opened-inode rechecks remain. Only for this exact managed path, ENOENT on the per-unit credential directory itself also counts as absent input; every ancestor above it must still exist as a directory without symlinks. Foreground missing parents, deeper missing ancestors, symlinks and other lookup errors refuse. A valid consumed marker then permits empty-key restart without rewriting the marker; without a marker, absent input still refuses enrollment. Enrollment still requires the engine receipt gates and durable marker commit, but never unlinks or fsyncs the read-only copy's directory. systemd retains that service-private copy until teardown. Foreground inputs retain current-user-owned `0600` validation and deletion plus directory fsync after commit. Marker validation, marker-plus-present-credential refusal, empty-key restart, ambient tsnet-key refusal and all readiness gates remain.

After both notify services are READY and the existing drift checks succeed, the installer unlinks the fixed source and credstore link and fsyncs both directories. Any failure after staging also attempts this cleanup, including reload/enable/start/drift and stop failures; start/drift failure still requests target stop. Cleanup refusal is an explicit installation error naming the two fixed paths and requiring operator revocation/inspection. Stale enrollment residue refuses reinstall before commands; uninstall removes safe source/link residue before stopping services, with or without `--purge`. A crash or unsafe replaced entry may leave residue requiring explicit operator care; there is no journal or racing-root-writer fence. Retry requires a freshly issued key. The temporary source is the bounded single-use enrollment handoff, not persistent configuration storage. The initial systemd credential handoff is exercised by M1 below; consumed-state restart and reboot acceptance remain **UNEXECUTED** and outside M1.

### Managed Linux M1 acceptance (THR-327 seq187)

**PASSED** on main `455c9c5b689fa25f625e2df8cae1b551c2a1de86` (short `455c9c5b`) in [hosted run 42978877282](https://github.com/t-benze/happyranch/actions/runs/42978877282), completed 2026-11-11. This is an exact-source receipt, not a claim that later heads were rerun.

The shipped `.github/workflows/managed-m1.yml` is manual `workflow_dispatch` only on a disposable Ubuntu 24.04 hosted runner. `scripts/ci/m1_install_ready_uninstall.sh` provisions the binaries/configuration, a disposable Headscale cell and expected peer, and a synthetic loopback HTTP backend. The passing run exercised the product installer with a fresh single-use ten-minute file key, both `Type=notify` services active/running after READY, post-start drift checks, pairing and an authenticated connector-loopback request returning the expected HTTP 200 body, then product `uninstall --purge` and every residue assertion in the same run. Removed residue includes the units/target enablement, enrollment source/link/operator input, persistent service state and both runtime directories. Payload, configuration, logs and the service account are documented retained items; runner disposal removes the fixture.

Plain diagnostics record runtime-directory owner/mode/type and loaded runtime directives, manager reload timestamps, unit journals/status/cat and installer streams. The workflow keeps required lint/static checks and daily Product E2E separate. **M2 tailnet transport, full-daemon acceptance, restart/reboot recovery and deployment remain UNEXECUTED and outside M1.** M1's HTTP request enters the connector at loopback and uses a synthetic backend; it does not traverse the tailnet data path or run the full daemon, and initial startup/uninstall is not restart/reboot proof.

### LAB-ONLY provider adapter

`LabProviderAdapter` exists only for controlled lab/customer-network conformance (Mac-client → Linux-home): it requires `lab_only: true` in config AND `--lab-only` on the CLI `run`, binds only an explicitly configured concrete lab address (`0.0.0.0`/`::`/empty refused), runs the full locked gateway pipeline per request with a static explicitly-configured lab device proof (never a production verifier), and forwards to literal loopback with the bearer injected on the final hop. Denials are HTTP 403 with category-level prose only (never the bearer, paths, input, or exception text); the listener never logs raw request lines. The adapter's banner labels it `LAB-ONLY CONFORMANCE ADAPTER - not a product or Supported-DIY lane; does not close THR-034`.

### Service lifecycle, diagnostics, upgrade/rollback

`SystemdServiceManager` (injectable `systemctl`) implements install/uninstall/start/stop/restart/enable/disable/status with fail-closed non-zero exits; `upgrade` writes the new unit over an owner-only backup, `daemon-reload`s, restarts, verifies the unit reaches `active`, and AUTO-ROLLS BACK to the previous unit on a failed start; `rollback` restores the most recent backup. `diagnose` reports readiness gates, service state, store integrity, policy currency, and provider state — never the daemon bearer. CLI: `python -m runtime.remote_access.cli {run,install,uninstall,start,stop,restart,enable,disable,status,readiness,diagnose,upgrade,rollback} --config <path>`; `readiness` exits 0 only when ready.

**Coherent hardened system-mode lifecycle (fix-forward).** `install` stages the service config, policy, and (consistent, verified) trust-state snapshot+anchor pair into the declared systemd-managed directories that resolve to the same location systemd creates for the dedicated service user (`StateDirectory=` — system mode `/var/lib/<state_dir>`, user mode the XDG state home), with owner-only permissions (and `chown` to the service user/group in system mode). The rendered unit points `--config` at that managed config — never at a `~/.happyranch` path the hardened unit cannot read — and passes `--lab-only` when the config carries a lab provider. A corrupt or partial source trust-state pair refuses installation (fail closed: revocation history must never be silently dropped). **The managed snapshot+anchor pair is AUTHORITATIVE once it exists (second fix-forward, TASK-6006): the source operator pair is only an INITIAL SEED when no managed pair exists.** On reinstall the existing managed pair is preserved or monotonically reconciled — a stale source pair (lower generation) is refused as a rollback, a same-generation pair with different bytes is refused as a split/conflict, an identical pair is a no-op, and only a strictly newer source pair (higher generation) is adopted — staged transactionally (both files written and fsynced as temps before any rename, so an interrupted staging never rolls back and never leaves a usable mixed pair; a crash between the renames leaves a mismatched pair that `load()` rejects). A revocation therefore survives reinstall/upgrade-recovery across a new store/restart. The service path automatically consumes `$CREDENTIALS_DIRECTORY` (the `LoadCredential=` injection the unit renders) with no redundant config and no daemon-home token read; a missing injected credential fails closed. Literal `127.0.0.1` final-hop enforcement and secret-free argv/env/unit/log/diagnostic/error output are preserved.

### Conformance and tests

Deterministic fail-closed unit tests cover startup/readiness (including the negative case: a REAL occupied-port bind failure — through the shipping ``LabProviderAdapter`` — emits NO `READY=1`, reports secret-free `STATUS=provider failed to start; no listener`, leaves no listener, keeps the loop retrying, and recovers once the port frees, while an unexpected provider defect still propagates), revocation across restart, replay/rollback rejection, credential leakage, and service-manager failures with fakes. Real user-systemd conformance tests (`tests/remote_access/test_linux_systemd_conformance.py`, `-m integration`) launch the **ACTUAL rendered `ConnectorSupervisor`** under the real user manager: install the unit (managed-config `--config`, `LoadCredential=`, `--lab-only`), start it against the real `Type=notify` READY contract (READY only after all gates pass AND the listener started), verify active + live PID + the lab listener actually bound + an end-to-end HTTP request through the lab listener reaching the literal-loopback daemon, then restart and stop with the listener gone; upgrade/rollback round-trip, enable/disable, and daemon-reload also run against the real user manager. A dedicated occupied-port conformance starts the same rendered unit with the lab port held by another socket: the process stays alive (same PID, never `failed`, no systemd restart-throttle), never reports READY, and binds + reaches active after the port is released. Runners without user systemd skip with an explicit environment reason (deterministic capability-based skip), retaining the unit-level fail-closed battery as coverage.

## 20. Supported-DIY customer-owned-network adapter contract (phase unit 3A — implemented)

### Scope and status

Phase unit 3A (TASK-6032, fix-forward TASK-6039) ships the **production customer-owned-network (Supported-DIY) provider adapter** and the bounded DIY product path: explicit local pairing and re-pairing ceremony, customer-network configuration with safe validation (encrypted tailscale mode only — the plaintext explicit concrete-address mode is removed), secret-free diagnostics, secure credential storage/removal through the already-approved abstractions, connector-enforced binding/allow-list, revocation/lost-device/recovery flows (one authoritative live-stream registry per process; cross-process CLI revocation reconciled by the connector loop; remove revokes-first), and truthful user-visible lifecycle/error states. It terminates at the **same connector contract and allow-list** as every other lane (§12) and preserves every fixed invariant. **The existing `lab_provider` remains LAB-ONLY** — it is not renamed, relabeled, or replaced, and its synthetic tests do not close THR-034.

### Wire contract (inherited THR-034, served by the DIY adapter)

The adapter serves the wire contract the signed macOS `ClientBridge` already speaks:

- **Pairing redemption:** `POST /pair` with the one-time code in the body → `200 {"credential": "hrpair_<hex>"}` exactly once; any failure (unknown/expired/consumed/blank) is `403` with no credential field — identical deny, no existence oracle. The route is connector-local and never forwarded to the daemon.
- **Authenticated forwarding:** every other request presents `X-HappyRanch-Device-Credential: <credential>`; the adapter consumes the credential at the boundary (it is STRIPPED from the forwarded request — it must never reach the daemon), resolves it to the paired device by sha256 digest, and runs the full locked gateway pipeline (identity/bind/proof/policy/normalize/allowlist/strip/bearer) before forwarding to literal `127.0.0.1` with the daemon bearer injected on the final hop.

### Ceremony

- `pair --device <name>` mints a short-lived (default 5 min), single-use 8-char code (confusion-free alphabet) and persists only its sha256 digest. The code is printed ONCE.
- Redeem validates digest, expiry, single-use; consumes the token; issues a fresh per-device `hrpair_` credential (digest-only persisted); records a `DeviceAuthorization` at a MONOTONIC epoch with a credential TTL (default 365 days). **Re-pairing the same device mints a NEW credential at a HIGHER epoch — the old authority is invalidated** (digest replaced, epoch rollback rejected). **Every ceremony mutation (issue/redeem/revoke/remove) is serialized in-process AND across processes**: the store exposes ONE owner-only inter-process transaction (an `fcntl.flock` on `<state>.lock` beside the snapshot; stdlib only, no schema/dependency change) covering load, generation validation, snapshot publication, and anchor publication as a single serialized mutation boundary — concurrent redemption of one code from threads OR separate CLI/connector processes yields EXACTLY ONE credential, concurrent mutations are never lost to last-writer-wins, and the snapshot+anchor pair is always published consistently and loadable; the lock file is owner-only (0600/0700), never unlinked (flock is bound to the open file description; deleting a held lock file would break exclusion), auto-released by the kernel on holder crash/outage (no stale-lock recovery needed), and a bounded contended acquire fails the waiter closed with `StateStoreError` (no mutation applied).
- `revoke [--device <name>]` revokes one device (or ALL) through the authoritative `RevocationCoordinator` transaction: live HTTP/SSE streams close fail-closed BEFORE the persisted state change; the revocation epoch advances monotonically and persists across restart (a revoked device is still denied after a fresh process re-loads the store). Per-device revocation conservatively closes ALL live streams (device-level stream attribution is a later refinement; closing more than needed is the safe side) and leaves other devices authorized. **The supervisor owns ONE authoritative live-stream registry and ONE pairing manager per process** (shared by the gateway ctx factory, the provider, and the ceremony surface), so an in-process revocation closes the REAL shipping streams — never an unrelated empty registry. A CLI `revoke` runs in a separate process from the connector; it persists the epoch and NEVER claims stream closure it cannot prove — the connector's `run` loop reconciles the persisted revocation on its next pass (bounded by `poll_seconds`) and closes its live streams fail-closed. Because the stream registry is ONE-SHOT (`close_all` seals it permanently — the TASK-6044 finding), reconciliation removes external admission first, then seals/closes active flows, then performs downstream runtime cleanup. A listener-stop failure retains the adapter for idempotent retry while registry sealing denies stale authorization; no cleanup handle is discarded and no stream is double-closed. The cached registry and pairing manager are dropped only after that ordering, and the provider adapter and every captured ctx-factory reference are rebuilt against a FRESH registry and restarted only when readiness passes — so a re-paired device or an unaffected current device opens NEW streams in the same process lifetime (the shipping process is never permanently sealed), old/revoked credentials and WebSocket upgrades remain denied, and a revoke with no live streams (registry never sealed) causes no rotation and no listener gap.
- `remove-device --device <name>` **revokes FIRST** (live streams close through the authoritative transaction, the revocation epoch advances and persists) and THEN deletes the record and its credential entirely; a removed/lost device can never retain an open stream and the revocation survives restart. The removed credential thereafter denies identically to an absent one; a closure failure fails the removal closed (the device is revoked, the record is not deleted until closure is certain).
- `recovery --factory-reset` is the explicit operator action that deletes BOTH snapshot+anchor files (per the store's crash-consistency contract) to return to the first-run deny-all default; partial deletion (one file) is never performed.

### Credential storage and removal

Pairing codes and device credentials are stored ONLY as sha256 digests inside the already-approved non-normative `AtomicFileTrustStateStore` envelope (additive OPTIONAL `credential_digest` on device records and `pending_pairings` in the payload; pre-3A envelopes still load). No raw code/credential is ever persisted, logged, rendered in diagnostics/status/errors, placed in argv/env, or included in fixtures/audit. The daemon bearer is never involved in pairing.

### Customer-network configuration and validation

`ConnectorConfig.diy.network` selects the customer-owned network: `mode: "tailscale"` (ride-installed system Tailscale — `tailscale ip -4` resolves the customer's own tailnet address; no embedded tsnet, no new dependency). **The former `mode: "explicit"` concrete-address mode is REMOVED and fails closed** (TASK-6039 fix-forward): it bound the plaintext connector listener to an arbitrary LAN/public interface with no authenticated encrypted transport, breaching the fixed no-plaintext-service-path invariant. The customer-owned network is the customer's own WireGuard-encrypted tailnet — the only bind surface. A leftover `mode: explicit`/`address` in an operator config is refused with a clear migration message. Bind-address validation still refuses wildcard, loopback, multicast, link-local, reserved/broadcast, and non-IPv4 addresses (fail closed — a connector listens only on a concrete tailnet address). The adapter requires the explicit `--diy` opt-in on `run` (parallel to `--lab-only`); lab and diy providers are mutually exclusive; a provider-less run is rejected (never `READY=1`).

### Truthful lifecycle/error states

`pairing-status`/`list-devices`/`diagnose` report truthful, secret-free states: `pending` / `consumed` / `expired` pairing tokens, and `paired` / `expired` / `revoked` devices (never digests or credentials). Network-facing denials are 403 with the stable category only.

### Real-network acceptance and honest residual gaps

`tests/remote_access/test_diy_acceptance.py` (`-m integration`; skipped with an explicit reason on hosts without a non-loopback IPv4) runs a REAL away-client process (the THR-034 wire contract) over a REAL network path to the REAL shipping connector (`python -m runtime.remote_access.cli run --diy`) forwarding to a REAL loopback daemon. The customer-network address is resolved through the REAL shipping resolution path (`TailscaleCliResolver` → subprocess → strict validation) with a stub `tailscale ip -4` executable printing the host's non-loopback IPv4 (the test host has no tailnet). Proven: allowed route success (daemon receives the injected bearer on the final hop), forbidden route denial, direct remote daemon attempt refused (daemon loopback-only), daemon bearer never usable as a pairing credential, replayed code denial, re-pair invalidating old authority, revocation persisted across connector restart, removed-credential denial, network/control-plane outage fail-closed (daemon down → listener stops → client refused; daemon back → supervised listener recovers), credential/token leakage scans (credentials only in the intended client redeem output; bearer never in connector logs; digests only in trust state), and — fix-forward — a **genuine cross-process SSE negative**: a live in-flight SSE stream (the daemon holds the body open) served by the connector PROCESS is closed by a `revoke` from a SEPARATE CLI PROCESS within one `poll_seconds` interval via the connector's authoritative-registry reconciliation, and the CLI output reports the persisted epoch without any false stream-closure claim. Adapter-seam negatives (revocation and remove-device closing genuinely in-flight SSE streams, restart with persisted revocation, re-pair invalidating old authority) plus the adversarial concurrent-redemption regression (exactly one credential; no lost state) are deterministic unit tests. The second fix-forward (TASK-6045) adds the **shipping-process rotation regression**: after a separate-process `revoke` AND `remove-device` close genuinely in-flight SSE streams, a re-paired credential and an unaffected current credential BOTH open NEW SSE streams on the same connector process (the one-shot registry is rotated, not left sealing the process), while old/revoked credentials and WebSocket upgrades remain denied; and the deterministic MULTI-PROCESS ceremony races (separate OS processes over one shared file-backed store; issue/redeem/revoke/remove with a load→publication seam) prove exactly one redemption credential, no lost mutation, a consistent loadable snapshot+anchor pair, and fail-closed contention.

**Honest residual gaps (reported, not fabricated):** this implementation/acceptance ran on a single Linux host (x86_64, Ubuntu) with NO macOS build host and NO Tailscale/headscale client or network, so the genuine signed-macOS-client launch/Keychain surface and the WireGuard/tailnet transport hop remain unproven here — the inherited THR-034 signed-device acceptance is NOT closed by this unit and the unit must not be labeled acceptance-complete. The exact missing environment/evidence: a macOS host with the production `app/mac` `ClientBridge` binary (unchanged by this PR — the PR diff touches no `app/` file) connecting over a real customer-owned Tailscale/headscale tailnet to a Linux home running this connector, with allowed, forbidden-route, direct-daemon/bearer, restart/persisted-revocation, re-pair/old-authority, replay/removed-credential, outage fail-closed, and leak negatives executed against that real two-host path. The connector serves the identical wire contract the macOS `ClientBridge` speaks; the same-host Python client remains a supplemental harness only. Managed persistence schema/auth/enrollment, production Headscale/DERP provisioning, tsnet defaults, telemetry, pilot/pricing/launch, and DIY-completes-hosting claims remain out of scope.


### M4 home UDP enforcement amendment (TASK-15886)

The [runbook](../operations/ci-m4-tailnet.md#home-udp-enforcement-proof)
owns the exact gate and controls. The pktap/tcpdump parser, observer self-test,
socket observations and manual observer-probe workflow are removed. PR1459
closed log diagnostics remain corroboration; contradictory regions still veto.

Acceptance jointly requires, in order: unchanged authenticated current-run
singleton999/expected endpoint/no-upstream/no-auto-update/no-mesh identity;
test-owned guest nft UDP DROP rules present under the same identity before and
after the window; a fresh native bridge GET with the exact real-daemon200 body
inside that window; and the unchanged client UDP-disable setting. Output matches
the service UID, input the socket's service cgroupv2; non-loopback IPv4/IPv6 UDP
is blocked without changing product code/units. The client acknowledges completed
response consumption over the existing orgs route/credential before the host's
after snapshot. Existing operator/run/attempt/SHA/key/expiry envelopes bind both
receipts. Closed labels and bounded integers only are public. Missing, stale,
contradictory or changed evidence refuses before separate post-proof200/exposure.
The original35s window and all existing deadlines remain; counters are informational.

Pinned Tailscale1.78.0 explicitly falls back to DERP when UDP/STUN fails and uses
TCP443 for DERP; a direct WireGuard path needs bidirectional UDP. Thus the working
peer request under home UDP enforcement used DERP, under the singleton identity.
This trusts home VM root/kernel and pinned process/config inputs; it is not an
in-memory map dump, an all-native-packet observation, signed-app or GUI proof.

Prepare/premerge exercises real ingress/egress positive+negative UDP controls
under a throwaway stand-in UID/cgroup on a private veth/namespace, using3478
without public ingress changes. It proves selector/counter behavior, not the
installed sidecar/native path. Controls remove their resources; teardown removes
the acceptance nft table and clean-state fails on residue. Unsettled F1 writers
still prevent cleanup. No product/bridge/ABI/dependency/auth/permission, SG/SSH,
credential/billing, TLS, binding, pairing or forbidden/refused-route change.
managed-m4.yml remains manual/main-only/non-required;
required CI and Product E2E are unchanged. Certificate ledger stays3/5, zero issuance.


TASK-15887 repairs the local-output control: Linux NF_DROP can return EPERM to
sendto. Only selected output sends may report that errno, and they still require
receiver timeout plus exactly one matching drop; every negative control must
arrive with zero drop increment. Other errors refuse. No package installation
was needed by the source repair; the initial retained clean-state had already
executed nft successfully. Distro nftables/iproute2 packages, if explicitly
installed on a disposable VM, are documented allowed package residue; this never
permits a leftover test table, account, unit, namespace or veth.

The guest and coordinator project UDP control diagnostics to fixed labels
(`passed`, `refused`, `unknown`), a closed stage subcause (unknown values become
`unknown`) and bounded non-Boolean integers only. The coordinator records this
as `udp_control` in summary.json. Raw exceptions/nft stderr stay in a temporary
0700 guest scratch directory and are erased before return, outside log archives.
An early prepare failure before any Headscale start attempt records journal
state `not applicable: fixture not started`; all collected entries still must
be current-run-only. Once fixture start is attempted, the nonempty Headscale
journal requirement remains mandatory; installed-product journal requirements
are unchanged. JOB-6727 remains failed/spent, with its original unknown UDP
subcause and consequent journal failure; this repair does not reclassify it.

M4 native attempt9 **PASSED** ([run 43404266680](https://github.com/t-benze/happyranch/actions/runs/43404266680))
on main `167307599bb6fa77a77b58757231faec57dd9ba9` (short `16730759`, PR1475).
Independent QA TASK-15908 recorded **PASS, 42/42** acceptance rows.
Native attempts1–8 remain failed/spent:

- Attempt1 (TASK-15684): first empty-membership poll returned `null`.
- Attempt2 (TASK-15690): no macOS capacity/steps.
- Attempt3 (TASK-15691): failed before observed membership/install; underlying
  decrypt/join cause remains unresolved.
- Attempt4 (TASK-15753): C init0, immediate C start-2; address wait not reached,
  actual cause unresolved.
- Attempt5 (TASK-15766): init0/start-2, `executable`.
- Attempt6 (TASK-15774): failed at derp-proof; post-proof200/exposure not reached.
- Attempt7 (TASK-15847): failed/spent.
- Attempt8 (TASK-15890/run43394234276): failed at DERP-exposure.

All five observer probes remain failed/spent: runs43368317931,43371075839,
43372501871,43373949599,43377704582. PR1472 stays draft/unmerged salvage; two
unused TASK-15883 probes are retired. Other failures remain spent: Linux
JOB-6610/6615/6618; premerge JOB-6641/6643/6644/6647; JOB-6699 and JOB-6722.
No allowance is replenished.

Custody boundary (engineering_manager TASK-15621): the no-raw-address/PID/tuple/payload rule applies to the packet-proof and capture-diagnostic public fields. The pre-existing reviewed pairs handoff payload synthetic tailnet address and VM service journal metadata are existing public surfaces and are outside that assertion; credentials, enrollment/pairing material and raw capture lines remain forbidden everywhere.


## 20. macOS home lifecycle foundation (THR-360 C1+C2)

The per-user LaunchAgent lifecycle foundation is implemented in
`runtime/remote_access/launchd_agent.py` behind the service-manager protocol.
The maintained [macOS lifecycle contract](../agent-guides/contracts/remote-access-and-remote-jobs.md#macos-connector-lifecycle-slice-thr-360-c1c2)
defines paths, domain selection, CLI behavior and residual work. This additive
section narrows the historical macOS-home future-work entry: source service
management exists; macOS-home conformance and production readiness do not.

The founder's own macOS user owns the LaunchAgent, without admin or a
LaunchDaemon. The fixed default label is `ai.happyranch.connector`, under
`~/Library/LaunchAgents`, with owner-only plist/backup files and user Library
logs. `plistlib` round-trip validates syntax before replacement. Arguments
reference the source config without copying credentials into the plist. Linux
continues using its existing systemd backend, argv, units and dedicated account.
All CLI lifecycle service-manager failures now print `error:` and exit nonzero.
Rendered `LimitLoadToSessionType=["Aqua", "Background"]` permits GUI-login and
headless user sessions. Install/upgrade rewrite old definitions with this key;
validation and rollback continue accepting old backups without it. The plist's
`Disabled=true` default and all other keys remain unchanged.

The manager prefers `gui/<uid>` and probes `user/<uid>` only after an explicit
`Could not find domain for` response or exit 125 with `Domain does not support
specified action` (GUI domain unavailable to an SSH/Jenkins caller without an
Aqua session). Only a successful user-domain print permits fallback; a failed
probe reports both diagnostics. Other GUI diagnostics and later failures of the
pinned domain refuse without switching domains or escalating privileges.
Without GUI login, the explicitly started user-domain service runs for the
current boot/background session while that domain exists; reboot/logged-out
persistence is unproven. Autoload of `~/Library/LaunchAgents` after boot requires
a GUI login. The packaged Mac app runs in the GUI domain. Install enables login
startup unless `--no-enable` preserves the existing setting (fresh plist disabled); it does not start.
Disabled overrides match exact labels; sibling/custom/probe labels leave the
plist `Disabled` fallback intact. Malformed exact-label rows refuse.
Start bootstraps or kickstarts while preserving prior disablement, restart
uses `kickstart -k` on a loaded service, stop bootouts, and uninstall bootouts,
disables and removes the plist idempotently. Enable/disable alone do not stop
an existing process. `KeepAlive=true` recovers on every exit; the ten-second
throttle limits rapid retries. Upgrade/rollback reread replaced plists through
bootout/bootstrap, back up owner-only files and verify process recovery.
Successful bootout can precede process exit (`SIGTERMed`). Stop polls print
for at most 30s after bootout, at intervals <=0.5s; all print/domain probes
consume that same deadline. Only not-found with an accessible domain proves
absence. Deadline, denied/lost domain or malformed output fails closed with
files retained. Already absent skips bootout. Sidecar stop settles before
connector stop; replacement and uninstall cannot write/remove before absence.
No ExitTimeOut or other plist key changes. The connector-managed finally path
uses the same per-target settle, preserving its 100s total cleanup cap and
recording each attempted target's last <=2048-character raw print and elapsed
settle seconds. Scratch removal shares that deadline; later targets/removal
receive only the remaining time.
Its stop/restart/uninstall CLI calls allow <=120s for the two agents within
the unchanged 240s lifecycle, 3300s suite and 5400s job budgets.
Backups are completely written, flushed and fsynced in a nonselectable temporary
file before atomic publication. Rollback fully reads and validates its chosen
backup before bootout; invalid candidates leave the running service untouched.

Status reports the selected `domain` (`gui/<uid>` or `user/<uid>`),
loaded/running/PID and nullable last-exit code/signal from launchctl; absent,
unloaded and inaccessible are distinct. Only exact top-level `state = running`
with a positive PID claims active/running. `waiting`, `not running`, `spawn scheduled`,
`xpcproxy`, `exited`, `exiting`, `penalty box` and all other nonempty states remain
inactive, with PID zero and raw `sub_state` capped at 2048 characters. Missing/empty
state, duplicate observed fields, malformed numeric fields, unbalanced braces or
quotes, and running without a valid PID refuse. Nested job/process fields do not
replace top-level state; braces inside double-quoted values, including escaped
quotes/backslashes, do not change depth. Running alone is not readiness.

C3 (PR 2) injects a macOS readiness sink into the unchanged shared notify loop.
The connector owns an atomic 0600 JSON readiness record at
`<managed-state-root>/<label>.readiness.json`, with PID, foreground-run start
wall time, ready Boolean, last healthy wall time, increasing sequence and fixed
non-secret reason. It writes starting/not-ready before checks, ready on first
and subsequent healthy passes, and not-ready on readiness/listener loss and
shutdown. Exclusive same-directory temporary files are flushed/fsynced before
rename; failed publication retains the prior complete record and cleans up the
temporary file. No STATUS input, bearer, key or credential content is recorded.

C4 (PR 3) finalizes the Darwin default state root as
`~/Library/Application Support/HappyRanch/connector/<state_dir>` (default
`state_dir=happyranch-connector`). The readiness file is
`<managed-state-root>/<label>.readiness.json`; custom labels get separate files.
`managed_dir_root` retains its override semantics: `<override>/<state_dir>`.
Directories are traversed without following any symlink; new directories are
0700 and an existing writable state leaf must be current-euid owned 0700.
Existing ancestor modes remain unchanged. Readiness publication/cleanup uses
the pinned parent descriptor and status refuses aliased parents. The C3
provisional `~/.local/state` path was never released/deployed; no migration or
compatibility code is needed. Linux StateDirectory/state-root resolution stays
unchanged.

The founder-approved macOS same-user posture reads the daemon token directly
through `DarwinFileDaemonCredentialProvider` (the file-provider interface).
`daemon_token_path` must be explicit, normally
`~/Library/Application Support/HappyRanch/daemon.token` for the bundled app.
The app's `AppDelegate` selects that daemon home and `EnvironmentSanitizer`
passes `HAPPYRANCH_DAEMON_HOME`. `runtime.runtime.token_file()` alone defaults to
`~/.happyranch/daemon.token` and is therefore not a safe connector default.
Darwin rejects configured `credentials_directory` or any presence of
`CREDENTIALS_DIRECTORY`, including empty, with fixed clean configuration errors.
The token reader follows no leaf or parent symlink and requires a regular
single-link file owned by the current euid, no group/other mode bits, valid UTF8,
nonempty after stripping, and at most 64 KiB. Named/open inode identity and
before/after metadata checks bound replacement/read drift; failures expose only
a fixed non-secret reason. Linux credential classes and selection stay unchanged.

`launchd_files.DARWIN_ENROLLMENT_KEY_PATH` is
`~/Library/Application Support/HappyRanch/connector/happyranch-connector/enrollment.key`;
overridden layouts use `<managed-state-root>/enrollment.key`.
`credentials.read_darwin_enrollment()` is the C5/C6 handoff reader: an absolute
literal, no-symlink-parent/leaf, current-euid, single-link regular 0600 file,
nonempty and at most 64 KiB, returning a bytearray. This matches the Linux
installer contract except root ownership is replaced by current-euid ownership
without a group-owner requirement. It performs no staging/enrollment. Plists,
config argv and CLI/status observations carry paths only, never token/key values.
Standalone coverage uses real filesystem objects on Linux with Darwin selection;
alternate-euid cases substitute process identity against real ownership metadata.
Native Darwin path/credential execution is NOT RUN; no C4 Mac mini run is authorized.

A watchdog thread begins before publication/checks and force-exits 75 after
`watchdog_sec` without a completed healthy pass (including publication), using
monotonic time and no main-loop/filesystem lock at expiry. Startup and shutdown
are bounded by that same deadline. launchd KeepAlive owns restart; observed
readiness/listener loss still closes admission and exits 1. The thread requires
Python scheduling and cannot guarantee recovery from host sleep or a runtime-wide
freeze. It makes no claim of OS process-birth authentication.

CLI status adds readiness fields while preserving all native process fields.
Ready requires launchd running with positive PID P, record PID P, ready=true,
and healthy wall-time age in [0, watchdog_sec + poll_seconds]; the stated margin
is one configured poll interval. Future wall times fail freshness. Otherwise it
reports not-loaded, starting, running-not-ready, stale-readiness, pid-mismatch,
record-missing/corrupt/foreign/unavailable. Process absence/startup takes
precedence, with the file observation separately retained. Invalid/missing,
oversized (>4096 bytes), symlink/special/foreign-owner/multiply-linked/non-0600
or unreadable records never produce ready or crash status; raw invalid content
is not exposed. The maintained contract lists every added JSON field.
Linux sd_notify, systemd manager bytes, units, installer and status stay unchanged.

No native proof is claimed in this PR; the existing sleep-agent suite is unchanged.
Darwin sidecar integration, signing, frozen entry/bundling, Swift coexistence and packaged-app
acceptance remain future work (C6a Go build/readiness and C6-loss recovery are
recorded below). No change to Swift HomeConnector is included.

C5 (PR 4) adds the per-user managed installer through Darwin-only dispatch in
`runtime.remote_access.installer.main`; Linux's installer class/parser and systemd
manager remain unchanged. Its commands are `install --enrollment-key-file`,
`check-drift`, and `uninstall [--purge]`. Install's optional `--config` defaults
to the existing source CLI config. The operator provisions a managed-only config
and policy; 0600 no-follow reads validate both before staging under C4's final
state directory. The config uses `system=false`, default unit/state names and no
custom argv/root override. The token path stays explicit; the token is not copied.
The source-entry assumption is an installed/importable `runtime.remote_access.cli`
in the installing absolute Python interpreter, invoked with `run --managed --config`
pointing at staged `config.json`. No bundle path is invented; frozen entry refuses.

The C4 key reader validates the explicit absolute literal, nonempty <=64KiB
single-link same-user 0600 input before writes/launchctl. C5 stores `enrollment.key`,
wipes its memory copy, preserves the operator input and refuses an existing
stored key. C6b below supersedes that reinstall rule after C6a consumption; failure may retain partial files
requiring inspection/revocation and explicit purge. Existing trust/anchors are
never seeded or replaced. Config, copied policy, digest receipt and fixed logs
are 0600. New directories are 0700; managed connector/state roots require 0700.
Literal home traversal refuses unsafe, foreign or symlinked directories/files;
safe shared ancestor modes are retained. Preflight refuses conflicting files;
install and check-drift refuse every plist pending entry. State traversal refuses
cross-device subtrees, >4096 entries or depth >32, without claiming a concurrent-writer fence or transaction.

The existing `LaunchdServiceManager` writes/enables the plist; installation does
not bootstrap/start or claim readiness. Identical plists are enabled without new
backups. `check-drift` observes plist/config/policy digests from `install.json`,
layout and log metadata, initially reporting `readiness=not-verified`, `sidecar=not-installed`
(C6b below replaces these placeholders with both process/readiness observations).
It detects missing/differing/unsafe files and a changed source interpreter, with
non-secret `error:`/exit 1 on refusal. Digests are observations, not authentication.
Uninstall preflights, delegates stop/bootout/disable/plist removal, rechecks and
removes config/policy/receipt and fixed logs. Normal uninstall retains state/key;
purge additionally removes the validated state subtree. Partial/missing installs
are idempotent. Both removal modes accept an interrupted-publication pending
plist only when it is a current-user single-link regular 0600 file, checked on an
opened no-follow, nonblocking descriptor. Only after verified stop/bootout does
uninstall revalidate the opened and no-follow named inode, unlink the pending
file and sync its parent. Unsafe pending entries refuse before lifecycle effects;
failed stop/bootout retains pending/config/key. Unsafe state also refuses removal.
The same-user concurrent-rename limitation remains. No source
input, token, unrelated log, shared parent or lifecycle backup is removed.
The maintained contract defines exact paths and remaining limitations.
Standalone filesystem/fake-launchctl tests add no native acceptance. C5 uses
ZERO Mac-mini runs; C6a/C6b deliver sidecar integration below; C7/C8 and
combined end-of-goal native acceptance remain open.

Start-failure probe context records bounded plist lint, mode/owner versus current
UID, session types and a label-filtered launchd log excerpt before cleanup.
Observation failures/timeouts are recorded without replacing the start failure;
the original deadline and command cap apply. A finally-path receipt records
scratch removal after disposal on success and failure.

The source-only `connector-launchd` native suite uses a unique harmless sleep
program, not the real connector: install, start and PID, SIGKILL and replacement
PID, stop/unloaded, uninstall/absent, plus guaranteed cleanup attempts and
explicit incomplete-cleanup errors. Before domain selection it records UID,
`launchctl managername`, both domain print exit codes and capped diagnostics;
it retains these facts on selection failure and records a selected domain only
on success. Per-step `status_observations` retains the last raw service `print`
and `print-disabled` excerpts (each <=2048 characters) and actual exit codes
for absence, install/start, running/recovery polls, stop/stopped, uninstall/absent
and cleanup. Parser failures retain the already captured raw text; command
exceptions retain available output or null when unavailable, plus a bounded
error diagnostic. Inactive/unknown states keep polling until the original deadline;
malformed output and exhaustion still fail. Capture adds no commands and preserves
the 90-second observation and 1MiB command-output caps.
QA owns execution on the existing Mac-mini job; no new job or trigger is introduced.
Neither fake-runner tests nor this stand-in prove network, credentials,
readiness, sidecar, installer or packaged-app acceptance.


C6a (PR 5) adds the Go-side Darwin/arm64 CGO-disabled target under the existing
`app/linux/tsnet-sidecar` module, using Go 1.23.12 and unchanged go.mod/go.sum.
The required `--readiness-file` flag is an absolute clean literal path; optional
`--watchdog-interval` defaults to 30s and must be positive. Linux refuses both
flags and keeps its existing sd_notify/WATCHDOG_USEC behavior. Runtime Darwin
selection uses C3's exact six-field JSON record and fixed reasons: starting,
healthy, waiting-for-readiness, readiness-or-listener-lost, stopping. Starting
is published before Server.Up; healthy requires all existing enrollment,
durability, expected-peer, loopback-probe and listener gates. Healthy publication
refreshes at half the watchdog interval, capped at 100ms. Listener loss publishes
false and exits nonzero; SIGTERM/SIGINT publish false/stopping before teardown.

C6-loss (PR 6) checks connector TCP reachability only in the Darwin launchd
healthy loop. It dials the configured literal-loopback `ConnectorAddr` every
`min(1s, watchdog_interval/4)`, with timeout
`min(250ms, watchdog_interval/8)` (each floored at 1ns). One failed dial publishes
`ready=false` with the existing C3 reason `readiness-or-listener-lost`, then
exits 1 after service teardown. The normal detection budget is cadence plus
timeout: at most 1.25s with the default 30s watchdog, plus Go scheduling and
readiness-publication/teardown time. For watchdog interval w, the cap-aware
combined probe budget is min(1s,w/4)+min(250ms,w/8), with each term floored at
1ns; for example, w=3s gives 750ms+250ms=1s. The independent monotonic watchdog
still exits 75 if publication or teardown stalls. A successful probe immediately closes the
connection without sending protocol data or credentials. TCP reachability does
not prove application-level health. Connector-loss recovery is sidecar exit +
launchd KeepAlive, without a second supervisor. Linux still relies on systemd
BindsTo; its serving/readiness path is unchanged.

The Go writer mirrors C3's descriptor-relative no-follow parent traversal,
current-euid 0700 writable directory, exclusive 0600 temp, file fsync and atomic
rename. The unchanged Python status reader accepts the record. A separate
monotonic watchdog starts before publication/startup and exits 75 without waiting
for service/filesystem locks after an interval without completed healthy
publication; shutdown remains bounded. launchd owns restart. Go scheduling is
required; host sleep/runtime freeze recovery is unproven. Darwin ignores
CREDENTIALS_DIRECTORY and always uses the existing same-user 0600 one-use
credential-file/consumed-marker/deletion/empty-key restart contract.

`tools/generate_inventory.py --target darwin-arm64 [--check]` maintains separate
`third_party/darwin-arm64/{dependency-inventory.json,THIRD_PARTY_NOTICES.md}`;
Linux's historical library inventory and notices remain byte-identical.
`--check` verifies without writes. C6-loss reconciles Darwin against the command
package graph, adding the already-pinned `github.com/mdlayher/sdnotify@v1.0.0`
module/license omitted by the earlier library-only inventory. Darwin-only build
modules relative to Linux remain `github.com/google/uuid@v1.6.0` and
`github.com/prometheus-community/pro-bing@v0.4.0`, already pinned in go.mod/go.sum.
Build instructions and exact record fields are in the sidecar README. Darwin
checks here are cross-build/test compilation/vet only; native execution is NOT
RUN (zero authorized). C6b below delivers Python handoff/installer integration
and replaces C5's sidecar placeholder with real observations. App bundling/frozen entry, signing and
packaged-app acceptance remain open; Swift HomeConnector is unchanged.


C6b (PR 7) integrates the Darwin sidecar with the existing managed installer.
It owns `ai.happyranch.connector` and `ai.happyranch.tsnet-sidecar` through the
same LaunchdServiceManager (the sole launchctl caller), both KeepAlive with the
existing 10-second throttle. Required install inputs are an explicit absolute
`--sidecar-binary` and private `--sidecar-config` JSON; no bundled path is guessed.
The binary is a literal executable, regular/single-link, root/current-euid owned,
without group/other write bits. Config uses Go's string fields, refuses unknown/
duplicate fields, validates private HTTPS control/role/peer/private-only policy,
a valid listen port and a connector address matching the managed loopback port.
Installer-owned StateDir/CredentialFile replace source path fields. It stages
0600 `sidecar.json` in connector state, uses a separate current-user 0700
`happyranch-tsnet-sidecar` state leaf under the C4 Library root, and passes only
config/readiness/credential paths plus `--watchdog-interval` from watchdog_sec.
The readiness leaf is `ai.happyranch.tsnet-sidecar.readiness.json` in sidecar state.
No credential content or environment is rendered. Source Python must be installed/
importable; frozen entry and executable signing/content attestation are not supplied.

Install enables but never starts either agent, retaining C5. Linux's managed
installer starts its target and blocks on Type=notify; launchd has neither a READY
boundary nor dependency target. Darwin installer start/stop/restart/status/enable/
disable operate the composite; the existing managed-config CLI delegates lifecycle
and uninstall to it (managed install requires installer inputs). Start/enable is
connector then sidecar; stop/disable is sidecar then connector. Restart stops both
with bootout/absence verification before starting both in forward order. Uninstall
stops both before any file removal, rechecks the private layout, disables both,
then removes both plists, safe pending files, staged configuration/receipt and four
fixed logs. Sidecar stop failure leaves connector and all files untouched; connector
stop failure also retains all files. Failed sidecar start may leave connector active.
Source DIY/lab CLI and all Linux behavior stay unchanged.

Startup gates wait for the connector probe/listener and exit nonzero on failure.
After startup, PR1494's Darwin TCP probe publishes ready=false with reason
readiness-or-listener-lost on connector loss, closes admission and exits 1.
launchd KeepAlive restarts it; it may cycle under the existing 10-second throttle
until the connector is ready. TCP reachability does not prove protocol health.
There is no BindsTo/Upholds relationship, login ordering guarantee or in-process
supervisor. Status has connector/sidecar
objects with all C3 process/readiness fields and ready only when both are ready.
Absent plist and service adds not-installed; other C3 substates (including not-loaded,
starting, running-not-ready, stale/corrupt/PID mismatch) remain. Drift validates the
version-2 receipt's staged config/policy/sidecar/plist digests, executable paths,
layout/logs and enrollment state, and reports both observations. Process state
alone cannot imply readiness. A C5-only receipt requires explicit uninstall/reinstall;
an unconsumed stored key requires explicit purge before fresh enrollment. No
automatic migration or trust-state replacement is performed.

Key only means staged: reinstall refuses replacement. Marker only means consumed:
reinstall without enrollment input verifies the exact SHA256(RoleIdentity+NUL+
ControlURL) newline marker and preserves node identity/state. Both key and marker
refuse install/start/drift, as does an invalid marker. Neither present refuses
start/drift and requires a fresh explicit key for install. Go alone consumes/deletes
the key and writes the marker. Normal uninstall preserves both state trees (including
marker, node state and ambiguous enrollment for inspection); purge additionally
removes both validated no-follow 0700 trees. Unsafe entries refuse before effects.
Both modes support partial/repeated removal. Shared parents, operator inputs,
daemon token, unrelated logs and backups remain. Same-user rename and C3 wall-clock/
process-identity/scheduling limitations remain; receipts are observations, not auth.

Retained standalone mac_native launchd/installer tests use temporary real files and
scripted launchctl; no native run is authorized or claimed for C6b. Goal budget is
PR 7/10; Mac mini 6/8 used, slice 0 runs. C7 below supplies app bundling/frozen
entry and signing enumeration; C8 retains Swift coexistence and combined
packaged/native acceptance. No app screen, dependency or CI trigger changes.

### C7 — frozen daemon entry and bundled sidecar (PR 8)

The daemon's fixed hidden `--remote-access` entry dispatches before startup to
the existing connector CLI. `--remote-access installer ...` selects the Darwin
installer. Frozen connector ProgramArguments are the absolute bundled daemon,
`--remote-access run --managed --config <staged-config>`; source `-m` argv is
unchanged. The existing runtime PyInstaller hook collects the needed modules.

Build the existing sidecar command separately with the same pinned Go1.23.12,
`GOTOOLCHAIN=local`, `-mod=readonly`, `GOWORK=off`, Darwin/arm64 and cgo disabled.
Ship it at `Contents/Helpers/happyranch-tsnet-sidecar`; existing build/basic
checks require executable arm64 bytes. Frozen installer default derives that
path from `Contents/Resources/daemon/happyranch-daemon`; explicit operator binary
paths take precedence. Source installs retain their explicit binary requirement;
the private sidecar config is required in both modes. Sidecar validation,
enrollment, lifecycle and same-user token custody do not change.

Retain both existing Darwin THIRD_PARTY_NOTICES and dependency inventory as
originals under the app licenses manifest's `runtime:Go-sidecar-Darwin-arm64`
owner, validated and archived through the existing notice path. Both existing
signers enumerate a helper from the retained baseline before the outer app and
use the existing executable-signing branch/identity, with no entitlement or
notarization change. Older artifact pins remain untouched; this supplies no
new-artifact signing or publication approval.

Assumption: absolute plist bundle paths are operator-managed. A missing or
nonexecutable plist executable, or connector argv differing from the current
bundle/source, makes check-drift refuse with uninstall/reinstall guidance. A
move is detected even if the old executable still exists. No watcher or
automatic rewrite is added; existing normal/purge state-retention rules apply.

C7 authorizes no native run/app build (PR8/10, Mac mini6/8, slice0). Portable
tests and Darwin cross-compilation are source evidence only. Packaged-app
execution, signing and combined native acceptance remain unproven and depend
on the separate THR-346 packaged-app check pending founder approval. Linux
implementation/inventories, Swift sources, dependencies, required lint/static
checks and CI triggers remain unchanged.

### C8 — Swift coexistence and combined source acceptance (PR 9)

Before Darwin managed `install`, `start`, `restart` or `enable` performs any
managed file write or launchctl operation, it reads the current user's TCP
listeners through OS-shipped `/usr/sbin/lsof` (`-nP -a -u <uid> -iTCP:8443
-sTCP:LISTEN -Fpun`). Apple's lsof 4.91 also emits the default `f` descriptor
field with this selection. The parser validates ASCII descriptor numbers or
documented non-error FD tokens before each file's address; malformed, unknown,
foreign-UID or incomplete file records remain unavailable. The `err` FD token
also refuses. See Apple's pinned [field emission](https://github.com/apple-oss-distributions/lsof/blob/7a8a1b2a3c0f35c30a5fcd0927f31d441c3e5255/lsof/proc.c)
and [FD grammar](https://github.com/apple-oss-distributions/lsof/blob/7a8a1b2a3c0f35c30a5fcd0927f31d441c3e5255/lsof/lsof.8).
A non-loopback listener on 8443 refuses with a fixed,
secret-free Swift HomeConnector message. A failed, malformed, diagnostic-bearing,
oversized (64 KiB) or timed-out (5s) inventory also refuses. Loopback listeners,
including the managed connector, do not conflict. `status` and `check-drift`
include `coexistence.state` (`clear`, `conflict`, `unavailable`) and a fixed
message; composite ready also requires clear inventory. Stop, disable and
uninstall remain available. No Swift preference is invented, and the app's
connector is never stopped or modified by the managed installer.

The signal follows the shipped Swift HomeConnector's port 8443 and tailnet-IP
binding. An unrelated current-user non-loopback listener on that port is a
false positive. The read-only observation cannot serialize a later Swift start,
and a future Swift port change would escape detection until parity is updated.
Operators must still avoid enabling both listeners. This is same-user
cooperative admission, not an atomic exclusion mechanism.

Both managed plists now pin `EnvironmentVariables.HOME` to the installing
process's home and `TMPDIR` when set. No credentials are placed in environment
or argv, and launchctl's shared environment is never changed. Both keys are
part of plist drift comparison: a changed installing HOME/TMPDIR requires
uninstall/reinstall. The generic LaunchAgent renderer's default remains unchanged.
Source mode still requires an absolute interpreter that can import the checkout
outside its working directory; no product PYTHONPATH or WorkingDirectory is added.

The new allowlisted `connector-managed` native suite uses the existing job's
private HOME/TMPDIR and fixed UID-scoped labels `ai.happyranch.connector` and
`ai.happyranch.tsnet-sidecar`. Before managed effects it proves both services
absent in `user/<uid>` and selectable `gui/<uid>`, and both private plists absent.
Any collision or unavailable observation fails closed without installing or
cleaning preexisting targets. Cleanup ownership begins only after this proof.
The source suite stages an offline scratch venv/.pth using already-bootstrapped
packages, provisions the existing pinned Go1.23.12 toolchain, builds the checked-out
sidecar with `GOFLAGS="-mod=readonly -modcacherw"` in this suite only, then drives
the real source installer CLI. Modules remain readonly; downloaded cache
directories remain writable.
It exercises both-agent install/start/status, exact connector PID SIGKILL and
KeepAlive replacement, stop/drift, coexistence refusal using its own temporary
non-loopback 8443 listener (occupied port refuses), normal uninstall and purge.
Status is recorded verbatim as bounded JSON; the sidecar must remain not ready
with a valid negative readiness record (running-not-ready, starting or PID-mismatch
while launchd retries). Missing/corrupt records and fabricated ready are rejected.
Synthetic config/policy/enrollment/token files and a loopback unavailable control
endpoint provide no real enrollment or daemon. No real credentials are used.
Bounded raw launchctl print/print-disabled excerpts and finally-path service,
plist and scratch receipts survive failures. Scratch removal validates the
created root identity and traverses literal directories through no-follow fds;
symlinks are unlinked without following targets. Permission errors add owner
write/execute only to the contained parent directory fd and retry once. Regular
files, outside targets and the root's parent are never chmodded. Each entry
checks the shared cleanup deadline; depth >=128 refuses. `scratch_removed` is
always a Boolean and `scratch_error` is empty on success or <=512 characters
on failure/retention. Removal failure and cleanup uncertainty still fail the suite;
any suite-local retained scratch remains subject to the existing job EXIT trap.
The existing connector-launchd stand-in suite is unchanged.

C8 maker delivery and this fix-forward use ZERO Mac-mini runs (PRs 9/10;
Mac mini 8/8 spent). Build31 at `bc42318f` passed build/install/start/status and
KeepAlive recovery, then failed at stop and immediate cleanup absence. The
subsequent build32 at `52fa59a9` passed lifecycle and final service/plist absence
but failed removing its Go module cache before the suite scratch receipt.
Build31/build32 scratch residue remains unobserved and untouched; further native
runs are Founder-reserved. The repaired head's combined native suite is NOT RUN
in this leg. A future run proves source
CLI/native lifecycle only: real tailnet enrollment/readiness is unproven, as are
login/reboot persistence and packaged execution. Packaged-app connector acceptance
depends on the separate THR-346 packaged-app check, pending founder approval.
No Jenkins config, dependency, Swift, Linux, Go-source/inventory, signing identity,
CI trigger or required lint/static check changes are included.

### Mac client native enrollment and peer dial addendum (THR-327, PR1a)

The Mac-only archive implements the approved TASK-16100/TASK-16088 native slice;
Swift transport selection follows in PR1b; Keychain/UI remains a later slice. Managed init rejects
presence (including empty) of TS_AUTHKEY, TS_AUTH_KEY, TSNET_FORCE_LOGIN and
TS_DEBUGSYSPOLICY_AUTH_KEY, sets explicit persistent Dir/ControlURL/Hostname,
uses non-ephemeral membership and discards logs with logtail disabled. Up waits
for Running/IP, closes/releases the enrollment engine, reopens the same state
with an empty key and waits again, then durably commits the consumed marker.
One context caps the attempt at 120 seconds. Cancel/close serialize with startup;
no key replay or automatic interrupted recovery is supplied. The isolated
ManagedTailnet/profile-UUID directory uses private owned files, no-symlink path
traversal, an exclusive lock and atomic nonsecret phase/marker persistence.
Explicit empty-key checks can inspect interrupted submitting membership; joined
resume requires matching profile/state/marker. A confirmed-revoked profile is
not admitted. Cancellation/timeout never proves enrollment was undone.

Managed dials use only exact current embedded-map peers and the captured
v1.78.0 NetstackDialTCP callback, with address/route/key checks, a per-engine peer
key pin, post-dial/admission checks and per-write revalidation. Legacy dial
exports refuse in managed mode; legacy-initialized engines preserve their
existing ephemeral/transport behavior. This changes no connector, sidecar,
server, DIY, signing or revocation contract. See the Mac README for ABI/test
commands; real-tailnet and macOS acceptance remains separate and unclaimed.


### Mac ClientBridge managed lane addendum (THR-327, PR1b)

The explicit `.managed` ClientBridge lane calls configure-only managed init and
one 120-second managed Up; saved-membership resume supplies an empty key.
Its caller-owned malloc/calloc buffer transfers custody to ManagedEnrollmentKey,
which wipes the entire initialized allocation including terminator with
memset_s before free on every exit, immediately after init before Up.
PR2 owns login-Keychain deletion before this API; no key String/environment,
logging, defaults or fallback store is introduced.

Both pairing and all subsequent HTTP/SSE/upgrades/probes use only
`tsnet_conn_dial_managed` with shared read/write/close handling. Pairing retains
one 30-second deadline, bounded fragmented responses, partial writes and no
code retry. Initial target refusal (-17) and peer loss/change (-18) remain
separate from pairing 403 and ordinary unreachable. Changed target/peer closes
traffic/engine, discards credential/pin and requires empty-key reopen and
explicit fresh pairing, retaining saved membership. Native ownership remains
reserved until cancellation, Close and outstanding dials settle; generations
reject late handles/credentials. The DIY default still uses NWConnection;
the GUI developer environment enrollment/transport fallback is removed.
CLIENT pairing alone no longer publishes online: authenticated runtime health
through the paired bridge is required. Keychain/UI, native screenshots and
release signing/pins remain later slices. Swift compile/tests and real managed
tailnet acceptance are NOT RUN on the Linux implementation host; see the Mac
README and PR evidence for exact limitations and the retained DIY keepers.

### Mac join UI and login-Keychain custody addendum (THR-327, PR2)

The existing CLIENT remote form now has an explicit Managed network selector;
DIY remains the default NWConnection lane. The managed target is fixed before
joining to match ClientBridge's immutable audience. Join uses a private,
non-restored SecureField and a serialized file-based **login** Keychain store:
exact service `ai.happyranch.HappyRanchApp.managed-enrollment`, attempt-UUID account,
generic password, synchronizable=false, Data Protection omitted, default creator
ACL, no access group/accessibility class/secret metadata. No entitlement or signing
policy changes. Stage once, clear the field immediately, retrieve into owned C
storage, require exact successful deletion and absence confirmation **before**
calling native init/Up. Failure blocks network; locked/ACL guidance is fixed and
there is no fallback store or raw Security/upstream error publication. Owned
bytes are wiped before free on every exit; this is not forensic memory erasure.

Before managed actions, enumerate stale metadata, delete every exact account in
that login Keychain and confirm absence. Cancel invalidates late callbacks and
awaits Security results and existing native teardown; no replay or automatic
resume. Saved-profile selection and empty-key membership checks are explicit;
native marker/state validation remains authoritative. A private nonsecret
`revoked` file blocks saved membership when the operator-confirmed action is
chosen. Confirmation shows and binds the active membership while connected,
or the explicitly selected saved membership after disconnect. The displayed
hostname, UUID and control server identify the exact membership marked; a
failed write keeps that same membership blocked through in-process refresh.
Failed/uncertain persistence blocks actions. Fresh recovery creates a
new UUID profile and requires a fresh enrollment key and fresh pairing.

Joined/unpaired/pairing is offline. Only authenticated paired runtime health is
online; managed health uses five-second checks and maps loss to reconnecting,
then paired-unreachable. Credential 401/403 says access denied/expired; timeout
says unreachable; neither asserts revocation. Pairing 403 says invalid/expired
pairing code, native -17/-18 remain distinct, and enrollment refusal does not
pretend to distinguish used from expired keys. Cancel/interruption warns that
remote enrollment may have completed and the key may be consumed. Disconnect
closes traffic and retains membership. ClientBridge gains only fixed health
categories and an awaitable wrapper on its existing teardown queue; the Bool
health API, transport and native lifecycle contracts remain.

PR2 adds real-Keychain custody and UI state tests under `app/mac/Tests` and
retains DIY listener keepers. Linux maker verification cannot execute Swift,
Security.framework or GUI capture. Native screenshots of every phase/error,
Swift build/tests, signed ACL/locked behavior, actual deletion-failure/wipe proof
and live join/relaunch/revocation remain **NOT RUN** pending a separately chosen
native venue. See the Mac README for the real-state capture checklist; no test-only
production state injection is provided. PR3 still owns release binding/signing.

### Linux managed identity ingress v1 (THR-327 slice 1a)

The explicit `linux-managed-identity-v1` profile uses the fixed
`/run/happyranch-connector/ingress.sock`, not a caller-selected endpoint. Go
`Profile` and Python `managed.profile` select it; only omission or an empty
string retains legacy ExpectedPeer/TCP behavior and Mac/DIY hosting is unchanged.
Non-string values (including null) and unknown strings refuse; the Go command
returns configuration exit 2 before state or credential handling. The identity
profile is Linux-only. `ExpectedPeer` and
`ConnectorAddr` are omitted in the new sidecar profile. Enrollment/restart retain
durable state/consumption, private-only config, connector liveness, listener and
watchdog gates; no peer is required for READY. Health makes no expected-peer
selection. An empty paired set grants no access.

Each tsnet connection resolves `LocalClient.WhoIs(remote IP:port)` and requires a
nonempty `Node.StableID`, with no hostname/IP fallback. It opens one fresh Unix
connection and writes one frame: ASCII `HRID`, byte version 1, uint16 big-endian
UTF-8 byte count, then StableID; total at most 1024 bytes. HTTP follows unchanged.
The Python listener lives in `diy_provider.py` with its managed transport override
in `managed_provider.py`; the shared `httpd.py` handler checks SO_PEERCRED against
the fixed happyranch service UID before frame parsing. Unknown version, missing,
empty, oversize, invalid UTF-8, CR/LF/NUL, truncated or duplicate frames close.
Initial frame/request-line reads have a two-second socket timeout. The socket is
0600 in an owned 0700 directory; existing/unsafe socket paths refuse rather than
being overwritten. Identity lives only in the handler's request-local
`ingress_node_identity` context; reserved HappyRanch/Tailscale identity headers
are stripped, including duplicates, while the existing device-credential header
continues to serve the unchanged pairing pipeline. Identity is not yet used for
pairing or authorization (slice 2).

Slice 2b-1 originally added only `RuntimeDirectoryMode=0700` through
`ConnectorUnitSpec.ingress_profile` for the fixed system service. Existing
hardening, MDWE, AF_UNIX allowance, capabilities, notify/watchdog and
target/bind/uphold relations remain exact. The later managed-identity connector
start-rate-limit change is described in
[THR-327 renewal unit upgrade](../agent-guides/contracts/remote-access-and-remote-jobs.md#thr-327-renewal-unit-upgrade-task-19228);
sidecar and legacy/other connector limits remain unchanged.
The legacy installer still validates legacy configs; slice 3b owns generated
profile/unit selection and migration. No service was installed or restarted.
CA/TLS/control/DERP trust changes belong to slice 1b. Real Headscale v0.25.1 WhoIs
and native recovery acceptance remain M2/later-slice work.

## Pinned pairing and per-device authorization (slice 2)

THR-327's managed ceremony core extends the existing anchored transaction to v3;
there is no second trust file. PinnedPairingManager exposes fixed in-process
status, digest-only invite issuance, captured-generation/tuple approval and rejection,
and device revocation for future helper wiring. It does not authenticate a helper
or install an IPC endpoint. The authoritative design is PR #1565 at
e11ad4a5ffabc99b88244b9fbb27168a81c50a39, §§2, 4, 5 and slice 2 in §8.

An invitation becomes the sole pending actual (control_plane_id, stable_node_id)
in one serialized transaction. Approval durably commits an internal device ID,
pin, credential digest, monotonic epoch, expiry and revoked flag before the
credential is deliverable. The same-node handle-bound completion is one-use;
matching an invite fences its digest/generation in-process before any write.
Failed publication makes a best-effort durable burn; persistent storage failure
cannot reopen the invite in that owner, and startup burns a persisted unconsumed
invite before serving. Only fresh explicit issuance supersedes the fence.
Unfinished invitation/pending/delivery authority burns on restart, and a lost
undelivered grant requires a new invitation/approval. Completed grants survive
restart. Unknown/missing/mistyped fields, duplicate keys, torn state and anchor
rollback fail closed. Approval refuses a new managed grant when 32 pinned device
records already exist, including revoked pins; parsing does not cap historical/DIY
records. Legacy anchored unpinned records, including more than 32 devices, remain
DIY-usable/revocable/removable, load as re-pair-required for managed, and cannot pass
pinned admission or spend the pinned grant budget.

Literal no-follow traversal requires a real final parent owned by the effective
UID and tightens its mode to exactly 0700, including the shipped owned-0755
installer layout. Symlinked/non-directory/foreign-owned parents refuse. Existing
unsafe snapshot/anchor/lock metadata refuses without chmod/chown repair; stricter
installer layout remains owned by slice 3b.

The pure authorization.admit function reloads current anchored trust and requires
credential digest/epoch/expiry/revocation/audience plus exact control-plane/StableID
pin equality. StableID enters as a trusted plain argument from ingress; the
control-plane ID is fixed connector configuration. Headers, names, IPs, membership
and old credentials cannot supply or change a pin. Status is secret-free, with
bounded escaped identity labels, StableID fingerprint and comparison phrase;
OS-derived friendly-label transport is not part of this core slice.

Attributed stream registration carries internal device ID and epoch. Pinned revoke
persists invalidation, fences old registrations and closes only the selected device's
streams before success. Physical cleanup failure remains RevocationIncomplete;
other devices remain usable. Existing unattributed/DIY paths keep their versioned
semantics. Request, WebSocket and SSE admission wiring is explicitly deferred to
slice 2b after PR #1572. No UI/helper/socket/installer, live Headscale or host change
is delivered or authorized by this subsection.

### Linux native account sign-in (P23)

The GTK system-Python shell owns the fixed `test` / `https://test.happyranch.ai`
native sign-in consumer, system-browser flow, loopback callback, Ed25519
installation key, serial rotation and sign-out. It requires system
`python3-cryptography` alongside GI; it uses Ed25519/raw serialization compatible
with the authorized Jammy 3.4.8 API and hashlib S256. Account credentials never
enter the daemon, WebKit, argv, environment, CLI output or diagnostics.

Account key/session custody uses only the unlocked default login Secret Service
collection in a separate environment/origin-bound schema. Unavailable/locked/
denied custody is visibly memory-only; there is no plaintext/0600 fallback.
Stored bytes require current Services validation, with no offline grace.
Definite 503 and TLS/DNS/connect/timeout/no-body/unparseable failures show
“authorization unavailable”. Ambiguous refresh output invalidates the local
session tuple, keeps the installation key and requires fresh sign-in without
replay; failed successor saving keeps the successor in memory and attempts to
remove stale custody. A refresh 401 requires new sign-in.

Cancellation/generation fencing and one lifecycle lock protect exchange/rotation
saves. Sign-out seals admission, drains an issued refresh and logs out its winning
access generation, then deletes account tuple **and installation key**, even if
server confirmation fails. Fresh Secret Service readback is required to claim
local deletion; uncertainty stays visible. A later sign-in is a new installation
(the accepted Linux policy for parent coordination with Mac P22).

Before presenting a one-use refresh, key-only custody must be confirmed. A failed
pre-issuance custody write sends no refresh; a definite nonconsumption 503 may
restore the predecessor. This prevents replay even after response/save loss.
The expired-access sign-out rotation uses the same confirmed key-only gate.
If the provider disappears after issuance and final deletion cannot be
confirmed, reopening retains the installation key without an issued predecessor.
Failed prerequisite confirmation sends no refresh; sign-out still attempts
final tuple/key deletion and reports uncertainty.

Close also seals admission/publication, then drains an issued refresh before
advancing the epoch: successor custody or predecessor invalidation must settle
before shutdown joins its tracked panel worker. Ambiguous output retains the key
and requires sign-in again on reopen, never issued-old replay. GTK projection,
Cancel and close admission do not take the custody-held lifecycle lock; the final
join occurs after the GTK loop exits. Successful session lists use a bounded
16 KiB JSON budget for ten nine-field rows and maximally escaped 128-byte labels;
other responses and keyring custody keep the strict 8 KiB budget.

This slice grants identity only. Retained LAN home mode (THR-327), home custody
and the local daemon token stay untouched; there is no home fallback. P20/P21
own join, tsnet, devices, leases, connector admission, Host/Client mode, Move and
removal. Real-network/TEST-host and stock-distro acceptance remain **NOT RUN**;
local protocol/keyring/widget checks do not qualify those boundaries. See the
[Linux release handbook](../operations/linux-release-handbook.md#linux-native-account-sign-in-p23)
for implementation placement, dependency, custody and supported focused venues.
