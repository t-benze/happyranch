"""Explicit fixed coding release import, without coding allocation or activation."""
from __future__ import annotations

import base64
import hashlib
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from runtime.workflows.authority import WorkflowAuthorityError
from runtime.workflows.profile_coordinator import ProfileCoordinatorError


class ImportCurrent(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    state: Literal['admitted', 'unavailable']
    reason: Annotated[str, Field(pattern=r'^[A-Za-z0-9._:-]{1,128}$')] | None

    @model_validator(mode='after')
    def disposition(self) -> ImportCurrent:
        if (self.state == 'unavailable') != (self.reason is not None):
            raise ValueError('coding_release_import_receipt_invalid')
        return self
