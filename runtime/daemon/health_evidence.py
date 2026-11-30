"""Opaque read cursors for retained Health evidence (no exact list totals)."""
from __future__ import annotations

import base64
import binascii
import json

from fastapi import HTTPException

from runtime.daemon.metrics import _BOOT_ID

PAGE_SIZE = 50


def encode_cursor(value: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(value, separators=(',', ':')).encode()).decode()


def decode_cursor(value: str) -> dict:
    try:
        if len(value) > 2048:
            raise ValueError('oversized cursor')
        result = json.loads(base64.b64decode(value, altchars=b'-_', validate=True))
        if not isinstance(result, dict):
            raise ValueError('invalid cursor')
        return result
    except (ValueError, TypeError, binascii.Error):
        raise HTTPException(422, 'invalid evidence cursor') from None


def receipt_page(receipts: dict, cursor: str | None = None, *, boot_id: str = _BOOT_ID) -> dict:
    total = receipts['published_total']
    recent = receipts.get('recent', [])
    oldest = total - len(recent) + 1
    pinned = decode_cursor(cursor) if cursor else {
        'kind': 'receipts', 'boot_id': boot_id, 'cutoff': total, 'before': total + 1,
        'oldest': oldest, 'observed_at': receipts.get('observed_at')}
    if (pinned.get('kind') != 'receipts' or
            any(type(pinned.get(key)) is not int for key in ('cutoff', 'before', 'oldest'))):
        raise HTTPException(422, 'invalid receipt cursor')
    if (pinned.get('boot_id') != boot_id or pinned['cutoff'] > total
            or pinned['oldest'] < oldest or not 1 <= pinned['before'] <= pinned['cutoff'] + 1):
        raise HTTPException(409, 'receipt cursor expired; restart the retained window')
    selected = [(total - index, item) for index, item in enumerate(recent)
                if total - index <= pinned['cutoff'] and total - index < pinned['before']]
    more = len(selected) > PAGE_SIZE
    following = dict(pinned, before=selected[PAGE_SIZE - 1][0]) if more else None
    return {'items': [item for _, item in selected[:PAGE_SIZE]],
            'more_results_available': more,
            'next_cursor': encode_cursor(following) if following else None,
            'observed_at': pinned.get('observed_at'), 'coverage': 'retained receipt window only'}


def first_receipt_page(host: dict, boot_id: str) -> None:
    receipts = host['receipts']
    page = receipt_page(receipts, boot_id=boot_id)
    receipts['recent'] = page['items']
    receipts['more_results_available'] = (page['more_results_available']
        if 'host_receipts' in host.get('source_observations', {}) else None)
    receipts['next_cursor'] = page['next_cursor']
