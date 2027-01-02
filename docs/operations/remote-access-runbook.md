# HappyRanch Remote Access — Self-Hosted headscale + DERP Runbook

## Home-network port upgrade (THR-327 seq758)

Home mode uses fixed LAN ports: Headscale coordination and embedded DERP on
TCP 28443, STUN on UDP 23478, metrics on 127.0.0.1:29090, and TLS gRPC on
127.0.0.1:29443. These numbers do not establish trust. The control URL is
`https://control.happyranch.invalid:28443`. Linux and Mac clients learn the
explicit DERP/STUN ports from the server map; the home CONNECT forwarder
accepts the fixed name on 28443 or 443 and dials the same admitted LAN IP:28443.

Upgrade in this order:

1. On the current **old build**, **Turn off** home-network access and confirm it is off.
2. Install the new .deb / Mac build.
3. **Turn on** home-network access with the new build.
4. Replace the two manual LAN-only UFW rules, using the same LAN subnet.
5. Re-invite **each previously approved device**. Devices and their trust are not migrated.

If the new build was installed while the host was still READY on the old
ports, both Turn on and Turn off refuse before stopping services or changing
files: “This home network was set up by an older version. Reinstall the previous
version, Turn off there, then install this version and Turn on.”
“此家庭网络由旧版本设置。请重新安装之前的版本，在旧版本中关闭家庭网络，然后安装此版本并开启。”

For .deb recovery, replace `PREVIOUS_VERSION`, `NEW_VERSION` and `amd64` with
the exact previously installed/new package versions and host architecture,
then use the local package files:

```sh
sudo apt install --allow-downgrades ./happyranch_PREVIOUS_VERSION_amd64.deb
# Open the previous build, Turn off, and confirm it is off.
sudo apt install ./happyranch_NEW_VERSION_amd64.deb
# Open the new build and Turn on.
```

For Mac, restore the previous build, Turn off there, then install the new build
and Turn on. This is a manual home-network recovery procedure, not an updater
rollback or a device migration. Complete steps 4 and 5 afterward.

For a LAN of `192.168.1.0/24`, run these exact rules; substitute the **same
actual LAN subnet** in all four commands if yours differs:

```sh
sudo ufw delete allow from 192.168.1.0/24 to any port 8443 proto tcp
sudo ufw delete allow from 192.168.1.0/24 to any port 3478 proto udp
sudo ufw allow from 192.168.1.0/24 to any port 28443 proto tcp
sudo ufw allow from 192.168.1.0/24 to any port 23478 proto udp
```

F3-managed old rules are separate from these untagged manual rules. Before
upgrading an F3 host, old-build Turn off removes its exact owned 8443/tcp and
3478/udp rules. The ownership comment is necessary but insufficient: removal
also compares the source subnet, destination dial IP, port, protocol and all
other normalized rule fields. New-build Turn off/Turn on matches only
28443/tcp and 23478/udp; it does **not** remove old rules by comment alone.

If the old build was not turned off successfully, restore that build and Turn
off there first. For leftover old F3 rules, inspect `sudo ufw status numbered`
and the persisted rule specifications, verify the exact source subnet,
destination dial IP, protocol, port and `happyranch-home-headscale` ownership
comment, and delete only those exact rules. For example, if those verified
values are `192.168.1.0/24` and `192.168.1.40`:

```sh
sudo ufw delete allow proto tcp from 192.168.1.0/24 to 192.168.1.40 port 8443 comment happyranch-home-headscale
sudo ufw delete allow proto udp from 192.168.1.0/24 to 192.168.1.40 port 3478 comment happyranch-home-headscale
```

Substitute the verified original values; do not remove unrelated rules with the
same ports or comment. Confirm the old owned rules are absent before new-build
Turn on, then inspect its new scoped rules. No automatic firewall migration or
trust migration exists.

Do not expose metrics or gRPC beyond loopback. These home rules are separate
from the managed/DIY examples later in this runbook.

The new build never admits an old READY binding, reconnect URL or consumed
marker. Old-build Turn off already removes the old publication and activation
state. Only its exact retained `https://control.happyranch.invalid:8443`
sidecar/provision configuration can be verified as a prior own provision and
regenerated; it supplies no trust to the new activation. All provenance,
receipt-digest, custody, ownership and authorization checks remain mandatory.


Current Linux home-host daemon outages (TASK-19401): the managed connector now
retries startup without a start-rate limit, retaining its 120-second per-attempt
timeout and every readiness/security check. The sidecar follows connector
readiness. With every other gate healthy, allow up to 250 seconds after the
desktop daemon returns for both existing startup budgets and polling; verify
this in the installed-systemd acceptance lane. No button is needed after the
new connector unit has been applied. An install with needrestart may still
wait for a 120-second start timeout while the app is closed; later retries
continue. This change does not eliminate that apt delay/message.

The retry-only upgrade description below predates the fixed-port cutover.
Hosts still on the old home ports must use the five-step port upgrade above;
Turn on again under this build applies only to an intact **new-port** profile.

Upgrading a READY d05afaac/98a87688 host does **not** replace its helper-published
connector unit automatically. With no button it keeps the old failure behaviour.
The new package's configure-only postinst reloads the system manager after
replacing packaged renewal fragments, including upgrades from old packages
without a postinst. It never activates units, touches user managers or repairs
state, and tolerates reload failure. After a successful package reload,
authenticated **Turn on again**, on an intact admitted ready publication,
republishes the exact previous connector bytes and reloads before ordinary
restart. It does not mint, replay activation, or repair unknown/stale inventory.
If it refuses, stop and retain the journal's fixed
`remote-access-renewal-unit-mismatch unit=service|timer property=...` line.
TASK-19410 proved the pre-fix package replacement left `NeedDaemonReload=yes`;
the strict check remains and still refuses when reload fails or any property
mismatches. Do not manually modify units or promise Turn off recovery; the
existing partial-cleanup limit remains. The manager must rerun the failed and
healthy upgrade cases with the postinst package before founder upgrade acceptance.

For an already-READY upgrade, read Status, quit the app, reinstall the new deb
with `sudo apt-get install -y --reinstall ./happyranch_0.1.0-1_amd64.deb`, reopen,
wait 15 seconds, read Status, then press Turn on again once. If that press is
refused with `ready-restart-failed-turn-off` after Status read failed/offline,
wait 30 seconds and confirm Status is ready/available. Then press Turn on again
once more: expect `enableCompleted` and both tagged LAN rules. The first refused
press must leave no untracked firewall effect; any retained effect must be
journaled and removable by Turn off. This is the known pre-existing N3/N5 case;
F3 does not repair it. A second refusal on a ready/available host is a stop
condition. Do not add a manual daemon-reload or service restart. F3 upgrade
acceptance uses this procedure; an identical archive
reinstall does not model replacement by a different build's unit-file mtimes.

## Managed home LAN firewall (THR-327 F3)

The managed home root helper's Enable adds 28443/tcp and 23478/udp allows only
when UFW is installed and active. Both are scoped from the exact selected LAN
subnet to the Headscale listener IP and commented `happyranch-home-headscale`.
The same dial-IP selector supplies the interface/address; its kernel prefix
must yield an unambiguous private network no wider than /16. Otherwise Status
reports `skipped_subnet_rejected` and F2's advisory remains available. Absent or
inactive UFW is a no-op. Firewalld/raw nftables receive F2 advice only, with no F3 mutation.
The helper never enables/disables/resets/reorders UFW or issues a separate reload.

Existing hand-added rules coexist: an identical untagged/differently commented
allow is left untouched (`preexisting_not_owned`: already allowed by your
existing rule); a different action/log collision is left untouched
(`blocked_by_existing`: your existing rule blocks this port). Turn off does not
remove either. An exact tagged HappyRanch rule is adopted. Only no-match adds.
The helper holds UFW's own lock across matching and its fixed rule command.
Because the distro CLI releases this process-wide POSIX lock, the helper closes
the old handle and re-acquires the lock before fresh exact-spec readback. Specs
use the distro's hex encoding for the fixed comment, matching persisted UFW rules without changing its matcher. A zero CLI
exit alone does not establish an add or removal: readback must prove the exact
tagged rule present or absent, respectively. If a rule survives deletion,
rollback/replacement cleanup/Turn off refuse success; Status and the journal
retain `remove_intent` and the audit records uncertainty. Hand-added LAN rules
continue to coexist and are never removed by F3.

