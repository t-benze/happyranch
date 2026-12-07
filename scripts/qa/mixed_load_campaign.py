#!/usr/bin/env python3
"""B04 synthetic H/C load observations; no product acceptance verdicts.

Use the documented B03 CLI unchanged. See linux-deb-venue.md for job commands,
manual browser/native windows, package identity and unavailable producers.
"""
from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
from uuid import uuid4

import httpx

SOURCE = Path(__file__).resolve().parents[2]
B03 = SOURCE / 'scripts/qa/isolated_runtime_copy.py'
API = '/api/v1/orgs/alpha'
CONTROL = {'version': 1, 'proof': {'kind': 'founder'}}
PROOF = base64.urlsafe_b64encode(json.dumps(CONTROL).encode()).decode().rstrip('=')


def stamp() -> dict[str, Any]:
    return {'utc': datetime.now(timezone.utc).isoformat(), 'monotonic': time.monotonic()}


def write_json(path: Path, value: Any) -> None:
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.replace(path)


def materialize(path: Path, size: int) -> dict[str, Any]:
    digest = hashlib.sha256()
    with path.open('xb') as stream:
        remaining = size
        while remaining:
            block = b'b04 synthetic bytes\n' * 4096
            block = block[:min(remaining, len(block))]
            stream.write(block)
            digest.update(block)
            remaining -= len(block)
    return {'bytes': size, 'sha256': digest.hexdigest()}


def process_tree() -> list[dict[str, Any]]:
    """Native process observations, with races/unreadable counters left explicit."""
    rows = {}
    for entry in Path('/proc').glob('[0-9]*/stat'):
        try:
            fields = entry.read_text().rpartition(') ')[2].split()
            pid = int(entry.parent.name)
            rows[pid] = dict(pid=pid, ppid=int(fields[1]), state=fields[0],
                             start_ticks=int(fields[19]), rss_bytes=int(fields[21]) * os.sysconf('SC_PAGE_SIZE'))
        except (OSError, ValueError, IndexError):
            continue
    owned = {os.getpid()}
    while additions := {pid for pid, row in rows.items() if row['ppid'] in owned} - owned:
        owned.update(additions)
    result = []
    for pid in sorted(owned & rows.keys()):
        row = rows[pid]
        try:
            text = Path(f'/proc/{pid}/smaps_rollup').read_text()
            row['pss_bytes'] = int(re.search(r'^Pss:\s+(\d+)', text, re.M)[1]) * 1024
            row['fds'] = len(list(Path(f'/proc/{pid}/fd').iterdir()))
        except (OSError, TypeError):
            row['pss_bytes'] = None
        result.append(row)
    return result


class PaceProxy(ThreadingHTTPServer):
    """Loopback, body-bounded pacing only; bearer/proof headers pass unchanged."""
    daemon_threads = False

    def __init__(self, port: int, rate: int, observations: Any) -> None:
        self.upstream_port, self.rate = port, rate
        self.observations = observations
        self.lock = threading.Lock()
        self.active: dict[int, dict[str, Any]] = {}
        self.operations: set[str] = set()
        self.operation_drafts: dict[str, str] = {}
        self.errors: list[str] = []
        super().__init__(('127.0.0.1', 0), ProxyHandler)

    def snapshot(self) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(row) for row in self.active.values()]


