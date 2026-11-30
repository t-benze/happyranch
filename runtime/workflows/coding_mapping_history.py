"""SELECT-only version-aware mapping/original native admission closure.

Caller admits the complete native/J schema and owns one coherent SQLite read
transaction/connection/lock with raw native values for the entire call. This
reader establishes saved grammar, original operation/generation prefix and
historical admission/publication/native containment and, for custody records
only, original setup closure. Agent-read role records never inherit custody. No current default,
grant, task/SID/policy/source-rule/capability/J graph authenticity is asserted.
No current pointer, roster, cache, filesystem, objects or network is read.
"""
from __future__ import annotations

import base64
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from runtime.workflows._read_exhaustion import check as _budget_check
