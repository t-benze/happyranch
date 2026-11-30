"""Closed agent-read role records; parsing never confers repository authority."""
from __future__ import annotations

import base64
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from runtime.workflows.artifacts import CodeChangeDescriptor, SHA256, Token
from runtime.workflows.repository_artifacts import Component, RepositoryAuthority, RepositoryId, RepositoryIssuer