class ProxyHandler(BaseHTTPRequestHandler):
    server: PaceProxy

    def log_message(self, *_: Any) -> None:
        pass  # Never log headers, request bodies or credentials.

    def do_GET(self) -> None:
        self.forward()

    def do_POST(self) -> None:
        self.forward()

    def do_PUT(self) -> None:
        self.forward()

    def forward(self) -> None:
        if (not (self.path.startswith(API + '/') or self.path == '/api/v1/orgs')
                or self.headers.get('Transfer-Encoding')):
            self.send_error(400)
            return
        length = int(self.headers.get('Content-Length', '0'))
        if not 0 <= length <= 2_097_152:
            self.send_error(413)
            return
        operation = re.search(r'/thread-file-operations/([0-9a-f-]{36})(?:/|$)', self.path)
        paced = bool(operation and re.search(r'/(check|store)/\d+$', self.path))
        key = threading.get_ident()
        row = dict(path=self.path, operation_id=operation[1] if operation else None,
                   declared_bytes=length, forwarded_bytes=0, paced=paced, **stamp())
        with self.server.lock:
            self.server.active[key] = row
            if operation:
                self.server.operations.add(operation[1])
                row['draft_id'] = self.server.operation_drafts.get(operation[1])
        self.connection.settimeout(15)
        upstream = http.client.HTTPConnection('127.0.0.1', self.server.upstream_port, timeout=30)
        try:
            upstream.putrequest(self.command, self.path, skip_host=True, skip_accept_encoding=True)
            for name, value in self.headers.items():
                if name.lower() not in ('host', 'connection', 'proxy-connection', 'transfer-encoding'):
                    upstream.putheader(name, value)
            upstream.putheader('Host', f'127.0.0.1:{self.server.upstream_port}')
            upstream.putheader('Connection', 'close')
            upstream.endheaders()
            left, started = length, time.monotonic()
            begin_body = bytearray()
            response = None
            while left:
                # Admission can refuse before consuming a body. Preserve that
                # real response instead of manufacturing a BrokenPipe failure.
                if upstream.sock and select.select([upstream.sock], [], [], 0)[0]:
                    response = upstream.getresponse()
                    break
                block = self.rfile.read(min(65536, left))
                if not block:
                    raise ConnectionError('client body closed')
                upstream.send(block)
                if operation and self.command == 'PUT' and self.path.endswith(operation[1]) and length <= 65536:
                    begin_body.extend(block)
                left -= len(block)
                with self.server.lock:
                    row['forwarded_bytes'] = length - left
                if paced:
                    time.sleep(max(0, (length - left) / self.server.rate - (time.monotonic() - started)))
            if begin_body:
                draft = json.loads(begin_body).get('destination', {}).get('draft_id')
                if isinstance(draft, str):
                    with self.server.lock:
                        self.server.operation_drafts[operation[1]] = draft
            if response is None:
                response = upstream.getresponse()
            body = response.read(1_048_577)
            if len(body) > 1_048_576:
                raise ValueError('control response capture bound')
            row['http_status'] = response.status
            try:
                observation = json.loads(body)
                # Never retain proof, header or arbitrary error-body text.
                row['response_state'] = observation.get('state')
                detail = observation.get('detail')
                if isinstance(detail, dict):
                    row['response_code'] = detail.get('code')
            except (ValueError, AttributeError):
                row['response_json_unavailable'] = True
            self.send_response(response.status)
            for name, value in response.getheaders():
                if name.lower() not in ('content-length', 'transfer-encoding', 'connection'):
                    self.send_header(name, value)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (OSError, ValueError, http.client.HTTPException) as exc:
            with self.server.lock:
                self.server.errors.append(type(exc).__name__)
                row['transport_error'] = type(exc).__name__
            self.close_connection = True
        finally:
            upstream.close()
            with self.server.lock:
                self.server.observations.write(json.dumps(dict(row, ended=stamp())) + '\n')
                self.server.observations.flush()
                self.server.active.pop(key, None)


