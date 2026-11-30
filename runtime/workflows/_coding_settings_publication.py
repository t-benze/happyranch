"""Synchronous uncommitted append, owned only by the settings admission writer."""
from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime, timezone