The helper service's narrow sandbox carve-out is
`ReadWritePaths=-/run/ufw.lock`, because UFW needs a writable lock even for
inspection. `/run` stays read-only; all existing hardening remains enabled.
The `-` means systemd ignores an absent file at service start, so availability
is checked without creating the lock before either rule can be added. Do not
assume `ufw.service` creates it at boot: its distro startup script differs from
the UFW CLI. The package instead ships
`/usr/lib/tmpfiles.d/happyranch-ufw-lock.conf`, containing only
`f /run/ufw.lock 0644 root root -`. systemd-tmpfiles creates this empty lock at
boot with UFW's own mode and owner; it does not run UFW or change any rule.
F3 adds no maintainer script, install-time tmpfiles command or helper restart.
The existing configure-only postinst reloads the system manager after package
replacement. Distro triggers and the helper's D-Bus activation lifecycle remain
in place.
If absent or read-only, both ports show `skipped_ufw_lock_unavailable`
("skipped: ufw lock unavailable"); Enable adds neither rule. If Status says
"skipped: ufw lock unavailable", reboot once and press Turn on again. This can
be needed after a fresh install or upgrade before the new lock and unit's mount
are available together. Check the lock and helper's effective mount policy if
the skip persists after reboot.
Never make `/run` writable or run UFW outside the helper to bypass this skip.
If rules were already acquired, unavailable cleanup retains its intent and
reports uncertainty instead of claiming removal. Existing rules remain owned
until a later verified cleanup.

Turn off and failed-Enable rollback remove only the
fixed comment AND exact allow/source/destination/port/protocol specification.
The protected activation journal records each intent before the effect and
completion afterward, so interrupted add/delete remains recoverable. Old
journals without the optional firewall record still recover. If cleanup is
uncertain it retains the intent and refuses successful cleanup. Pending and
absent/inactive/lock-unavailable skip records retain their no-effect provenance
until cleanup commits `removed` directly; interrupted no-effect cleanup requires
neither UFW nor its lock. Existing native `remove_intent` records still fail
closed until verified removal.
A native supervisor retains the original activation-directory custody until the
worker process group and all descendants are killed and reaped, including on
backend death. The worker and supervisor share one absolute cap, bounded by
the original operation deadline and existing eight-second worker budget. It is
never extended after lock acquisition and is checked immediately before effects. A later Turn off cannot
enter while an earlier worker could still act. Fresh-auth joined recovery may
reconcile the scoped F3 plan; renewal/timer/activation replay remain forbidden.
Repeating Enable with unchanged firewall facts leaves settled journal/audit
bytes untouched. Making UFW inactive later retains ownership so Turn off still
removes the exact tagged rules from its persisted configuration.
UFW's normal success messages are captured separately from the helper's strict
JSON result, including messages bound to stdout during UFW import. A completed
rule add must not become `activation-unverified` merely because `Rule added`
preceded that result. For preservation evidence, retain `ufw show added` and
`ufw status numbered` before Enable and after Turn off, comparing normalized
rules in their original order. A changed rules-file hash alone does not prove
a changed rule: UFW may rewrite headers or formatting. Keep both hashes and
the normalized comparison, including unrelated and identical untagged rules.
Replace failed remains installer-only: its existing pre-admission refusal for
home activation is unchanged. That path cannot acquire F3 rules; use Turn off
for an activation with a retained firewall plan.

`StatusV2` exposes per-port `firewall.ports`; the host CLI Status JSON exposes
`firewallPorts` with `28443/tcp` and `23478/udp`. Expected states include `added`,
`preexisting_not_owned`, `blocked_by_existing`, `skipped_ufw_absent`,
`skipped_ufw_inactive`, `skipped_ufw_lock_unavailable`, `skipped_subnet_rejected`,
`removed`; pending intents or
`unverified` require recovery/inspection. The joined transaction journal owns
these facts; the READY receipt deliberately has no firewall field. Setup-status
reads recorded effects without a UFW process. The bounded firewall advice child
also compares settled effects with live UFW. Deleted rules, inactive UFW and
unavailable reads report `unverified`; a matching manual allow reports
`preexisting_not_owned`. Status changes no rule, journal or pending intent.
If optional advice runs out of time, a delivered V2 frame retains recorded
facts; no port field proves reachability. A missing public field remains an
acceptance failure: retain raw StatusV2/error/timing evidence, rather than infer
that the READY commit discarded the journal. Existing deadlines remain fixed.
UFW's address-qualified formatter is understood only for the protected home
address; unknown home-port interface scope and custom supplemental rules remain
unverified.

Founder THR-327 seq749 assigns F3 acceptance to a manual run on the real host.
The disposable-VM budget is closed. This documentation authorizes no host action
by an agent. Before/after Turn on and Turn off, the founder should compare all
unrelated rule bytes/order and both identical untagged manual allows, then check
Status after the ordinary host restart. No duplicate or manual-rule deletion is
permitted. For LAN STUN from the Mac, the pinned server requires a Binding
Request with SOFTWARE `tailnode` and a final valid FINGERPRINT; a bare 20-byte
request is silently discarded. Require Binding Success 0x0101, exact cookie and
transaction ID, source `dial_ip:23478`, and XOR-MAPPED-ADDRESS equal to the Mac's
bound LAN IP and UDP port. On timeout retain the host's generated
`derp.server.enabled`/`stun_listen_addr`, actual UDP listener address/PID and
packet counters before/after that one request. The packaged configuration enables
embedded DERP/STUN and binds STUN to `dial_ip:23478`; source review cannot prove
runtime binding or delivery. Do not upgrade Headscale or change firewall rules
as a diagnostic shortcut.

