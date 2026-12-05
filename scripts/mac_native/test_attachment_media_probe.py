"""Portable qualification-receipt tests; no native/media execution claim."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from scripts.mac_native.attachment_media_probe import assess, fixtures, run


def evidence() -> tuple[list[dict], list[dict]]:
    events: list[dict] = []
    for codec in ('wav', 'mp3', 'h264-aac'):
        events.append({'event': 'case', 'phase': codec + ':control', 'status': 'PASS'})
    for phase in ('wav:short', 'mp3:short', 'h264-aac:short', 'wav:large-a.wav', 'wav:large-b.wav'):
        total = 160 * 1024 * 1024
        events.extend([{'event': 'slice', 'phase': phase, 'offset': 0, 'end': 65535, 'total': total},
                       {'event': 'slice', 'phase': phase, 'offset': 65536, 'end': 131071, 'total': total},
                       {'event': 'intent', 'phase': phase, 'step': 'seek90'},
                       {'event': 'slice', 'phase': phase, 'offset': int(total * .9), 'end': int(total * .9) + 65535, 'total': total},
                       {'event': 'case', 'phase': phase, 'status': 'PASS', 'play': True, 'seek': .9, 'paused': True}])
    events += [{'event': 'stalled'}, {'event': 'stop'}, {'event': 'abandoned', 'pending': 0}, {'event': 'complete'}]
    samples = [dict(phase=phase, observed=True, rss_kib=200000, webkit_children=2)
               for phase in ('wav:large-a.wav', 'wav:large-b.wav') for _ in range(2)]
    return events, samples


class AttachmentMediaReceiptTests(unittest.TestCase):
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
                self.assertEqual(result['decision'], 'AVPlayer with AVAssetResourceLoaderDelegate')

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
            child.poll.return_value = None
            child.pid = 12345
            with patch('scripts.mac_native.attachment_media_probe.subprocess.Popen', return_value=child), patch(
                'scripts.mac_native.attachment_media_probe.memory_tree', side_effect=OSError('synthetic sampling failure')
            ):
                result = run(root / 'product', {}, root, root, time.monotonic() + 10)
            receipt = json.loads((root / 'attachment-media-receipt.json').read_text())
            self.assertEqual(receipt['events'], rows)
            self.assertEqual(result['status'], 'INCONCLUSIVE')
            self.assertFalse(result['qualification']['complete'])
