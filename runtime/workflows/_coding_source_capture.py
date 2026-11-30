"""Private lossless fixed source-capture decoding; no writer or permission API."""
from __future__ import annotations

import base64
import math
import re
import struct
from dataclasses import dataclass
from datetime import datetime, timedelta

from runtime.workflows._read_exhaustion import check as _budget_check
