"""Closed agent-read role records; parsing never confers repository authority."""
from __future__ import annotations

import base64
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from runtime.workflows.artifacts import CodeChangeDescriptor, SHA256, Token
from runtime.workflows.coding_saved_records import ROLES, _check, _roles
from runtime.workflows.repository_artifacts import Component, RepositoryAuthority, RepositoryId, RepositoryIssuer


class Closed(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class AgentBinding(Closed):
    principal: Token
    team: Component


class Roles(Closed):
    implementer: AgentBinding
    code_reviewer: AgentBinding
    qa_engineer: AgentBinding
    agent_manager: AgentBinding


class Replacements(Closed):
    implementer: list[AgentBinding] = Field(max_length=16)
    code_reviewer: list[AgentBinding] = Field(max_length=16)
    qa_engineer: list[AgentBinding] = Field(max_length=16)
    agent_manager: list[AgentBinding] = Field(max_length=16)


class Release(Closed):
    identity: Literal['release/happyranch/coding']
    version: Annotated[int, Field(ge=1, le=1)]
    definition_digest: Literal['6ee02be98738d3c95fe584b165abe07d0dbef66e510133c117ee0d62c953cad8']


class RepositoryReference(Closed):
    repository_id: RepositoryId
    repo_key: Component
    origin_digest: SHA256
    object_format: Literal['sha1', 'sha256']


class RoleMapping(Closed):
    release: Release
    roles: Roles
    eligible_replacements: Replacements
    repository_references: list[RepositoryReference] = Field(min_length=1, max_length=8)
    authority: RepositoryAuthority

    @model_validator(mode='after')
    def independent(self) -> RoleMapping:
        _roles(self.roles.model_dump(), self.eligible_replacements.model_dump())
        # Every replacement remains a possible single-slot independent binding.
        for role in ROLES:
            others = {getattr(self.roles, key).principal for key in ROLES if key != role}
            for candidate in getattr(self.eligible_replacements, role):
                _check(candidate.principal not in others)
        ids = [item.repository_id for item in self.repository_references]
        _check(len(ids) == len(set(ids)))
        return self


class MappingPin(Closed):
    id: Token
    generation: Annotated[int, Field(ge=1, le=9223372036854775807)]
    digest: SHA256
