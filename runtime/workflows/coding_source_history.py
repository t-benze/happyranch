"""Unmounted SELECT-only retained native source identities.

Caller independently admits the COMPLETE native/J structure and owns one
coherent raw-value SQLite transaction/connection/lock throughout. These are
TODAY'S task rows and retained original result/session-start identities, never
original source admission, a claimed result, replayed J or current permission.
No transaction control, native writer, tracker reconstruction or mount occurs.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime

from runtime.workflows._read_exhaustion import check as _budget_check
from runtime.workflows.coding_authority_history import _check as _authority_check

_TASK_COLUMNS = (
    'id', 'status', 'assigned_agent', 'team', 'brief', 'task_type',
    'revision_count', 'created_at', 'updated_at', 'completed_at',
    'parent_task_id', 'final_output_summary', 'final_output_dir', 'executor_pid',
    'block_kind', 'note', 'orchestration_step_count', 'cancelled_at',
    'revisit_of_task_id', 'last_heartbeat', 'session_timeout_seconds',
    'blocked_on_job_ids', 'dispatched_from_thread_id', 'active_chain',
    'active_fanout', 'current_session_id', 'zombie_flagged_at',
)
_TASK_TYPES = (
    ('text',), ('text',), ('null', 'text'), ('text',), ('text',), ('text',),
    ('integer',), ('text',), ('text',), ('null', 'text'), ('null', 'text'),
    ('null', 'text'), ('null', 'text'), ('null', 'integer'), ('null', 'text'),
    ('null', 'text'), ('null', 'integer'), ('null', 'text'), ('null', 'text'),
    ('null', 'text'), ('null', 'integer'), ('null', 'text'), ('null', 'text'),
    ('null', 'text'), ('null', 'text'), ('null', 'text'), ('null', 'text'),
)
_RESULT_COLUMNS = (
    'id', 'task_id', 'agent', 'session_id', 'status', 'output_summary',
    'decision_json', 'confidence_score', 'learnings', 'risks_flagged',
    'duration_seconds', 'token_count', 'estimated_cost', 'output_dir',
    'created_at', 'waiting_on_job_ids', 'verdict', 'local_ci',
)
_RESULT_TYPES = (
    ('integer',), ('text',), ('text',), ('text',), ('text',), ('null', 'text'),
    ('null', 'text'), ('null', 'integer'), ('null', 'text'), ('null', 'text'),
    ('null', 'integer'), ('null', 'integer'), ('null', 'real'), ('null', 'text'),
    ('text',), ('null', 'text'), ('null', 'text'), ('null', 'text'),
)
_AUDIT_COLUMNS = ('id', 'task_id', 'agent', 'action', 'payload', 'timestamp')
_AUDIT_TYPES = (('integer',), ('text',), ('text',), ('text',), ('null', 'text'), ('text',))


    # The WHOLE original decision/command remains in this exact native row.
    # Original callback/source capture, mapping/effective roles, action claim,
    # source_rule and current-use equality belong to later independent owners.
