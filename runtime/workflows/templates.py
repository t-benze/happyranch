"""Immutable U1B workflow-template authoring and version publication.

This service is deliberately inert: it validates one closed pure-data
versioned document-review definition and stores canonical bytes.  It does not activate
templates, create workflow instances/tasks, dispatch work, or emit effects.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

from runtime.infrastructure.database import Database
