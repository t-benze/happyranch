"""Canonical K3a agent-read records, independent of document/custody encodings."""
from __future__ import annotations

import base64


def encode_row(row: dict) -> dict:
    # SQL BLOB and TEXT remain distinct, including empty values.
    return {k: {'sql_blob_base64': base64.b64encode(v).decode('ascii')}
            if type(v) is bytes else v for k, v in row.items()}
