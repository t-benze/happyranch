"""SELECT-only saved coding release with distinct human and system origins.

Callers own the admitted schema and coherent snapshot. No package observation,
current authority or initializer belongs in these history readers.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal
