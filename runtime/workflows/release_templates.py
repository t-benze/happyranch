"""Disabled release catalog: fixed package bytes, no workflow store or effects."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
from importlib import resources
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
