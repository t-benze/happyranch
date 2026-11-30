"""Closed K3a commands and agent-read pins; no repository or execution grant."""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Annotated, Literal, Union
from pydantic import Field, RootModel, StrictBool, StrictInt, model_validator

from runtime.workflows.artifacts import CodeChangeDescriptor, SHA256, Token