class Campaign:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.scratch = Path(tempfile.mkdtemp(prefix='b04-campaign-', dir=os.environ['TMPDIR']))
        self.root = self.scratch / 'venue'
        self.short = Path(tempfile.mkdtemp(prefix='hr-' + Path(os.environ['TMPDIR']).name + '-', dir='/tmp'))
        self.env = {key: os.environ[key] for key in ('PATH', 'LANG', 'LC_ALL') if key in os.environ}
        self.env.update(TMPDIR=os.environ['TMPDIR'], TMP=os.environ['TMPDIR'], TEMP=os.environ['TMPDIR'],
                        B03_SOCKET_DIR=str(self.short))
        self.client_env = dict(self.env, HOME=str(self.root / 'user'),
                               HAPPYRANCH_DAEMON_HOME=str(self.root / 'daemon'), PYTHONPATH=str(SOURCE))
        self.meta: dict[str, Any] = dict(format='happyranch-b04-load@1', scope='raw synthetic venue observations only',
            source_sha=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=SOURCE, text=True).strip(),
            source_status=subprocess.check_output(['git', 'status', '--porcelain'], cwd=SOURCE, text=True),
            driver_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            b03_sha256=hashlib.sha256(B03.read_bytes()).hexdigest(), python=sys.executable,
            proxy_requests='proxy-requests.jsonl.gz',
            python_version=sys.version, parameters=vars(args) | {'evidence_dir': str(args.evidence_dir)},
            scratch=str(self.scratch), commands=[], cycles=[], windows=[], teardown={},
            limitations=['No product pass/fail thresholds', 'No server-exposed attachment live-byte counter found; null, never inferred from RSS or capacity',
                'One synthetic alpha org; no second-org isolation claim', 'No scripted native/browser interactions or Q28 play/seek cycles',
                'Power loss, 100k inventory, maximal secrets, uncertain COMMIT/CAS producers NOT RUN',
                'Client pacing and Linux instrumented timings; no reference-hardware or Mac qualification'])
        self.children: list[subprocess.Popen[bytes]] = []
        self.logs: list[tuple[Path, Any]] = []
        self.drafts: dict[str, str] = {}
        self.proxy: PaceProxy | None = None
        self.supervisor: subprocess.Popen[bytes] | None = None
        self.sampler_stop = threading.Event()
        self.sample_thread: threading.Thread | None = None
        self.raw = gzip.open(args.evidence_dir / 'receipt.json.gz', 'wt')
        self.raw.write('{"raw_samples":[')
        self.samples = 0
        self.phase = 'setup'

    def b03(self, command: str) -> str:
        run = subprocess.run([sys.executable, str(B03), command, str(self.root)], env=self.env,
                             cwd=SOURCE, capture_output=True, timeout=70)
        self.meta['commands'].append(dict(command='B03 ' + command, exit_code=run.returncode))
        if run.returncode:
            raise RuntimeError('B03 ' + command + ' failed; inspect private scratch')
        return run.stdout.decode()

    def request(self, method: str, path: str, payload: Any = None, *, timeout: float = 30) -> dict[str, Any]:
        with httpx.Client(base_url=self.url, headers=self.headers, timeout=timeout, trust_env=False) as client:
            response = client.request(method, path, json=payload)
        body = response.json()
        return {'http_status': response.status_code, 'body': body}

    def required(self, method: str, path: str, payload: Any = None) -> dict[str, Any]:
        result = self.request(method, path, payload)
        if result['http_status'] not in (200, 201):
            raise RuntimeError('campaign setup request refused: HTTP ' + str(result['http_status']))
        return result['body']

    def cli_start(self, label: str, *arguments: str, paced: bool = False) -> subprocess.Popen[bytes]:
        out = (self.scratch / (label + '.stdout')).open('wb')
        err = (self.scratch / (label + '.stderr')).open('wb')
        self.logs.extend([(Path(out.name), out), (Path(err.name), err)])
        child = subprocess.Popen([sys.executable, '-m', 'cli.main', 'threads', *arguments],
            env=self.paced_env if paced else self.client_env, cwd=SOURCE,
            stdout=out, stderr=err, stdin=subprocess.DEVNULL)
        self.children.append(child)
        self.meta['commands'].append(dict(label=label, argv=['threads', *arguments], pid=child.pid, **stamp()))
        return child

    def cli_finish(self, label: str, child: subprocess.Popen[bytes]) -> dict[str, Any]:
        code = child.wait(timeout=self.args.cycle_timeout)
        rows = []
        for line in (self.scratch / (label + '.stdout')).read_text().splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
        return dict(label=label, exit_code=code, receipts=rows, **stamp())

    def upload(self, label: str, *, paced: bool = False) -> subprocess.Popen[bytes]:
        control = self.scratch / (label + '.json')
        self.drafts[label] = str(uuid4())
        write_json(control, CONTROL | {'destination': {'kind': 'thread', 'thread_id': self.thread_id,
                                                       'draft_id': self.drafts[label]}})
        return self.cli_start(label, 'attachments', 'upload', '--org', 'alpha', '--file', str(self.fixture),
                              '--from-file', str(control), paced=paced)

    def sample(self) -> None:
        due = time.monotonic()
        while not self.sampler_stop.is_set():
            row = dict(**stamp(), phase=self.phase, scheduled_monotonic=due, processes=process_tree(),
                       proxy_active=self.proxy.snapshot() if self.proxy else [], attachment_live_bytes=None)
            row['tree_rss_bytes'] = sum(item['rss_bytes'] for item in row['processes'])
            try:
                health = self.request('GET', '/api/v1/health', timeout=0.25)
                row['health_http_status'] = health['http_status']
                row['host_sessions'] = health['body'].get('host_sessions')
                with self.proxy.lock:
                    operations = sorted(self.proxy.operations)
                row['operation_counters'] = [self.request('POST', API + '/thread-file-operations/' + op + '/status', CONTROL, timeout=0.25)
                                             for op in operations]
            except Exception as exc:
                row['counter_read_error'] = type(exc).__name__
            self.raw.write((',' if self.samples else '') + json.dumps(row))
            self.raw.flush()
            self.samples += 1
            due += self.args.cadence_ms / 1000
            self.sampler_stop.wait(max(0, due - time.monotonic()))

    def download(self, index: int) -> dict[str, Any]:
        observed = dict(leg='slow-download', index=index, started=stamp(), bytes=0)
        digest = hashlib.sha256()
        with httpx.Client(base_url=self.url, headers=self.headers, timeout=30, trust_env=False) as client:
            with client.stream('GET', self.download_path) as response:
                observed['http_status'] = response.status_code
                start = time.monotonic()
                for block in response.iter_bytes(65536):
                    digest.update(block)
                    observed['bytes'] += len(block)
                    if time.monotonic() - start > self.args.cycle_timeout:
                        raise TimeoutError('download observation deadline')
                    time.sleep(max(0, observed['bytes'] / self.args.download_rate - (time.monotonic() - start)))
        return observed | {'sha256': digest.hexdigest(), 'ended': stamp()}

    def legacy(self) -> dict[str, Any]:
        started = stamp()
        # Separate readers: multipart really contains five independent files.
        streams = [self.legacy_file.open('rb') for _ in range(5)]
        try:
            with httpx.Client(base_url=self.url, headers=self.headers, timeout=120, trust_env=False) as client:
                response = client.post(API + '/threads', data={'body': json.dumps({
                    'subject': 'B04 legacy five-file load', 'recipients': ['case_worker'],
                    'body_markdown': 'Synthetic multipart load'})},
                    files=[('files', (f'legacy-{i}.bin', stream, 'application/octet-stream')) for i, stream in enumerate(streams)])
            return dict(leg='legacy-five-file-multipart', started=started, ended=stamp(),
                        http_status=response.status_code, body=response.json())
        finally:
            for stream in streams:
                stream.close()

    def cycle(self, number: int) -> None:
        scan_label = f'cycle-{number}-scan-ready'
        scan = self.cli_finish(scan_label, self.upload(scan_label))
        if scan['exit_code'] or not scan['receipts']:
            raise RuntimeError('send-scan setup upload unavailable')
        scan_op = scan['receipts'][-1]['operation_id']
        labels = [f'cycle-{number}-upload-{i}' for i in (1, 2)]
        clients = [self.upload(label, paced=True) for label in labels]
        deadline = time.monotonic() + 20
        while len([row for row in self.proxy.snapshot() if row['paced']]) < 2:
            if any(child.poll() is not None for child in clients) or time.monotonic() > deadline:
                raise RuntimeError('two upload clients did not reach overlapping paced requests')
            time.sleep(0.005)
        window = dict(cycle=number, state='open', opened=stamp())
        self.meta['windows'].append(window)
        self.phase = f'cycle-{number}-load'
        write_json(self.args.evidence_dir / 'window.json', window | {'runtime': str(self.root), 'url': self.url})
        print('LOAD_WINDOW_OPEN ' + json.dumps(window), flush=True)
        result: dict[str, Any] = dict(cycle=number, scan_setup=scan, started=stamp())
        self.meta['cycles'].append(result)
        with ThreadPoolExecutor(max_workers=6) as workers:
            futures = [workers.submit(self.download, i) for i in range(4)]
            futures.append(workers.submit(self.legacy))
            send = {'body_markdown': 'Synthetic send scan', 'file_commit': {
                'version': 1, 'send_id': str(uuid4()), 'operation_ids': [scan_op]}}
            def scan_send() -> dict[str, Any]:
                started = stamp()
                return dict(leg='send-scan', started=started,
                            **self.request('POST', API + '/threads/' + self.thread_id + '/send', send), ended=stamp())
            futures.append(workers.submit(scan_send))
            signal_observation: dict[str, Any] = {'requested': self.args.signal, 'sent': False}
            if self.args.signal != 'none':
                time.sleep(self.args.signal_delay_ms / 1000)
                active = [row for row in self.proxy.snapshot() if row['paced']
                          and row.get('draft_id') == self.drafts[labels[1]]
                          and 0 < row['forwarded_bytes'] < row['declared_bytes']]
                if clients[1].poll() is None and active:
                    # The partial request's draft belongs to this retained Popen.
                    clients[1].send_signal(getattr(signal, self.args.signal))
                    signal_observation.update(sent=True, pid=clients[1].pid, at=stamp(), active_requests=active)
                else:
                    signal_observation['not_run_reason'] = 'no partial upload request observed at signal time'
            result['os_signal'] = signal_observation
            result['loads'] = []
            for future in futures:
                try:
                    result['loads'].append(future.result(timeout=self.args.cycle_timeout))
                except Exception as exc:
                    result['loads'].append({'observation_error': type(exc).__name__})
            result['uploads'] = [self.cli_finish(label, child) for label, child in zip(labels, clients)]
        window.update(state='closed', closed=stamp())
        write_json(self.args.evidence_dir / 'window.json', window)
        print('LOAD_WINDOW_CLOSED ' + json.dumps(window), flush=True)
        self.phase = f'cycle-{number}-cleanup'
        before = json.loads(self.b03('census'))
        # Cancel original, known upload IDs only; bound scan/seed receipts are not retried.
        result['cleanup'] = []
        with self.proxy.lock:
            operations = sorted(self.proxy.operations)
        for op in operations:
            result['cleanup'].append(self.request('POST', API + '/thread-file-operations/' + op + '/cancel', CONTROL))
        after = json.loads(self.b03('census'))
        census_name = f'cycle-{number}-census.json.gz'
        with gzip.open(self.args.evidence_dir / census_name, 'wt') as stream:
            json.dump(dict(before_cleanup=before, after_cleanup=after), stream)
        result['census'] = census_name
        result['ended'] = stamp()
        with self.proxy.lock:
            self.proxy.operations.clear()
            self.proxy.operation_drafts.clear()

    def run(self) -> None:
        self.b03('init')
        log = (self.scratch / 'supervisor.log').open('wb')
        self.logs.append((Path(log.name), log))
        self.supervisor = subprocess.Popen([sys.executable, str(B03), 'launch', str(self.root)],
            env=self.env, cwd=SOURCE, stdout=log, stderr=log)
        deadline = time.monotonic() + 60
        while not (self.root / 'daemon/daemon.port').exists():
            if self.supervisor.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError('B03 listener unavailable')
            time.sleep(0.05)
        self.url = 'http://127.0.0.1:' + (self.root / 'daemon/daemon.port').read_text().strip()
        self.headers = {'Authorization': 'Bearer ' + (self.root / 'daemon/daemon.token').read_text().strip(),
                        'X-HappyRanch-File-Proof': PROOF}
        self.b03('exercise')
        self.proxy_observations = gzip.open(self.args.evidence_dir / 'proxy-requests.jsonl.gz', 'wt')
        self.proxy = PaceProxy(int(self.url.rsplit(':', 1)[1]), self.args.upload_rate, self.proxy_observations)
        self.proxy_thread = threading.Thread(target=self.proxy.serve_forever)
        self.proxy_thread.start()
        client_home = self.scratch / 'client-daemon'
        client_home.mkdir(mode=0o700)
        (client_home / 'daemon.port').write_text(str(self.proxy.server_port))
        shutil.copyfile(self.root / 'daemon/daemon.token', client_home / 'daemon.token')
        self.paced_env = dict(self.client_env, HAPPYRANCH_DAEMON_HOME=str(client_home))
        self.meta['runtime'] = dict(url=self.url, path=str(self.root), supervisor_pid=self.supervisor.pid,
                                    proxy_port=self.proxy.server_port)
        events = [json.loads(line) for line in (self.root / 'events.jsonl').read_text().splitlines()]
        self.meta['runtime']['daemon_pid'] = next(row['pid'] for row in events if row['event'] == 'daemon_enter')
        self.sample_thread = threading.Thread(target=self.sample)
        self.sample_thread.start()
        self.fixture, self.legacy_file = self.scratch / 'large.bin', self.scratch / 'legacy.bin'
        self.meta['fixture'] = materialize(self.fixture, self.args.bytes)
        self.meta['legacy_fixture'] = materialize(self.legacy_file, self.args.legacy_bytes)
        self.thread_id = self.required('POST', API + '/threads', {'subject': 'B04 synthetic load',
            'body_markdown': 'Synthetic load target', 'recipients': ['case_worker']})['thread_id']
        payload = self.scratch / 'seed-send.json'
        write_json(payload, {'body_markdown': 'Synthetic download source'})
        seed = self.cli_finish('seed', self.cli_start('seed', 'send', '--org', 'alpha', '--thread-id',
            self.thread_id, '--from-file', str(payload), '--attach', str(self.fixture)))
        self.meta['seed'] = seed
        if seed['exit_code']:
            raise RuntimeError('download source setup unavailable')
        attachment = self.required('GET', API + '/threads/' + self.thread_id + '/attachments?agent=founder')['attachments'][0]
        self.download_path = API + '/threads/' + self.thread_id + '/attachments/' + attachment['attachment_id'] + '?agent=founder'
        for number in range(1, self.args.cycles + 1):
            self.cycle(number)

    def close(self) -> None:
        self.phase = 'teardown'
        teardown = self.meta['teardown']
        for child in self.children:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
                    teardown.setdefault('cli_kill_fallbacks', []).append(child.pid)
        if self.proxy:
            self.proxy.shutdown()
            self.proxy_thread.join(timeout=5)
            self.proxy.server_close()  # waits for bounded owned request threads
            teardown['proxy_errors'] = self.proxy.errors
            self.proxy_observations.close()
        if self.supervisor:
            try:
                # Allow the finite synthetic providers to retire; do not clear holds.
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if self.request('GET', '/api/v1/health')['body']['host_sessions']['admission']['active'] == 0:
                        break
                    time.sleep(0.05)
                self.b03('stop')
                teardown['supervisor_exit_code'] = self.supervisor.wait(timeout=70)
                teardown['final_census'] = json.loads(self.b03('census'))
                if teardown['supervisor_exit_code'] == 0:
                    self.b03('teardown')
                    self.short.rmdir()
                    teardown['runtime_removed'] = True
                    teardown['socket_directory_removed'] = True
            except Exception as exc:
                teardown['error'] = type(exc).__name__
        self.sampler_stop.set()
        if self.sample_thread:
            self.sample_thread.join(timeout=40)
        if self.sample_thread and self.sample_thread.is_alive():
            raise RuntimeError('sampler still active; preserve receipt and scratch')
        teardown['remaining_observed_descendants'] = [row for row in process_tree()
                                                     if row['pid'] != os.getpid() and row['state'] != 'Z']
        for window in self.meta['windows']:
            if window['state'] == 'open':
                window.update(state='closed', closed=stamp(), interrupted=True)
                write_json(self.args.evidence_dir / 'window.json', window)
        self.meta['streams'] = []
        for path, stream in self.logs:
            stream.close()
            with path.open('rb') as reader:
                digest = hashlib.file_digest(reader, 'sha256').hexdigest()
                size = path.stat().st_size
                reader.seek(0)
                head = reader.read(65536)
                reader.seek(max(65536, size - 65536))
                tail = reader.read(65536)
            self.meta['streams'].append(dict(name=path.name, bytes=size, sha256=digest,
                excerpt=(head + tail).decode(errors='replace')))
        if teardown.get('runtime_removed') and all(child.poll() is not None for child in self.children):
            shutil.rmtree(self.scratch)
            teardown['scratch_removed'] = True
        self.meta.update(sample_count=self.samples, ended=stamp())
        self.raw.write('],"campaign":' + json.dumps(self.meta) + '}\n')
        self.raw.close()
        write_json(self.args.evidence_dir / 'summary.json', dict(
            receipt='receipt.json.gz', sample_count=self.samples, windows=self.meta['windows'],
            error=self.meta.get('error'), teardown={key: value for key, value in teardown.items()
                                                   if key != 'final_census'}, product_verdict=None))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence-dir', required=True, type=Path)
    parser.add_argument('--bytes', type=int, default=10_485_760)
    parser.add_argument('--legacy-bytes', type=int, default=1_048_576)
    parser.add_argument('--cycles', type=int, default=1)
    parser.add_argument('--cadence-ms', type=int, default=100)
    parser.add_argument('--upload-rate', type=int, default=2_097_152, help='Bytes/s per paced upload request')
    parser.add_argument('--download-rate', type=int, default=1_048_576, help='Bytes/s per download reader')
    parser.add_argument('--signal', choices=('none', 'SIGINT', 'SIGTERM'), default='SIGINT')
    parser.add_argument('--signal-delay-ms', type=int, default=50)
    parser.add_argument('--cycle-timeout', type=int, default=1800)
    args = parser.parse_args()
    if (not 1 <= args.bytes <= 1_000_000_000 or not 1 <= args.legacy_bytes <= 10_485_760
            or not 1 <= args.cycles <= 1000 or not 10 <= args.cadence_ms <= 1000
            or min(args.upload_rate, args.download_rate, args.cycle_timeout) <= 0 or args.signal_delay_ms < 0):
        parser.error('invalid size/cycle/cadence/rate/timeout')
    scratch = Path(os.environ['TMPDIR'])
    if scratch != scratch.resolve() or not scratch.name.startswith('TASK-'):
        parser.error('canonical task TMPDIR required')
    if not args.evidence_dir.is_absolute():
        parser.error('absolute fresh evidence directory required')
    os.umask(0o077)
    args.evidence_dir.mkdir(parents=True, exist_ok=False)
    campaign = Campaign(args)
    def interrupted(number: int, _frame: Any) -> None:
        raise RuntimeError('campaign supervisor received signal ' + str(number))
    previous = {number: signal.signal(number, interrupted) for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        campaign.run()
    except Exception as exc:
        campaign.meta['error'] = type(exc).__name__ + ': ' + str(exc)
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
        campaign.close()
    # Exit reports harness availability/teardown only, never a product verdict.
    ok = not campaign.meta.get('error') and campaign.meta['teardown'].get('runtime_removed', False)
    print('CAMPAIGN_RECORDED ' + str(args.evidence_dir / 'receipt.json.gz'), flush=True)
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
