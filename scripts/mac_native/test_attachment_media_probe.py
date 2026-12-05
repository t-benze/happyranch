"""Portable qualification-receipt tests; no native/media execution claim."""
from __future__ import annotations

import json
import os
import plistlib
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from scripts.mac_native.attachment_media_probe import assess, fixtures, run, memory_tree, finish_memory
from scripts.mac_native import attachment_volume_probe


def evidence() -> tuple[list[dict], list[dict]]:
    events: list[dict] = []
    for codec in ('wav', 'mp3', 'h264-aac'):
        events.append({'event': 'case', 'phase': codec + ':control', 'status': 'PASS'})
    for phase in ('wav:short', 'mp3:short', 'h264-aac:short', 'wav:large-a.wav', 'wav:large-b.wav'):
        total = 160 * 1024 * 1024
        def piece(offset: int, seek: int = 0) -> list[dict]:
            fields = dict(phase=phase, offset=offset, end=offset + 65535, total=total, seek=seek)
            return [dict(fields, event='request', requestedEnd=offset + 65535),
                    dict(fields, event='slice'), dict(fields, event='served', bytes=65536)]
        events += piece(0) + piece(65536)
        for number, step, target in ((1, 'seek90', .9), (2, 'rapidPausedSeek', .8)):
            events += [dict(event='intent', phase=phase, seek=number, step=step, target=target)]
            events += piece(int(total * target), number)
            events += [dict(event='reached', phase=phase, seek=number, paused=True)]
        events += [dict(event='case', phase=phase, status='PASS', play=True, seek=.9, paused=True)]
    events += [{'event': 'stalled'}, {'event': 'stop'}, {'event': 'abandoned', 'pending': 0}, {'event': 'complete'}]
    samples = [dict(phase=phase, observed=True, rss_kib=200000, webkit_children=3, webkit_roles=['WebContent', 'GPU', 'Networking'])
               for phase in ('wav:large-a.wav', 'wav:large-b.wav') for _ in range(2)]
    return events, samples


