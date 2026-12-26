/** Eight org-local attribute operations; no automatic conflict replay or UI. */
import { request, type RequestOptions } from './client';
import type {
  AttributeChange, AttributeDefinitionCreateFields, AttributeDefinitionFields, AttributeDefinitionRead, AttributeDefinitionsRead,
  TaskAttributeHistoryRead, TaskAttributesRead,
} from './taskAttributeTypes';

const definitions = (slug: string) => `/orgs/${slug}/task-attributes/definitions`;
const attributes = (slug: string, taskId: string) => `/orgs/${slug}/tasks/${encodeURIComponent(taskId)}/attributes`;

type DefinitionReadOptions = Pick<RequestOptions, 'signal' | 'pinnedRead'>;

export const listDefinitions = (slug: string, params?: { include_archived?: boolean; session_id?: string }, options?: DefinitionReadOptions):
Promise<AttributeDefinitionsRead> => request(definitions(slug), { params, ...options });

export const getDefinition = (slug: string, definitionId: string, params?: { version?: number; session_id?: string }, options?: DefinitionReadOptions):
Promise<AttributeDefinitionRead> => request(`${definitions(slug)}/${encodeURIComponent(definitionId)}`, { params, ...options });

export const createDefinition = (slug: string, body: AttributeDefinitionCreateFields & { expected_version: 0 }):
Promise<AttributeDefinitionRead> => request(definitions(slug), { method: 'POST', replayOnUnauthorized: false, body });

export const updateDefinition = (slug: string, definitionId: string,
  body: Partial<AttributeDefinitionFields> & { expected_version: number }): Promise<AttributeDefinitionRead> =>
  request(`${definitions(slug)}/${encodeURIComponent(definitionId)}`, { method: 'PATCH', replayOnUnauthorized: false, body });

export const archiveDefinition = (slug: string, definitionId: string, expectedVersion: number):
Promise<AttributeDefinitionRead> => request(`${definitions(slug)}/${encodeURIComponent(definitionId)}/archive`, {
  method: 'POST', replayOnUnauthorized: false, body: { expected_version: expectedVersion },
});

export type TaskAttributeThreadProof = {
  thread_id: string;
  invocation_token: string;
  agent: string;
};

type TaskAttributeProof = string | TaskAttributeThreadProof;
const proofParams = (proof?: TaskAttributeProof) =>
  typeof proof === 'string' ? { session_id: proof } : proof ?? {};

export const getAttributes = (slug: string, taskId: string, proof?: TaskAttributeProof): Promise<TaskAttributesRead> =>
  request(attributes(slug, taskId), { params: proofParams(proof) });

export const saveAttributes = (slug: string, taskId: string, changes: AttributeChange[], proof?: TaskAttributeProof):
Promise<TaskAttributesRead> => request(attributes(slug, taskId), {
  method: 'PUT', body: { changes }, params: proofParams(proof),
});

export const getAttributeHistory = (slug: string, taskId: string, params?: { definition_id?: string } & ({ session_id?: string } | TaskAttributeThreadProof)):
Promise<TaskAttributeHistoryRead> => request(`${attributes(slug, taskId)}/history`, { params });
