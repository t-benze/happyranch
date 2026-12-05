"""Standalone MAC-1 evidence-verdict checks, outside retired Python units."""
from __future__ import annotations

import base64
import gzip
import hashlib
import http.client
import io
import json
import os
import subprocess
import struct
import sys
import tarfile
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from unittest.mock import patch

from scripts.mac_native.suite_app_scheme import PNG_CAP, ROOT, UPLOAD_DIGEST, assess, qualify_cold_client, qualify_dialogs, qualify_steps, read_events, run, screenshot_archive, synthetic_daemon
from scripts.mac_native.suite_app_scheme import live_switch_archive, qualify_live_switch
from scripts.mac_native.app_scheme_diagnostics import sample_stalled_processes
from scripts.mac_native.app_scheme_test_evidence import archive_events, assess_native, source_inventory, terminal_results
from scripts.mac_native.suite_supervisor import CommandTimeout, _build_environment, _command, _prepare_keychain
from scripts.mac_native import probe


def native_evidence(parameterized: bool = True) -> tuple[bytes, list[dict], dict]:
    inventory = {'xctest': ['HappyRanchAppTests.HomeCandidateOwnershipTests/testKeepsActive'],
                 'swift_testing': ['HappyRanchAppTests/HomeInviteModelTests.swift/retainsSave']}
    raw = ("Test Case '-[HappyRanchAppTests.HomeCandidateOwnershipTests testKeepsActive]' started.\n"
           "Test Case '-[HappyRanchAppTests.HomeCandidateOwnershipTests testKeepsActive]' passed (0.1 seconds).\n").encode()
    signature = 'retainsSave(_:)' if parameterized else 'retainsSave()'
    key = f'HappyRanchAppTests.HomeInviteModelTests/{signature}/HappyRanchAppTests/HomeInviteModelTests.swift:12:3'
    records = [dict(version=0, kind='test', payload=dict(kind='function', id=key, name=signature,
               sourceLocation=dict(fileID='HappyRanchAppTests/HomeInviteModelTests.swift'), isParameterized=parameterized))]
    kinds = (['runStarted', 'testStarted'] + (['testCaseStarted', 'testCaseEnded'] * 2 if parameterized else [])
             + ['testEnded', 'runEnded'])
    for kind in kinds:
        records.append(dict(version=0, kind='event', payload=dict(kind=kind, **(
            {} if kind in ('runStarted', 'runEnded') else {'testID': key}))))
    return raw, records, inventory


def native_stream(records: list[dict]) -> bytes:
    return ('\n'.join(json.dumps(row) for row in records) + '\n').encode()


def screenshot_png(width: int = 760, height: int = 560) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress((b'\0' + b'\xff' * (width * 3)) * height)) + chunk(b'IEND', b''))


def recovery_diagnostics(scale: int, *, tall_top: int | None = None) -> dict:
    # Explicit test-side geometry, independent of the measured predicate.
    diagnostics = {}
    for key, top, height in [('guidance', 100, 80), ('reopen', 210, 70), ('recheck', 400, 40)]:
        tall = key == 'guidance' and tall_top is not None
        if tall:
            top, height = tall_top, 400
        bottom = top + height
        diagnostics[key] = dict(identity=key, tag='BUTTON' if key == 'recheck' else 'P', textPrefix=key,
            rootFontSize=16 * scale / 100, stylesOK=True,
            rect=dict(top=top,bottom=bottom,left=100,right=600,width=500,height=height),
            clip=dict(top=50,bottom=334 if tall else 510,left=70,right=700),
            hit=dict(point=dict(x=350,y=(max(top,50)+min(bottom,334 if tall else 510))/2),matches=True,
                     tag='P',textPrefix=key),
            segment=[max(top,50)-top,min(bottom,334 if tall else 510)-top],
            rejection='partial-vertical' if tall else '' )
    return diagnostics


def screenshot_files(folder: Path, locale: str, with_scroll: bool = False) -> list[dict]:
    records = []
    for theme in ('light', 'dark'):
        for scale in (100, 200):
            for dialog in ('settings', 'connection', 'main'):
                name = f'{locale}-{theme}-{scale}-{dialog}.png'
                (folder / name).write_bytes(screenshot_png())
                records.append(dict(event='screenshot', name=name, theme=theme, webTheme=theme))
                if scale == 200 and with_scroll:
                    for number in (1, 2):
                        name = f'{locale}-{theme}-{scale}-{dialog}-scroll-{number}.png'
                        (folder / name).write_bytes(screenshot_png())
                        records.append(dict(event='screenshot', name=name, theme=theme, webTheme=theme))
                    records.append(dict(event='capture_complete', locale=locale, theme=theme, textPercent=scale,
                        dialog=dialog, scrollCaptures=2, scrollers=[dict(index=0, pages=2, step=300, maximum=600)]))
    for scale, suffix in ((100, '-100'), (200, '')):
        name = f'mac-recovery-no-relaunch-{locale}{suffix}.png'
        (folder / name).write_bytes(screenshot_png())
        records.append(dict(event='screenshot', name=name, locale=locale, theme='dark', webTheme='dark',
                            textPercent=scale, dialog='main', width=760, height=560,
                            recoveryVisible=dict(guidance=True, reopen=scale == 100, recheck=scale == 100)))
    if with_scroll:
        for number in (1, 2):
            name = f'mac-recovery-no-relaunch-{locale}-scroll-{number}.png'
            (folder / name).write_bytes(screenshot_png())
            records.append(dict(event='screenshot', name=name, locale=locale, theme='dark', webTheme='dark',
                                textPercent=200, dialog='main', width=760, height=560,
                                recoveryVisible=dict(guidance=False, reopen=number == 1, recheck=number == 2)))
        records.append(dict(event='capture_complete', locale=locale, theme='dark', textPercent=200,
                            dialog='recovery', scrollCaptures=2, scrollers=[dict(index=0, pages=2, step=300, maximum=600)]))
    if with_scroll:
        for scale in (100, 200):
            elements = []
            for key in ('guidance', 'reopen', 'recheck'):
                elements.append(dict(key=key, pages=1))
                name = f'mac-recovery-no-relaunch-{locale}-{scale}-{key}-1.png'
                (folder / name).write_bytes(screenshot_png())
                records.append(dict(event='screenshot', name=name, locale=locale, theme='dark', webTheme='dark',
                    textPercent=scale, dialog='main', width=760,height=560,
                    recoveryElement=key,recoveryPage=1,recoveryPages=1,
                    recoveryVisible=dict(guidance=True,reopen=True,recheck=True)))
            records.append(dict(event='recovery_capture_complete', locale=locale,theme='dark',textPercent=scale,elements=elements))
    for row in records:
        if 'recoveryVisible' in row:
            d = recovery_diagnostics(row['textPercent'])
            for key, shown in row['recoveryVisible'].items():
                if not shown:
                    d[key].update(segment=None,rejection='hit-test-miss',hit=dict(point=dict(x=350,y=250),matches=False,tag='DIV',textPrefix='occluder'))
            row['recoveryDiagnostics'] = d
    return records


