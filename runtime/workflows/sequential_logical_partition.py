"""Text-key interval custody for the report-only pending audit."""
from __future__ import annotations

from copy import deepcopy


def _text_middle(lower: str, upper: str | None) -> str | None:
    if upper is None:
        return lower + chr(127)
    common = 0
    while common < min(len(lower), len(upper)) and lower[common] == upper[common]:
        common += 1
    if common == len(lower):
        if common == len(upper):
            return None
        candidate = lower + chr(ord(upper[common]) // 2)
    else:
        lo, hi = ord(lower[common]), ord(upper[common])
        candidate = (lower[:common] + chr((lo + hi) // 2) if hi - lo > 1
                     else lower + chr(127))
    # SQLite TEXT binding cannot encode surrogate code points.
    candidate = ''.join(chr(0xe000) if 0xd800 <= ord(c) <= 0xdfff else c for c in candidate)
    return candidate if lower < candidate < upper else None


def split_pending(job: dict) -> list[dict]:
    """Two disjoint (after,end] children whose union is exactly the parent.

    None is an open upper endpoint, never a guessed maximum damaged key.
    Adjacent/unrepresentable bounds keep the whole obligation unchanged.
    """
    lower, upper = job['after'], job['end']
    first = _text_middle(lower[0], upper[0] if upper is not None else None)
    middle = ([first, ''] if first is not None else
              [lower[0], _text_middle(lower[1], upper[1] if upper is not None and upper[0] == lower[0] else None)])
    if middle[1] is None or not tuple(lower) < tuple(middle) or (upper is not None and not tuple(middle) < tuple(upper)):
        return [deepcopy(job)]
    return [dict(job, end=middle, high=middle), dict(job, after=middle)]


def pending_gap(position: dict, retries: list[dict]) -> tuple[dict | None, dict]:
    """Resweep outside queued intervals; only durably recorded bounds may skip."""
    after = position['after']
    intervals = sorted((entry for entry in retries if entry['domain'] == 'pending'
                        and entry['job'].get('partition')), key=lambda entry: tuple(entry['job']['after']))
    for entry in intervals:
        job = entry['job']
        if tuple(after) < tuple(job['after']):
            return dict(kind='pending', partition=True, gap=True, after=after,
                        end=job['after'], high=job['after']), position
        if job['end'] is None or tuple(after) < tuple(job['end']):
            if not entry['recorded']:
                return None, position
            return None, dict(after=job['end'] or ['', ''], high=None)
    return dict(kind='pending', partition=True, gap=True, after=after, end=None, high=None), position
