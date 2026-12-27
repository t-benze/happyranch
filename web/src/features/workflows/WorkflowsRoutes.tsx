/**
 * Workflows tab (THR-424 v4): list / create / view / edit founder definitions.
 * Runs and Setup are no longer sub-tabs: runs are traced on their initiating
 * task (run detail stays reachable by link) and Setup lives in Settings →
 * Organization. The old sub-tab URLs redirect.
 */
import { Navigate, useLocation, useParams } from 'react-router-dom';
import { workflowSetupDestination } from '@/lib/workflowSetupLocation';
import { ContentWrap } from '@/design-system/layouts/ContentWrap/ContentWrap';
import { WorkflowList } from './authoring/WorkflowList';
import { WorkflowDetail } from './authoring/WorkflowDetail';
import { WorkflowCreateDraftRoute, WorkflowCreateRoute, WorkflowEditRoute } from './authoring/WorkflowEditor';

const VIEWS = {
  list: WorkflowList,
  detail: WorkflowDetail,
  edit: WorkflowEditRoute,
  create: WorkflowCreateRoute,
  createDraft: WorkflowCreateDraftRoute,
} as const;

export function WorkflowsPage({ view }: { view: keyof typeof VIEWS }): JSX.Element {
  const { slug = '', definitionId = '', draftKey = '' } = useParams();
  const View = VIEWS[view];
  // Remount per org and entry so no draft or read crosses identities.
  return <ContentWrap><View key={JSON.stringify([slug, view, definitionId, draftKey])} /></ContentWrap>;
}

/** /workflows/setup[?workflow=…] → Settings → Organization (workflow setup section). */
export function WorkflowSetupRedirect(): JSX.Element {
  const { slug = '' } = useParams();
  const { search } = useLocation();
  return <Navigate replace {...workflowSetupDestination(`/orgs/${slug}/settings`, search)} />;
}

/** /workflows/runs → Workflows. Runs are followed on their initiating tasks. */
export function WorkflowRunsRedirect(): JSX.Element {
  const { slug = '' } = useParams();
  return <Navigate replace to={`/orgs/${slug}/workflows`} />;
}