For manual inspection, run `sudo ufw status numbered` and `sudo ufw show added`.
If manual recovery is needed, read the exact subnet and dial IP from the
protected activation journal and compare the comment and full specification.
Only after confirming ownership, repeat the corresponding full command with
`delete` before `allow`, for example (replace these synthetic addresses with
the journal's exact values):

```sh
sudo ufw delete allow proto tcp from 192.168.42.0/24 to 192.168.42.10 port 28443 comment happyranch-home-headscale
sudo ufw delete allow proto udp from 192.168.42.0/24 to 192.168.42.10 port 23478 comment happyranch-home-headscale
```

Never delete by port alone or by a stale numbered-rule index. Leave unrelated
and identical untagged founder rules untouched. The cloud provisioning examples
later in this historical runbook describe a separate self-hosted deployment;
they are not commands issued by managed home Enable.

For the fixed outside-home test server, follow the founder-run [test-server hardening guide](remote-access-test-server-hardening.md) (PR-A; version/relay/ACL decisions remain deferred).

**Phase-2 Part A** — deploy artifact runbook
**Author:** dev_agent (config + docs only — founder executes)
**Status:** Historical Phase-2 provisioning artifact (THR-097 / PR #425).

The steps below preserve that earlier self-hosted control-plane/Mac environment
setup, including its reusable-key example. Current THR-327 seq187/227 managed
Linux installation, single-use credential-file handoff and lifecycle are maintained
in [the remote-access guide](../agent-guides/contracts/remote-access-and-remote-jobs.md)
and [the normative contract](../specs/2026-08-26-managed-remote-access-contract.md#managed-linux-m1-acceptance-thr-327-seq187).
Bounded M1 **PASSED** on main `455c9c5b689fa25f625e2df8cae1b551c2a1de86`
([run 42978877282](https://github.com/t-benze/happyranch/actions/runs/42978877282)).
M2 tailnet transport, full-daemon acceptance, restart/reboot recovery and deployment
remain **UNEXECUTED** and outside M1. This historical runbook is not evidence of
those outcomes or authorization to provision/deploy.

## Local home Enable failure diagnosis

Founder THR-327 seq643 moves this milestone's home-network acceptance to a
founder-run Linux host test. No new hosted M1 run is required or authorized by
this change; the historical receipt above remains tied to its recorded source.

The packaged helper's Enable admission/capture refusals use local syslog with
fixed internal stage names and exception class only. A failure in the activation
child's `enable` step additionally writes one `remote-access-activation-failure`
warning to that existing syslog destination, attributed to
`happyranch-remote-access-helper.service` in the system journal. Read it locally:

```sh
journalctl -u happyranch-remote-access-helper.service --since '10 minutes ago' --no-pager -o cat
```

The activation warning contains only exception class, innermost product source
file:line and the fixed `enable` step. It follows at most eight explicit causes
or suppressed contexts to locate an underlying failure hidden by a closed product
wrapper; it never formats exception text or a traceback. For example:

```text
remote-access-activation-failure exception=OSError source=runtime/remote_access/installer.py:1561 step=enable
```

Line numbers vary with the installed version. Source paths are limited to
160 characters relative to shipped `runtime/` code; class names are limited to
64 characters. No exception messages/arguments, user paths, locals,
keys, tokens, join material, authentication URLs or pairing codes are recorded.
Child stderr remains private/discarded; syslog avoids changing that transport.
Journal delivery failure preserves exit 1 and the existing uncertainty,
retries, budgets, timeouts and checks. Absence of a warning does not prove
success; READY still requires its protected receipt and all existing checks.

---

### First policy renewal after Enable

Enable explicitly starts and verifies the owned renewal timer. Its first firing
may coincide with Enable holding the activation lock. Only that unattended
renewal path waits up to 20 seconds (below the unit's 30-second start timeout),
then revalidates under the same lock. Expiration still fails closed and journals
`lock-busy`; fresh-auth renewal and all other lock callers remain nonblocking.
This avoids a first-fire lock refusal projecting paused/offline while the host
is serving. Status still requires the existing independent renewal/policy proof.


## Daemon stop budget

The packaged user `happyranch-daemon.service` explicitly sets
`TimeoutStopSec=60`; its desktop service wrapper gives the daemon child
60 seconds after TERM before KILL (then a bounded reap). Source deployments
using `scripts/daemon.sh stop` also allow 60 seconds. This leaves room for the
jobs shutdown mitigation's 30-second TERM grace and finalization. Long native
drains can still exhaust the outer budget; this is not crash recovery.
The generated `systemd_unit.py` limits belong to separate processes:
connector 10 seconds, tsnet sidecar 35 seconds, verifier 5 seconds. They do
not stop the daemon and are unchanged. Existing installed units require the
normal separately authorized release/install; this PR does not restart them.

## Desktop package host

The Linux root installer supports `--layout source` (default, unchanged source
units at `/opt/happyranch`) and `--layout deb` (the installed desktop package at
`/opt/happyranch-desktop`). The latter uses:

* connector: `/opt/happyranch-desktop/python/bin/python3 -I -m runtime.remote_access.cli run --managed --config /etc/happyranch/connector.json`;
* sidecar: `/opt/happyranch-desktop/bin/happyranch-tsnet-sidecar --config /etc/happyranch/sidecar.json --credential-file ${CREDENTIALS_DIRECTORY}/enrollment-key`.

`packaging/linux/build-payload.sh` installs the runtime wheel into the private
Python and ships `python3 -> python3.12` plus this sidecar. The installer checks
literal root-owned, non-group/world-writable prefix directories and executable
files, including that exact Python link. Both executables and every payload
parent through `/opt/happyranch-desktop` and `/opt` must grant the configured
`happyranch` service account execute/search access, evaluated using Unix DAC
owner bits first, otherwise matching primary/supplementary group bits, otherwise
other bits. Missing access refuses before config/unit publication or start and
names the path and permission; fresh-host provisioning rechecks after account
creation. The installer never creates or chmods the dpkg prefix. Install/upgrade
the package separately with the required deployment approval; neither provisioning nor installation below builds a package.

Public clean-install Enable uses the existing omitted-input provision,
prepare_headscale, publish_home_units and publish_invite_config owners before
forward activation. It requires no operator JSON, ExpectedPeer or enrollment-key
file. Release user/home derive only from authenticated UID/B8 evidence. The
worker repeats protected capture under the same activation flock, borrows its
descriptor for publication, and keeps the original 480-second budget through B16.
Systemd creates service state/log/runtime paths at start; missing optional B8
paths are not writable mounts and are never created by helper preparation.
Complete staging after ReplaceFailed closure and proven retained post-Disable
config/fragments support the next Enable at generation 0. Partial cleanup keeps
Retry turn off; unknown/pending state is never adopted or deleted by Enable.
These source/temp-root checks do not qualify installed polkit, sandbox or I6
cross-device operation. The explicit operator flow below retains its inputs.

The .deb additionally ships checksum-pinned Headscale v0.25.1 inert at
`/opt/happyranch-desktop/libexec/headscale/headscale` (0755, dpkg root ownership).
It is outside `bin/`, with no wrapper or symlink. Payload builds verify the
official native amd64/arm64 asset before copying or inspecting it and never
execute it. Exact BSD-3-Clause text, linked-module originals/inventory and Go
1.23.4 toolchain notices ship in the payload's `licenses/` and the .deb's
`/usr/share/doc/happyranch/licenses/`; see the [release handbook](linux-release-handbook.md#build-the-intermediate-payload).
This bundling creates no service, user, config, socket or state and performs no
start/enable. TASK-16780 owns lifecycle wiring to this fixed path.

Prepare operator-owned, single-link regular JSON input files with no symlinked
parents and no group/world write bits. Inputs are bounded to 64 KiB each. Supply
stable tenant/home/connector IDs; keep the same files for that installation.
For the planned release daemon, `connector.json` is:

```json
{
  "tenant_id": "YOUR-STABLE-TENANT",
  "home_id": "YOUR-STABLE-HOME",
  "connector_id": "YOUR-STABLE-CONNECTOR",
  "daemon_token_path": "/etc/happyranch/daemon.token",
  "policy_path": "/etc/happyranch/policy.json",
  "state_path": "/var/lib/happyranch-connector/trust-state.json",
  "system": true,
  "service_user": "happyranch",
  "service_group": "happyranch",
  "managed": {"bind_host": "127.0.0.1", "bind_port": 18443},
  "excluded_daemon_ports": [8765]
}
```

The service account has `/nonexistent` as its home. Do not use the supervisor's
home-based trust-state default. Provisioning creates the service-writable state
paths, including private `/var/lib/happyranch-tsnet-sidecar`. `sidecar.json` is:

```json
{
  "StateDir": "/var/lib/happyranch-tsnet-sidecar",
  "ControlURL": "https://<TEST_CONTROL_HOST>:8443",
  "RoleIdentity": "home-sidecar-YOUR-STABLE-ID",
  "ExpectedPeer": "YOUR-EXPECTED-PEER",
  "DERPPolicy": "private-only",
  "ListenAddr": ":443",
  "ConnectorAddr": "127.0.0.1:18443",
  "ExcludedDaemonPorts": [8765]
}
```

The real `ControlURL` comes from private operator configuration outside this repository.

Do not put an enrollment key or `CredentialFile` in this JSON. The existing
systemd credential-file override supplies it. The operator supplies a fresh
single-use Headscale key at installation, and later performs local pairing;
provisioning generates neither keys nor device credentials.

Supply `policy.json` as the current operational `PolicyEnvelope`: schema 1,
`artifact_version` equal to the shipped `runtime/remote_access/route_policy.json`
version, that complete artifact under `artifact`, current aware UTC `issued_at`,
`max_age_seconds` (for example 3600), revision 1 or the current revision, and
`state: "active"`. This is the same envelope used by
`scripts/ci/m1_install_ready_uninstall.sh`. Both structural policy validation and
freshness run before any service start; preserve the policy's existing renewal
process. Provisioning does not mint a new policy or relax its lifetime.

After host-install authorization, stage inputs with the packaged interpreter:

```sh
sudo /opt/happyranch-desktop/python/bin/python3 -I -m runtime.remote_access.installer provision --layout deb --connector-config /root/remote-access-inputs/connector.json --sidecar-config /root/remote-access-inputs/sidecar.json --policy-file /root/remote-access-inputs/policy.json --release-user benze --data-home /home/benze/.local/share/happyranch
```

The installer records the resolved data home at provisioning time. Supply the
actual `$XDG_DATA_HOME/happyranch` as `--data-home` when XDG is customized;
sudo cannot read the login environment. Omission defaults to the passwd home
plus `.local/share/happyranch`. The existing directory must belong to the release
uid, have no symlink components or group/other write bits, and be outside
`~/.happyranch`, `/etc` and `/var`. Provisioning and install also refuse paths
hidden/inaccessible in the verifier's unchanged hardened namespace: `/tmp`,
`/var/tmp`, `/dev`, `/usr/lib/modules`, `/proc/kallsyms`, `/proc/kcore`,
`/proc/kmsg`, `/dev/kmsg`, and descendants. The renderer and installer share one
directive/path table. The diagnostic names the path and hiding directive;
choose a visible directory such as `/home/<user>/.local/share/happyranch`.
Comparison follows no-follow traversal; symlinked parents refuse rather than
being followed. Do not relax hardening or add a data-home bind mount.
The token source defaults to
`<data_home>/daemon.token`; `--daemon-token-source /absolute/path` can override it.
Use the actual absolute token-source path as an input. It must be a literal,
single-link regular 0600 file containing a nonempty UTF8 token. The installer
copies it to `/etc/happyranch/daemon.token`, mode 0600, owned by
`happyranch:happyranch`. The managed connector reads this validated copy through
the unchanged `FileDaemonCredentialProvider`, as on main; its unit has no daemon
`LoadCredential`. It never reads the provisioning input in the release data
home. The root verifier has no `LoadCredential` and reads no bearer.
Configs are root-owned, group `happyranch`, mode 0640.
The root-owned 0600 `/etc/happyranch/provision.json` records the layout, exact
source path, token SHA-256 and config digests. No token value enters that record,
units, argv or diagnostics. Provision never starts services; it refuses existing
config/token/record destinations. Partial files remain for operator inspection;
there is no upgrade journal, rollback or automatic recovery.

Install only after the separate remote-access activation approval, supplying
the existing root-owned 0600 enrollment-key file:

```sh
sudo /opt/happyranch-desktop/python/bin/python3 -I -m runtime.remote_access.installer install --layout deb --enrollment-key-file /root/remote-access-inputs/enrollment.key
sudo /opt/happyranch-desktop/python/bin/python3 -I -m runtime.remote_access.installer check-drift
```

Deb installation requires complete, unchanged, valid provisioning before unit
writes or service-manager calls. Existing enrollment refusal, cleanup and
post-start target-stop behavior remain. Check-drift reads the installed layout,
compares exact units plus fragment/drop-ins/reload/active state, revalidates the
configs/current policy, and rereads BOTH the current token source and staged
copy against the recorded hash. A later daemon-token rotation therefore fails
drift even when the staged copy is unchanged. Reprovisioning/renewal requires
explicit operator recovery; it does not overwrite existing files automatically.
Use `uninstall --layout deb` (and optionally the existing `--purge`) to remove
units/state. Configs, provisioning record, staged token, package, logs and account are retained.
The release install record and verifier socket/service are removed.
A missing package is not required for uninstall; unit safety checks still apply.
The separately callable `disable-headscale --layout deb` root operator entry
and legacy uninstall remove the proven inert Headscale unit/policy/custody and
config/DERP/leaf/key/public-CA files and empty CA directory bound by the final
root-only publication receipt,
keeping package payload/notices. The staged-profile uninstall refusal remains;
helper Turn off and activation-state cleanup remain later slices. Unknown
or edited/unreceipted config/DERP/leaf/key/CA and all DB/Noise/socket entries
refuse and remain.
The `home-ca/` signing/staging tree is preserved. The config prefix selects from
complete kernel IPv4/IPv6 default-route inventory (including every ECMP hop).
An exactly four-byte `RTA_TABLE` overrides the header table; absent attributes
use the header. Malformed/duplicate/truncated attributes or unknown interface
indices refuse `inventory` before any route can be ignored. Ignore only valid
non-main IPv4 defaults without a preferred source; source-less main IPv4 defaults
still refuse `inventory`. Valid IPv6 defaults are excluded from IPv4 selection. Only ignored routes left gives `no_address`. Sourced defaults
remain candidates across all tables: two assigned RFC1918 sources (even the same
address) give `multiple_addresses`, and a non-RFC1918 IPv4 source gives `dial_ip`.
Source-specific defaults in either family, IPv4 nexthop-object defaults and
IPv6 nexthop groups/multipath or objects without a resolved output interface
refuse. A single-interface IPv6 RA nexthop-object default is inventoried and
excluded from IPv4 selection. Down/loopback refusals remain unchanged. No metric
ranking, device-name/type filter, interface-address fallback or supplied address
is accepted.
Port preflight precedes all publication. Unchanged address/config reruns are
idempotent; a changed address still refuses `address-changed` in this inert path.
Use the separately delivered [Refresh home address action](#pr3--linux-refresh-home-address)
for authenticated refresh; do not rerun inert publication to change the address.
Publication is receipt-last; missing members or pending
residue refuse without automatic repair. Cleanup rechecks each digest/custody
before deletion; a crash with a partial pair and retained receipt also refuses.
Preparation invokes the fixed root-run materializer through the existing command
runner, validating its closed status and source custody. ensure validates the
initial handoff; complete unchanged reruns use read-only status and digests; renew-leaf runs only after status reports due. Only
server leaf/key enter service UID:GID 0600 custody. control-ca.pem is
root:happyranch 0640; empty-ca-directory is root:root 0755 and empty. The CA key
is never read/copied by the installer. Source/destination digests and public CA
fingerprint are bound before publication. Files and empty directory use
exclusive pending plus atomic no-replace publication; the extended existing
receipt is last. Config-only receipts remain admitted for extension. Due inert
renewal retains config/DERP/public-CA/directory inodes and the signing key, and
never reloads. Interrupted extension or renewal refuses without repair; cleanup
removes only fully receipted members and retires the publication receipt after
them. Helper Turn off and running-service coordination remain 3b-2h.
Only a valid creation receipt plus fresh identity/shape, unshared group, stopped unit and no process using its UID permits userdel then conditional
groupdel. Unowned accounts remain visibly `preserved: not created by HappyRanch`.
Before userdel succeeds, failures keep account/receipt. A later groupdel failure
keeps receipt and remaining objects, never recreates the user, and returns typed
secret-free `partial-cleanup-uncertain`, exit1. Explicit retry rechecks the valid
receipt and all remaining objects, skips an absent user only when its UID is
unused, refuses UID reuse/changed identity/shared or mismatched group, and deletes
only a matching empty remaining group. Remove the receipt last after every owned
object is confirmed absent; receipt-only retries converge. Other uncertainty is
`cleanup-uncertain`, never success. No automatic repair/retry. See the
[maintained A–E contract](../agent-guides/contracts/remote-access-and-remote-jobs.md#inert-linux-headscale-custody-prefix-thr-327-slice-3b-2f-1).

Preparation first refuses competing fragments/drop-ins in the default systemd
load paths with no-follow checks and zero effects (`foreign-unit`; unsafe
parent/I/O `custody-uncertain`). The maintained contract lists the exact paths
and literal merged-`/usr` alias exception. Preparation reuses cleanup's bounded
no-follow link inventory over all those paths before any account, receipt,
custody or unit effect. A symlink named for or whose literal target basename is
the unit refuses even when dangling: wants/requires and aliases are foreign.
Alias drop-ins across those paths cannot become applicable because the alias
itself refuses, even without a drop-in. Preserve every foreign byte/mode/link;
no adoption. Cleanup shares the all-load-path admission and retains its extra
check before stop/disable for matching alias/enablement symlinks under
`/etc/systemd/system` or
`/run/systemd/system`: wants/requires links, foreign/dangling targets and manual
links to the managed unit are all foreign because this installer creates none.
Typed secret-free `cleanup-uncertain`, exit1, preserves account, receipt, unit,
custody and links. Unrelated links remain; no-follow inventory uncertainty or
exhaustion refuses. A–E partial-cleanup/retry rules above remain unchanged.

The same admission also refuses **any object** whose name starts with
`happyranch-headscale.` anywhere under those unit roots, except the installer's
exact owned `/etc/systemd/system/happyranch-headscale.service` fragment. This
includes same-stem timer/socket/path/mount/automount triggers, masks and drop-in
directories. Every regular unit file and drop-in `.conf` is read as bounded
bytes: a literal `happyranch-headscale` reference refuses, regardless of directive
(Wants/Requires/BindsTo/Upholds/PartOf/OnFailure/OnSuccess/Triggers/Unit/Also or
otherwise). The installer's exact owned fragment is excluded from that content
check. Every regular file under `/usr/share/dbus-1/system-services`,
`/usr/local/share/dbus-1/system-services` and `/etc/dbus-1/system-services`, when
present, receives the same literal-byte check with no link following. The
bounded no-follow reader uses the existing 64 KiB per-file limit; read failure,
unsafe or changing files, oversize, or shared 65,536-entry/depth-32 exhaustion
refuses before any preparation effect. Foreign bytes/modes/links/identities stay
unchanged. Cleanup uses this same admission before stop/disable; A–E identity,
receipt authority, partial-cleanup uncertainty and explicit retry are unchanged.

This is sampled admission in the fixed default roots under a **cooperative
root-writer** assumption. Executables in `system-generators` directories and
root writers acting after preparation are outside this inventory; they can
create later activation policy. No generator execution/inspection or concurrent
root-writer fence is implemented. Custom compiled/environment unit load paths
and native whole-host acceptance remain existing limitations. Preparation never
starts/enables/reloads a unit and grants no later activation authority.

Managed Linux no longer takes a fixed `daemon_port`. The connector and sidecar
exclusion lists remain sorted, equal and always include DEV 8765 plus operator
exclusions. The ingress address is exactly `127.0.0.1:<managed.bind_port>`;
ingress cannot use an excluded port. Every resolved daemon port is checked
against those exclusions, so leave the random release port out of static config.
The Go sidecar keeps its existing literal-loopback and excluded-port checks.
macOS and existing DIY/lab fixed-target configurations retain their contracts.

`/etc/happyranch/release-daemon.json` is root-owned 0644 and records exactly:
`user`, `uid`, `data_home`, `unit=happyranch-daemon.service`, and
`fragment_path=/usr/lib/systemd/user/happyranch-daemon.service`. Install/drift
revalidate the target uid and data directory. The root verifier reads the port
file no-follow (regular, correct uid, single link, at most 16 bytes, decimal
1..65535), refuses DEV/excluded ports, and verifies the active user unit, exact
packaged fragment and empty DropInPaths. **No drop-ins are tolerated.** It matches
the loopback LISTEN inode to a MainPID fd, then separately proves the server fd
of the connector's exact established connection before any HTTP/bearer bytes.
The connector rereads this evidence per connection; refusals log a short machine
reason and return HTTP 503, with no fixed-port fallback. DEV 8765 and
`~/.happyranch` are never modified. Random startup and desktop changes are PR-D.

#### Linux source Home inspection

Before any separately authorized package change, reserve exclusive maintenance.
Obtain the matching Linux deb through a trusted channel. Verify its digest,
source revision, architecture and package version independently. Use the
[private staging instructions](linux-release-handbook.md#source-home-pre-install-inspection).
If any prerequisite or observation is missing, stop. Never run an inspector
from the checkout or from an old installation.

| Output | Operator action |
| --- | --- |
| `free-absent` | Only a separately approved clean install is a candidate. |
| `free-matching` | No package replacement needed. This is an inventory observation only. |
| `replace-only` | Older inert package. Seek separate approval for clean replacement. No start. |
| `resident-helper`, `active-or-queued`, `active-package`, `active-account`, `busy`, `occupied-port` | Resolve with the active owner. Reload alone cannot refresh a resident helper. |
| `retained-provision`, `activation-residue`, `credential-residue`, `service-residue`, `firewall-residue` | Even Off may retain a provision. Preserve the recorded and observed effects. Contact the owning administrator. |
| `source-intent`, `source-uncertain` | Keep the fence and both records. No manual removal, offline trust deletion or release takeover. |
| Any other result, error or missing output | Stop. Have the administrator verify host and package custody and recheck in a new exclusive window. |

Stop if the activation directory changes, a unit or drop-in refers to Home,
or a system load root contains even an empty `service.d`. Empty root-owned
`/etc/credstore` can retain 0700 or 0755. The same modes are valid for
empty `/run/happyranch-connector` and `/var/lib/happyranch-connector`
owned by the expected service account. Leave existing modes intact.
Stop if either retained audit file or either stored UFW table exceeds
1 MiB, or if a rule is incomplete or unrecognized. A trailing comma in a port
list, an unfinished network prefix or port 65536 blocks both admission and
retirement. A multiport match without a port list or with an incompatible
protocol such as GRE also blocks both transitions. Preserve both rule
files and ownership records for inspection.
The inspector limits each native reply to 4 MiB and four seconds.
There is no overall deadline. Treat an incomplete result as unknown.
Keep any interrupted intent intact. `source-intent` also covers private
staging and unfinished withdrawal. A torn publication can instead yield
`source-uncertain`. Neither result proves that Home served or that
abandonment is safe. Only an independent installed owner with continuous
history from before staging could withdraw an inert failed setup. That
owner is unavailable here. Policy expiry alone neither authorizes removal
nor prevents that owner from verifying interrupted cleanup. A veto or
history gap during a read can leave a pending entry. Preserve it and
leave any `partial_cleanup` fenced. A retired pair can coexist with a free
inspection result. It preserves the generation and supplies no proof of
Turn off.
Preserve the source pair, pending entries and configuration directory
for the owning administrator. Never copy, display or remove a token to
reconcile a lost reply. No operator stage, retry or cleanup command exists.

Inspect immediately before and after an authorized change. Never adopt a
listener, assume a tagged allow belongs to this host, stop or purge release
services, or change manual rules to obtain a free result. The inspector
observes stored UFW marks only. It does not prove effective filtering or
network reachability. It cannot authorize activation or explain a missing
reply. Only the later owner can repeat admission under lock.

**Linux source checkout.** The reserved `scripts/daemon.sh start --home`
path has [launch proof](../agent-guides/contracts/remote-access-and-remote-jobs.md#linux-source-launch-proof-thr-421-5356).
This build supplies no matching installed companion or source activation.
On a missing, old or incomplete companion stop here. Do not point the
release configuration at DEV, run the checkout as root, copy a token or
start a second service. For a timed-out attempt check local status and
authenticated data separately before retrying. Only plain start is available
for local use. No source invite or device approval is available yet.

A retained manual-install release record uses this same owner-binding format;
its age and installation origin do not invalidate it. The helper also requires
exact keys, the authenticated caller's passwd user/UID, a canonical supported
data folder with no symlink traversal, and a real caller-owned leaf without
group/world write permission. Invalid record/fragment/home custody refuses
`release_home_invalid`; user/UID mismatch refuses `owner_mismatch`. Do not delete
the record or chmod/chown a folder to bypass a refusal. Preserve the evidence,
check the nonsecret binding fields and folder metadata, and have the release
installation owner correct a confirmed registration problem through the supported
installation procedure before retrying. File size/mode alone do not validate it.

After ReplaceFailed closure, retained inert configs and a stopped connector are
expected. Status now proves Off through the existing Enable admission reads;
missing connector IPC by itself never means Off. Unsafe/unrecognized or
unavailable proof refuses `host-state-unrecognized`. CLI/GUI code
`hostStateUnrecognized` says the files or release runtime owner could not be
verified and asks to check the local installation. No read repairs state.

After admission, Enable may report a closed preparation-failure category and a
plain localized reason, for example inventory: “The home network routes could
not be verified.” / “无法验证家庭网络路由。” The GUI says “Turn on failed.” /
“开启失败。” and keeps “Its effect is unknown.” / “其影响未知。” Earlier
provisioning may already have changed files. Use Check current status; a fresh
known status owns Off/Ready. Unavailable or failed reads keep the reason and
unsafe actions held. Do not infer cleanup, delete files or automatically re-enable.
The CLI prints one terminal JSON: enablePreparationFailed/category/unknown/
nativeRecovery (exit 1), or enableCompleted/unknown/refresh (exit 0). Admission
is never printed as completion. Older peers, invalid/late/wrong-correlation
signals or missing category retain outcomeUnknown. No result query or replay
exists; closing observation drops the reason rather than transferring it.

For a verified staged-inert/post-Disable host, retained policy expiry alone no
longer prevents Off or Turn on. Capture and inert publication defer expiry only;
all artifact/provenance/custody checks still apply. After the existing
`headscale_start_verify` intent is durable, forward Enable re-stamps the SAME
shipped policy under its held flock and requires currentness before that effect's
reload and before ANY enable/start. Existing inert publication reloads occur
earlier. Failure enables/starts no unit; the later managed-services renewal and
timer-before-target order remain. Recovery never renews. Ready Enable retains
its existing owned-unit restart/verification path and reconciles the scoped F3
UFW plan above. Status never writes policy or any other retained file.

Only bounded sidecar `health.json` / `.health-N` diagnostics may remain while
that unit is inactive and quiescent; other runtime entries and verifier
`control.sock` refuse. Diagnostic files cannot prove readiness; a live verified
observation peer is required. A host with absent journal, exact retained staged
configs/token/manual release record, empty state directories, preserved sidecar
runtime diagnostics, empty root verifier directory and the expected account
needs only Turn on in the fixed build. Do not delete or rewrite retained files.
This is a fixture-proven host-shape result, not installed/live-host acceptance.

CLI JSON and the EN/zh-CN Connection view retain `hostStateUnrecognized` and
show a bounded category: residue (retained state), owner (runtime owner),
provenance (installation records/shipped policy), custody (protected file safety),
inventory (component set), quiescence (stopped services), timeout, or unknown.
Legacy owner-binding errors map to owner; absent/malformed categories map to
unknown. No host metadata or secret is included.

The CLI's ReplaceFailed call first receives admission-only `accepted`, then
waits on the original bus for its authenticated, method/serial/helper-owner
correlated `LifecycleCompleted` receipt. Within the original 480-second cutoff
(482-second caller fallback), a completed receipt returns
`replaceFailedCompleted`, recovery `refresh`, exit 0; a known failed receipt
returns `lifecycleFailed` with category `failed`, `refused` or `partial_cleanup`,
recovery `nativeRecovery`, exit 1. An uncertain or category-free failure, or a
lost, invalid or late receipt, retains `outcomeUnknown` / `nativeRecovery`, exit 1.
All these results retain effect `unknown`; check status even after completion.
No polling or automatic retry follows. After an unknown result, inspect the
existing closure witness and then status; do not replay solely because the
call ended unknown. Private worker results and slot release alone are not a
terminal client receipt.

The root-owned socket is `/run/happyranch-release-verifier/control.sock`, mode
0660 root:happyranch, under a root-owned 0755 directory. Only the closed
`resolve` / `confirm <local-port> <daemon-port>` protocol is accepted. It accepts
no paths or usernames and reads no daemon token. The connector remains the
unprivileged `happyranch` account with its existing empty capabilities.

If install times out, inspect the connector journal's initial `failing_gates`
categories and the verifier journal's closed refusal reason. An installer
rollback stops the units; a later `verifier_unavailable` probe alone does not
identify the original startup failure. Unchanged waiting gates are logged once;
raw evidence and exception text are never logged by the verifier.
For `credential_permissions:credential_unreadable`, the connector also journals
`daemon credential refused: <reason>` with a closed injection reason (not
configured, missing, symlink, unreadable, permissions or empty), or `unavailable`
for unknown failures. Inspect that reason before changing provisioning or
service setup. Credential readers, permission checks and selection logic are
unchanged; the managed unit has no daemon `LoadCredential` and the staged
`/etc/happyranch/daemon.token` configuration selects `FileDaemonCredentialProvider`.

Verifier hardening (the separate root service only):

| Setting | Reason |
| --- | --- |
| `User=root`, `Group=happyranch` | Read another uid's proc fd links and query that user's manager; socket access remains group-scoped. |
| `ProtectSystem=strict` | No persistent filesystem writes. |
| `ProtectHome=read-only` | Read the recorded port file while preventing home writes; hiding homes would break verification. |
| `NoNewPrivileges=yes`, empty `AmbientCapabilities` | No exec-time privilege gains or ambient propagation. |
| `CapabilityBoundingSet=CAP_DAC_READ_SEARCH CAP_SYS_PTRACE CAP_SETUID CAP_SETGID` | Read protected home/proc metadata and allow systemctl's local user-bus bridge to change uid/gid; no capabilities are added to the connector. |
| `PrivateTmp=yes`, `PrivateDevices=yes` | Isolate temporary files and hide physical devices. |
| `ProtectKernelTunables=yes`, `ProtectKernelModules=yes`, `ProtectKernelLogs=yes`, `ProtectControlGroups=yes` | Prevent kernel/control-plane modification and kernel log reads. |
| `RestrictAddressFamilies=AF_UNIX` | Only local verifier/user-manager IPC; verifier does not dial TCP. |
| Omit `PrivateNetwork`, `ProtectProc`, `ProcSubset`, `PrivateUsers` | Must observe host `/proc/net/tcp`, the target process fds, and host user manager with real uid authority. |
| `RestrictSUIDSGID=yes`, `RestrictRealtime=yes`, `LockPersonality=yes` | Prevent set-id files, realtime scheduling and ABI switching. |
| `MemoryDenyWriteExecute=yes`, `SystemCallArchitectures=native` | No executable writable mappings or foreign syscall ABI. |
| `UMask=0077`, `TasksMax=16`, `MemoryMax=96M`, `LimitNOFILE=128` | Bound accidental file exposure, process count, memory and descriptors. |
| `Type=simple`, `Restart=on-failure`, `RestartSec=1`, `TimeoutStopSec=5` | Socket activation and bounded stop/recovery; no false notify readiness. |

Systemctl's local user-bus syntax is documented in the
[systemctl manual](https://www.freedesktop.org/software/systemd/man/latest/systemctl.html).
The service deliberately retains the host network namespace even though its
only sockets are Unix sockets. Unit text and fixture checks do not prove that
all hardening settings work together; hosted M1/M2 must supply that evidence.
M1's synthetic server and M2's real daemon use the runner user manager and exact
packaged FragmentPath, with a CI source-wheel ExecStart instead of the `.deb`
binary. Neither allows a drop-in exception. M2 requires a squatter/non-MainPID
port-file negative. M3/M4's legacy shared-driver assumptions require separate
alignment before reuse. These source changes authorize no host installation,
activation or Mac testing.

## Overview

This runbook walks through provisioning a **self-hosted headscale control plane**
with an **embedded DERP relay**, all behind **Caddy + Let's Encrypt** for TLS.

When complete, you will have:
- A headscale coordination server at your chosen hostname (e.g. `headscale.example.com`)
- A DERP relay on the same host (STUN on UDP 3478, DERP HTTPS on 443)
- **No dependency on Tailscale's SaaS control plane or public DERP fleet**

The HappyRanch Mac client (Phase 1, PR #425) will connect to this control plane
via its `HAPPYRANCH_TSNET_TRANSPORT=1` / `HAPPYRANCH_TSNET_CONTROL_URL` /
`HAPPYRANCH_TSNET_AUTH_KEY` environment variables.

---

## Prerequisites

You need:
1. A **Linux host** (VM or bare-metal) with a **public IPv4 address**
   - Recommended: 2+ GB RAM, 10 GB disk
   - OS: Ubuntu 22.04+ or Debian 12+
2. **Docker** and **Docker Compose v2** installed on the host
3. A **domain name** you control (e.g. `example.com`) — you will create an
   A record for the headscale server
4. **Firewall rules** allowing inbound:
   - TCP 80   (Let's Encrypt HTTP-01 challenge)
   - TCP 443  (headscale API + DERP HTTPS)
   - UDP 3478 (DERP STUN)

---

## Step 1: Host provisioning

Provision a Linux VM or bare-metal host with a public IPv4 address.

```bash
# Example: Ubuntu 22.04
sudo apt update && sudo apt upgrade -y

# Install Docker (official)
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER

# Install Docker Compose plugin (v2)
sudo apt install -y docker-compose-v2

# Verify
docker --version
docker compose version

# Open firewall ports (example: UFW)
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw allow 3478/udp
sudo ufw enable
```

> **Cloud-specific note:** If your cloud provider has a separate firewall
> (AWS security groups, GCP firewall rules, DigitalOcean cloud firewall),
> open TCP 80, TCP 443, and UDP 3478 there as well.

---

## Step 2: DNS — create an A record for the control-plane hostname

Choose a subdomain for your headscale server, e.g. `headscale.example.com`.

Create a **DNS A record** pointing that hostname to the host's **public IPv4**:

| Type | Name               | Value          | TTL   |
|------|--------------------|----------------|-------|
| A    | headscale          | `<public-ip>`  | 300   |

Wait for DNS propagation (usually < 5 minutes). Verify:

```bash
dig +short headscale.example.com
# Should return the host's public IP
```

---

## Step 3: Clone the deploy artifact and configure secrets

On the provisioned host:

```bash
# Clone the happyranch repo (or copy the deploy/remote-access/ directory)
git clone https://github.com/t-benze/happyranch.git
cd happyranch/deploy/remote-access
```

Copy the environment template and fill in real values:

```bash
cp .env.example .env
```

Edit `.env` with your actual values:

```bash
# The full URL of your headscale server (must use https://)
HEADSCALE_SERVER_URL=https://headscale.example.com

# The DERP public hostname (same host, without https://)
DERP_PUBLIC_HOSTNAME=headscale.example.com

# Optional: custom STUN port if your cloud maps it differently
# DERP_STUN_PORT=3478

# Optional: Let's Encrypt email for TLS certificate issuance
# Uncomment the tls line in Caddyfile if setting this
# TLS_EMAIL=you@example.com
```

---

## Step 4: Verify TLS configuration

The Caddyfile includes `tls {$TLS_EMAIL}` which reads the email from the
`TLS_EMAIL` variable passed by docker-compose from your `.env` file.  Set
`TLS_EMAIL=you@example.com` in `.env` to receive certificate expiry
notifications from Let's Encrypt.

If `TLS_EMAIL` is empty (the default), Caddy still obtains valid
Let's Encrypt certificates — the email is only used for notifications.

---

## Step 5: Set the DERP hostname in derp.yaml

**This step is REQUIRED before starting the stack.**

Docker Compose does NOT expand environment variables inside bind-mounted
files.  The file `derp/derp.yaml` contains the literal placeholder
`changeme.example.com` — you MUST edit it to your real hostname.

```bash
# Replace the placeholder with your real DERP hostname
sed -i 's/changeme.example.com/headscale.example.com/g' derp/derp.yaml

# Verify the replacement
grep hostname derp/derp.yaml
# Expected: hostname: "headscale.example.com"
```

> If you skip this step, clients will receive a DERP map pointing at
> `changeme.example.com` — a non-routable hostname — and DERP relay
> fallback will fail.

---

## Step 6: Start the stack

```bash
docker compose up -d
```

Check that both services are running:

```bash
docker compose ps
```

Expected output:

```
NAME                  STATUS
happyranch-headscale  Up (healthy)
happyranch-caddy      Up
```

Check logs for any startup errors:

```bash
docker compose logs headscale
docker compose logs caddy
```

---

## Step 7: Verify the control plane is reachable

From the host itself:

```bash
# headscale health endpoint (internal, via Docker network)
curl -s http://localhost:8080/health
# Expected: OK

# Control plane public URL (via Caddy + TLS)
curl -s https://headscale.example.com/health
# Expected: OK
```

> **Troubleshooting:** If the public URL returns a TLS error, check:
> - DNS A record is correct (`dig +short headscale.example.com`)
> - Port 443 is open to the internet
> - Caddy logs: `docker compose logs caddy`
> - Let's Encrypt may take 30-60 seconds on first request

---

## Step 8: Health check — headscale nodes list

Use the headscale CLI inside the container:

```bash
# Should return an empty list (no nodes registered yet)
docker compose exec headscale headscale nodes list
```

Expected output:

```
ID | Hostname | Name | ... | LastSeen | Expiry
(empty — no nodes registered)
```

---

## Step 9: DERP reachability probe

Verify the DERP relay is accessible:

```bash
# Check that the STUN port is open (from an external machine, or the host)
nc -vzu headscale.example.com 3478
# Expected: Connection to headscale.example.com 3478 port [udp/stun] succeeded!

# Check DERP HTTPS endpoint (should return WebSocket upgrade or 404 — either is fine)
curl -s -o /dev/null -w "%{http_code}" https://headscale.example.com/
# Expected: any HTTP response (200, 404, etc.) — confirms TLS + headscale are running
```

The DERP relay is working if:
- UDP 3478 is reachable
- HTTPS 443 on the control-plane hostname returns a headscale response

---

## Step 10: Create the admin user

Before minting auth keys you need a user in headscale.  Create the
`admin` user now:

```bash
# Create the admin user
docker compose exec headscale headscale users create admin

# Verify the user was created
docker compose exec headscale headscale users list
# Expected output:
# ID | Name
# 1  | admin
```

---

## Step 11: Mint a device auth key

This is the key the HappyRanch Mac client consumes via
`HAPPYRANCH_TSNET_AUTH_KEY`.

```bash
# Create a REUSABLE auth key (recommended for a small tailnet)
# The key is printed ONCE — save it immediately.
docker compose exec headscale headscale preauthkeys create \
  --reusable \
  --expiration 365d \
  --user admin \
  --output json
```

The output contains the auth key:

```json
{"key": "abc123def456..."}
```

**Save this key securely.** You will use it in the next step to configure
the HappyRanch Mac client.

Options:
- `--reusable` — the same key can register multiple nodes (useful for dev)
- `--expiration 365d` — key expires after one year
- `--user admin` — nodes register under the `admin` user in headscale
- Omit `--reusable` for one-time keys (more secure for production)

To verify the key was created:

```bash
docker compose exec headscale headscale preauthkeys list --user admin
```

---

## Step 12: Wire the HappyRanch Mac client back to this control plane

On the Mac running the HappyRanch app, set these environment variables:

```bash
# Enable the in-process tsnet WireGuard tunnel
export HAPPYRANCH_TSNET_TRANSPORT=1

# Point at YOUR self-hosted headscale (NOT Tailscale SaaS)
export HAPPYRANCH_TSNET_CONTROL_URL=https://headscale.example.com

# The auth key minted in Step 11
export HAPPYRANCH_TSNET_AUTH_KEY=abc123def456...

# Optional: custom hostname for the node
export HAPPYRANCH_TSNET_HOSTNAME=my-macbook
```

Then launch the app. The client's `ensureTsnetEngine()` will:
1. Read `HAPPYRANCH_TSNET_AUTH_KEY` and `HAPPYRANCH_TSNET_CONTROL_URL`
2. Call `tsnet_init(authKey, controlURL, hostname)` — this points at YOUR headscale
3. Call `tsnet_start()` — registers the node with your headscale

Verify the node appeared:

```bash
# On the server
docker compose exec headscale headscale nodes list
```

Expected: a new node with the hostname you set (or `happyranch-tsnet` if not set).

---

## Step 13: Verify end-to-end connectivity (optional)

Once a Mac client is registered, you can verify the tailnet is working:

```bash
# On the server, ping the Mac node's Tailscale IP
docker compose exec headscale headscale nodes list
# Copy the Tailscale IP of the Mac node (100.64.x.y)

# From the Mac node, verify it can reach the headscale server
# (tsnet local_addr returns the node's own Tailscale IP)
```

---


### Home Turn off directory removal

Turn off keeps the helper sandbox unchanged. For EROFS only beneath `/var/lib`
or `/run`, it asks PID 1 to remove the same checked empty fixed custody directory
with a capability-less transient `/usr/bin/rmdir` unit, bounded to 20 seconds
(30-second caller timeout). It then proves absence via the pinned parent.
Missing tools, command failure, timeout, retained entries or custody drift keep
partial cleanup. Never widen ReadWritePaths or remove directories manually to
bypass this refusal. Local `remote-access-lifecycle-failure` warnings identify
only exception class, shipped source-relative file:line, fixed stage/reason and
cleanup ordinal; they include no user paths, contents or credentials.


## Appendix A: Directory layout

```
deploy/remote-access/
├── docker-compose.yml       # Docker Compose stack (headscale + Caddy)
├── Caddyfile                # Caddy reverse proxy + TLS config
├── .env.example             # Environment variable placeholders
├── .env                     # REAL secrets (gitignored — founder creates from .example)
├── .gitignore               # Ignores .env
├── headscale/
│   └── config.yaml          # headscale server config (self-hosted, no Tailscale SaaS)
├── derp/
│   └── derp.yaml            # DERP region map (self-hosted relay ONLY)
docs/operations/remote-access-runbook.md # This file
```

---

## Appendix B: Troubleshooting

### Caddy can't obtain a TLS certificate
- Verify DNS A record is correct and propagated
- Verify port 80 is open (Let's Encrypt HTTP-01 challenge)
- Check Caddy logs: `docker compose logs caddy`
- Ensure `tls {$TLS_EMAIL}` is uncommented in Caddyfile

### headscale starts but isn't reachable
- Check `docker compose logs headscale` for errors
- Verify `.env` has `HEADSCALE_SERVER_URL` set
- The `server_url` in config.yaml references `${HEADSCALE_SERVER_URL}` — ensure the env var is set

### Node registration fails ("auth key invalid")
- Verify the auth key was copied correctly (no trailing whitespace)
- Check if the key expired: `headscale preauthkeys list --user admin`
- Create a new key if needed (Step 11)

### DERP STUN is unreachable
- Verify UDP 3478 is open on both the host firewall and cloud firewall
- Check headscale logs for DERP startup messages
- Try `nc -vzu <hostname> 3478` from an external machine

### DERP relay traffic doesn't flow
- DERP uses WebSocket over HTTPS on port 443. Caddy must forward WebSocket upgrades.
- The default Caddy `reverse_proxy` directive handles WebSocket automatically.
- If behind an additional CDN/proxy, ensure WebSocket support is enabled.

---

## Appendix C: Day-to-day operations

### View registered nodes
```bash
docker compose exec headscale headscale nodes list
```

### Expire (remove) a node
```bash
docker compose exec headscale headscale nodes expire --identifier <node-id>
```

### List preauth keys
```bash
docker compose exec headscale headscale preauthkeys list --user admin
```

### Revoke a preauth key
```bash
docker compose exec headscale headscale preauthkeys expire --user admin --key <key-prefix>
```

### View logs
```bash
docker compose logs -f headscale
docker compose logs -f caddy
```

### Update headscale
```bash
docker compose pull headscale
docker compose up -d headscale
```

### Backup
```bash
# The persistent state lives in the headscale-data Docker volume.
# Back it up:
docker run --rm -v happyranch_headscale-data:/data -v $(pwd):/backup alpine \
  tar czf /backup/headscale-backup-$(date +%Y%m%d).tar.gz -C /data .

# Back up the .env file as well (contains secrets).
```


### Inert home admin prefix (3b-2g-1)

The package now includes root:root 0755
`/opt/happyranch-desktop/libexec/remote-access/happyranch-home-admin`, beside the
home CA materializer and outside PATH. It uses the existing pinned x/net HTTP/2
module and existing collected notices. Packaging never invokes it. Only the
fixed protected local socket's Create/List/ExpirePreAuthKey RPCs are admitted;
secret wire bytes use anonymous pipes and failures use fixed categories.
Before reading secrets, runner startup discards standard logger output, including
x/net frame logs enabled at package init by inherited `GODEBUG=http2debug=1/2`.
The private binary response pipe remains separate. Python carries one original
monotonic deadline through transport, complete projection, user/duplicate-ID
validation and final success; expiry raises sanitized uncertainty. Checks are
cooperative and do not establish hard OS-I/O or scheduling deadlines.
The uncalled `home_admin.RootHomeInviteMinter` holds a per-invite-user lock over
mint/recovery; root-only operation reservations and the lost-create deadline
fence survive helper restart. Preserve every reservation and uncertain/pending
fence; do not remove them to retry issuance. Complete list/expiry settlement is
required. No cleanup or live maintenance command is added.

Items 4 and 5 now deliver inert issuer-directory provisioning/owned cleanup
and the uncalled local-node mint composition. Activation remains absent.
HomeInviteConfig reader moves to 3b-2g-2 because the runtime tailnet endpoint exists only after node
activation and will require a root activation receipt. Both activation refusals,
unit bytes and home_transport=False remain unchanged. No host install, root,
real Headscale or systemd acceptance is claimed. See the remote-access contract's
“Inert Linux home admin transport” subsection for custody, wire and budget rules.


## History

Citations removed from the body, with the section they supported:

- `THR-097` — HappyRanch Remote Access — Self-Hosted headscale + DERP Runbook (original line 3).

### PR3 — Linux Refresh home address

Linux Main v2 `host.refreshHomeAddress` takes exact `{}` and calls the existing
zero-input RefreshHomeAddress. Native confirmation defaults to Cancel and explains
brief disconnects, invalidated unused invites and preserved approved devices before
fresh existing polkit authorization. The controlling-terminal CLI is
`happyranch connection host refresh-home-address`, default No (`Continue? [y/N] `).
Its original cutoff/deadline is 480/482 seconds (122-second admission).
Only Refresh accepts lifecycleFailed/rolled_back; it says the old address was kept.
Completed, refused, uncertain/lost reply and declined attempts re-read status;
receipts alone never prove address success and never automatically replay Refresh.

Fresh known changed/uncertain offers remain reachable with unavailable connector,
unknown invite or unverified setup. Current/failed/unknown/stale/refreshing do not
offer Refresh. Fresh current + ready permits a separate Create invite, then the
existing native Copy flow. If invite creation reports uncertainty or the
reply is lost, recheck status. The helper may already have consumed the
single delivery even if the last ownership or time check withheld the invite.
Never replay the request or remove pending files. Preserve the journal and
audit for the owning administrator. Use the existing recovery action only
under verified ownership and fresh authorization.

Retained unsettled holders show refreshing/Check again;
if the refresh was stopped on this boot, restart this computer. A settled interrupted
or current terminal result with admission still closed shows uncertain and offers a
new deliberate Refresh. Safe-custody corrupt admission is recoverable for a current
terminal result; unsafe/corrupt authoritative records never offer recovery. Never
delete/chmod records or use Disable to escape the fence. Inert publication remains
inert. See the remote-access contract's PR3 section for the read-only custody and
freshness predicates. Mac C19 on a Mac, installed system prompts and the real-network
session remain NOT RUN qualification, separate from synthetic source evidence.