class DialogCaptureEvidenceTests(unittest.TestCase):
    def test_recovery_visibility_rejects_clipped_hidden_occluded_or_wrong_scale_content(self) -> None:
        # Same Node VM venue as live-switch DOM checks, executing the actual
        # qualifier predicate against independently specified viewport geometry.
        script = r"""
            const assert = require('node:assert/strict');
            const { readFileSync } = require('node:fs');
            const { runInNewContext } = require('node:vm');
            const source = readFileSync('app/mac/Sources/HappyRanchApp/AppSchemeQualification.swift', 'utf8');
            const predicate = source.split('static let recoveryVisibility = #' + '"'.repeat(3))[1].split('"'.repeat(3) + '#')[0];
            function check(scale, options = {}) {
                const rect = (top, bottom, left = 100, right = 600) => ({top, bottom, left, right, width:right-left, height:bottom-top});
                const root = {parentElement:null, getBoundingClientRect:() => rect(0, 560, 0, 760)};
                const pane = {parentElement:root, clientTop:0,clientLeft:0,clientHeight:(options.clipBottom ?? 510)-50,clientWidth:630, getBoundingClientRect:() => rect(50, options.clipBottom ?? 510, 70, 700)};
                const recheck = options.zh ? '重新检查' : 'Recheck';
                const reopen = options.zh ? '更新后，请退出 HappyRanch 并重新打开。' : 'After updating, quit HappyRanch and open it again.';
                const node = (textContent, bounds) => ({textContent,tagName:'P', parentElement:pane, getBoundingClientRect:() => bounds, contains:() => false});
                const guidance = node('Update this app to match the service.', options.guidanceRect ?? rect(100, 180));
                const again = node(reopen, options.reopenRect ?? rect(210, 280));
                const button = node(recheck, options.buttonRect ?? rect(400, 440));
                const nodes = [guidance, again, button];
                pane.querySelectorAll = tag => tag === 'p' ? [guidance, again] : [button];
                const document = {documentElement:root, querySelector:() => pane,
                    elementFromPoint:(x,y) => options.occluded ? pane : nodes.find(e => {
                        const r = e.getBoundingClientRect(); return x>=r.left && x<=r.right && y>=r.top && y<=r.bottom;
                    })};
                const getComputedStyle = e => ({fontSize:options.fontSize ?? `${16*scale/100}px`,
                    visibility:options.hidden && e === pane ? 'hidden' : 'visible', display:'block',
                    opacity:options.transparent && e === guidance ? '0' : '1',
                    overflowY:e === pane ? 'auto' : 'visible', overflowX:e === pane ? 'hidden' : 'visible'});
                const result = JSON.parse(JSON.stringify(runInNewContext(`(function () { ${predicate} })()`,
                    {document, getComputedStyle, innerHeight:560, innerWidth:760, scale, recheck, reopen,reset:!options.samples,window:options.samples || {}})));
                return options.report ? result : result.visible;
            }
            const samples = {};
            const first = check(200,{report:true,samples,clipBottom:334,guidanceRect:{top:50,bottom:450,left:100,right:600,width:500,height:400}});
            assert.equal(first.visible.guidance,false);
            assert.equal(first.covered.guidance,false,'unseen tail must fail');
            const last = check(200,{report:true,samples,clipBottom:334,guidanceRect:{top:-66,bottom:334,left:100,right:600,width:500,height:400}});
            assert.equal(last.visible.guidance,false);
            assert.equal(last.covered.guidance,true,'tall guidance full union');
            assert.equal(last.diagnostics.guidance.hit.matches,true);
            assert.equal(last.diagnostics.guidance.rejection,'partial-vertical');
            const missed = check(200,{report:true,occluded:true});
            assert.equal(missed.diagnostics.guidance.rejection,'hit-test-miss');
            assert.equal(missed.covered.guidance,false);
            for (const zh of [false, true]) {
                for (const scale of [100, 200]) assert.deepEqual(check(scale, {zh}), {guidance:true,reopen:true,recheck:true});
                assert.equal(check(200, {zh, buttonRect:{top:600,bottom:640,left:100,right:600,width:500,height:40}}).recheck, false);
                for (const [top, bottom] of [[520,590], [-10,60]]) {
                    assert.equal(check(200, {zh, reopenRect:{top,bottom,left:100,right:600,width:500,height:70}}).reopen, false);
                }
                assert.equal(check(200, {zh, clipBottom:430}).recheck, false, 'ancestor clips button');
                assert.equal(check(200, {zh, buttonRect:{top:400,bottom:440,left:680,right:740,width:60,height:40}}).recheck, false);
                assert.equal(check(200, {zh, transparent:true}).guidance, false);
                for (const options of [{hidden:true}, {occluded:true}, {fontSize:'16px'}]) {
                    assert.deepEqual(check(200, {zh, ...options}), {guidance:false,reopen:false,recheck:false});
                }
            }
        """
        result = subprocess.run(['node', '-e', script], cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_build103_boolean_receipts_remain_strictly_rejected_without_new_coverage(self) -> None:
        fixture = json.loads((ROOT / 'scripts/mac_native/fixtures/build103-recovery.json').read_text())
        self.assertEqual(fixture['probe_gzip_sha256'], 'f06354e85a20d9ad11d2fa7eb5b8fa69ade1cb85df2fccbf2456d67a0c6135db')
        self.assertEqual([p['exit_code'] for p in fixture['processes']], [1,1])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def command(argv: list[str], *args: object, **kwargs: object) -> tuple[int, bytes]:
                process = next(p for p in fixture['processes'] if argv[-1] == 'dialogs-' + p['locale'])
                Path(argv[-3]).write_text('\n'.join(json.dumps(e) for e in process['receipts'] + process['completions'])+'\n')
                return process['exit_code'], b''
            section = {}
            with patch('scripts.mac_native.suite_app_scheme._command', side_effect=command):
                qualify_dialogs(['product','--qualify-app-scheme','assets','policy','1234'], {},
                                root,time.monotonic()+10,section,root)
            self.assertEqual(section['dialogs']['status'],'FAIL')
            self.assertEqual([len(p['events']) for p in section['dialogs']['processes']], [70,61])
            for process in section['dialogs']['processes']:
                with self.subTest(locale=process['locale']):
                    # Coverage diagnostics run before file/count admission, so
                    # these assertions observe the original strict predicate,
                    # independently of the new companion requirement or exit 1.
                    self.assertEqual(process['recovery_coverage'], {'100':True,'200':False},
                                     'build103 has no proof of unseen guidance coverage')
                    self.assertTrue(process['recovery_diagnostics'])
                    self.assertTrue(all(e['recoveryDiagnostics'] is None for e in process['recovery_diagnostics']))
                    rows = [e for e in process['events'] if e['name'].startswith('mac-recovery-')]
                    self.assertTrue(all(r['recoveryVisible']['guidance'] is False for r in rows if r['textPercent']==200))
                    self.assertTrue(all('recoveryDiagnostics' not in r for r in rows))

    def test_dispatcher_archives_full_bilingual_report_without_echoing_png_payloads(self) -> None:
        # Model twice build 80's EN-only report, at the real serialization/CLI
        # boundary. PNG validation belongs to the archive keeper below.
        payload = base64.b64encode(b'synthetic-png-data' * 4500).decode('ascii')
        dialogs = dict(status='PASS', processes=[dict(locale=locale, status='PASS') for locale in ('en', 'zh')],
                       screenshots=[dict(locale=locale, data=payload) for locale in ('en', 'zh') for _ in range(62)])
        for failure in (False, True):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as folder:
                output = Path(folder) / 'probe.json'
                stdout, stderr = io.StringIO(), io.StringIO()
                def native(report: dict, evidence_dir: Path) -> None:
                    self.assertEqual(evidence_dir, output.parent)
                    report['app_scheme'] = dict(dialogs=dialogs)
                    if failure:
                        raise RuntimeError('synthetic qualification failure')
                with (patch.object(sys, 'argv', ['probe.py', '--suite', 'app-scheme', '--output', str(output)]),
                      patch.object(sys, 'platform', 'darwin'), patch.object(probe.signal, 'signal'),
                      patch('scripts.mac_native.suite_app_scheme.run', side_effect=native),
                      redirect_stdout(stdout), redirect_stderr(stderr)):
                    code = probe.main()
                raw = output.read_bytes()
                self.assertGreater(len(raw), 12_000_000)
                self.assertEqual(json.loads(raw)['app_scheme']['dialogs'], dialogs)
                self.assertEqual(code, int(failure))
                console = (stdout.getvalue() + stderr.getvalue()).encode()
                self.assertLess(len(console), 4096, 'PNG payloads must stay in the archived report, below the 4 MiB console cap')
                summary = json.loads(stdout.getvalue())
                self.assertEqual(summary['status'], 'FAIL' if failure else 'PASS')
                self.assertEqual(summary['counts'], dict(screenshots=124, locales=2, passed_locales=2))
                self.assertEqual(summary['artifact'], str(output))
                self.assertEqual(summary['sha256'], hashlib.sha256(raw).hexdigest())

    def test_archive_roundtrips_full_locale_and_refuses_missing_alias_oversize_or_wrong_dimensions(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            expected = screenshot_files(root, 'en')
            rows = screenshot_archive(root, 'en')
            self.assertEqual({row['name'] for row in rows}, {row['name'] for row in expected})
            self.assertEqual(len(rows), 14)
            recovery = [row for row in rows if row['name'].startswith('mac-recovery-no-relaunch-')]
            self.assertEqual([(row['name'], row['text_percent']) for row in recovery],
                             [('mac-recovery-no-relaunch-en-100.png', 100), ('mac-recovery-no-relaunch-en.png', 200)])
            for row in rows:
                self.assertEqual(base64.b64decode(row['data']), screenshot_png())
                self.assertEqual(row['sha256'], hashlib.sha256(screenshot_png()).hexdigest())
                self.assertEqual((row['width'], row['height']), (760, 560))
            for number in (1, 2):
                (root / f'en-dark-200-connection-scroll-{number}.png').write_bytes(screenshot_png())
            scrolled = screenshot_archive(root, 'en', {('dark', 'connection'): 2})
            self.assertEqual(len(scrolled), 16)
            self.assertEqual([row['scroll_capture'] for row in scrolled if row['name'].startswith('en-dark-200-connection')], [0, 1, 2])
            last_scroll = next(row for row in scrolled if row['name'] == 'en-dark-200-connection-scroll-2.png')
            self.assertEqual(base64.b64decode(last_scroll['data']), screenshot_png())
            for number in (1, 2):
                (root / f'mac-recovery-no-relaunch-en-scroll-{number}.png').write_bytes(screenshot_png())
            recovery_scrolled = screenshot_archive(root, 'en', {('dark', 'recovery'): 2})
            self.assertEqual(len(recovery_scrolled), 16)
            self.assertEqual([row['scroll_capture'] for row in recovery_scrolled if '-en-scroll-' in row['name']], [1, 2])
            self.assertEqual(base64.b64decode(recovery_scrolled[-1]['data']), screenshot_png())
            (root / 'mac-recovery-no-relaunch-en-scroll-1.png').unlink()
            with self.assertRaises(OSError):
                screenshot_archive(root, 'en', {('dark', 'recovery'): 2})
            with self.assertRaises(ValueError):
                screenshot_archive(root, 'en', {('dark', 'recovery'): 17})
            (root / 'en-dark-200-connection-scroll-1.png').unlink()
            with self.assertRaises(OSError):
                screenshot_archive(root, 'en', {('dark', 'connection'): 2})
            with self.assertRaises(ValueError):
                screenshot_archive(root, 'en', {('dark', 'connection'): 17})
            image = root / 'en-light-100-settings.png'
            for invalid in ('missing', 'alias', 'oversize', 'dimensions'):
                with self.subTest(invalid=invalid):
                    image.unlink()
                    if invalid == 'alias':
                        image.symlink_to(root / 'en-light-100-main.png')
                    elif invalid == 'oversize':
                        with image.open('wb') as output:
                            output.truncate(PNG_CAP + 1)
                    elif invalid == 'dimensions':
                        image.write_bytes(screenshot_png(759))
                    with self.assertRaises((OSError, ValueError)):
                        screenshot_archive(root, 'en')
                    if image.exists() or image.is_symlink():
                        image.unlink()
                    image.write_bytes(screenshot_png())

    def test_process_collection_requires_both_locales_complete_receipts_and_zero_exit(self) -> None:
        for failure in ('none', 'missing-file', 'missing-receipt', 'nonzero', 'missing-completion',
                        'duplicate-completion', 'missing-scroll', 'scroll-gap', 'duplicate-receipt', 'wrong-theme',
                        'partial-progress', 'navigation-timeout', 'recovery-missing-file-100',
                        'recovery-missing-file-200', 'recovery-missing-receipt-100', 'recovery-missing-receipt-200',
                        'recovery-duplicate', 'recovery-wrong-scale', 'recovery-wrong-locale', 'recovery-wrong-theme',
                        'recovery-scroll-missing-file', 'recovery-scroll-missing-receipt', 'recovery-scroll-missing-completion',
                        'recovery-clipped-100', 'recovery-clipped-200', 'recovery-untyped-visibility',
                        'recovery-target-missing-file', 'recovery-target-missing-receipt',
                        'recovery-target-missing-completion', 'recovery-target-count', 'recovery-missing-diagnostics',
                        'recovery-tall-union', 'recovery-unseen-guidance', 'recovery-tall-gap',
                        'recovery-tall-occluded', 'recovery-tall-wrong-font', 'recovery-tall-changed-text'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as folder:
                root = Path(folder); downloads = root / 'downloads'; downloads.mkdir()
                calls = []
                def command(argv: list[str], *args: object, **kwargs: object) -> tuple[int, bytes]:
                    locale = argv[-1].removeprefix('dialogs-'); calls.append(locale)
                    rows = screenshot_files(downloads, locale, with_scroll=True)
                    if locale == 'zh' and failure.startswith('recovery-'):
                        scale = 100 if failure.endswith('-100') else 200
                        name = f'mac-recovery-no-relaunch-{locale}{"-100" if scale == 100 else ""}.png'
                        receipt = next(row for row in rows if row.get('name') == name)
                        if failure.startswith('recovery-missing-file-'):
                            (downloads / name).unlink()
                        elif failure.startswith('recovery-missing-receipt-'):
                            rows.remove(receipt)
                        elif failure == 'recovery-duplicate':
                            rows.append(receipt.copy())
                        elif failure == 'recovery-wrong-scale':
                            receipt['textPercent'] = 100
                        elif failure == 'recovery-wrong-locale':
                            receipt['locale'] = 'en'
                        elif failure == 'recovery-wrong-theme':
                            receipt['webTheme'] = 'light'
                        elif failure == 'recovery-scroll-missing-file':
                            (downloads / f'mac-recovery-no-relaunch-{locale}-scroll-1.png').unlink()
                        elif failure == 'recovery-scroll-missing-receipt':
                            rows = [row for row in rows if row.get('name') != f'mac-recovery-no-relaunch-{locale}-scroll-1.png']
                        elif failure == 'recovery-scroll-missing-completion':
                            rows = [row for row in rows if row.get('dialog') != 'recovery']
                        elif failure.startswith('recovery-clipped-'):
                            for row in rows:
                                if row.get('textPercent') == int(failure.rsplit('-', 1)[1]) and 'recoveryVisible' in row:
                                    row['recoveryVisible']['recheck'] = False
                                    d = row['recoveryDiagnostics']['recheck']
                                    d.update(rect=dict(top=600,bottom=640,left=100,right=600,width=500,height=40),
                                             segment=None,rejection='outside-clip',
                                             hit=dict(point=None,matches=False,tag='',textPrefix=''))
                        elif failure == 'recovery-target-missing-file':
                            (downloads / f'mac-recovery-no-relaunch-{locale}-200-guidance-1.png').unlink()
                        elif failure == 'recovery-target-missing-receipt':
                            rows = [r for r in rows if r.get('name') != f'mac-recovery-no-relaunch-{locale}-200-guidance-1.png']
                        elif failure == 'recovery-target-missing-completion':
                            rows = [r for r in rows if r.get('event') != 'recovery_capture_complete']
                        elif failure == 'recovery-target-count':
                            next(r for r in rows if r.get('event') == 'recovery_capture_complete')['elements'][0]['pages'] = 0
                        elif failure == 'recovery-missing-diagnostics':
                            receipt.pop('recoveryDiagnostics')
                        elif failure == 'recovery-untyped-visibility':
                            receipt['recoveryVisible']['recheck'] = 1
                    if failure == 'recovery-tall-union' or ((failure.startswith('recovery-tall-') or failure == 'recovery-unseen-guidance') and locale == 'zh'):
                        for row in rows:
                            if row.get('textPercent') == 200 and 'recoveryVisible' in row:
                                row['recoveryVisible']['guidance'] = False
                                row['recoveryDiagnostics']['guidance'] = recovery_diagnostics(200,tall_top=50)['guidance']
                        if failure.startswith('recovery-tall-'):
                            completion = next(r for r in rows if r.get('event') == 'recovery_capture_complete' and r['textPercent'] == 200)
                            completion['elements'][0]['pages'] = 2
                            first = next(r for r in rows if r.get('recoveryElement') == 'guidance' and r['textPercent'] == 200)
                            first['recoveryPages'] = 2
                            last = json.loads(json.dumps(first))
                            last.update(name=f'mac-recovery-no-relaunch-{locale}-200-guidance-2.png',recoveryPage=2)
                            last['recoveryDiagnostics']['guidance'] = recovery_diagnostics(200,tall_top=-66)['guidance']
                            d = last['recoveryDiagnostics']['guidance']
                            if failure == 'recovery-tall-gap':
                                last['recoveryDiagnostics']['guidance'] = recovery_diagnostics(200,tall_top=-250)['guidance']
                            elif failure == 'recovery-tall-occluded':
                                d.update(segment=None,rejection='hit-test-miss')
                                d['hit']['matches'] = False
                            elif failure == 'recovery-tall-wrong-font':
                                d.update(rootFontSize=16,segment=None,rejection='wrong-font-size')
                            elif failure == 'recovery-tall-changed-text':
                                d['textPrefix'] = 'different guidance'
                            (downloads / last['name']).write_bytes(screenshot_png())
                            rows.append(last)
                    if locale == 'zh' and failure == 'missing-file':
                        (downloads / f'{locale}-dark-100-main.png').unlink()
                    if locale == 'zh' and failure == 'missing-receipt':
                        rows = [row for row in rows if row.get('name') != f'{locale}-dark-100-main.png']
                    if locale == 'zh' and failure == 'missing-completion':
                        rows = [row for row in rows if row.get('event') != 'capture_complete']
                    if locale == 'zh' and failure == 'duplicate-completion':
                        rows.append(next(row for row in rows if row['event'] == 'capture_complete').copy())
                    if locale == 'zh' and failure == 'missing-scroll':
                        (downloads / f'{locale}-light-200-connection-scroll-1.png').unlink()
                    if locale == 'zh' and failure == 'scroll-gap':
                        rows = [row for row in rows if row.get('name') != f'{locale}-light-200-connection-scroll-1.png']
                    if locale == 'zh' and failure == 'duplicate-receipt':
                        rows.append(rows[0].copy())
                    if locale == 'zh' and failure == 'wrong-theme':
                        next(row for row in rows if row.get('theme') == 'dark' and row['event'] == 'screenshot')['webTheme'] = 'light'
                    if locale == 'zh' and failure == 'partial-progress':
                        rows = [dict(event='capture_progress', step='applied-theme', locale=locale, timeoutMs=2000),
                                dict(event='capture_step', step='applied-theme', locale=locale, result='timeout')]
                    if locale == 'zh' and failure == 'navigation-timeout':
                        rows = [dict(event='capture_progress', step='navigation', mode='dialogs-zh', timeoutMs=10000),
                                dict(event='capture_navigation', navigationPhase='committed', waitingFor='WKNavigation.didFinish'),
                                dict(event='capture_step', step='navigation', result='timeout', elapsedMs=10001,
                                     navigationPhase='committed', waitingFor='WKNavigation.didFinish')]
                    Path(argv[-3]).write_text('\n'.join(json.dumps(row) for row in rows) + '\n')
                    if locale == 'zh' and failure in ('partial-progress', 'navigation-timeout'):
                        with Path(argv[-3]).open('a') as output:
                            output.write('{"event":"capture')  # killed write is not a complete receipt
                        return 124, b''
                    return (1 if locale == 'zh' and failure == 'nonzero' else 0), b''
                section = {}
                with patch('scripts.mac_native.suite_app_scheme._command', side_effect=command):
                    qualify_dialogs(['product', '--qualify-app-scheme', 'assets', 'policy', '1234'], {},
                                    root, time.monotonic() + 10, section, downloads)
                self.assertEqual(calls, ['en', 'zh'])
                self.assertEqual(section['dialogs']['status'], 'PASS' if failure in ('none','recovery-tall-union') else 'FAIL',
                                 [p.get('capture_error_reason') for p in section['dialogs']['processes']])
                if failure in ('none','recovery-tall-union'):
                    self.assertEqual([len(p['recovery_completion_events']) for p in section['dialogs']['processes']], [2,2])
                incomplete = failure in ('missing-file', 'missing-scroll', 'missing-completion', 'duplicate-completion',
                                         'partial-progress', 'navigation-timeout', 'recovery-missing-file-100',
                                         'recovery-missing-file-200', 'recovery-scroll-missing-file',
                                         'recovery-scroll-missing-completion', 'recovery-target-missing-file',
                                         'recovery-target-missing-completion','recovery-target-count')
                self.assertEqual(len(section['dialogs']['screenshots']), 34 if incomplete else 70 if failure == 'recovery-tall-union' else 69 if failure.startswith('recovery-tall-') else 68)
                self.assertEqual([row['status'] for row in section['dialogs']['processes']],
                                 ['PASS', 'PASS' if failure in ('none','recovery-tall-union') else 'FAIL'])
                for locale in ('en',) if incomplete else ('en', 'zh'):
                    self.assertEqual({row['name'] for row in section['dialogs']['screenshots']
                                      if row['locale'] == locale and row['name'].startswith('mac-recovery-')},
                                     {f'mac-recovery-no-relaunch-{locale}-100.png',
                                      f'mac-recovery-no-relaunch-{locale}.png',
                                      f'mac-recovery-no-relaunch-{locale}-scroll-1.png',
                                      f'mac-recovery-no-relaunch-{locale}-scroll-2.png'} |
                                     {f'mac-recovery-no-relaunch-{locale}-{scale}-{key}-1.png'
                                      for scale in (100,200) for key in ('guidance','reopen','recheck')} |
                                     ({f'mac-recovery-no-relaunch-{locale}-200-guidance-2.png'}
                                      if failure == 'recovery-tall-union' or (locale == 'zh' and failure.startswith('recovery-tall-')) else set()))
                if failure == 'partial-progress':
                    failed = section['dialogs']['processes'][1]
                    self.assertEqual(failed['exit_code'], 124)
                    self.assertEqual(failed.get('last_step', {}).get('step'), 'applied-theme')
                    self.assertEqual(failed['diagnostic_events'][-1]['result'], 'timeout')
                    self.assertEqual(failed['capture_error_reason'], 'missing scroll capture completion')
                    self.assertEqual(failed['events'], [])
                if failure == 'navigation-timeout':
                    failed = section['dialogs']['processes'][1]
                    self.assertEqual(failed['exit_code'], 124)
                    self.assertEqual(failed['last_step']['step'], 'navigation')
                    self.assertEqual(failed['diagnostic_events'][1]['event'], 'capture_navigation')
                    self.assertEqual(failed['diagnostic_events'][1]['navigationPhase'], 'committed')
                    timeout = failed['diagnostic_events'][-1]
                    self.assertEqual(timeout['waitingFor'], 'WKNavigation.didFinish')
                    self.assertEqual(timeout['elapsedMs'], 10001)


class LiveSwitchEvidenceTests(unittest.TestCase):
    def test_collector_retains_failed_dom_diagnostic_when_captures_are_missing(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            diagnostic = dict(event='live-switch-dom-failure', surface='main',
                              failed=['mainHeading'], visibleText='连接你的智能体 CLI。')
            def command(argv: list[str], *args: object, **kwargs: object) -> tuple[int, bytes]:
                Path(argv[-3]).write_text(json.dumps(diagnostic) + '\n')
                return 1, b''
            section = {}
            with patch('scripts.mac_native.suite_app_scheme._command', side_effect=command):
                qualify_live_switch(['product', '--qualify-app-scheme', 'assets', 'policy', '0'], {},
                                    root, time.monotonic() + 10, section, root)
            retained = json.loads(json.dumps(section))['live_switch']
            self.assertEqual(retained['status'], 'FAIL')
            self.assertEqual(retained['diagnostic_events'], [diagnostic])
            self.assertEqual(retained['screenshots'], [])

    def test_chinese_dom_matches_zero_org_main_and_requires_chinese_on_every_surface(self) -> None:
        self.check_chinese_dom(r"""
            assert.equal(check('main'), true, 'zero-org ConnectRuntimeStep must pass');
            assert.equal(check('settings'), true);
            assert.equal(check('connection'), true);
            for (const surface of ['main', 'settings', 'connection']) {
                assert.equal(check(surface, { english: true, lang: 'en' }), false, `${surface}: English-only DOM`);
                assert.equal(check(surface, { english: true }), false, `${surface}: lang alone is insufficient`);
                assert.equal(check(surface, { lang: 'en' }), false, `${surface}: wrong document language`);
            }
            for (const overrides of [
                { heading: '欢迎使用 HappyRanch。' }, { heading: 'Connect your agentic CLI.' },
                { label: 'Window controls' }, { settings: 'Settings' }, { connection: 'Connection' },
                { dialog: 'settings' }, { missingHeader: true }, { missingMain: true },
            ]) assert.equal(check('main', overrides), false, JSON.stringify(overrides));
            for (const surface of ['settings', 'connection']) {
                for (const overrides of [{ title: 'English' }, { copy: 'English' }, { dialog: 'other' }, { dialog: null }]) {
                    assert.equal(check(surface, overrides), false, `${surface}: ${JSON.stringify(overrides)}`);
                }
            }
        """)

    def test_chinese_dom_failure_diagnostic_names_clauses_and_bounds_visible_text(self) -> None:
        self.check_chinese_dom(r"""
            const visible = '可见'.repeat(3000);
            const diagnostic = check('main', { heading: 'English', settings: 'Settings', visible }, true);
            assert.deepEqual(JSON.parse(JSON.stringify(diagnostic)), {
                surface: 'main', failed: ['headerSettings', 'mainHeading'], visibleText: visible.slice(0, 2048),
            });
            assert.ok(!diagnostic.visibleText.includes('hidden-secret'));
            assert.deepEqual(Array.from(check('main', {}, true).failed), []);
            for (const surface of ['main', 'settings', 'connection']) {
                const failure = check(surface, { english: true, lang: 'en' }, true);
                assert.ok(failure.failed.includes('documentLanguage'));
                assert.ok(failure.failed.includes(surface === 'main' ? 'mainHeading' : 'dialogTitle'));
                assert.ok(failure.failed.includes(surface === 'main' ? 'headerLabel' : 'dialogCopy'));
            }
        """)

    def check_chinese_dom(self, assertions: str) -> None:
        # Existing Node VM venue, executing the actual qualifier JavaScript.
        # DOM inputs are independent EN/zh-CN literals, never an oracle read
        # from the predicate or the DOM being checked. No browser/native claim.
        script = r"""
            const assert = require('node:assert/strict');
            const { readFileSync } = require('node:fs');
            const { runInNewContext } = require('node:vm');
            const source = readFileSync('app/mac/Sources/HappyRanchApp/AppSchemeQualification.swift', 'utf8');
            const predicate = source.split('static let liveSwitchChineseDOM = #' + '"'.repeat(3))[1].split('"'.repeat(3) + '#')[0];
            function check(surface, overrides = {}, diagnose = false) {
                const english = overrides.english ?? false;
                const values = {
                    lang: 'zh-CN', dialog: surface === 'main' ? null : surface,
                    label: english ? 'Window controls' : '窗口控件',
                    settings: english ? 'Settings' : '设置', connection: english ? 'Connection' : '连接',
                    heading: english ? 'Connect your agentic CLI.' : '连接你的智能体 CLI。',
                    title: english ? (surface === 'settings' ? 'Settings' : 'Connection') : (surface === 'settings' ? '设置' : '连接'),
                    copy: english ? (surface === 'settings' ? 'Language' : 'This computer') : (surface === 'settings' ? '语言' : '此电脑'),
                    visible: english ? 'Connect your agentic CLI. Settings Connection' : '连接你的智能体 CLI。 设置 连接', ...overrides,
                };
                const header = { getAttribute: () => values.label, querySelector: selector => ({
                    textContent: selector.includes('settings') ? values.settings : values.connection,
                }) };
                const pane = values.dialog === null ? null : { getAttribute: () => values.dialog,
                    querySelector: () => ({ textContent: values.title }), textContent: values.copy };
                const main = values.missingMain ? null : { textContent: values.heading };
                const document = { documentElement: { lang: values.lang },
                    body: { innerText: values.visible, textContent: 'hidden-secret' + values.visible },
                    querySelector: selector => selector === '[data-desktop-dialog]' ? pane :
                        selector === '[data-desktop-header]' ? (values.missingHeader ? null : header) :
                        selector === 'main' || selector === 'main h1' ? main : null };
                return runInNewContext(`(function () { ${predicate} })()`, { document, surface, diagnose });
            }
        """
        result = subprocess.run(['node', '-e', script + assertions], cwd=ROOT,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_archive_retains_separate_closed_images_and_refuses_invalid_files(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            names = [f'live-switch-zh-{theme}-{scale}-{dialog}.png'
                     for theme, scale in (('light', 100), ('dark', 200))
                     for dialog in ('main', 'settings', 'connection')]
            for name in names:
                (root / name).write_bytes(screenshot_png())
            (root / 'unrelated.png').write_bytes(b'ignored')
            rows = live_switch_archive(root)
            self.assertEqual([row['name'] for row in rows], names)
            for row in rows:
                self.assertEqual(base64.b64decode(row['data']), screenshot_png())
                self.assertEqual(row['bytes'], len(screenshot_png()))
                self.assertEqual(row['sha256'], hashlib.sha256(screenshot_png()).hexdigest())
                self.assertEqual((row['width'], row['height']), (760, 560))
            image = root / names[0]
            for invalid in ('missing', 'alias', 'oversize', 'dimensions', 'header', 'aggregate'):
                with self.subTest(invalid=invalid):
                    image.unlink()
                    if invalid == 'alias':
                        image.symlink_to(root / names[1])
                    elif invalid == 'oversize':
                        image.write_bytes(b'x' * (PNG_CAP + 1))
                    elif invalid == 'dimensions':
                        image.write_bytes(screenshot_png(759))
                    elif invalid == 'header':
                        image.write_bytes(b'x' * 100)
                    elif invalid == 'aggregate':
                        for name in names:
                            (root / name).write_bytes(screenshot_png().ljust(PNG_CAP, b'\0'))
                    with self.assertRaises((OSError, ValueError)):
                        live_switch_archive(root)
                    if image.exists() or image.is_symlink():
                        image.unlink()
                    for name in names:
                        (root / name).write_bytes(screenshot_png())

    def test_collector_requires_all_ordered_steps_captures_and_success(self) -> None:
        # These are native protocol inputs, never simulated locale persistence.
        steps = [
            dict(step='start-en', locale='en', nativeLaunchLocale='en'),
            dict(step='control-change', locale='zh-CN', changed=True),
            dict(step='native-reply', locale='zh-CN', persisted=True, replyCount=1),
            dict(step='native-saved', locale='zh-CN', persisted=True, webSaved=True),
            dict(step='durable-readback', locale='zh-CN', scratch=True),
            dict(step='native-chrome-unchanged', nativeLaunchLocale='en', unchanged=True),
        ]
        failures = ['none', 'nonzero', 'timeout', 'missing-file', 'missing-capture', 'duplicate-capture',
                    'wrong-theme', 'wrong-scale', 'wrong-dialog', 'wrong-name', 'wrong-locale', 'wrong-dimensions',
                    'no-chinese-dom', 'session-only', 'unsaved', 'wrong-readback', 'not-scratch', 'native-changed',
                    'numeric-bool', 'reply-not-persisted', 'duplicate-setter', 'reordered-steps', 'early-capture', 'failure', 'step-error', 'partial-write']
        failures += ['missing-' + step['step'] for step in steps]
        failures += ['duplicate-' + step['step'] for step in steps]
        for failure in failures:
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as folder:
                root = Path(folder); downloads = root / 'downloads'; downloads.mkdir()
                rows = [dict(event='live-switch-step', **step) for step in steps]
                captures = []
                for theme, scale in (('light', 100), ('dark', 200)):
                    for dialog in ('main', 'settings', 'connection'):
                        name = f'live-switch-zh-{theme}-{scale}-{dialog}.png'
                        (downloads / name).write_bytes(screenshot_png())
                        captures.append(dict(event='live-switch-screenshot', name=name, locale='zh', theme=theme,
                            webTheme=theme, textPercent=scale, dialog=dialog, width=760, height=560, chineseDOM=True))
                rows[5:5] = captures
                if failure.startswith('missing-') and failure[8:] in [step['step'] for step in steps]:
                    rows = [row for row in rows if row.get('step') != failure[8:]]
                elif failure.startswith('duplicate-') and failure[10:] in [step['step'] for step in steps]:
                    rows.append(next(dict(row) for row in rows if row.get('step') == failure[10:]))
                elif failure == 'missing-file':
                    (downloads / captures[0]['name']).unlink()
                elif failure == 'missing-capture':
                    rows.remove(captures[0])
                elif failure == 'duplicate-capture':
                    rows[5] = dict(captures[1])
                elif failure.startswith('wrong-') and failure != 'wrong-readback':
                    key, value = {'wrong-theme': ('webTheme', 'dark'), 'wrong-scale': ('textPercent', 200),
                                  'wrong-dialog': ('dialog', 'settings'), 'wrong-name': ('name', '../outside.png'),
                                  'wrong-locale': ('locale', 'en'), 'wrong-dimensions': ('width', 759)}[failure]
                    rows[5][key] = value
                elif failure == 'no-chinese-dom':
                    rows[5]['chineseDOM'] = False
                elif failure == 'session-only':
                    rows[3]['persisted'] = False
                elif failure == 'unsaved':
                    rows[3]['webSaved'] = False
                elif failure == 'wrong-readback':
                    rows[4]['locale'] = 'en'
                elif failure == 'not-scratch':
                    rows[4]['scratch'] = False
                elif failure == 'native-changed':
                    rows[-1]['nativeLaunchLocale'] = 'zh-CN'
                elif failure == 'numeric-bool':
                    rows[3]['persisted'] = 1
                elif failure == 'reply-not-persisted':
                    rows[2]['persisted'] = False
                elif failure == 'duplicate-setter':
                    rows[2]['replyCount'] = 2
                elif failure == 'reordered-steps':
                    rows[0], rows[1] = rows[1], rows[0]
                elif failure == 'early-capture':
                    rows[4], rows[5] = rows[5], rows[4]
                elif failure == 'failure':
                    rows.append(dict(event='failure', reason='qualification'))
                elif failure == 'step-error':
                    rows.append(dict(event='capture_step', result='error', step='snapshot'))
                elif failure == 'partial-write':
                    rows.pop()
                def command(argv: list[str], *args: object, **kwargs: object) -> tuple[int, bytes]:
                    self.assertEqual(argv[-1], 'live-switch')
                    Path(argv[-3]).write_text('\n'.join(json.dumps(row) for row in rows) + '\n' +
                                             ('{"event":"live-switch-step"' if failure == 'partial-write' else ''))
                    if failure == 'timeout':
                        raise TimeoutError('synthetic')
                    return (1 if failure == 'nonzero' else 0), b''
                section = {'dialogs': {'status': 'existing-sentinel'}}
                with patch('scripts.mac_native.suite_app_scheme._command', side_effect=command):
                    qualify_live_switch(['product', '--qualify-app-scheme', 'assets', 'policy', '1234'], {},
                                        root, time.monotonic() + 10, section, downloads)
                self.assertEqual(section['dialogs'], {'status': 'existing-sentinel'})
                self.assertEqual(section['live_switch']['status'], 'PASS' if failure == 'none' else 'FAIL')
                self.assertEqual(len(section['live_switch']['screenshots']), 0 if failure == 'missing-file' else 6)
                self.assertTrue(section['live_switch']['events'])


class ColdClientCompositionEvidenceTests(unittest.TestCase):
    def test_requires_exact_composition_receipt_and_successful_process(self) -> None:
        receipt = dict(event='cold_client', status='PASS', entries=3, dialogs=True, no_target=True, unchanged_target=True)
        for failure in ('none', 'missing', 'duplicate', 'failed', 'entries', 'dialogs', 'no-target', 'target-changed', 'nonzero'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                rows = [dict(receipt)]
                if failure == 'missing':
                    rows = []
                elif failure == 'duplicate':
                    rows *= 2
                elif failure == 'failed':
                    rows[0]['status'] = 'FAIL'
                elif failure == 'entries':
                    rows[0]['entries'] = 4
                elif failure == 'dialogs':
                    rows[0]['dialogs'] = False
                elif failure == 'no-target':
                    rows[0]['no_target'] = False
                elif failure == 'target-changed':
                    rows[0]['unchanged_target'] = False
                def command(argv: list[str], *args: object, **kwargs: object) -> tuple[int, bytes]:
                    self.assertEqual(argv[-1], 'cold-client')
                    Path(argv[-3]).write_text('\n'.join(json.dumps(row) for row in rows) + '\n')
                    return (1 if failure == 'nonzero' else 0), b''
                section = {}
                with patch('scripts.mac_native.suite_app_scheme._command', side_effect=command):
                    qualify_cold_client(['product', '--qualify-app-scheme', 'assets', 'policy', '0'], {},
                                        root, time.monotonic() + 10, section, root)
                self.assertEqual(section['cold_client']['status'], 'PASS' if failure == 'none' else 'FAIL')


class NativeWorkloadEvidenceTests(unittest.TestCase):
    def test_timeout_retains_partial_streams_xctest_and_swift_archive_without_passing(self) -> None:
        raw, records, inventory = native_evidence()
        stalled = 'HappyRanchAppTests.HomeCandidateOwnershipTests/testStalled'
        inventory['xctest'].append(stalled)
        raw += b"Test Case '-[HappyRanchAppTests.HomeCandidateOwnershipTests testStalled]' started.\n"
        stdout = b'warning\n' * 4000 + raw + b'warning\n' * 4000
        stderr = b'diagnostic\n' * 4000 + b'error: synthetic timeout context\n'
        for complete, partial_line in ((False, False), (True, False), (False, True)):
            stream = native_stream(records if complete else records[:4]) + (b'{' if partial_line else b'')
            with self.subTest(complete_events=complete, partial_line=partial_line), tempfile.TemporaryDirectory(dir=ROOT) as folder:
                report = {}
                def transfer(url: str, archive: Path, *args: object) -> dict:
                    with tarfile.open(archive, 'w:gz'):
                        pass
                    return {'curl_exit_code': 0}
                def command(argv: list[str], env: dict, cwd: Path, deadline: float, **kwargs: object) -> tuple[int, bytes]:
                    if 'test' not in argv:
                        return (1, b'') if '--show-bin-path' in argv else (0, b'')
                    event_write = ''
                    output = stdout if '--disable-swift-testing' in argv else b'Swift Testing partial\n'
                    if '--event-stream-output-path' in argv:
                        events = argv[argv.index('--event-stream-output-path') + 1]
                        event_write = f'Path({events!r}).write_bytes({stream!r}); '
                    script = ('from pathlib import Path; import os, time; ' + event_write
                              + f'os.write(1, {output!r}); os.write(2, {stderr!r}); time.sleep(60)')
                    return _command([sys.executable, '-c', script], env, cwd, time.monotonic() + 0.5, **kwargs)
                with patch.dict('os.environ', {'TMPDIR': folder}), patch(
                    'scripts.mac_native.suite_app_scheme._command', side_effect=command
                ), patch('scripts.mac_native.suite_app_scheme.curl_attempt', side_effect=transfer), patch(
                    'scripts.mac_native.suite_app_scheme.verify_checksum'
                ), patch('scripts.mac_native.suite_app_scheme.source_inventory', return_value=inventory), patch(
                    'scripts.mac_native.suite_app_scheme._prepare_keychain'
                ):
                    with self.assertRaisesRegex(RuntimeError, 'bin_path failed'):
                        run(report, Path(folder))
                section = json.loads(json.dumps(report))['app_scheme']
                for library, output in (('xctest', stdout), ('swift_testing', b'Swift Testing partial\n')):
                    row = next(row for row in section['commands'] if row['name'] == 'product_' + library)
                    self.assertIsNone(row['exit_code'], 'a killed command has no observed normal exit')
                    self.assertEqual(row['command_error'], 'CommandTimeout')
                    self.assertEqual(row['timeout_seconds'], 570)
                    for name, data in (('stdout', output), ('stderr', stderr)):
                        captured = row[name]
                        self.assertEqual(captured['bytes'], len(data))
                        self.assertEqual(captured['sha256'], hashlib.sha256(data).hexdigest())
                        self.assertEqual(captured['head'], data[:2048].decode())
                        self.assertEqual(captured['tail'], data[-2048:].decode())
                        self.assertEqual(captured['excerpts_truncated'], len(data) > 4096)
                    if library == 'xctest':
                        self.assertNotIn('Test Case', row['head'] + row['tail'])
                        self.assertEqual(row['test_results']['lines'], terminal_results(raw.decode())['lines'])
                    self.assertIn('synthetic timeout context', row['error_context']['text'])
                    artifact = section['native_tests']['diagnostic_artifacts'][library]
                    encoded = (Path(folder) / artifact['path']).read_bytes()
                    self.assertEqual(artifact['bytes'], len(encoded))
                    self.assertEqual(artifact['sha256'], hashlib.sha256(encoded).hexdigest())
                    saved = json.loads(encoded)
                    for name, data in (('stdout', output), ('stderr', stderr)):
                        self.assertEqual(gzip.decompress(base64.b64decode(saved[name]['data'])), data)
                    self.assertIn('processes', saved['timeout_diagnostics'])
                native = section['native_tests']
                self.assertEqual(native['status'], 'FAIL', 'complete events cannot excuse either timeout')
                self.assertIn('swift test exit unobserved', native['errors'])
                self.assertEqual(native['library_exits'], [None, None])
                self.assertIn(stalled, [row['id'] for row in native['unfinished_cases']])
                self.assertIn(dict(library='XCTest', id=stalled, event='started'), native['lifecycle'])
                xctest = next(case for case in native['cases'] if case['library'] == 'XCTest')
                self.assertEqual(xctest['status'], 'PASS', 'preserve observed partial outcomes')
                if not complete:
                    running = next(row for row in native['unfinished_cases'] if 'retainsSave' in row['id'])
                    self.assertEqual(running['status'], 'INCOMPLETE')
                archive = native['event_archive']
                self.assertEqual(gzip.decompress(base64.b64decode(archive['data'])), stream)
                self.assertEqual(archive['sha256'], hashlib.sha256(stream).hexdigest())

    def test_full_package_workload_enables_both_libraries_and_records_each_case(self) -> None:
        for parameterized, code in ((True, 0), (False, 0), (False, 1), (False, None)):
            raw, records, inventory = native_evidence(parameterized=parameterized)
            save_suite = 'HappyRanchAppTests.AttachmentSaveBridgeTests'
            inventory['xctest'].append(save_suite + '/testTwoSaves')
            save_raw = (f"Test Case '-[{save_suite} testTwoSaves]' started.\n"
                        f"Test Case '-[{save_suite} testTwoSaves]' passed (0.1 seconds).\n").encode()
            stream = native_stream(records) + (b'{' if code is None else b'')
            with tempfile.TemporaryDirectory(dir=ROOT) as folder:
                report, calls, images = {}, [], []
                clock = [0.0]
                def hdiutil(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess:
                    images.append(argv)
                    return subprocess.CompletedProcess(argv, 7, b"", b"synthetic create refused")
                def transfer(url: str, archive: Path, *args: object) -> dict:
                    with tarfile.open(archive, 'w:gz'):
                        pass
                    return {'curl_exit_code': 0}
                def command(argv: list[str], *args: object, **kwargs: object) -> tuple[int, bytes]:
                    calls.append((argv, kwargs))
                    if 'test' in argv:
                        output = b''
                        if '--disable-swift-testing' in argv:
                            output = save_raw if '--filter' in argv else raw if '--skip' in argv else raw + save_raw
                        if '--event-stream-output-path' in argv:
                            Path(argv[argv.index('--event-stream-output-path') + 1]).write_bytes(stream)
                        if '--filter' in argv:
                            clock[0] += 10  # Command boundary consumes the shared library budget.
                        observed_code = code if '--filter' in argv else 0
                        if observed_code is None:
                            raise CommandTimeout(output, b'')
                        return observed_code, output
                    return (1, b'') if '--show-bin-path' in argv else (0, b'')
                with patch('scripts.mac_native.suite_app_scheme.time.monotonic', side_effect=lambda: clock[0]), patch.dict('os.environ', {'TMPDIR': folder}), patch(
                    'scripts.mac_native.suite_app_scheme._command', side_effect=command
                ), patch('scripts.mac_native.suite_app_scheme.curl_attempt', side_effect=transfer), patch(
                    'scripts.mac_native.suite_app_scheme.verify_checksum'
                ), patch('scripts.mac_native.suite_app_scheme.source_inventory', return_value=inventory), patch(
                    'scripts.mac_native.suite_app_scheme._prepare_keychain'
                ), patch('scripts.mac_native.attachment_volume_probe.subprocess.run', side_effect=hdiutil):
                    with self.assertRaisesRegex(RuntimeError, 'bin_path failed'):
                        run(report, Path(folder))
                self.assertEqual([argv[argv.index('-fs') + 1] for argv in images], ['HFS+', 'FAT32'])
                volumes = report['app_scheme']['attachment_volumes']
                for key in ('disk_full', 'unsupported'):
                    self.assertEqual(volumes[key]['commands'][0]['exit_code'], 7)
                    self.assertIn('synthetic create refused', volumes[key]['commands'][0]['stderr'])
                names = [row['name'] for row in report['app_scheme']['commands']]
                self.assertLess(names.index('media_product_build'), names.index('product_xctest'))
                self.assertTrue((Path(folder) / 'attachment-media-receipt.json').is_file())
                media = json.loads((Path(folder) / 'attachment-media-receipt.json').read_text())
                self.assertEqual(media.get('qualification', {}).get('decision'), 'undecided')
                self.assertTrue(media['qualification']['missing_facts'])
                test_calls = [(argv, kwargs) for argv, kwargs in calls if 'test' in argv]
                self.assertEqual(len(test_calls), 3, 'fresh Save process, complementary XCTest remainder, independent Swift Testing')
                self.assertEqual(test_calls[0][0][-2:], ['--filter', save_suite])
                self.assertEqual(test_calls[1][0][-2:], ['--skip', save_suite])
                self.assertNotIn('--filter', test_calls[2][0])
                self.assertNotIn('--skip', test_calls[2][0])
                for index, (argv, kwargs) in enumerate(test_calls):
                    for option in ('--enable-testable-imports', '--no-parallel'):
                        self.assertIn(option, argv)
                    self.assertIn('--enable-xctest' if index < 2 else '--disable-xctest', argv)
                    self.assertIn('--disable-swift-testing' if index < 2 else '--enable-swift-testing', argv)
                    self.assertEqual(argv[argv.index('-c') + 1], 'release')
                    self.assertEqual(kwargs['output_cap'], 16 * 1024 * 1024)
                    self.assertIn('timeout_observer', kwargs)
                argv = test_calls[2][0]
                self.assertEqual(argv[argv.index('--event-stream-version') + 1], '0')
                for row in report['app_scheme']['commands']:
                    if row['name'] in ('product_xctest', 'product_xctest_saves', 'product_swift_testing'):
                        self.assertGreater(row['timeout_seconds'], 0)
                        self.assertLessEqual(row['timeout_seconds'], 570)
                        self.assertEqual(row['diagnostic_timeout_seconds'], 30)
                test_rows = [row for row in report['app_scheme']['commands'] if row['name'].startswith('product_')]
                self.assertEqual([row['timeout_seconds'] for row in test_rows], [570, 560, 570])
                result = report['app_scheme']['native_tests']
                self.assertEqual(result['status'], 'PASS' if code == 0 else 'FAIL')
                if code == 0:
                    self.assertEqual([row['status'] for row in result['cases']], ['PASS'] * (4 if parameterized else 3))
                    if parameterized:
                        self.assertEqual([row['case'] for row in result['cases'][2:]], [1, 2])
                    else:
                        self.assertEqual(result['cases'][2]['starts'], 1)
                        self.assertEqual(result['cases'][2]['ends'], 1)
                saves = next(case for case in result['cases'] if case['id'] == save_suite + '/testTwoSaves')
                self.assertEqual(saves['starts'], 1)
                self.assertEqual(saves['outcomes'], ['passed'])
                artifact = result['diagnostic_artifacts']['xctest']
                captured = json.loads((Path(folder) / artifact['path']).read_text())
                self.assertEqual(result['library_exits'], [code, 0])
                self.assertEqual(captured['library_exit_code'], code)
                self.assertEqual([row['exit_code'] for row in captured['invocations']], [code, 0])
                self.assertEqual([row['selection'] for row in captured['invocations']], ['saves', 'remaining'])
                self.assertEqual([gzip.decompress(base64.b64decode(row['stdout']['data'])) for row in captured['invocations']], [save_raw, raw])
                archive = result['event_archive']
                compressed = base64.b64decode(archive['data'], validate=True)
                self.assertEqual(gzip.decompress(compressed), stream)
                self.assertEqual(archive['bytes'], len(stream))
                self.assertEqual(archive['sha256'], hashlib.sha256(stream).hexdigest())
                self.assertEqual(archive['gzip_bytes'], len(compressed))
                self.assertEqual(archive['gzip_sha256'], hashlib.sha256(compressed).hexdigest())

    def test_timeout_samples_only_owned_processes_before_kill(self) -> None:
        capture, observed = {}, []
        stack = b'synthetic stalled test stack\n'
        def diagnostic(argv: list[str], env: dict, cwd: Path, deadline: float, **kwargs: object) -> tuple[int, bytes]:
            if argv[0] == '/bin/ps':
                pid = capture['driver_pid']
                return 0, f'{pid} 1 {pid} /test/PackageTests.xctest\n999999 1 1 /unrelated\n'.encode()
            pid = int(argv[1])
            os.kill(pid, 0)  # The actual stalled process must still be alive.
            observed.append(pid)
            self.assertEqual(argv[2:5], ['1', '1', '-file'])
            Path(argv[5]).write_bytes(stack)
            return 0, b'sampled\n'
        with tempfile.TemporaryDirectory() as folder:
            scratch = Path(folder)
            with patch('scripts.mac_native.app_scheme_diagnostics._command', side_effect=diagnostic):
                with self.assertRaises(CommandTimeout):
                    _command([sys.executable, '-c', 'import time; time.sleep(60)'], dict(os.environ), scratch,
                             time.monotonic() + 0.2, timeout_observer=lambda pid: sample_stalled_processes(
                                 pid, dict(os.environ), scratch, time.monotonic() + 5, capture))
            self.assertEqual(observed, [capture.get('driver_pid')])
            self.assertTrue(capture['complete'])
            self.assertEqual(gzip.decompress(base64.b64decode(capture['samples'][0]['stack']['data'])), stack)
            with self.assertRaises(ProcessLookupError):
                os.kill(capture['driver_pid'], 0)  # Reaped only after sampling.

    def test_disposable_fixture_cleans_exact_scratch_keychain_and_checks_preferences(self) -> None:
        for fails in (False, True):
            with self.subTest(create_fails=fails), tempfile.TemporaryDirectory() as folder:
                scratch = Path(folder); env = _build_environment(scratch)
                keychain = scratch / 'home/Library/Keychains/login.keychain-db'
                checks, operations = [], []
                def command(argv: list[str], *args: object, **kwargs: object) -> tuple[int, bytes]:
                    if argv[1] == '-i':
                        operation = kwargs['input_data'].split(b' ', 1)[0].decode()
                        operations.append(operation)
                        if operation == 'create-keychain':
                            keychain.write_bytes(b'synthetic')
                            return (1 if fails else 0), b''
                    elif argv[1] == 'delete-keychain':
                        self.assertEqual(argv[2], str(keychain))
                        operations.append('delete-keychain'); keychain.unlink()
                    else:
                        self.assertEqual(argv[2:], ['-d', 'user'], 'preference commands are read-only')
                        operations.append(argv[1])
                    return 0, b''
                def row(name: str, status: str, expected: object, actual: object) -> None:
                    checks.append(dict(name=name, status=status, expected=expected, actual=actual))
                with patch('scripts.mac_native.suite_supervisor._command', side_effect=command):
                    if fails:
                        with self.assertRaises(RuntimeError), ExitStack() as cleanup:
                            _prepare_keychain(cleanup, env, scratch, time.monotonic() + 30, row, checks)
                    else:
                        with ExitStack() as cleanup:
                            _prepare_keychain(cleanup, env, scratch, time.monotonic() + 30, row, checks)
                            self.assertTrue(keychain.is_file())
                self.assertFalse(keychain.exists())
                self.assertEqual(operations.count('delete-keychain'), 1)
                self.assertEqual(operations.count('list-keychains'), 2)
                self.assertEqual(operations.count('default-keychain'), 2)
                self.assertNotIn('input_data', json.dumps(checks))

    def test_source_census_includes_xctest_and_multiline_swift_testing(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            tests = Path(folder) / 'HappyRanchAppTests'; tests.mkdir()
            (tests / 'Ownership.swift').write_text('''final class Ownership: XCTestCase {
                func testCandidate() async throws {}
            }
            @Suite struct Invite {
                @Test("save", arguments: [false, true])
                func save(_ failed: Bool) async {}
            }''')
            self.assertEqual(source_inventory(Path(folder)), {
                'xctest': ['HappyRanchAppTests.Ownership/testCandidate'],
                'swift_testing': ['HappyRanchAppTests/Ownership.swift/save']})

    def test_missing_failed_skipped_or_incomplete_case_never_passes(self) -> None:
        for failure in ('missing_xctest', 'failed_xctest', 'skipped_xctest', 'duplicate_xctest',
                        'missing_swift_function', 'missing_swift_case', 'missing_swift_end', 'swift_issue',
                        'swift_skip', 'partial_stream', 'bad_schema', 'missing_run_end', 'nonzero_exit'):
            with self.subTest(failure=failure):
                raw, records, inventory = native_evidence()
                if failure == 'missing_xctest':
                    raw = b''
                elif failure in ('failed_xctest', 'skipped_xctest'):
                    raw = raw.replace(b'passed', b'failed' if failure == 'failed_xctest' else b'skipped')
                elif failure == 'duplicate_xctest':
                    raw += raw
                elif failure == 'missing_swift_function':
                    inventory['swift_testing'].append('HappyRanchAppTests/HomeInviteModelTests.swift/cancel')
                elif failure == 'missing_swift_case':
                    records = [row for row in records if row['payload']['kind'] not in ('testCaseStarted', 'testCaseEnded')]
                elif failure == 'missing_swift_end':
                    records.pop(6)
                elif failure in ('swift_issue', 'swift_skip'):
                    records.insert(4, dict(version=0, kind='event', payload=dict(
                        kind='issueRecorded' if failure == 'swift_issue' else 'testSkipped', testID=records[0]['payload']['id'])))
                elif failure == 'bad_schema':
                    records[0]['version'] = 99
                elif failure == 'missing_run_end':
                    records.pop()
                stream = native_stream(records)
                if failure == 'partial_stream':
                    stream += b'{'
                result = assess_native(raw, stream, inventory, 1 if failure == 'nonzero_exit' else 0)
                self.assertEqual(result['status'], 'FAIL')

    def test_ordinary_function_lifecycle_and_parameter_cases_are_independent(self) -> None:
        raw, records, inventory = native_evidence()
        _, ordinary, ordinary_inventory = native_evidence(parameterized=False)
        ordinary_key = ordinary[0]['payload']['id'].replace('retainsSave()', 'ordinarySave()')
        ordinary[0]['payload'].update(id=ordinary_key, name='ordinarySave()')
        for row in ordinary[1:]:
            if 'testID' in row['payload']:
                row['payload']['testID'] = ordinary_key
        inventory['swift_testing'].append(ordinary_inventory['swift_testing'][0].replace('retainsSave', 'ordinarySave'))
        records.insert(1, ordinary[0])
        records[-1:-1] = ordinary[2:-1]  # ordinary function start/end, same run
        result = assess_native(raw, native_stream(records), inventory, 0)
        self.assertEqual(result['status'], 'PASS', result['errors'])
        rows = [row for row in result['cases'] if row['id'] == ordinary_key]
        self.assertEqual(rows, [dict(library='Swift Testing', id=ordinary_key, lifecycle='function',
                                     status='PASS', starts=1, ends=1)])
        self.assertEqual([row['case'] for row in result['cases'] if 'case' in row], [1, 2])

    def test_ordinary_lifecycle_never_falls_back_to_terminal_text(self) -> None:
        for failure in ('missing_start', 'missing_end', 'duplicate_start', 'duplicate_end', 'reversed',
                        'issue', 'late_issue', 'skip', 'cancel', 'unexpected_case', 'unknown_owner',
                        'outside_run', 'bad_parameterization'):
            with self.subTest(failure=failure):
                raw, records, inventory = native_evidence(parameterized=False)
                key = records[0]['payload']['id']
                event = lambda kind: dict(version=0, kind='event', payload=dict(kind=kind, testID=key))
                if failure in ('missing_start', 'missing_end'):
                    records.pop(2 if failure == 'missing_start' else 3)
                elif failure in ('duplicate_start', 'duplicate_end'):
                    records.insert(3, event('testStarted' if failure == 'duplicate_start' else 'testEnded'))
                elif failure == 'reversed':
                    records[2], records[3] = records[3], records[2]
                elif failure in ('issue', 'late_issue', 'skip', 'cancel'):
                    kind = {'issue': 'issueRecorded', 'late_issue': 'issueRecorded',
                            'skip': 'testSkipped', 'cancel': 'testCancelled'}[failure]
                    records.insert(4 if failure == 'late_issue' else 3, event(kind))
                elif failure == 'unexpected_case':
                    records.insert(3, event('testCaseEnded'))
                elif failure == 'unknown_owner':
                    records[2]['payload']['testID'] = 'foreign'
                elif failure == 'outside_run':
                    records[1], records[2] = records[2], records[1]
                else:
                    records[0]['payload']['isParameterized'] = 'false'
                raw += b'\nTest "retainsSave" passed after 0.001 seconds.\n'
                result = assess_native(raw, native_stream(records), inventory, 0)
                self.assertEqual(result['status'], 'FAIL')
                if failure in ('issue', 'late_issue', 'skip', 'cancel'):
                    self.assertEqual(result['cases'][-1]['status'], 'FAIL')

    def test_raw_archive_preserves_failed_partial_bytes_and_refuses_overflow(self) -> None:
        raw = b'{"version":0}\n{"partial":'
        self.assertEqual(gzip.decompress(base64.b64decode(archive_events(raw)['data'])), raw)
        for value in (b'', b'x' * (16 * 1024 * 1024 + 1)):
            with self.assertRaises(ValueError):
                archive_events(value)
        with patch('scripts.mac_native.app_scheme_test_evidence.EVENT_ARCHIVE_CAP', 1):
            with self.assertRaises(ValueError):
                archive_events(raw)

    def test_results_beyond_old_16k_bound_are_retained_without_truncation(self) -> None:
        raw, records, inventory = native_evidence()
        for index in range(400):
            key = f'HappyRanchSupervisorTests.ParserTests/testAdditionalCase{index}'
            inventory['xctest'].append(key)
            raw += (f"Test Case '-[HappyRanchSupervisorTests.ParserTests testAdditionalCase{index}]' started.\n"
                    f"Test Case '-[HappyRanchSupervisorTests.ParserTests testAdditionalCase{index}]' passed (0.1 seconds).\n").encode()
        retained = terminal_results(raw.decode())
        self.assertGreater(retained['json_bytes'], 16384)
        self.assertFalse(retained['truncated'])
        self.assertEqual(len(retained['lines']), 401)
        result = assess_native(raw, native_stream(records), inventory, 0)
        self.assertEqual(result['status'], 'PASS')
        self.assertEqual(len(result['cases']), 403)


def evidence() -> tuple[list[dict], list[dict]]:
    events = [dict(event='root', path='/onboarding', root=1),
              dict(event='deep_reload', path='/onboarding', origin='happyranch-app://app', root=1)]
    for method in ('POST', 'PUT'):
        events.append(dict(event='json', method=method, bytes=20, intact=True,
                           sha256=hashlib.sha256(b'{"synthetic":"mac1"}').hexdigest()))
    events.append(dict(event='upload', fileBytes=10485760, intact=True, sha256=UPLOAD_DIGEST))
    sends = []
    for mode, count, base in (('stream', 5, 1000), ('abort', 2, 10000)):
        events.append(dict(event='native_stream_open', requestID='stream-owner' if mode == 'stream' else 'abort-owner'))
        for index in range(count):
            sent = base + index * 1000
            sends.append(dict(event='send', mode=mode, index=index, sentWallMs=sent))
            events.append(dict(event='receipt', mode=mode, index=index, sentWallMs=sent, receiptWallMs=sent + 25))
    events.extend([dict(event='abort', pageWallMs=11030),
                   dict(event='native_stop', nativeWallMs=11040, requestID='abort-owner'), dict(event='download_finish')])
    for step in ('stream', 'abort', 'download'):
        events.extend([dict(event='done', processStep=step), dict(event='process_exit', step=step, exit_code=0)])
    events.append(dict(event='stream_end', mode='stream', count=5))
    events.extend(dict(event='step', step=step, status='PASS') for step in ('stream', 'abort', 'download'))
    return events, sends


class QualificationVerdictTests(unittest.TestCase):
    def test_native_process_failure_cannot_suppress_abort_or_download(self) -> None:
        for failure in ('watchdog', 'timeout', 'output_cap', 'malformed_events', 'partial_events'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as folder:
                scratch = Path(folder)
                calls = []
                def command(argv: list[str], *args: object, **kwargs: object) -> tuple[int, bytes]:
                    calls.append(argv)
                    path = Path(argv[-3])
                    path.write_bytes(b'{"event":"startup"}\n')
                    if argv[-1] == 'stream':
                        if failure == 'timeout':
                            raise TimeoutError('synthetic-private-value')
                        if failure == 'output_cap':
                            raise RuntimeError('synthetic-private-value')
                        if failure == 'malformed_events':
                            path.write_bytes(b'invalid\n')
                        elif failure == 'partial_events':
                            path.write_bytes(b'{"event":"startup"}\n{"event":')
                        return 124, b''
                    path.write_text('{"event":"done"}\n')
                    return 0, b''
                section = {'events': []}
                with patch('scripts.mac_native.suite_app_scheme._command', side_effect=command):
                    code = qualify_steps(['product', '--qualify-app-scheme', 'assets', 'policy', '1234'], {},
                                         scratch, time.monotonic() + 150, section, scratch / 'downloads')
                self.assertEqual(code, 1)
                self.assertEqual([argv[-1] for argv in calls], ['stream', 'abort', 'download'])
                self.assertEqual(len({argv[-3] for argv in calls}), 3, 'separate JSONL files')
                self.assertTrue(all(argv[0] == 'product' for argv in calls), 'fresh product invocation per step')
                self.assertEqual([row['step'] for row in section['native_processes']], ['stream', 'abort', 'download'])
                self.assertEqual([row['processStep'] for row in section['events'] if row['event'] == 'done'], ['abort', 'download'])
                self.assertNotIn('synthetic-private-value', json.dumps(section))
        # Exercise the real subprocess boundary too: a terminated child has no
        # actor, realm or message handler that can starve either later child.
        with tempfile.TemporaryDirectory() as folder:
            scratch = Path(folder)
            script = ('import json,os,sys; from pathlib import Path; '
                      'step=sys.argv[-1]; '
                      'Path(sys.argv[-3]).write_text(json.dumps({"event":"startup","pid":os.getpid()})+"\\n"'
                      '+(json.dumps({"event":"done"})+"\\n" if step!="stream" else "")); '
                      'sys.exit(124 if step=="stream" else 0)')
            section = {'events': []}
            code = qualify_steps([sys.executable, '-c', script], {}, scratch, time.monotonic() + 10,
                                 section, scratch / 'downloads')
            self.assertEqual(code, 1)
            self.assertEqual([row['exit_code'] for row in section['native_processes']], [124, 0, 0])
            starts = [row for row in section['events'] if row['event'] == 'startup']
            self.assertEqual([row['processStep'] for row in starts], ['stream', 'abort', 'download'])
            self.assertEqual(len({row['pid'] for row in starts}), 3)

    def test_each_process_exit_and_done_are_required(self) -> None:
        for step in ('stream', 'abort', 'download'):
            for failure in ('missing_exit', 'duplicate_exit', 'nonzero_exit', 'missing_done', 'termination', 'navigation'):
                with self.subTest(step=step, failure=failure):
                    events, sends = evidence()
                    receipt = next(row for row in events if row.get('event') == 'process_exit' and row.get('step') == step)
                    if failure == 'missing_exit':
                        events.remove(receipt)
                    elif failure == 'duplicate_exit':
                        events.append(receipt.copy())
                    elif failure == 'nonzero_exit':
                        receipt['exit_code'] = 124
                    elif failure == 'missing_done':
                        events = [row for row in events if not (row.get('event') == 'done' and row.get('processStep') == step)]
                    else:
                        events.append(dict(event='content_process_terminated' if failure == 'termination' else 'navigation_failure'))
                    self.check_status(events, sends, 'FAIL')

    def test_command_retains_xctest_outcomes_and_closed_loader_diagnostics(self) -> None:
        outcomes = [f"Test Case '-[HappyRanchAppTests.AppSchemeLoadTests testCase{index}]' passed (0.001 seconds)"
                    for index in range(12)]
        page_facts = dict(bootstrap='complete', initialOrigin='app', initialTop='true', origin='app', protocol='app',
                          host='app', top='true', secure='false', readyState='complete', webkit='object',
                          handlers='object', appTransport='object', postMessage='function', crypto='object', random='function')
        diagnostic = dict(label='ready', checkpoint='initial', contextRead='valid', bind='true', readiness='ready',
                          contextResult='string', bindResult='bool', diagnosticsResult='dictionary',
                          pageFacts=', '.join(f'{key}={value}' for key, value in page_facts.items()), healthInvocations=1,
                          loaded=1, failed=0, callbacks=3)
        forged = {**diagnostic, 'label': 'synthetic-private-value', 'contextRead': 'synthetic-private-value',
                  'pageFacts': 'origin=synthetic-private-value, secret=synthetic-private-value',
                  'context': 'synthetic-private-value', 'callbacks': 'synthetic-private-value'}
        middle = '\n'.join(outcomes + ['MAC1_LOADER ' + json.dumps(row) for row in (diagnostic, forged)])
        raw = (b'warning\n' * 2000 + middle.encode() + b'\n' + b'warning\n' * 2000)
        for code in (0, 1):
            with self.subTest(code=code), tempfile.TemporaryDirectory(dir=ROOT) as folder:
                report = {}
                with patch.dict('os.environ', {'TMPDIR': folder}), patch(
                    'scripts.mac_native.suite_app_scheme._command', side_effect=[(code, raw), (1, b'')],
                ):
                    with self.assertRaisesRegex(RuntimeError, ('macos' if code == 0 else 'swift_version') + ' failed'):
                        run(report, Path(folder))
                row = json.loads(json.dumps(report))['app_scheme']['commands'][0]
                self.assertNotIn('Test Case', row['head'] + row['tail'])
                self.assertEqual(row.get('test_results', {}).get('lines'), outcomes)
                self.assertFalse(row['test_results']['truncated'])
                retained = row.get('loader_diagnostics', {})
                self.assertEqual(retained.get('matching_lines'), 2)
                self.assertFalse(retained['truncated'])
                self.assertEqual(retained['rows'][0], {**diagnostic, 'pageFacts': page_facts})
                self.assertNotIn('synthetic-private-value', json.dumps(retained))

    def test_loader_diagnostics_report_explicit_bounded_truncation(self) -> None:
        raw = (b'MAC1_LOADER {"label":"ready","checkpoint":"initial"}\n' * 2000)
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            report = {}
            with patch.dict('os.environ', {'TMPDIR': folder}), patch(
                'scripts.mac_native.suite_app_scheme._command', return_value=(1, raw),
            ):
                with self.assertRaisesRegex(RuntimeError, 'swift_version failed'):
                    run(report, Path(folder))
            retained = report['app_scheme']['commands'][0].get('loader_diagnostics', {})
            self.assertEqual(retained.get('matching_lines'), 2000)
            self.assertTrue(retained['truncated'])
            self.assertGreater(len(retained['rows']), 0)
            self.assertLessEqual(len(json.dumps(retained).encode()), 65536)

    def test_failed_command_retains_bounded_error_context_in_report(self) -> None:
        # Drive the suite's actual failure/report boundary without running Mac tools.
        middle = (b'preceding context\nExample.swift:42:7: error: missing argument\n'
                  b' 42 | changedCall()\n    | ^ missing owner\n'
                  b'error: second diagnostic\nfollowing context\n')
        for label, raw, truncated in (
            ('middle', b'build head\n' + b'unrelated warning\n' * 4000 + middle
             + b'unrelated warning\n' * 4000 + b'error: fatalError\n', False),
            ('overflow', (b'error: ' + b'x' * 1000 + b'\n') * 100, True),
            ('unicode', ('error: ' + '\u5931\u8d25' * 40000).encode(), True),
            ('no_errors', b'warning: ordinary warning\n', False),
        ):
            with self.subTest(label=label), tempfile.TemporaryDirectory(dir=ROOT) as folder:
                report = {}
                with patch.dict('os.environ', {'TMPDIR': folder}), patch(
                    'scripts.mac_native.suite_app_scheme._command', return_value=(1, raw),
                ) as command:
                    with self.assertRaisesRegex(RuntimeError, 'swift_version failed'):
                        run(report, Path(folder))
                command.assert_called_once()
                # Round-trip exactly the JSON record probe.py retains after failure.
                row = json.loads(json.dumps(report))['app_scheme']['commands'][0]
                self.assertEqual(row['exit_code'], 1)
                self.assertEqual(row['bytes'], len(raw))
                self.assertEqual(row['sha256'], hashlib.sha256(raw).hexdigest())
                self.assertEqual(row['head'], raw[:2048].decode(errors='replace'))
                self.assertEqual(row['tail'], raw[-2048:].decode(errors='replace'))
                self.assertIn('compiler_errors', row)
                if label == 'middle':
                    expected_errors = (b'Example.swift:42:7: error: missing argument\n'
                                       b'error: second diagnostic\nerror: fatalError')
                elif label == 'overflow':
                    expected_errors = (b'error: ' + b'x' * 1000 + b'\n') * 99 + b'error: ' + b'x' * 1000
                elif label == 'unicode':
                    expected_errors = ('error: ' + '\u5931\u8d25' * 40000).encode()
                else:
                    expected_errors = b''
                self.assertEqual(gzip.decompress(base64.b64decode(row['compiler_errors']['data'])), expected_errors)
                self.assertLessEqual(len(json.dumps(row['compiler_errors']).encode()), 65536)
                errors = row.get('error_context')
                self.assertIsInstance(errors, dict, 'command report must retain compiler diagnostics')
                self.assertEqual(errors['truncated'], truncated)
                self.assertLessEqual(len(json.dumps(errors).encode()), 65536)
                if label == 'middle':
                    self.assertNotIn('missing argument', row['head'] + row['tail'])
                    for line in middle.decode().splitlines():
                        self.assertIn(line, errors['text'])
                    self.assertIn('error: fatalError', errors['text'])
                    self.assertEqual(errors['matching_lines'], 3)
                    self.assertLess(errors['text'].count('unrelated warning'), 10)
                elif label in ('overflow', 'unicode'):
                    self.assertIn('error: ', errors['text'])
                    self.assertEqual(errors['matching_lines'], 100 if label == 'overflow' else 1)
                else:
                    self.assertEqual(errors['text'], '')
                    self.assertEqual(errors['matching_lines'], 0)
                self.assertEqual(report['app_scheme']['qualification']['status'], 'NOT RUN')

    def test_shipping_owner_receipt_save_admission(self) -> None:
        result = subprocess.run(
            ['node', '--experimental-transform-types', 'scripts/mac_native/app_scheme_page_probe.mjs'],
            cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def check_status(self, events: list[dict], sends: list[dict], status: str, code: int = 0) -> None:
        self.assertEqual(assess(events, sends, code, b'mac1 download\n')['status'], status)

    def test_prompt_events_and_bounded_abort_pass(self) -> None:
        self.check_status(*evidence(), 'PASS')

    def test_eof_and_each_independent_step_are_required(self) -> None:
        for failure in ('missing_eof', 'wrong_eof_count', 'duplicate_eof', 'failure_event',
                        'missing_step', 'failed_step', 'duplicate_step'):
            with self.subTest(failure=failure):
                events, sends = evidence()
                eof = next(row for row in events if row['event'] == 'stream_end')
                step = next(row for row in events if row.get('event') == 'step' and row.get('step') == 'stream')
                if failure == 'missing_eof':
                    events.remove(eof)
                elif failure == 'wrong_eof_count':
                    eof['count'] = 4
                elif failure == 'duplicate_eof':
                    events.append(eof.copy())
                elif failure == 'failure_event':
                    events.append(dict(event='failure', reason='qualification'))
                elif failure == 'missing_step':
                    events.remove(step)
                elif failure == 'failed_step':
                    step['status'] = 'FAIL'
                else:
                    events.append(step.copy())
                self.check_status(events, sends, 'FAIL')
                if failure != 'failure_event':
                    self.assertEqual(assess(events, sends, 0, b'mac1 download\n')['step_results'],
                                     {'stream': 'FAIL', 'abort': 'PASS', 'download': 'PASS'})

    def test_buffered_or_missing_receipts_never_pass(self) -> None:
        for failure in ('buffered', 'missing', 'duplicate', 'foreign_send', 'negative_latency', 'too_fast_send'):
            with self.subTest(failure=failure):
                events, sends = evidence()
                receipt = next(row for row in events if row['event'] == 'receipt')
                if failure == 'buffered':
                    receipt['receiptWallMs'] += 1000
                elif failure == 'missing':
                    events.remove(receipt)
                elif failure == 'duplicate':
                    events.append(receipt.copy())
                elif failure == 'foreign_send':
                    sends[0]['sentWallMs'] += 1
                elif failure == 'negative_latency':
                    receipt['receiptWallMs'] = receipt['sentWallMs'] - 1
                else:
                    sends[1]['sentWallMs'] = 1005
                    second = [row for row in events if row['event'] == 'receipt'][1]
                    second['sentWallMs'] = 1005; second['receiptWallMs'] = 1030
                self.check_status(events, sends, 'FAIL')

    def test_abort_missing_late_or_post_stop_bytes_fail(self) -> None:
        for failure in ('missing', 'late', 'late_bytes', 'foreign_stop'):
            with self.subTest(failure=failure):
                events, sends = evidence()
                stop = next(row for row in events if row['event'] == 'native_stop')
                if failure == 'missing':
                    events.remove(stop)
                elif failure == 'late':
                    stop['nativeWallMs'] += 1000
                elif failure == 'late_bytes':
                    events.append(dict(event='native_write', requestID='abort-owner', nativeWallMs=11050))
                else:
                    stop['requestID'] = 'unrelated-request'
                self.check_status(events, sends, 'FAIL')
                self.assertFalse(assess(events, sends, 0, b'mac1 download\n')['abort_pass'])

    def test_root_json_upload_download_and_timeout_are_required(self) -> None:
        for event in ('root', 'deep_reload', 'json', 'upload', 'download_finish', 'done'):
            with self.subTest(event=event):
                events, sends = evidence()
                events = [row for row in events if row['event'] != event]
                self.check_status(events, sends, 'FAIL')
        events, sends = evidence()
        result = assess(events, sends, 124, b'mac1 download\n')
        self.assertEqual(result['status'], 'FAIL')
        self.assertEqual(len(result['measurements']), 7)
        self.assertTrue(result['partial'])
        self.assertEqual(assess(events, sends, 0, b'wrong')['status'], 'FAIL')
        for path in ('/', '/settings'):
            with self.subTest(path=path):
                events, sends = evidence()
                next(row for row in events if row['event'] == 'deep_reload')['path'] = path
                self.assertFalse(assess(events, sends, 0, b'mac1 download\n')['deep_reload_pass'])

    def test_partial_event_file_keeps_prior_receipts(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'events.jsonl'
            path.write_bytes(b'{"event":"receipt","index":0}\n{"event":')
            self.assertEqual(read_events(path), [{'event': 'receipt', 'index': 0}])
            path.write_bytes(b'invalid\n')
            with self.assertRaises(json.JSONDecodeError):
                read_events(path)

    def test_synthetic_fixture_requires_native_credential_and_preserves_json(self) -> None:
        with synthetic_daemon() as (port, _):
            connection = http.client.HTTPConnection('127.0.0.1', port, timeout=2)
            connection.request('GET', '/api/v1/health')
            response = connection.getresponse()
            self.assertEqual(response.status, 401)
            response.read(); connection.close()
            connection = http.client.HTTPConnection('127.0.0.1', port, timeout=2)
            connection.request('PUT', '/api/v1/mac-qualification/echo', b'{"synthetic":"mac1"}',
                               {'Authorization': 'Bearer synthetic-mac1'})
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            result = json.loads(response.read())
            self.assertEqual(result['bytes'], 20)
            self.assertTrue(result['intact'])
            connection.close()


if __name__ == '__main__':
    unittest.main()