class AttachmentMediaReceiptTests(unittest.TestCase):
    def test_case_javascript_sequences_and_late_play_settlements_keep_diagnostics(self) -> None:
        # Execute the actual embedded case body. This browser boundary double
        # proves diagnostics/order only, never native decoding or WebKit policy.
        source = (Path(__file__).resolve().parents[2] /
                  'app/mac/Sources/HappyRanchApp/AttachmentMediaQualification.swift').read_text()
        body = source.split('let result = try await view.callAsyncJavaScript(#"""', 1)[1].split('"""#', 1)[0]
        script = r'''
import assert from 'node:assert/strict';
let clock=0, mode='pass', late;
globalThis.performance={now:()=>clock};
globalThis.setTimeout=f=>{clock+=1000;queueMicrotask(f);};
const m={paused:true,seeking:false,currentTime:0,duration:10,readyState:4,networkState:1,error:null,
 pause(){this.paused=true;},load(){},canPlayType(t){return t==='video/mp4'?'maybe':'probably';},
 set src(s){this.currentTime=0;this.duration=mode==='load'?NaN:10;},
 play(){
  if(mode==='pending')return new Promise((resolve,reject)=>{late={resolve,reject};});
  if(mode==='reject')return Promise.reject(new DOMException('x'.repeat(600),'NotAllowedError'));
  if(mode==='stall')return Promise.resolve();
  // A prior timed-out promise may resolve/reject as the next source starts.
  if(late){late.reject(new DOMException('old source','AbortError'));late=undefined;}
  this.paused=false;this.currentTime=1.1;return Promise.resolve();
 }};
globalThis.document={getElementById:()=>m,visibilityState:'visible'};
globalThis.window={webkit:{messageHandlers:{mediaProbeIntent:{postMessage:async()=>true}}}};
const AsyncFunction=Object.getPrototypeOf(async function(){}).constructor;
const run=new AsyncFunction('source',BODY);
const rows=[];
for(mode of ['pass','load','reject','pending','pass','stall','pass']){
 const row=await run('synthetic');rows.push(row);
 assert.equal(row.muted,true);assert.equal(row.readyState,4);assert.equal(row.networkState,1);
 assert.deepEqual(row.canPlayType,{'audio/wav':'probably','audio/mpeg':'probably','video/mp4':'maybe',
  'video/mp4; codecs="avc1.42E01E, mp4a.40.2"':'probably'});
 if(mode==='pass'){assert.equal(row.status,'PASS');assert.equal(row.playPromise,'resolved');assert.equal(row.paused,true);assert.equal(row.errorName,'');}
 else {assert.equal(row.status,'FAIL');assert.equal(row.play,false);assert.equal(row.currentTime,0);}
 if(mode==='load'){assert.equal(row.duration,null);assert.equal(row.durationState,'NaN');assert.equal(row.stage,'load');assert.equal(row.playPromise,'not-called');}
 if(mode==='reject'){assert.equal(row.errorName,'NotAllowedError');assert.equal(row.playErrorName,'NotAllowedError');assert.equal(row.playPromise,'rejected');assert.equal(row.errorMessage.length,512);assert.equal(row.playErrorMessage.length,512);}
 if(mode==='pending'){assert.equal(row.playPromise,'pending');assert.equal(row.stage,'playPromise');assert.equal(row.errorName,'TimeoutError');}
 if(mode==='stall'){assert.equal(row.playPromise,'resolved');assert.equal(row.stage,'play');assert.equal(row.errorName,'TimeoutError');}
}
assert.equal(rows[3].playPromise,'pending','late rejection cannot rewrite the old snapshot');
console.log(JSON.stringify(rows));
'''.replace('BODY', json.dumps(body))
        result = subprocess.run(['node', '--input-type=module', '-e', script], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        self.assertEqual(len(json.loads(result.stdout)), 7)

    def test_control_playback_failures_are_host_or_harness_results_with_diagnostics(self) -> None:
        # Run-2 shapes plus the formerly missing distinction: policy rejection,
        # pending promise, and a resolved promise with a clock that never moves.
        for stage, promise, name in (('load', 'not-called', 'TimeoutError'),
                                     ('playPromise', 'rejected', 'NotAllowedError'),
                                     ('playPromise', 'pending', 'TimeoutError'),
                                     ('play', 'resolved', 'TimeoutError')):
            with self.subTest(stage=stage, promise=promise):
                events, samples = evidence()
                details = dict(stage=stage, play=False, playPromise=promise, errorName=name,
                    errorMessage='synthetic bounded cause', playErrorName=name if promise == 'rejected' else '',
                    playErrorMessage='synthetic policy' if promise == 'rejected' else '',
                    readyState=1, networkState=2, currentTime=0, duration=None if stage == 'load' else 10,
                    durationState='NaN' if stage == 'load' else '10', mediaError=0,
                    canPlayType={'audio/wav': 'probably', 'audio/mpeg': 'maybe', 'video/mp4': ''})
                for row in events:
                    if row.get('phase', '').endswith(':control'):
                        row.update(status='FAIL', **details)
                result = assess(events, samples, 0)
                self.assertEqual(result['status'], 'INCONCLUSIVE')
                self.assertEqual(result.get('result'), 'HOST_OR_HARNESS_CANNOT_PLAY_MEDIA')
                self.assertEqual(result['decision'], 'undecided')
                self.assertEqual(result['qualified_negatives'], [])
                self.assertEqual(result['control_diagnostics']['wav'], dict(status='FAIL', **details))

    def test_classifier_keeps_missing_controls_and_qualified_negatives_distinct(self) -> None:
        events, samples = evidence()
        self.assertEqual(assess(events, samples, 0).get('result'), 'SCHEME_QUALIFIED')
        missing = [row for row in events if row.get('phase') != 'wav:control']
        self.assertEqual(assess(missing, samples, 0).get('result'), 'MISSING_FACTS')
        # This control played successfully but failed seeking; it does not prove
        # this host cannot play, and it still cannot qualify the sliced codec.
        for row in events:
            if row.get('phase') == 'wav:control':
                row.update(status='FAIL', play=True, stage='seek90')
        self.assertEqual(assess(events, samples, 0).get('result'), 'MISSING_FACTS')
        for row in events:
            if row.get('phase') == 'wav:control':
                row.update(status='PASS')
            if row.get('phase') == 'wav:short' and row.get('event') == 'case':
                row.update(status='FAIL', stage='play', play=False, playPromise='resolved',
                           errorName='TimeoutError', errorMessage='clock stalled', currentTime=0)
        result = assess(events, samples, 0)
        self.assertEqual(result.get('result'), 'WKWEBVIEW_QUALIFIED_NEGATIVE')
        self.assertEqual(result['decision'], 'AVPlayer with AVAssetResourceLoaderDelegate')
        self.assertEqual(result['cases']['wav:short']['diagnostics']['playPromise'], 'resolved')
        # A different failed codec control cannot erase an observed WAV negative.
        for row in events:
            if row.get('phase') == 'mp3:control':
                row.update(status='FAIL', play=False, stage='load')
        self.assertEqual(assess(events, samples, 0).get('result'), 'WKWEBVIEW_QUALIFIED_NEGATIVE')

    def test_policy_or_hidden_window_is_not_a_scheme_negative_after_good_control(self) -> None:
        for phase, detail in ((phase, detail) for phase in ('wav:short', 'wav:control') for detail in (
                {'playPromise': 'rejected', 'playErrorName': 'NotAllowedError'},
                {'visibilityState': 'hidden'}, {'windowVisible': False}, {'windowOcclusionVisible': False})):
            with self.subTest(phase=phase, detail=detail):
                events, samples = evidence()
                for row in events:
                    if row.get('event') == 'case' and row.get('phase') == phase:
                        row.update(status='FAIL', stage='play', play=False, **detail)
                result = assess(events, samples, 0)
                self.assertEqual(result['status'], 'INCONCLUSIVE')
                self.assertEqual(result.get('result'), 'HOST_OR_HARNESS_CANNOT_PLAY_MEDIA')
                self.assertEqual(result['decision'], 'undecided')
                self.assertEqual(result['qualified_negatives'], [])
                self.assertIn('wav:codec control' if phase.endswith(':control')
                              else phase + ':playback policy or visibility', result['missing_facts'])

    def test_missing_controls_pause_continuation_or_memory_cannot_select_scheme(self) -> None:
        events, samples = evidence()
        self.assertEqual(assess(events, samples, 0)['decision'], 'bounded scheme')
        for fault in ('control', 'pause', 'continuation', 'growth', 'webkit', 'timeout', 'complete', 'abandon'):
            changed = [dict(row) for row in events]
            memory = [dict(row) for row in samples]
            if fault == 'control':
                changed = [row for row in changed if row.get('phase') != 'mp3:control']
            elif fault == 'pause':
                for row in changed:
                    if row.get('event') == 'case' and row.get('phase') == 'wav:large-b.wav':
                        row['paused'] = False
            elif fault == 'continuation':
                changed = [row for row in changed if not (row.get('event') == 'slice' and row.get('offset') == 65536)]
            elif fault == 'growth':
                for row in memory:
                    if row['phase'] == 'wav:large-b.wav':
                        row['rss_kib'] += 100000
            elif fault == 'webkit':
                for row in memory:
                    row['webkit_children'] = 0
            elif fault == 'complete':
                changed = [row for row in changed if row.get('event') != 'complete']
            elif fault == 'abandon':
                changed = [row for row in changed if row.get('event') != 'stop']
            with self.subTest(fault=fault):
                result = assess(changed, memory, None if fault == 'timeout' else 0)
                self.assertNotEqual(result['status'], 'PASS')
                self.assertEqual(result['decision'], 'AVPlayer with AVAssetResourceLoaderDelegate' if result['status'] == 'FAIL' else 'undecided')
                if result['status'] == 'INCONCLUSIVE':
                    self.assertTrue(result['missing_facts'])

    def test_failed_codec_control_is_inconclusive_about_slices(self) -> None:
        events, samples = evidence()
        for row in events:
            if row.get('phase') == 'wav:control' or row.get('phase') == 'wav:large-a.wav' and row.get('event') == 'case':
                row['status'] = 'FAIL'
        self.assertEqual(assess(events, samples, 0)['status'], 'INCONCLUSIVE')
        for row in events:
            if row.get('phase') == 'wav:control':
                row['status'] = 'PASS'
        self.assertEqual(assess(events, samples, 0)['status'], 'FAIL')

    def test_sequential_scan_to_90_percent_is_a_qualified_negative(self) -> None:
        events, samples = evidence()
        phase = 'wav:large-b.wav'
        start = next(i for i, row in enumerate(events) if row.get('phase') == phase and row.get('event') == 'intent')
        end = next(i for i in range(start + 1, len(events)) if events[i].get('event') == 'reached')
        total = 160 * 1024 * 1024
        scan = []
        for offset in range(131072, int(total * .9) + 1, 2 * 1024 * 1024):
            fields = dict(phase=phase, offset=offset, end=min(offset + 2 * 1024 * 1024 - 1, total - 1), total=total, seek=1)
            scan += [dict(fields, event='request', requestedEnd=fields['end']), dict(fields, event='slice'),
                     dict(fields, event='served', bytes=fields['end'] - offset + 1)]
        events[start + 1:end] = scan
        result = assess(events, samples, 0)
        self.assertEqual(result['status'], 'FAIL')
        self.assertEqual(result['decision'], 'AVPlayer with AVAssetResourceLoaderDelegate')
        self.assertGreater(result['cases'][phase]['seeks'][0]['requested_bytes_before_target'], 8 * 1024 * 1024)

    def test_buffered_small_mp3_proves_playback_without_false_negative(self) -> None:
        events, samples = evidence()
        phase = 'mp3:short'
        events = [row for row in events if row.get('phase') != phase or row.get('event') not in ('request', 'slice', 'served')]
        total = 3416064
        pieces = []
        for offset in range(0, total, 2 * 1024 * 1024):
            fields = dict(phase=phase, offset=offset, end=min(offset + 2 * 1024 * 1024 - 1, total - 1), total=total, seek=0)
            pieces += [dict(fields, event='request', requestedEnd=fields['end']), dict(fields, event='slice'),
                       dict(fields, event='served', bytes=fields['end'] - offset + 1)]
        at = next(i for i, row in enumerate(events) if row.get('phase') == phase)
        events[at:at] = pieces
        result = assess(events, samples, 0)
        self.assertEqual(result['status'], 'PASS') # large WAVs independently prove uncached seeking
        self.assertEqual(result['cases'][phase]['seeks'][0]['status'], 'INCONCLUSIVE')
        self.assertTrue(result['cases'][phase]['play_seek_pause'])

    def test_rapid_seek_cannot_supply_first_seek_evidence(self) -> None:
        events, samples = evidence()
        phase = 'wav:large-b.wav'
        events = [row for row in events if not (row.get('phase') == phase and row.get('seek') == 1
                  and row.get('event') in ('request', 'slice', 'served'))]
        result = assess(events, samples, 0)
        self.assertEqual(result['status'], 'INCONCLUSIVE')
        self.assertEqual(result['decision'], 'undecided')
        self.assertIn(phase + ':seek90 uncached seek', result['missing_facts'])
        # A seek timeout without its own uncached request is still missing
        # observation, even when the decoder's earlier playback succeeded.
        for row in events:
            if row.get('phase') == phase and row.get('event') == 'case':
                row.update(status='FAIL', stage='seek90', play=True)
        result = assess(events, samples, 0)
        self.assertEqual(result['status'], 'INCONCLUSIVE')
        self.assertEqual(result['decision'], 'undecided')

    def test_xpc_attribution_requires_own_new_pids_and_verified_exit(self) -> None:
        def process(pid: int, name: str, parent: int = 1) -> dict:
            return dict(pid=pid, parent=parent, uid=os.getuid(), rss_kib=100, start='synthetic start', name=name)
        rows = {10: process(10, 'probe'), 20: process(20, 'com.apple.WebKit.WebContent'),
                21: process(21, 'com.apple.WebKit.GPU'), 22: process(22, 'com.apple.WebKit.Networking'),
                23: process(23, 'com.apple.WebKit.WebContent')}
        reported = dict(WebContent=20, GPU=21, Networking=22)
        with patch('scripts.mac_native.attachment_media_probe.process_snapshot', return_value=rows):
            sample = memory_tree(10, reported, {})
            self.assertEqual([row['pid'] for row in sample['webkit_candidates']], [20, 21, 22])
            self.assertEqual(sample['webkit_children'], 0, 'must wait for teardown cross-check')
            finish_memory([sample], rows)
            self.assertEqual(sample['webkit_children'], 0, 'surviving XPC is unqualified')
            finish_memory([sample], {})
            self.assertEqual(sample['rss_kib'], 400)
            self.assertEqual(sample['webkit_children'], 3)
            self.assertEqual(sample['webkit_roles'], ['WebContent', 'GPU', 'Networking'])
            self.assertEqual(memory_tree(10, reported, rows)['webkit_candidates'], [], 'pre-existing PIDs never count')
            self.assertEqual(memory_tree(10, {}, {})['webkit_candidates'], [], 'missing SPI is not observed')
            self.assertEqual(memory_tree(10, reported, None)['webkit_candidates'], [], 'unknown baseline never qualifies')
            # Raw candidates survive reassessment; an unrelated same-user XPC
            # is never included just because it appeared during the run.
            self.assertNotIn(23, [row['pid'] for row in sample['webkit_candidates']])

    def test_generated_fixtures_have_real_lengths_and_no_external_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'media'
            fixtures(root)
            self.assertEqual((root / 'large-b.wav').stat().st_size, 160 * 1024 * 1024)
            self.assertEqual((root / 'large-a.wav').stat().st_size, 16 * 1024 * 1024)
            with (root / 'small.wav').open('rb') as stream:
                self.assertEqual(stream.read(4), b'RIFF')
                stream.seek(44)
                self.assertEqual(stream.read(65536), bytes(65536))
            with (root / 'silence.mp3').open('rb') as stream:
                self.assertEqual(stream.read(4), bytes.fromhex('fffb9000'))
            self.assertEqual((root / 'silence.mp3').stat().st_size, 417 * 8192)

    def test_receipt_keeps_native_events_when_sampling_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rows = [{"event": "phase", "phase": "wav:large-a.wav"}]
            (root / 'attachment-media.jsonl').write_text(json.dumps(rows[0]) + '\n')
            child = MagicMock()
            child.__enter__.return_value = child
            child.poll.side_effect = [None, 0, 0]
            child.pid = 12345
            child.returncode = 0
            with patch('scripts.mac_native.attachment_media_probe.process_snapshot', return_value={}), patch('scripts.mac_native.attachment_media_probe.subprocess.Popen', return_value=child), patch(
                'scripts.mac_native.attachment_media_probe.memory_tree', side_effect=OSError('synthetic sampling failure')
            ):
                result = run(root / 'product', {}, root, root, time.monotonic() + 10)
            receipt = json.loads((root / 'attachment-media-receipt.json').read_text())
            self.assertEqual(receipt['events'], rows)
            self.assertEqual(result['status'], 'INCONCLUSIVE')
            self.assertFalse(result['qualification']['complete'])


class AttachmentVolumeFixtureTests(unittest.TestCase):
    def test_owned_images_detach_after_success_attach_failure_and_workload_failure(self) -> None:
        for fault in ('none', 'create', 'attach', 'info', 'workload', 'detach', 'timeout', 'plist'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                image = root / 'attachment-full-volume/disk.dmg'
                attached = False
                calls = []
                def hdiutil(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess:
                    nonlocal attached
                    arguments = argv[1:]
                    calls.append(arguments[0])
                    output = b''
                    if arguments[0] == 'create':
                        image.write_bytes(b'synthetic image')
                        self.assertEqual(arguments[arguments.index('-type') + 1], 'UDIF')
                        self.assertEqual(arguments[arguments.index('-layout') + 1], 'NONE')
                    elif arguments[0] == 'attach':
                        attached = True  # even a nonzero/timeout may have attached
                    elif arguments[0] == 'info':
                        output = plistlib.dumps([] if fault == 'plist' else {'images': [{'image-path': str(image), 'system-entities': [{'dev-entry': '/dev/disk999'}]}] if attached else []})
                    elif arguments[0] == 'detach' and fault != 'detach':
                        attached = False
                    if fault == 'timeout' and arguments[0] == 'attach':
                        raise subprocess.TimeoutExpired(argv, 30, stderr=b'synthetic timeout detail')
                    code = 7 if arguments[0] == fault else 0
                    return subprocess.CompletedProcess(argv, code, output, b'synthetic failure detail' + b'x' * 9000 if code else b'')
                receipt = {}
                with patch.object(attachment_volume_probe.subprocess, 'run', side_effect=hdiutil), patch.object(
                    attachment_volume_probe.os.path, 'ismount', side_effect=lambda _: attached
                ):
                    try:
                        with attachment_volume_probe.volume(root, 'attachment-full-volume', 'HFS+', '32m', receipt):
                            if fault == 'workload':
                                raise RuntimeError('synthetic native failure')
                    except (AttributeError, ValueError, RuntimeError, subprocess.TimeoutExpired):
                        self.assertNotEqual(fault, 'none')
                if fault not in ('create', 'info', 'plist'):
                    self.assertIn('detach', calls)
                uncertain = fault in ('detach', 'info', 'plist')
                self.assertEqual(image.exists(), uncertain)
                self.assertEqual(attached, uncertain)
                self.assertEqual(receipt['cleanup'], 'uncertain; image and scratch preserved' if uncertain else 'detached and image deleted')
                self.assertEqual((root / 'attachment-cleanup-uncertain').exists(), uncertain)
                self.assertIn('commands', receipt)
                commands = receipt['commands']
                self.assertEqual([row['subcommand'] for row in commands], calls)
                for row in commands:
                    self.assertIn('exit_code', row)
                    self.assertLessEqual(len(row['stderr'].encode()), 4096)
                if fault in ('create', 'attach', 'info', 'detach', 'timeout'):
                    failed = next(row for row in commands if row.get('error') or row['exit_code'])
                    self.assertEqual(failed['subcommand'], 'attach' if fault == 'timeout' else fault)
                    self.assertEqual(failed['exit_code'], None if fault == 'timeout' else 7)
                    self.assertIn('synthetic', failed['stderr'])
