"""Closed human settings grammars; parsing conveys no publication authority."""
from __future__ import annotations

import base64
import re

from typing import Annotated, Literal

from pydantic import Field, model_validator

from runtime.workflows._read_exhaustion import check as _budget_check

from runtime.workflows.repository_artifacts import Component, RepositoryAuthority, RepositoryId
from runtime.workflows.artifacts import SHA256, Token
