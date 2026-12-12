BEGIN TRANSACTION;
CREATE TABLE audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                agent TEXT NOT NULL,
                action TEXT NOT NULL,
                payload TEXT,
                timestamp TEXT NOT NULL
            );
INSERT INTO "audit_log" VALUES(1,'config:reviewer_agents','orchestrator','org_config_write','{"section": "reviewer_agents", "tiers": ["value"], "before": {}, "after": {"value": []}}','2026-12-12T07:09:10.238471+00:00');
INSERT INTO "audit_log" VALUES(2,'config:reviewer_agents_policy','orchestrator','org_config_write','{"section": "reviewer_agents_policy", "tiers": ["version"], "before": {}, "after": {"version": 2}}','2026-12-12T07:09:10.238471+00:00');
INSERT INTO "audit_log" VALUES(3,'config:dreaming','founder','org_config_write','{"section": "dreaming", "tiers": ["dreaming"], "before": {}, "after": {}}','2026-12-12T07:09:11.294330+00:00');
INSERT INTO "audit_log" VALUES(4,'config:threads','founder','org_config_write','{"section": "threads", "tiers": ["threads"], "before": {}, "after": {}}','2026-12-12T07:09:11.295392+00:00');
INSERT INTO "audit_log" VALUES(5,'config:session_timeout_seconds','founder','org_config_write','{"section": "session_timeout_seconds", "tiers": ["session_timeout_seconds"], "before": {}, "after": {}}','2026-12-12T07:09:11.295972+00:00');
INSERT INTO "audit_log" VALUES(6,'config:working_hours','founder','org_config_write','{"section": "working_hours", "tiers": ["working_hours"], "before": {}, "after": {}}','2026-12-12T07:09:11.296508+00:00');
INSERT INTO "audit_log" VALUES(7,'config:team-move-writer:f7a23e689e7c4137894cc38253fc3b74','native_writer','team_move_native_writer','{"version": 1, "org_slug": "scratch", "writer_id": "f7a23e689e7c4137894cc38253fc3b74", "publisher": "identity_names_load", "agents": [], "teams": [], "state": "active"}','2026-12-12T07:09:11.428925+00:00');
INSERT INTO "audit_log" VALUES(8,'config:team-move-writer:f7a23e689e7c4137894cc38253fc3b74','native_writer','team_move_native_writer','{"version": 1, "org_slug": "scratch", "writer_id": "f7a23e689e7c4137894cc38253fc3b74", "publisher": "identity_names_load", "agents": [], "teams": [], "state": "settled"}','2026-12-12T07:09:11.593784+00:00');
INSERT INTO "audit_log" VALUES(9,'s3-source','manager','task_created','{"model_override": "gpt-5-initiator", "reasoning_effort_override": "low", "override_source": "manager"}','2026-12-12T07:09:11.807120+00:00');
CREATE TABLE authority_audit (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_id TEXT NOT NULL REFERENCES authority_candidates(id),
                event_type   TEXT NOT NULL
                    CHECK (event_type IN
                        ('candidate_claimed','candidate_claim_lost',
                         'evaluation_recorded','candidate_consumed')),
                payload_json TEXT,
                created_at   TEXT NOT NULL
            );
CREATE TABLE authority_candidate_policy_pins (
                candidate_id TEXT PRIMARY KEY REFERENCES authority_candidates(id) ON DELETE RESTRICT,
                release_id TEXT NOT NULL REFERENCES authority_policy_releases(id) ON DELETE RESTRICT,
                activation_id TEXT NOT NULL REFERENCES authority_policy_activations(id) ON DELETE RESTRICT,
                activation_epoch INTEGER NOT NULL CHECK(activation_epoch > 0),
                provider_id TEXT NOT NULL,
                executor_kind TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
CREATE TABLE authority_candidates (
                id                       TEXT PRIMARY KEY,
                claim_key                TEXT NOT NULL UNIQUE,
                root_task_id             TEXT NOT NULL,
                team                     TEXT NOT NULL,
                manager_agent            TEXT NOT NULL,
                manager_session_id       TEXT NOT NULL,
                causal_event_id          TEXT NOT NULL,
                causal_event_digest      TEXT NOT NULL,
                causal_result_id         TEXT,
                policy_id                TEXT NOT NULL,
                policy_version           TEXT NOT NULL,
                policy_digest            TEXT NOT NULL,
                prompt_id                TEXT NOT NULL,
                prompt_version           TEXT NOT NULL,
                prompt_digest            TEXT NOT NULL,
                model_id                 TEXT NOT NULL,
                model_version            TEXT NOT NULL,
                model_digest             TEXT NOT NULL,
                snapshot_digest          TEXT NOT NULL,
                snapshot_retention_class TEXT NOT NULL DEFAULT 'digest_only'
                    CHECK (snapshot_retention_class IN ('digest_only','shadow','indefinite')),
                snapshot_redaction_class TEXT NOT NULL DEFAULT 'redacted'
                    CHECK (snapshot_redaction_class IN ('none','redacted')),
                fence_results_json       TEXT,
                disposition              TEXT
                    CHECK (disposition IS NULL OR disposition IN
                        ('continue_same_root','escalate','not_applicable','evaluator_error')),
                lifecycle_state          TEXT NOT NULL DEFAULT 'created'
                    CHECK (lifecycle_state IN ('created','evaluated','consumed')),
                consumed_at              TEXT,
                created_at               TEXT NOT NULL,
                updated_at               TEXT NOT NULL
            );
CREATE TABLE authority_continue_envelopes (
                id                   TEXT PRIMARY KEY,
                candidate_id         TEXT NOT NULL UNIQUE REFERENCES authority_candidates(id),
                root_task_id         TEXT NOT NULL,
                team                 TEXT NOT NULL,
                manager_agent        TEXT NOT NULL,
                manager_session_id   TEXT NOT NULL,
                causal_event_id      TEXT NOT NULL,
                causal_event_digest  TEXT NOT NULL,
                policy_id            TEXT NOT NULL,
                policy_version       TEXT NOT NULL,
                policy_digest        TEXT NOT NULL,
                clause_id            TEXT NOT NULL,
                action               TEXT NOT NULL
                    CHECK (action IN ('escalate_to_founder','continue_same_root')),
                state                TEXT NOT NULL DEFAULT 'active'
                    CHECK (state IN ('active','consumed','violated')),
                consumed_at          TEXT,
                created_at           TEXT NOT NULL,
                updated_at           TEXT NOT NULL
            );
CREATE TABLE authority_evaluations (
                id                       INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_id             TEXT NOT NULL UNIQUE REFERENCES authority_candidates(id),
                disposition              TEXT NOT NULL
                    CHECK (disposition IN
                        ('continue_same_root','escalate','not_applicable','evaluator_error')),
                disposition_code         TEXT NOT NULL
                    CHECK (disposition_code IN
                        ('continue_same_root','escalate','not_applicable','evaluator_error',
                         'low_confidence','timeout','malformed_output','injection_guard','audit_failure')),
                response_digest          TEXT NOT NULL,
                response_retention_class TEXT NOT NULL DEFAULT 'digest_only'
                    CHECK (response_retention_class IN ('digest_only','shadow','indefinite')),
                response_redaction_class TEXT NOT NULL DEFAULT 'redacted'
                    CHECK (response_redaction_class IN ('none','redacted')),
                fence_results_json       TEXT,
                created_at               TEXT NOT NULL
            );
CREATE TABLE authority_policy_activations (
                id TEXT PRIMARY KEY,
                team TEXT NOT NULL,
                epoch INTEGER NOT NULL CHECK(epoch > 0),
                release_id TEXT NOT NULL REFERENCES authority_policy_releases(id) ON DELETE RESTRICT,
                previous_activation_id TEXT REFERENCES authority_policy_activations(id) ON DELETE RESTRICT,
                expected_previous_epoch INTEGER CHECK(expected_previous_epoch IS NULL OR expected_previous_epoch >= 0),
                action TEXT NOT NULL CHECK(action IN ('activate','reactivate_rollback','bootstrap')),
                actor_kind TEXT NOT NULL CHECK(actor_kind='shared_local_operator_credential'),
                request_id TEXT NOT NULL UNIQUE,
                request_digest TEXT NOT NULL,
                created_at TEXT NOT NULL,
                activation_digest TEXT NOT NULL,
                UNIQUE(team, epoch)
            );
CREATE TABLE authority_policy_active_selector (
                team TEXT PRIMARY KEY,
                selector_id TEXT NOT NULL UNIQUE,
                family TEXT NOT NULL CHECK(family IN ('empty','legacy_v1','v2')),
                selector_epoch INTEGER NOT NULL
                    CHECK(selector_epoch >= 0 AND selector_epoch <= 2147483647),
                previous_selector_id TEXT,
                legacy_activation_id TEXT
                    REFERENCES authority_policy_activations(id) ON DELETE RESTRICT,
                v2_activation_id TEXT
                    REFERENCES authority_policy_v2_activations(id) ON DELETE RESTRICT,
                created_at TEXT NOT NULL,
                CHECK (
                    (family='empty' AND selector_epoch=0 AND previous_selector_id IS NULL
                     AND legacy_activation_id IS NULL AND v2_activation_id IS NULL)
                    OR (family='legacy_v1' AND selector_epoch>=1
                        AND legacy_activation_id IS NOT NULL AND v2_activation_id IS NULL)
                    OR (family='v2' AND selector_epoch>=1
                        AND legacy_activation_id IS NULL AND v2_activation_id IS NOT NULL)
                )
            );
CREATE TABLE authority_policy_active_selector_history (
                selector_id TEXT PRIMARY KEY,
                team TEXT NOT NULL,
                family TEXT NOT NULL CHECK(family IN ('empty','legacy_v1','v2')),
                selector_epoch INTEGER NOT NULL
                    CHECK(selector_epoch >= 0 AND selector_epoch <= 2147483647),
                previous_selector_id TEXT,
                legacy_activation_id TEXT
                    REFERENCES authority_policy_activations(id) ON DELETE RESTRICT,
                v2_activation_id TEXT
                    REFERENCES authority_policy_v2_activations(id) ON DELETE RESTRICT,
                created_at TEXT NOT NULL,
                UNIQUE(team, selector_epoch),
                CHECK (
                    (family='empty' AND selector_epoch=0 AND previous_selector_id IS NULL
                     AND legacy_activation_id IS NULL AND v2_activation_id IS NULL)
                    OR (family='legacy_v1' AND selector_epoch>=1
                        AND legacy_activation_id IS NOT NULL AND v2_activation_id IS NULL)
                    OR (family='v2' AND selector_epoch>=1
                        AND legacy_activation_id IS NULL AND v2_activation_id IS NOT NULL)
                )
            );
CREATE TABLE authority_policy_releases (
                id TEXT PRIMARY KEY,
                team TEXT NOT NULL,
                policy_id TEXT NOT NULL,
                version INTEGER NOT NULL CHECK(version > 0),
                title TEXT NOT NULL,
                normative_text TEXT NOT NULL,
                clauses_json TEXT NOT NULL,
                continuation_phrase TEXT NOT NULL,
                canonical_payload_json TEXT NOT NULL,
                policy_digest TEXT NOT NULL UNIQUE,
                based_on_release_id TEXT REFERENCES authority_policy_releases(id) ON DELETE RESTRICT,
                actor_kind TEXT NOT NULL CHECK(actor_kind='shared_local_operator_credential'),
                created_at TEXT NOT NULL,
                UNIQUE(team, policy_id, version)
            );
CREATE TABLE authority_policy_v2_activations (
                id TEXT PRIMARY KEY,
                team TEXT NOT NULL,
                selector_epoch INTEGER NOT NULL
                    CHECK(selector_epoch > 0 AND selector_epoch <= 2147483647),
                release_id TEXT NOT NULL
                    REFERENCES authority_policy_v2_releases(id) ON DELETE RESTRICT,
                release_digest TEXT NOT NULL,
                previous_selector_id TEXT,
                action TEXT NOT NULL
                    CHECK(action IN ('bootstrap','activate','reactivate_rollback')),
                request_id TEXT NOT NULL,
                request_digest TEXT NOT NULL,
                activation_digest TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(team, selector_epoch),
                UNIQUE(team, request_id)
            );
CREATE TABLE authority_policy_v2_attempts (
                attempt_id TEXT PRIMARY KEY,
                team TEXT NOT NULL,
                root_task_id TEXT NOT NULL,
                manager_agent TEXT NOT NULL,
                manager_session_id TEXT NOT NULL,
                result_id INTEGER NOT NULL
                    REFERENCES task_results(id) ON DELETE RESTRICT,
                binding_id TEXT NOT NULL,
                contract_id TEXT NOT NULL,
                contract_version TEXT NOT NULL,
                contract_digest TEXT NOT NULL,
                release_id TEXT NOT NULL,
                activation_id TEXT NOT NULL,
                activation_epoch INTEGER NOT NULL
                    CHECK(activation_epoch > 0 AND activation_epoch <= 2147483647),
                selector_id TEXT NOT NULL,
                stage TEXT NOT NULL CHECK(stage IN
                    ('admitted','claimed','claim_audited','evaluated',
                     'evaluation_audited','consumed','consumed_audited')),
                finalization_state TEXT NOT NULL
                    CHECK(finalization_state IN
                        ('unfinalized','continued','refused','owner_lost','inert_closed')),
                refusal_code TEXT,
                origin_boot_id TEXT NOT NULL,
                owner_attempt_id TEXT NOT NULL,
                assessment_digest TEXT NOT NULL,
                canonical_payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(root_task_id, manager_agent, manager_session_id, result_id)
            );
CREATE TABLE authority_policy_v2_candidate_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_id TEXT NOT NULL
                    REFERENCES authority_policy_v2_candidates(candidate_id) ON DELETE RESTRICT,
                team TEXT NOT NULL,
                root_task_id TEXT NOT NULL,
                manager_agent TEXT NOT NULL,
                manager_session_id TEXT NOT NULL,
                event TEXT NOT NULL CHECK(event IN ('claimed','evaluated','consumed','refused','final')),
                claim_key TEXT NOT NULL,
                attempt_id TEXT NOT NULL,
                result_id INTEGER NOT NULL,
                owner_attempt_id TEXT NOT NULL,
                origin_boot_id TEXT NOT NULL,
                canonical_payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(candidate_id, event)
            );
CREATE TABLE authority_policy_v2_candidates (
                candidate_id TEXT PRIMARY KEY,
                claim_key TEXT NOT NULL,
                team TEXT NOT NULL,
                root_task_id TEXT NOT NULL,
                manager_agent TEXT NOT NULL,
                manager_session_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL
                    REFERENCES authority_policy_v2_attempts(attempt_id) ON DELETE RESTRICT,
                result_id INTEGER NOT NULL
                    REFERENCES task_results(id) ON DELETE RESTRICT,
                binding_id TEXT NOT NULL,
                contract_id TEXT NOT NULL,
                contract_version TEXT NOT NULL,
                contract_digest TEXT NOT NULL,
                release_id TEXT NOT NULL,
                policy_version INTEGER NOT NULL
                    CHECK(policy_version > 0 AND policy_version <= 2147483647),
                policy_digest TEXT NOT NULL,
                activation_id TEXT NOT NULL,
                activation_epoch INTEGER NOT NULL
                    CHECK(activation_epoch > 0 AND activation_epoch <= 2147483647),
                selector_id TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                executor_kind TEXT NOT NULL,
                model_id TEXT NOT NULL,
                causal_result_id INTEGER NOT NULL,
                causal_result_digest TEXT NOT NULL,
                origin_boot_id TEXT NOT NULL,
                owner_attempt_id TEXT NOT NULL,
                schema_raw_digest TEXT NOT NULL,
                schema_inventory_digest TEXT NOT NULL,
                schema_object_count INTEGER NOT NULL
                    CHECK(schema_object_count >= 0 AND schema_object_count <= 100000),
                permission_surface_digest TEXT NOT NULL,
                lifecycle_stage TEXT NOT NULL DEFAULT 'created'
                    CHECK(lifecycle_stage IN ('created','evaluated','consumed')),
                canonical_payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(claim_key),
                UNIQUE(root_task_id, manager_agent, manager_session_id, result_id)
            );
CREATE TABLE authority_policy_v2_continue_envelopes (
                envelope_id TEXT PRIMARY KEY,
                candidate_id TEXT NOT NULL UNIQUE
                    REFERENCES authority_policy_v2_candidates(candidate_id) ON DELETE RESTRICT,
                claim_key TEXT NOT NULL,
                team TEXT NOT NULL,
                root_task_id TEXT NOT NULL,
                manager_agent TEXT NOT NULL,
                manager_session_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL
                    REFERENCES authority_policy_v2_attempts(attempt_id) ON DELETE RESTRICT,
                result_id INTEGER NOT NULL
                    REFERENCES task_results(id) ON DELETE RESTRICT,
                binding_id TEXT NOT NULL,
                contract_id TEXT NOT NULL,
                contract_version TEXT NOT NULL,
                contract_digest TEXT NOT NULL,
                release_id TEXT NOT NULL,
                policy_version INTEGER NOT NULL
                    CHECK(policy_version > 0 AND policy_version <= 2147483647),
                policy_digest TEXT NOT NULL,
                activation_id TEXT NOT NULL,
                activation_epoch INTEGER NOT NULL
                    CHECK(activation_epoch > 0 AND activation_epoch <= 2147483647),
                selector_id TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                executor_kind TEXT NOT NULL,
                model_id TEXT NOT NULL,
                causal_result_id INTEGER NOT NULL,
                causal_result_digest TEXT NOT NULL,
                evaluation_outcome TEXT NOT NULL
                    CHECK(evaluation_outcome IN ('continue_applies')),
                origin_boot_id TEXT NOT NULL,
                owner_attempt_id TEXT NOT NULL,
                lifecycle_state TEXT NOT NULL DEFAULT 'active'
                    CHECK(lifecycle_state IN ('active','consumed')),
                spending_result_id INTEGER,
                decision_state TEXT
                    CHECK(decision_state IS NULL OR decision_state IN
                        ('ready','claimed','applied','refused')),
                canonical_payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                CHECK((lifecycle_state='consumed') = (spending_result_id IS NOT NULL)),
                CHECK((lifecycle_state='consumed') = (decision_state IS NOT NULL))
            );
CREATE TABLE authority_policy_v2_control_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                team TEXT NOT NULL,
                request_id TEXT,
                request_digest TEXT,
                kind TEXT NOT NULL CHECK(kind IN
                    ('selector_initialized_empty','selector_initialized_legacy',
                     'release_created','activation_selected','activation_rejected')),
                release_id TEXT,
                activation_id TEXT,
                selector_id TEXT,
                action TEXT,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
CREATE TABLE authority_policy_v2_evaluations (
                evaluation_id TEXT PRIMARY KEY
                    REFERENCES authority_policy_v2_candidates(candidate_id) ON DELETE RESTRICT,
                candidate_id TEXT NOT NULL
                    REFERENCES authority_policy_v2_candidates(candidate_id) ON DELETE RESTRICT,
                claim_key TEXT NOT NULL,
                team TEXT NOT NULL,
                root_task_id TEXT NOT NULL,
                manager_agent TEXT NOT NULL,
                manager_session_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL,
                result_id INTEGER NOT NULL,
                binding_id TEXT NOT NULL,
                release_id TEXT NOT NULL,
                activation_id TEXT NOT NULL,
                activation_epoch INTEGER NOT NULL
                    CHECK(activation_epoch > 0 AND activation_epoch <= 2147483647),
                selector_id TEXT NOT NULL,
                policy_version INTEGER NOT NULL
                    CHECK(policy_version > 0 AND policy_version <= 2147483647),
                policy_digest TEXT NOT NULL,
                contract_digest TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                executor_kind TEXT NOT NULL,
                model_id TEXT NOT NULL,
                outcome TEXT NOT NULL CHECK(outcome IN
                    ('escalate_applies','continue_applies','neither_apply',
                     'uncertain','invalid')),
                assessment_digest TEXT NOT NULL,
                diagnostic_code TEXT CHECK(diagnostic_code IS NULL OR diagnostic_code IN
                    ('missing_assessment','null_assessment','malformed_output',
                     'binding_mismatch')),
                what_to_escalate_json TEXT,
                what_not_to_escalate_json TEXT,
                canonical_payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(candidate_id),
                CHECK((what_to_escalate_json IS NULL) =
                      (what_not_to_escalate_json IS NULL)),
                CHECK(what_to_escalate_json IS NOT NULL OR diagnostic_code IS NOT NULL),
                CHECK(what_to_escalate_json IS NULL OR diagnostic_code IS NULL)
            );
CREATE TABLE authority_policy_v2_pins (
                candidate_id TEXT PRIMARY KEY
                    REFERENCES authority_policy_v2_candidates(candidate_id) ON DELETE RESTRICT,
                claim_key TEXT NOT NULL,
                team TEXT NOT NULL,
                root_task_id TEXT NOT NULL,
                manager_agent TEXT NOT NULL,
                manager_session_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL,
                result_id INTEGER NOT NULL,
                binding_id TEXT NOT NULL,
                release_id TEXT NOT NULL,
                activation_id TEXT NOT NULL,
                activation_epoch INTEGER NOT NULL
                    CHECK(activation_epoch > 0 AND activation_epoch <= 2147483647),
                selector_id TEXT NOT NULL,
                policy_version INTEGER NOT NULL
                    CHECK(policy_version > 0 AND policy_version <= 2147483647),
                policy_digest TEXT NOT NULL,
                contract_digest TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                executor_kind TEXT NOT NULL,
                model_id TEXT NOT NULL,
                schema_raw_digest TEXT NOT NULL,
                schema_inventory_digest TEXT NOT NULL,
                schema_object_count INTEGER NOT NULL
                    CHECK(schema_object_count >= 0 AND schema_object_count <= 100000),
                permission_surface_digest TEXT NOT NULL,
                canonical_payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
CREATE TABLE authority_policy_v2_recovery_notifications (
                notification_id TEXT PRIMARY KEY,
                envelope_id TEXT NOT NULL UNIQUE
                    REFERENCES authority_policy_v2_continue_envelopes(envelope_id) ON DELETE RESTRICT,
                candidate_id TEXT NOT NULL,
                result_id INTEGER NOT NULL
                    REFERENCES task_results(id) ON DELETE RESTRICT,
                root_task_id TEXT NOT NULL,
                manager_agent TEXT NOT NULL,
                manager_session_id TEXT NOT NULL,
                selector_id TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'needed' CHECK(state IN
                    ('needed','publishing','published','admitted','settled','invalidated')),
                publication_attempt INTEGER NOT NULL DEFAULT 0
                    CHECK(publication_attempt >= 0 AND publication_attempt <= 2147483647),
                publisher_boot_id TEXT,
                lease_deadline TEXT,
                next_session_id TEXT,
                canonical_payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(result_id, candidate_id, root_task_id, manager_session_id)
            );
CREATE TABLE authority_policy_v2_releases (
                id TEXT PRIMARY KEY,
                team TEXT NOT NULL,
                policy_id TEXT NOT NULL,
                version INTEGER NOT NULL CHECK(version > 0 AND version <= 2147483647),
                title TEXT NOT NULL,
                what_to_escalate TEXT NOT NULL,
                what_not_to_escalate TEXT NOT NULL,
                contract_digest TEXT NOT NULL,
                canonical_payload_json TEXT NOT NULL,
                policy_digest TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                UNIQUE(team, policy_id, version)
            );
CREATE TABLE authority_policy_v2_root_dispatch (
                root_task_id TEXT PRIMARY KEY,
                generation_id TEXT NOT NULL UNIQUE
                    REFERENCES authority_policy_v2_recovery_notifications(notification_id) ON DELETE RESTRICT,
                envelope_id TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('pending','admitted','retired')),
                expected_manager_agent TEXT NOT NULL,
                expected_manager_session_id TEXT NOT NULL,
                canonical_payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
CREATE TABLE authority_policy_v2_session_bindings (
                binding_id TEXT PRIMARY KEY,
                team TEXT NOT NULL,
                root_task_id TEXT NOT NULL,
                manager_agent TEXT NOT NULL,
                manager_session_id TEXT NOT NULL,
                selector_id TEXT NOT NULL,
                activation_epoch INTEGER NOT NULL
                    CHECK(activation_epoch > 0 AND activation_epoch <= 2147483647),
                release_id TEXT NOT NULL
                    REFERENCES authority_policy_v2_releases(id) ON DELETE RESTRICT,
                policy_version INTEGER NOT NULL
                    CHECK(policy_version > 0 AND policy_version <= 2147483647),
                policy_digest TEXT NOT NULL,
                activation_id TEXT NOT NULL
                    REFERENCES authority_policy_v2_activations(id) ON DELETE RESTRICT,
                contract_id TEXT NOT NULL,
                contract_version TEXT NOT NULL,
                contract_digest TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                executor_kind TEXT NOT NULL,
                model_id TEXT NOT NULL,
                canonical_payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(root_task_id, manager_agent, manager_session_id)
            );
CREATE TABLE custom_skill_eligibility_events (
                id                      INTEGER PRIMARY KEY AUTOINCREMENT,
                skill_id                TEXT NOT NULL REFERENCES custom_skills(id),
                actor                   TEXT NOT NULL,
                preview_revision        INTEGER NOT NULL,
                rule_set_json           TEXT NOT NULL,
                affected_newly_visible  TEXT NOT NULL,
                affected_newly_hidden   TEXT NOT NULL,
                created_at              TEXT NOT NULL
            );
CREATE TABLE custom_skill_eligibility_rules (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                skill_id      TEXT NOT NULL REFERENCES custom_skills(id),
                scope_type    TEXT NOT NULL CHECK (scope_type IN ('org', 'team', 'agent')),
                scope_target  TEXT,
                effect        TEXT NOT NULL CHECK (effect IN ('allow', 'deny')),
                created_at    TEXT NOT NULL,
                created_by    TEXT NOT NULL,
                superseded_at TEXT
            );
CREATE TABLE custom_skill_events (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                skill_id      TEXT NOT NULL REFERENCES custom_skills(id),
                event_type    TEXT NOT NULL CHECK (event_type IN ('created', 'version_saved', 'validated', 'retired', 'restored')),
                actor         TEXT NOT NULL,
                version_id    INTEGER REFERENCES custom_skill_versions(id),
                metadata_json TEXT,
                created_at    TEXT NOT NULL,
                task_id       TEXT,
                session_id    TEXT
            );
CREATE TABLE custom_skill_materializations (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                skill_id        TEXT NOT NULL REFERENCES custom_skills(id),
                agent_name      TEXT NOT NULL,
                task_id         TEXT,
                session_context TEXT NOT NULL CHECK (session_context IN ('task', 'thread', 'wake', 'dream')),
                session_id      TEXT NOT NULL,
                version_id      INTEGER NOT NULL REFERENCES custom_skill_versions(id),
                content_hash    TEXT NOT NULL,
                success         INTEGER NOT NULL DEFAULT 0,
                error_message   TEXT,
                created_at      TEXT NOT NULL,
                CHECK ((session_context = 'task' AND task_id IS NOT NULL) OR (session_context != 'task'))
            );
CREATE TABLE custom_skill_purge_events (
                purge_id       TEXT PRIMARY KEY,
                skill_id       TEXT NOT NULL UNIQUE REFERENCES custom_skills(id),
                org_slug       TEXT NOT NULL,
                slug           TEXT NOT NULL,
                actor          TEXT NOT NULL,
                purged_at      TEXT NOT NULL,
                physical_erasure INTEGER NOT NULL DEFAULT 0 CHECK (physical_erasure = 0)
            );
CREATE TABLE custom_skill_versions (
                id                    INTEGER PRIMARY KEY AUTOINCREMENT,
                skill_id               TEXT NOT NULL REFERENCES custom_skills(id),
                parent_version_id      INTEGER REFERENCES custom_skill_versions(id),
                content_hash           TEXT NOT NULL,
                content_artifact_key   TEXT NOT NULL,
                skill_md_cache         TEXT,
                references_manifest    TEXT,
                assets_manifest        TEXT,
                validation_state       TEXT NOT NULL DEFAULT 'validation_required' CHECK (validation_state IN ('valid', 'invalid', 'validation_required')),
                validator_version       TEXT,
                validation_findings     TEXT,
                created_at              TEXT NOT NULL,
                author_kind             TEXT NOT NULL CHECK (author_kind IN ('agent', 'human')),
                author_identity          TEXT NOT NULL,
                source_task_id           TEXT,
                source_session_id        TEXT,
                task_brief_digest         TEXT
            );
CREATE TABLE custom_skills (
                id                  TEXT PRIMARY KEY,
                org_slug            TEXT NOT NULL,
                slug                TEXT NOT NULL,
                name                TEXT NOT NULL,
                description         TEXT NOT NULL DEFAULT '',
                policy_class        TEXT NOT NULL DEFAULT 'standard_operational' CHECK (policy_class = 'standard_operational'),
                origin_kind         TEXT NOT NULL CHECK (origin_kind IN ('agent', 'human')),
                origin_agent        TEXT,
                created_at          TEXT NOT NULL,
                created_by          TEXT NOT NULL,
                current_version_id  INTEGER,
                retired_at          TEXT,
                retired_by          TEXT,
                retired_reason      TEXT,
                purged_at           TEXT,
                purge_id            TEXT,
                owner_team          TEXT,
                maintainer_agent    TEXT,
                FOREIGN KEY (current_version_id) REFERENCES custom_skill_versions(id)
            );
CREATE TABLE dream_kb_candidates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dream_id TEXT NOT NULL,
                agent_name TEXT NOT NULL,
                slug TEXT NOT NULL,
                title TEXT NOT NULL,
                topic TEXT NOT NULL,
                rationale TEXT NOT NULL,
                body_markdown TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                promoted_kb_slug TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(dream_id, slug),
                FOREIGN KEY (dream_id) REFERENCES dreams(id)
            );
CREATE TABLE dreams (
                id TEXT PRIMARY KEY,
                agent_name TEXT NOT NULL,
                local_date TEXT NOT NULL,
                scheduled_for TEXT NOT NULL,
                window_start TEXT,
                window_end TEXT NOT NULL,
                started_at TEXT,
                ended_at TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                summary TEXT,
                transcript_path TEXT,
                new_learnings_count INTEGER NOT NULL DEFAULT 0,
                kb_candidate_count INTEGER NOT NULL DEFAULT 0,
                founder_thread_id TEXT,
                session_id TEXT,
                error TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(agent_name, local_date)
            );
CREATE TABLE identity_name_claims (
  normalized_name TEXT PRIMARY KEY NOT NULL CHECK(length(normalized_name)>0),
  owner_kind TEXT NOT NULL,
  owner_id TEXT NOT NULL,
  id_reserved INTEGER NOT NULL CHECK(id_reserved IN (0,1)),
  permanent INTEGER NOT NULL CHECK(permanent IN (0,1)),
  FOREIGN KEY(owner_kind,owner_id) REFERENCES identity_name_owners(kind,canonical_id),
  CHECK(id_reserved=1 OR permanent=1),
  CHECK(normalized_name=lower(normalized_name)
    AND (normalized_name=lower(owner_id) OR
      (length(normalized_name) BETWEEN 1 AND 64
       AND normalized_name NOT GLOB '*[^a-z0-9_-]*'
       AND substr(normalized_name,1,1) GLOB '[a-z0-9]')))
);
INSERT INTO "identity_name_claims" VALUES('founder','founder','founder',1,0);
INSERT INTO "identity_name_claims" VALUES('s3_alt','agent','s3_alt',1,0);
INSERT INTO "identity_name_claims" VALUES('s3_author','agent','s3_author',1,0);
INSERT INTO "identity_name_claims" VALUES('s3_manager','agent','s3_manager',1,0);
INSERT INTO "identity_name_claims" VALUES('s3_other','agent','s3_other',1,0);
INSERT INTO "identity_name_claims" VALUES('s3_other_manager','agent','s3_other_manager',1,0);
INSERT INTO "identity_name_claims" VALUES('s3_review','agent','s3_review',1,0);
CREATE TABLE identity_name_owners (
  kind TEXT NOT NULL CHECK(kind IN ('agent','founder')),
  canonical_id TEXT NOT NULL CHECK(length(canonical_id)>0),
  lifecycle TEXT NOT NULL CHECK(lifecycle IN ('active','pending','terminated','absent','founder')),
  current_label TEXT,
  revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>0),
  PRIMARY KEY(kind,canonical_id),
  CHECK((kind='founder' AND canonical_id='founder' AND lifecycle='founder')
     OR (kind='agent' AND lifecycle!='founder')),
  CHECK(current_label IS NULL OR
    (current_label=canonical_id OR
     (length(current_label) BETWEEN 1 AND 64
      AND current_label NOT GLOB '*[^A-Za-z0-9_-]*'
      AND substr(current_label,1,1) GLOB '[A-Za-z0-9]'))),
  CHECK(lifecycle='absent' OR current_label IS NOT NULL)
);
INSERT INTO "identity_name_owners" VALUES('founder','founder','founder','founder',1);
INSERT INTO "identity_name_owners" VALUES('agent','s3_alt','active','s3_alt',1);
INSERT INTO "identity_name_owners" VALUES('agent','s3_author','active','s3_author',1);
INSERT INTO "identity_name_owners" VALUES('agent','s3_manager','active','s3_manager',1);
INSERT INTO "identity_name_owners" VALUES('agent','s3_other','active','s3_other',1);
INSERT INTO "identity_name_owners" VALUES('agent','s3_other_manager','active','s3_other_manager',1);
INSERT INTO "identity_name_owners" VALUES('agent','s3_review','active','s3_review',1);
CREATE TABLE identity_name_schema (
  singleton INTEGER PRIMARY KEY CHECK(singleton=1),
  version INTEGER NOT NULL CHECK(version=1),
  org_slug TEXT NOT NULL CHECK(length(org_slug)>0)
);
INSERT INTO "identity_name_schema" VALUES(1,1,'scratch');
CREATE TABLE jobs (
                id                       TEXT PRIMARY KEY,
                task_id                  TEXT NOT NULL,
                agent_name               TEXT NOT NULL,
                title                    TEXT NOT NULL,
                rationale                TEXT,
                script_text              TEXT NOT NULL,
                interpreter              TEXT NOT NULL,
                cwd_hint                 TEXT,
                review_required          INTEGER NOT NULL DEFAULT 0,
                persistent               INTEGER NOT NULL DEFAULT 0,
                max_runtime_seconds      INTEGER,
                max_output_bytes         INTEGER NOT NULL DEFAULT 52428800,
                status                   TEXT NOT NULL DEFAULT 'pending',
                exit_code                INTEGER,
                reason                   TEXT,
                duration_ms              INTEGER,
                stdout_head              TEXT,
                stderr_head              TEXT,
                stdout_path              TEXT,
                stderr_path              TEXT,
                stdout_bytes             INTEGER,
                stderr_bytes             INTEGER,
                cwd_resolved             TEXT,
                started_at               TEXT,
                finished_at              TEXT,
                reviewed_at              TEXT,
                reviewed_by              TEXT,
                reject_reason            TEXT,
                created_at               TEXT NOT NULL
            , execution_backend TEXT, selected_runner_id TEXT, remote_bundle_json TEXT, remote_bundle_digest TEXT, current_remote_attempt_id TEXT);
CREATE TABLE kb_views (
                slug           TEXT PRIMARY KEY,
                view_count     INTEGER NOT NULL DEFAULT 0,
                last_viewed_at TEXT
            );
CREATE TABLE knowledge_archives (
        archive_id TEXT PRIMARY KEY,
        org_slug TEXT NOT NULL,
        source_id TEXT NOT NULL,
        version INTEGER NOT NULL CHECK (version > 0),
        operation_id TEXT NOT NULL UNIQUE REFERENCES knowledge_distill_operations(operation_id),
        manifest_json TEXT NOT NULL,
        items_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE (org_slug, source_id, version)
    );
CREATE TABLE knowledge_distill_operations (
        operation_id TEXT PRIMARY KEY,
        org_slug TEXT NOT NULL,
        submission_id TEXT NOT NULL,
        source_id TEXT NOT NULL,
        confirmation_json TEXT NOT NULL,
        capture_json TEXT NOT NULL,
        cutoff TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('Queued','Processing','Ready','Failed')),
        phase TEXT NOT NULL,
        requested_processor_id TEXT,
        processor_id TEXT,
        task_id TEXT,
        session_id TEXT,
        result_id INTEGER,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        failure_json TEXT,
        UNIQUE (org_slug, submission_id),
        CHECK ((state = 'Failed') = (failure_json IS NOT NULL))
    );
CREATE TABLE knowledge_import_items (
        org_slug TEXT NOT NULL,
        archive_id TEXT NOT NULL,
        archive_version INTEGER NOT NULL CHECK (archive_version > 0),
        item_id TEXT NOT NULL,
        recipient_id TEXT NOT NULL,
        operation_id TEXT NOT NULL REFERENCES knowledge_import_operations(operation_id),
        memory_id TEXT NOT NULL,
        expected_content TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('intent','writing','unwritten','held','completed')),
        reason TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        completed_at TEXT,
        PRIMARY KEY (org_slug, archive_id, archive_version, item_id, recipient_id),
        UNIQUE (org_slug, recipient_id, memory_id)
    );
CREATE TABLE knowledge_import_operations (
        operation_id TEXT PRIMARY KEY,
        org_slug TEXT NOT NULL,
        submission_id TEXT NOT NULL,
        archive_id TEXT NOT NULL,
        archive_version INTEGER NOT NULL CHECK (archive_version > 0),
        source_id TEXT NOT NULL,
        recipient_id TEXT NOT NULL,
        confirmation_json TEXT NOT NULL,
        results_json TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('Queued','Processing','Succeeded','Partially failed','Failed')),
        phase TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        UNIQUE (org_slug, recipient_id, submission_id)
    );
CREATE TABLE manager_supersessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                predecessor_task_id TEXT NOT NULL UNIQUE,
                successor_task_id TEXT NOT NULL UNIQUE,
                original_root_task_id TEXT NOT NULL,
                actor_agent TEXT NOT NULL,
                actor_session_id TEXT NOT NULL,
                rationale TEXT NOT NULL,
                attestation_evidence TEXT NOT NULL,
                predecessor_brief TEXT NOT NULL,
                successor_brief TEXT NOT NULL,
                predecessor_brief_sha256 TEXT NOT NULL,
                successor_brief_sha256 TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(predecessor_task_id) REFERENCES tasks(id),
                FOREIGN KEY(successor_task_id) REFERENCES tasks(id)
            );
CREATE TABLE org_settings (
                section     TEXT NOT NULL PRIMARY KEY,
                value_json  TEXT NOT NULL,
                updated_at  TEXT NOT NULL,
                updated_by  TEXT DEFAULT 'founder'
            );
INSERT INTO "org_settings" VALUES('reviewer_agents','[]','2026-12-12T07:09:10.238471+00:00','orchestrator');
INSERT INTO "org_settings" VALUES('reviewer_agents_policy','{"version":2}','2026-12-12T07:09:10.238471+00:00','orchestrator');
INSERT INTO "org_settings" VALUES('dreaming','{"enabled": false, "schedule": {"time": "02:00", "timezone": null, "catch_up_on_startup": true}, "agents": {"mode": "all", "include": [], "exclude": []}}','2026-12-12T07:09:11.294330+00:00','founder');
INSERT INTO "org_settings" VALUES('threads','{"enabled": true, "default_turn_cap": 500, "invocation_timeout_seconds": null}','2026-12-12T07:09:11.295392+00:00','founder');
INSERT INTO "org_settings" VALUES('session_timeout_seconds','null','2026-12-12T07:09:11.295972+00:00','founder');
INSERT INTO "org_settings" VALUES('working_hours','{"enabled": false, "agents": {"mode": "all", "include": [], "exclude": []}, "default": {}, "teams": {}, "overrides": {}}','2026-12-12T07:09:11.296508+00:00','founder');
CREATE TABLE remote_job_attempts (
          id TEXT PRIMARY KEY,
          job_id TEXT NOT NULL,
          ordinal INTEGER NOT NULL CHECK(ordinal >= 1),
          runner_id TEXT NOT NULL,
          runner_generation INTEGER NOT NULL,
          workspace_id TEXT NOT NULL,
          workspace_generation INTEGER NOT NULL,
          bundle_version INTEGER NOT NULL CHECK(bundle_version = 1),
          bundle_digest TEXT NOT NULL,
          state TEXT NOT NULL CHECK(state IN ('reserved','admitted','running','cancelling','reconciling','terminal')),
          fence_token TEXT NOT NULL UNIQUE,
          lease_generation INTEGER NOT NULL CHECK(lease_generation >= 1),
          lease_expires_at TEXT NOT NULL,
          connection_id TEXT,
          cancel_requested_at TEXT,
          cancel_accepted_at TEXT,
          public_status TEXT CHECK(public_status IN ('completed','failed','rejected')),
          primary_reason TEXT,
          terminal_digest TEXT,
          terminal_committed_at TEXT,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          UNIQUE(job_id, ordinal),
          FOREIGN KEY(job_id) REFERENCES jobs(id),
          FOREIGN KEY(runner_id) REFERENCES remote_runners(id),
          FOREIGN KEY(workspace_id, runner_id, runner_generation, workspace_generation)
            REFERENCES remote_runner_workspaces(id, runner_id, runner_generation, generation)
        );
CREATE TABLE remote_phase_receipts (
          id TEXT PRIMARY KEY,
          attempt_id TEXT NOT NULL,
          phase TEXT NOT NULL CHECK(phase IN ('pre_run','workspace_observation','run','post_run','finalization')),
          ordinal INTEGER NOT NULL CHECK(ordinal >= 1),
          outcome TEXT NOT NULL CHECK(outcome IN ('not_declared','started','succeeded','failed','timed_out','output_capped','cancelled','skipped','uncertain')),
          stable_reason TEXT,
          phase_digest TEXT,
          started_at TEXT,
          finished_at TEXT,
          runtime_limit_ms INTEGER,
          stdout_limit_bytes INTEGER,
          stderr_limit_bytes INTEGER,
          exit_code INTEGER,
          stdout_bytes INTEGER,
          stderr_bytes INTEGER,
          stdout_artifact_key TEXT,
          stderr_artifact_key TEXT,
          receipt_json TEXT NOT NULL,
          receipt_digest TEXT NOT NULL,
          accepted_frame_seq INTEGER NOT NULL,
          UNIQUE(attempt_id, phase, ordinal),
          FOREIGN KEY(attempt_id) REFERENCES remote_job_attempts(id)
        );
CREATE TABLE remote_pre_run_observations (
          id TEXT PRIMARY KEY,
          attempt_id TEXT NOT NULL,
          receipt_id TEXT NOT NULL,
          runner_id TEXT NOT NULL,
          runner_generation INTEGER NOT NULL,
          workspace_id TEXT NOT NULL,
          workspace_generation INTEGER NOT NULL,
          pre_run_digest TEXT NOT NULL,
          observation_policy_version INTEGER NOT NULL,
          exclusions_policy_digest TEXT NOT NULL,
          required_roots_json TEXT NOT NULL,
          observed_roots_json TEXT NOT NULL,
          observation_json TEXT NOT NULL,
          observation_digest TEXT NOT NULL,
          complete INTEGER NOT NULL CHECK(complete IN (0,1)),
          reusable INTEGER NOT NULL CHECK(reusable IN (0,1)),
          observed_at TEXT NOT NULL,
          FOREIGN KEY(attempt_id) REFERENCES remote_job_attempts(id),
          FOREIGN KEY(receipt_id) REFERENCES remote_phase_receipts(id),
          FOREIGN KEY(workspace_id, runner_id, runner_generation, workspace_generation)
            REFERENCES remote_runner_workspaces(id, runner_id, runner_generation, generation)
        );
CREATE TABLE remote_protocol_frames (
          attempt_id TEXT NOT NULL,
          connection_id TEXT NOT NULL,
          frame_seq INTEGER NOT NULL,
          frame_type TEXT NOT NULL,
          payload_digest TEXT NOT NULL,
          disposition TEXT NOT NULL CHECK(disposition IN ('accepted','duplicate','rejected')),
          received_at TEXT NOT NULL,
          PRIMARY KEY(attempt_id, connection_id, frame_seq),
          FOREIGN KEY(attempt_id) REFERENCES remote_job_attempts(id)
        );
CREATE TABLE remote_runner_enrollment_challenges (
          id TEXT PRIMARY KEY,
          org_slug TEXT NOT NULL,
          token_fingerprint TEXT NOT NULL,
          challenge_nonce TEXT NOT NULL,
          display_name TEXT NOT NULL,
          attestation_json TEXT NOT NULL,
          attestation_digest TEXT NOT NULL,
          ceremony_kind TEXT NOT NULL CHECK(ceremony_kind IN ('initial','generation_rotation')),
          target_runner_id TEXT,
          target_runner_generation INTEGER NOT NULL CHECK(target_runner_generation >= 1),
          expires_at TEXT NOT NULL,
          created_at TEXT NOT NULL,
          consumed_at TEXT,
          revoked_at TEXT,
          revoke_reason TEXT,
          csr_digest TEXT,
          runner_id TEXT,
          runner_generation INTEGER CHECK(runner_generation IS NULL OR runner_generation >= 1),
          enrollment_receipt_json TEXT,
          enrollment_receipt_digest TEXT,
          CHECK((revoked_at IS NULL) = (revoke_reason IS NULL)),
          CHECK(
            (ceremony_kind = 'initial' AND target_runner_id IS NULL
              AND target_runner_generation = 1)
            OR
            (ceremony_kind = 'generation_rotation' AND target_runner_id IS NOT NULL
              AND target_runner_generation > 1)
          ),
          CHECK(
            ceremony_kind = 'initial' OR runner_id IS NULL OR runner_id = target_runner_id
          ),
          CHECK(
            (consumed_at IS NULL AND csr_digest IS NULL AND runner_id IS NULL
              AND runner_generation IS NULL AND enrollment_receipt_json IS NULL
              AND enrollment_receipt_digest IS NULL)
            OR
            (consumed_at IS NOT NULL AND csr_digest IS NOT NULL AND runner_id IS NOT NULL
              AND runner_generation = target_runner_generation AND enrollment_receipt_json IS NOT NULL
              AND enrollment_receipt_digest IS NOT NULL)
          ),
          UNIQUE(token_fingerprint),
          UNIQUE(org_slug, challenge_nonce),
          FOREIGN KEY(runner_id) REFERENCES remote_runners(id),
          FOREIGN KEY(target_runner_id) REFERENCES remote_runners(id)
        );
CREATE TABLE remote_runner_schema_migrations (
          name TEXT PRIMARY KEY, stage TEXT NOT NULL, updated_at TEXT NOT NULL
        );
INSERT INTO "remote_runner_schema_migrations" VALUES('generic_remote_runner_identity_enrollment_v1','complete','2026-12-12T07:09:09.883Z');
INSERT INTO "remote_runner_schema_migrations" VALUES('generic_remote_jobs_s2_v1','complete','2026-12-12T07:09:10.060Z');
CREATE TABLE remote_runner_workspaces (
          id TEXT PRIMARY KEY,
          runner_id TEXT NOT NULL,
          runner_generation INTEGER NOT NULL,
          agent_name TEXT NOT NULL,
          generation INTEGER NOT NULL CHECK(generation >= 1),
          state TEXT NOT NULL CHECK(state IN ('ready','leased','recreate_pending','uncertain','retired')),
          active_attempt_id TEXT,
          root_locator_hash TEXT NOT NULL,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          retired_at TEXT,
          UNIQUE(id, runner_id, runner_generation, generation),
          FOREIGN KEY(runner_id) REFERENCES remote_runners(id)
        );
CREATE TABLE remote_runners (
          id TEXT PRIMARY KEY,
          org_slug TEXT NOT NULL,
          display_name TEXT NOT NULL,
          generation INTEGER NOT NULL CHECK(generation >= 1),
          state TEXT NOT NULL CHECK(state IN ('unavailable','available','busy','draining','revoked','unhealthy')),
          capacity INTEGER NOT NULL DEFAULT 1 CHECK(capacity = 1),
          protocol_min INTEGER NOT NULL DEFAULT 1,
          protocol_max INTEGER NOT NULL DEFAULT 1,
          capabilities_json TEXT NOT NULL,
          attestation_json TEXT NOT NULL,
          attestation_digest TEXT NOT NULL,
          attested_at TEXT NOT NULL,
          attestation_expires_at TEXT NOT NULL,
          cert_serial TEXT NOT NULL,
          cert_spki_sha256 TEXT NOT NULL,
          cert_expires_at TEXT NOT NULL,
          revocation_epoch INTEGER NOT NULL DEFAULT 0 CHECK(revocation_epoch >= 0),
          last_seen_at TEXT,
          unavailable_reason TEXT,
          unhealthy_reason TEXT,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          revoked_at TEXT,
          revoke_reason TEXT,
          UNIQUE(org_slug, display_name),
          UNIQUE(org_slug, cert_serial),
          UNIQUE(org_slug, cert_spki_sha256)
        );
CREATE TABLE schedules (
                id TEXT PRIMARY KEY,
                agent_name TEXT NOT NULL,
                team TEXT NOT NULL DEFAULT 'engineering',
                kind TEXT NOT NULL,
                fire_at TEXT NOT NULL,
                recurrence TEXT,
                timezone TEXT NOT NULL DEFAULT 'UTC',
                normalized_brief TEXT NOT NULL,
                source_instruction TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'armed',
                active INTEGER NOT NULL DEFAULT 1,
                expires_at TEXT,
                indefinite INTEGER NOT NULL DEFAULT 0,
                spawned_task_ids TEXT,
                last_fired_at TEXT,
                fire_count INTEGER NOT NULL DEFAULT 0,
                session_id TEXT,
                error TEXT,
                transcript_path TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            , end_reason TEXT);
CREATE TABLE session_token_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id    TEXT,
                agent      TEXT NOT NULL,
                session_id TEXT NOT NULL,
                executor   TEXT NOT NULL,
                model      TEXT,
                input_tokens          INTEGER,
                output_tokens         INTEGER,
                cache_read_tokens     INTEGER,
                cache_creation_tokens INTEGER,
                reasoning_tokens      INTEGER,
                usage_raw_json TEXT,
                scope_type TEXT,
                scope_id TEXT,
                thread_id TEXT,
                invocation_purpose TEXT,
                created_at TEXT NOT NULL,
                UNIQUE (task_id, agent, session_id)
            );
CREATE TABLE shared_artifact_cleanup_state (id INTEGER PRIMARY KEY CHECK(id=1),
        automatic_cleanup INTEGER NOT NULL CHECK(automatic_cleanup IN (0,1)),
        changed_at TEXT NOT NULL, config_file_value TEXT NOT NULL);
CREATE TABLE shared_artifact_generations (name TEXT NOT NULL, generation INTEGER NOT NULL,
        owner_kind TEXT, owner TEXT, owner_agent_id TEXT,
        origin_task_id TEXT, origin_thread_id TEXT, purpose TEXT,
        retention_class TEXT, reference_reason TEXT, created_at TEXT,
        renewed_at TEXT, expires_at TEXT, size_bytes INTEGER NOT NULL,
        sha256 TEXT NOT NULL, state TEXT NOT NULL,
        expired_on TEXT, recovery_started_at TEXT, recoverable_until TEXT,
        deleted_at TEXT, reason TEXT, hold_reason TEXT, classification_review_id TEXT,
        attribution_status TEXT, bound_at TEXT, timeout_at TEXT,
        continuing_use TEXT, requested_expires_at TEXT, system_derived INTEGER NOT NULL DEFAULT 0,
        protected_source INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(name,generation));
CREATE TABLE shared_artifact_inventory_reviews (review_id TEXT PRIMARY KEY,
        inventory_digest TEXT NOT NULL, reviewer_agent_id TEXT NOT NULL,
        reviewer_task_id TEXT NOT NULL, ruling_citation TEXT NOT NULL,
        decisions_json TEXT NOT NULL, reviewed_at TEXT NOT NULL);
CREATE TABLE shared_artifact_notice_receipts (name TEXT NOT NULL, generation INTEGER NOT NULL,
        expires_at TEXT NOT NULL, notice_kind TEXT NOT NULL,
        destination_thread_id TEXT, message_seq INTEGER, delivery_state TEXT NOT NULL,
        outbox_id TEXT, payload_json TEXT,
        PRIMARY KEY(name,generation,expires_at,notice_kind));
CREATE TABLE shared_artifact_operations (operation_id TEXT PRIMARY KEY,
        name TEXT NOT NULL, generation INTEGER NOT NULL, expected_revision INTEGER,
        expected_hash TEXT, operation TEXT NOT NULL, phase TEXT NOT NULL,
        reserved_bytes INTEGER NOT NULL DEFAULT 0, before_state TEXT, after_state TEXT,
        filesystem_identity TEXT, request_digest TEXT, created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL, failure TEXT, metadata_json TEXT);
CREATE TABLE shared_artifact_org_state (id INTEGER PRIMARY KEY CHECK(id=1),
        quota_above INTEGER NOT NULL DEFAULT 0, crossing_sequence INTEGER NOT NULL DEFAULT 0,
        reconciliation_status TEXT NOT NULL DEFAULT 'incomplete',
        rollout_started_at TEXT, last_completed_window TEXT, preview_acceptance TEXT,
        inventory_review_id TEXT, source_protection_verified INTEGER NOT NULL DEFAULT 0);
INSERT INTO "shared_artifact_org_state" VALUES(1,0,0,'incomplete',NULL,NULL,NULL,NULL,0);
CREATE TABLE shared_artifact_policy_activations (id INTEGER PRIMARY KEY CHECK(id=1),
        activation_id TEXT NOT NULL UNIQUE, actor TEXT NOT NULL, activated_at TEXT NOT NULL,
        legacy_row_count INTEGER NOT NULL, total_bytes INTEGER NOT NULL,
        evidence_json TEXT NOT NULL);
CREATE TABLE shared_artifact_thread_links (thread_id TEXT NOT NULL, message_seq INTEGER NOT NULL,
        ordinal INTEGER NOT NULL, name TEXT NOT NULL, generation INTEGER NOT NULL,
        PRIMARY KEY(thread_id,message_seq,ordinal));
CREATE TABLE shared_artifacts (name TEXT PRIMARY KEY, current_generation INTEGER NOT NULL,
        revision INTEGER NOT NULL DEFAULT 1);
CREATE TABLE skill_use_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_slug TEXT NOT NULL,
                skill_slug TEXT NOT NULL,
                skill_source TEXT NOT NULL CHECK (skill_source IN ('custom', 'bundled', 'unknown')),
                custom_skill_id TEXT,
                agent_name TEXT NOT NULL,
                task_id TEXT,
                session_context TEXT NOT NULL CHECK (session_context IN ('task', 'thread', 'wake', 'dream')),
                session_id TEXT NOT NULL,
                executor TEXT NOT NULL,
                signal_kind TEXT NOT NULL CHECK (signal_kind IN ('invoked', 'opened_skill_file')),
                provider_session_id TEXT,
                observed_at TEXT NOT NULL,
                source_ref TEXT NOT NULL,
                CHECK (session_context != 'task' OR task_id IS NOT NULL)
            );
CREATE TABLE skill_validation_events (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                skill_id       TEXT NOT NULL,
                slug           TEXT NOT NULL,
                agent          TEXT,
                source         TEXT NOT NULL DEFAULT 'user_authored',
                severity       TEXT NOT NULL DEFAULT 'info',
                ok             INTEGER NOT NULL DEFAULT 1,
                version        TEXT,
                findings       TEXT,
                reason_codes   TEXT,
                created_at     TEXT NOT NULL
            );
CREATE TABLE task_attachments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                ordinal INTEGER NOT NULL,
                storage_key TEXT NOT NULL,
                display_name TEXT NOT NULL,
                size_bytes INTEGER,
                content_type TEXT,
                uploaded_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                legacy_status TEXT,
                FOREIGN KEY (task_id) REFERENCES tasks(id),
                UNIQUE(task_id, ordinal),
                UNIQUE(storage_key)
            );
CREATE TABLE task_attribute_admissions (
                task_id TEXT PRIMARY KEY NOT NULL REFERENCES tasks(id),
                actor_id TEXT NOT NULL,
                actor_kind TEXT NOT NULL,
                admitted_at TEXT NOT NULL
            );
INSERT INTO "task_attribute_admissions" VALUES('TASK-001','daemon','system','2026-12-12T07:09:12.112303+00:00');
INSERT INTO "task_attribute_admissions" VALUES('TASK-002','daemon','system','2026-12-12T07:09:12.112391+00:00');
INSERT INTO "task_attribute_admissions" VALUES('TASK-003','daemon','system','2026-12-12T07:09:12.112878+00:00');
INSERT INTO "task_attribute_admissions" VALUES('TASK-004','daemon','system','2026-12-12T07:09:12.112928+00:00');
CREATE TABLE task_attribute_definition_versions (
                definition_id TEXT NOT NULL REFERENCES task_attribute_definitions(definition_id),
                version INTEGER NOT NULL CHECK (version >= 1),
                key TEXT NOT NULL,
                type TEXT NOT NULL CHECK (type IN ('numeric', 'string', 'boolean')),
                name TEXT NOT NULL,
                constraints_json TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                description TEXT,
                archived_at TEXT,
                PRIMARY KEY (definition_id, version)
            );
CREATE TABLE task_attribute_definitions (
                definition_id TEXT PRIMARY KEY NOT NULL,
                current_version INTEGER NOT NULL CHECK (current_version >= 1),
                created_at TEXT NOT NULL,
                archived_at TEXT,
                first_used_at TEXT,
                FOREIGN KEY (definition_id, current_version)
                    REFERENCES task_attribute_definition_versions(definition_id, version)
                    DEFERRABLE INITIALLY DEFERRED
            );
CREATE TABLE task_attribute_initial_values (
                task_id TEXT NOT NULL REFERENCES task_attribute_admissions(task_id),
                definition_id TEXT NOT NULL,
                definition_version INTEGER NOT NULL,
                value_json TEXT NOT NULL CHECK (json_valid(value_json) AND
                    json_type(value_json) IN ('integer', 'real', 'text', 'true', 'false')),
                PRIMARY KEY (task_id, definition_id),
                FOREIGN KEY (definition_id, definition_version)
                    REFERENCES task_attribute_definition_versions(definition_id, version)
            );
CREATE TABLE task_attribute_key_owners (
                key TEXT PRIMARY KEY NOT NULL,
                definition_id TEXT NOT NULL REFERENCES task_attribute_definitions(definition_id),
                reserved_at TEXT NOT NULL
            );
CREATE TABLE task_attribute_value_events (
                event_id INTEGER PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id),
                definition_id TEXT NOT NULL,
                definition_version INTEGER NOT NULL,
                revision INTEGER NOT NULL CHECK (revision >= 1),
                old_present INTEGER NOT NULL CHECK (old_present IN (0, 1)),
                new_present INTEGER NOT NULL CHECK (new_present IN (0, 1)),
                old_value_json TEXT,
                new_value_json TEXT,
                note TEXT,
                actor_id TEXT NOT NULL,
                actor_kind TEXT NOT NULL,
                at TEXT NOT NULL,
                source TEXT NOT NULL CHECK (source IN ('admission', 'edit', 'clear')),
                UNIQUE (task_id, definition_id, revision),
                FOREIGN KEY (definition_id, definition_version)
                    REFERENCES task_attribute_definition_versions(definition_id, version),
                CHECK ((old_present = 0 AND old_value_json IS NULL) OR
                    (old_present = 1 AND old_value_json IS NOT NULL AND json_valid(old_value_json) AND
                     json_type(old_value_json) IN ('integer', 'real', 'text', 'true', 'false'))),
                CHECK ((new_present = 0 AND new_value_json IS NULL) OR
                    (new_present = 1 AND new_value_json IS NOT NULL AND json_valid(new_value_json) AND
                     json_type(new_value_json) IN ('integer', 'real', 'text', 'true', 'false')))
            );
CREATE TABLE task_attribute_values (
                task_id TEXT NOT NULL REFERENCES tasks(id),
                definition_id TEXT NOT NULL,
                definition_version INTEGER NOT NULL,
                revision INTEGER NOT NULL CHECK (revision >= 1),
                present INTEGER NOT NULL CHECK (present IN (0, 1)),
                value_json TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (task_id, definition_id),
                FOREIGN KEY (definition_id, definition_version)
                    REFERENCES task_attribute_definition_versions(definition_id, version),
                CHECK ((present = 0 AND value_json IS NULL) OR
                    (present = 1 AND value_json IS NOT NULL AND json_valid(value_json) AND
                     json_type(value_json) IN ('integer', 'real', 'text', 'true', 'false')))
            );
CREATE TABLE task_completion_recoveries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                agent TEXT NOT NULL,
                origin_session_id TEXT NOT NULL,
                recovery_session_id TEXT NOT NULL UNIQUE,
                provider_session_id TEXT NOT NULL,
                claimed_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'claimed',
                accepted_result_id INTEGER,
                accepted_result_session_id TEXT,
                settled_at TEXT,
                UNIQUE(task_id, agent, origin_session_id),
                FOREIGN KEY(task_id) REFERENCES tasks(id)
            );
CREATE TABLE task_pause_controls (
    root_task_id TEXT NOT NULL PRIMARY KEY REFERENCES tasks(id),
    schema_version INTEGER NOT NULL CHECK (schema_version = 1),
    held INTEGER NOT NULL CHECK (held IN (0, 1)),
    generation INTEGER NOT NULL CHECK (typeof(generation) = 'integer' AND generation >= 0 AND generation <= 9223372036854775807),
    paused_at TEXT,
    resumed_at TEXT,
    updated_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    release_pending_generation INTEGER CHECK (release_pending_generation >= 0),
    admission_journal_json TEXT NOT NULL
);
CREATE TABLE task_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                agent TEXT NOT NULL,
                session_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'completed',
                output_summary TEXT,
                decision_json TEXT,
                confidence_score INTEGER,
                learnings TEXT,
                risks_flagged TEXT,
                duration_seconds INTEGER,
                token_count INTEGER,
                estimated_cost REAL,
                output_dir TEXT,
                created_at TEXT NOT NULL
            , waiting_on_job_ids TEXT, verdict TEXT, local_ci TEXT);
INSERT INTO "task_results" VALUES(1,'s3-source','s3_manager','s3-source-session','completed',NULL,'{"action":"workflow_start","workflows":[{"definition":{"capabilities":"workflow-sequential-capabilities@2","compiler":"workflow-sequential-compiler@2","definition_digest":"ac5873b24a043a685d8f06c8d8bdf13d8ab0fcb222fab13b417b4444e831633b","identity":"release/synthetic/assignments","interpreter":"workflow-sequential-interpreter@2","source_digest":"ac5873b24a043a685d8f06c8d8bdf13d8ab0fcb222fab13b417b4444e831633b","validator":"workflow-sequential-validator@2","version":1},"format":"workflow-sequential-start@2","inputs":[],"lower_limits":{"max_events":8,"max_recoveries":0,"max_visits":3},"operation_key":"s5-start-A","request":"Private assignment goal","role_overrides":[{"principal":"s3_author","role":"developer"},{"principal":"s3_manager","role":"manager"},{"principal":"s3_review","role":"reviewer"}],"settings":{"generation":1,"snapshot_digest":"a07f3d4f44c0fd15f7eafe8d411e1f14d3af1ef15911e1e3a7cb1b6a40835b3b"},"step_overrides":[]},{"definition":{"capabilities":"workflow-sequential-capabilities@2","compiler":"workflow-sequential-compiler@2","definition_digest":"ac5873b24a043a685d8f06c8d8bdf13d8ab0fcb222fab13b417b4444e831633b","identity":"release/synthetic/assignments","interpreter":"workflow-sequential-interpreter@2","source_digest":"ac5873b24a043a685d8f06c8d8bdf13d8ab0fcb222fab13b417b4444e831633b","validator":"workflow-sequential-validator@2","version":1},"format":"workflow-sequential-start@2","inputs":[],"lower_limits":{"max_events":8,"max_recoveries":0,"max_visits":3},"operation_key":"s5-start-B","request":"Private assignment goal","role_overrides":[{"principal":"s3_author","role":"developer"},{"principal":"s3_manager","role":"manager"},{"principal":"s3_review","role":"reviewer"}],"settings":{"generation":1,"snapshot_digest":"a07f3d4f44c0fd15f7eafe8d411e1f14d3af1ef15911e1e3a7cb1b6a40835b3b"},"step_overrides":[]}]}',80,NULL,NULL,NULL,NULL,NULL,NULL,'2026-12-12T07:09:11.806968+00:00',NULL,NULL,NULL);
INSERT INTO "task_results" VALUES(2,'s3-source','s3_manager','s6-historical-consume','completed',NULL,'{"action":"workflow_wait","consume_notifications":["seq-wake-c0be99a58724539859d31814d8bb5fe7d228dd0523822462597db604531045a4"]}',NULL,NULL,NULL,NULL,NULL,NULL,NULL,'2026-11-20T00:00:00+00:00',NULL,NULL,NULL);
CREATE TABLE tasks (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL DEFAULT 'pending',
                assigned_agent TEXT,
                team TEXT NOT NULL DEFAULT 'engineering',
                brief TEXT NOT NULL,
                task_type TEXT NOT NULL DEFAULT 'task',
                revision_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT,
                parent_task_id TEXT,
                final_output_summary TEXT,
                final_output_dir TEXT,
                executor_pid INTEGER
            , block_kind TEXT, note TEXT, orchestration_step_count INTEGER DEFAULT 0, cancelled_at TEXT, revisit_of_task_id TEXT, last_heartbeat TEXT, session_timeout_seconds INTEGER, model_override TEXT, reasoning_effort_override TEXT, override_source TEXT, blocked_on_job_ids TEXT, dispatched_from_thread_id TEXT, active_chain TEXT, active_fanout TEXT, current_session_id TEXT, zombie_flagged_at TEXT);
INSERT INTO "tasks" VALUES('s3-source','in_progress','s3_manager','engineering','Private source','task',0,'2026-12-12T07:09:11.806968+00:00','2026-12-12T07:09:11.806972+00:00',NULL,'s5-parent',NULL,NULL,NULL,NULL,NULL,0,NULL,NULL,NULL,NULL,'gpt-5-initiator','low','manager',NULL,NULL,NULL,NULL,'s6-historical-consume',NULL);
INSERT INTO "tasks" VALUES('s5-parent','in_progress','s3_manager','engineering','Wider goal','task',0,'2026-12-12T07:09:11.808821+00:00','2026-12-12T07:09:11.808822+00:00',NULL,NULL,NULL,NULL,NULL,'delegated',NULL,0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "tasks" VALUES('TASK-001','pending','s3_manager','engineering','Workflow run: RUN-1
Sequential structural carrier; no host execution.','subtask',0,'2026-12-12T07:09:11.895097+00:00','2026-12-12T07:09:11.895101+00:00',NULL,'s3-source',NULL,NULL,NULL,NULL,NULL,0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "tasks" VALUES('TASK-002','failed','s3_author','engineering','Workflow run: RUN-1
Follow the bound generic node brief.','subtask',0,'2026-12-12T07:09:11.895105+00:00','2026-12-12T07:09:11.895105+00:00','2026-11-19T00:00:00+00:00','TASK-001',NULL,NULL,NULL,NULL,NULL,0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'private-session-1',NULL);
INSERT INTO "tasks" VALUES('TASK-003','pending','s3_manager','engineering','Workflow run: RUN-2
Sequential structural carrier; no host execution.','subtask',0,'2026-12-12T07:09:11.897131+00:00','2026-12-12T07:09:11.897132+00:00',NULL,'s3-source',NULL,NULL,NULL,NULL,NULL,0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO "tasks" VALUES('TASK-004','pending','s3_author','engineering','Workflow run: RUN-2
Follow the bound generic node brief.','subtask',0,'2026-12-12T07:09:11.897135+00:00','2026-12-12T07:09:11.897135+00:00',NULL,'TASK-003',NULL,NULL,NULL,NULL,NULL,0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
CREATE TABLE team_move_operations (
    operation_id TEXT NOT NULL PRIMARY KEY CHECK(length(operation_id) BETWEEN 1 AND 256),
    schema_version INTEGER NOT NULL CHECK(typeof(schema_version)='integer' AND schema_version=1),
    org_slug TEXT NOT NULL CHECK(length(org_slug) BETWEEN 1 AND 256),
    principal TEXT NOT NULL CHECK(principal='founder'),
    operation_key TEXT NOT NULL UNIQUE CHECK(length(operation_key) BETWEEN 1 AND 256),
    request_bytes BLOB NOT NULL CHECK(typeof(request_bytes)='blob' AND length(request_bytes) BETWEEN 1 AND 2097152),
    request_digest TEXT NOT NULL CHECK(length(request_digest)=64 AND request_digest NOT GLOB '*[^0-9a-f]*'),
    admission_bytes BLOB NOT NULL CHECK(typeof(admission_bytes)='blob' AND length(admission_bytes) BETWEEN 1 AND 2097152),
    phase TEXT NOT NULL CHECK(phase IN ('waiting','commit_decided','fenced','reset','canonical','context','publish','repair_required','complete','refused','abandoned')),
    state_revision INTEGER NOT NULL CHECK(typeof(state_revision)='integer' AND state_revision BETWEEN 1 AND 9223372036854775807),
    active_slot INTEGER UNIQUE CHECK(active_slot IS NULL OR (typeof(active_slot)='integer' AND active_slot=1)),
    decision_bytes BLOB CHECK(decision_bytes IS NULL OR (typeof(decision_bytes)='blob' AND length(decision_bytes) BETWEEN 1 AND 2097152)),
    progress_bytes BLOB NOT NULL CHECK(typeof(progress_bytes)='blob' AND length(progress_bytes) BETWEEN 1 AND 2097152),
    diagnostic_bytes BLOB CHECK(diagnostic_bytes IS NULL OR (typeof(diagnostic_bytes)='blob' AND length(diagnostic_bytes) BETWEEN 1 AND 16384)),
    diagnostic_digest TEXT CHECK(diagnostic_digest IS NULL OR (length(diagnostic_digest)=64 AND diagnostic_digest NOT GLOB '*[^0-9a-f]*')),
    resume_phase TEXT CHECK(resume_phase IN ('commit_decided','fenced','reset','canonical','context','publish')),
    receipt_bytes BLOB CHECK(receipt_bytes IS NULL OR (typeof(receipt_bytes)='blob' AND length(receipt_bytes) BETWEEN 1 AND 16384)),
    receipt_digest TEXT CHECK(receipt_digest IS NULL OR (length(receipt_digest)=64 AND receipt_digest NOT GLOB '*[^0-9a-f]*')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK((phase IN ('complete','refused','abandoned') AND active_slot IS NULL AND receipt_bytes IS NOT NULL AND receipt_digest IS NOT NULL)
       OR (phase NOT IN ('complete','refused','abandoned') AND active_slot=1 AND receipt_bytes IS NULL AND receipt_digest IS NULL)),
    CHECK((phase IN ('waiting','refused','abandoned') AND decision_bytes IS NULL)
       OR (phase NOT IN ('waiting','refused','abandoned') AND decision_bytes IS NOT NULL)),
    CHECK((diagnostic_bytes IS NULL AND diagnostic_digest IS NULL)
       OR (diagnostic_bytes IS NOT NULL AND diagnostic_digest IS NOT NULL)),
    CHECK((phase='repair_required' AND resume_phase IS NOT NULL AND diagnostic_bytes IS NOT NULL)
       OR (phase!='repair_required' AND resume_phase IS NULL))
);
CREATE TABLE thread_exchange_deferrals (
                thread_id        TEXT NOT NULL,
                exchange_id      INTEGER NOT NULL,
                agent_name       TEXT NOT NULL,
                state            TEXT NOT NULL CHECK (state IN ('held','released','suppressed')),
                created_at       TEXT NOT NULL,
                released_at      TEXT,
                mint_token_prefix TEXT,
                catchup_pending  INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (thread_id, exchange_id, agent_name),
                FOREIGN KEY (thread_id, exchange_id)
                    REFERENCES thread_reply_exchange(thread_id, exchange_id)
            );
CREATE TABLE thread_file_bind_intents_v1 (
        actor_id TEXT NOT NULL, send_id TEXT NOT NULL, operation_id TEXT NOT NULL,
        attachment_id TEXT NOT NULL, thread_id TEXT NOT NULL, identity_json TEXT NOT NULL,
        sha256 TEXT NOT NULL, phase TEXT NOT NULL CHECK(phase IN ('intent','committed','returned','held')),
        PRIMARY KEY(actor_id,send_id,operation_id),
        FOREIGN KEY(actor_id,send_id) REFERENCES thread_message_operations_v1(actor_id,send_id));
CREATE TABLE thread_file_operations_v1 (
 operation_id TEXT NOT NULL PRIMARY KEY,
 actor_id TEXT NOT NULL,
 proof_kind TEXT NOT NULL CHECK(proof_kind IN ('founder','task','invocation')),
 task_id TEXT,
 session_id TEXT,
 proof_thread_id TEXT,
 invocation_id INTEGER,
 destination_json TEXT NOT NULL,
 draft_id TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('checking','storing','finalizing','ready','bound','cancelling','failed','cancelled','expired','held')),
 revision INTEGER NOT NULL CHECK(revision>=0),
 created_at REAL NOT NULL,
 last_byte_at REAL NOT NULL,
 expires_at REAL NOT NULL,
 reserved_bytes INTEGER NOT NULL CHECK(reserved_bytes>=0 AND reserved_bytes<=1000000000),
 check_bytes INTEGER NOT NULL CHECK(check_bytes>=0 AND check_bytes<=1000000000),
 store_bytes INTEGER NOT NULL CHECK(store_bytes>=0 AND store_bytes<=1000000000),
 error_code TEXT,
 metadata_json TEXT,
 size_bytes INTEGER,
 manifest BLOB,
 sha256 TEXT,
 snapshot_revision INTEGER,
 snapshot_availability TEXT,
 attachment_id TEXT UNIQUE,
 create_intent INTEGER NOT NULL CHECK(create_intent IN (0,1)),
 device INTEGER,
 inode INTEGER,
 extent_bytes INTEGER,
 mtime_ns INTEGER,
 ctime_ns INTEGER,
 cleanup_state TEXT NOT NULL CHECK(cleanup_state IN ('none','pending','absent','held')),
 writer_id TEXT,
 cancel_requested INTEGER NOT NULL CHECK(cancel_requested IN (0,1)),
 pinned_send_id TEXT,
 send_id TEXT,
 thread_id TEXT,
 message_seq INTEGER,
 CHECK((proof_kind='founder' AND task_id IS NULL AND session_id IS NULL AND proof_thread_id IS NULL AND invocation_id IS NULL)
    OR (proof_kind='task' AND task_id IS NOT NULL AND session_id IS NOT NULL AND proof_thread_id IS NULL AND invocation_id IS NULL)
    OR (proof_kind='invocation' AND task_id IS NULL AND session_id IS NULL AND proof_thread_id IS NOT NULL
        AND invocation_id IS NOT NULL AND invocation_id>0)),
 CHECK((manifest IS NULL AND metadata_json IS NULL AND size_bytes IS NULL AND sha256 IS NULL
        AND snapshot_revision IS NULL AND snapshot_availability IS NULL AND attachment_id IS NULL AND create_intent=0
        AND device IS NULL AND inode IS NULL AND extent_bytes IS NULL AND mtime_ns IS NULL AND ctime_ns IS NULL AND store_bytes=0)
    OR (manifest IS NOT NULL AND metadata_json IS NOT NULL AND size_bytes IS NOT NULL AND size_bytes>=0 AND size_bytes<=1000000000
        AND sha256 IS NOT NULL AND snapshot_revision IS NOT NULL AND snapshot_availability IS NOT NULL
        AND snapshot_availability IN ('available','key_locked')
        AND attachment_id IS NOT NULL AND typeof(manifest)='blob'
        AND length(manifest)=((size_bytes+2097151)/2097152)*36
        AND length(sha256)=64 AND sha256 NOT GLOB '*[^0-9a-f]*' AND store_bytes<=size_bytes)),
 CHECK(state NOT IN ('storing','finalizing','ready','bound') OR manifest IS NOT NULL),
 CHECK(state!='bound' OR (send_id IS NOT NULL AND thread_id IS NOT NULL AND message_seq IS NOT NULL AND pinned_send_id IS NULL))
);
CREATE TABLE thread_file_usage_v1 (
 usage_id TEXT NOT NULL PRIMARY KEY,
 kind TEXT NOT NULL CHECK(kind IN ('epoch','reservation','object','cursor')),
 epoch INTEGER NOT NULL CHECK(epoch>=0),
 operation_id TEXT UNIQUE REFERENCES thread_file_operations_v1(operation_id),
 reserved_bytes INTEGER NOT NULL CHECK(reserved_bytes>=0),
 materialized_bytes INTEGER NOT NULL CHECK(materialized_bytes>=0),
 held_bytes INTEGER NOT NULL CHECK(held_bytes>=0),
 requested_bytes INTEGER NOT NULL DEFAULT 0 CHECK(requested_bytes>=0),
 disk_reserved_bytes INTEGER NOT NULL DEFAULT 0 CHECK(disk_reserved_bytes>=0),
 initial_disk_bytes INTEGER NOT NULL DEFAULT 0 CHECK(initial_disk_bytes>=0),
 disk_floor_bytes INTEGER NOT NULL DEFAULT 0 CHECK(disk_floor_bytes>=0),
 inode_reserved INTEGER NOT NULL DEFAULT 0 CHECK(inode_reserved IN (0,1)),
 settlement TEXT NOT NULL DEFAULT 'active' CHECK(settlement IN ('active','complete','held','released')),
 reserve_json TEXT,
 materializations_json TEXT NOT NULL DEFAULT '{}',
 release_json TEXT,
 device INTEGER,
 inode INTEGER,
 extent_bytes INTEGER,
 identity_json TEXT,
 cursor_json TEXT,
 complete INTEGER NOT NULL CHECK(complete IN (0,1)),
 released INTEGER NOT NULL CHECK(released IN (0,1)),
 updated_at REAL NOT NULL,
 CHECK(released=0 OR (reserved_bytes=0 AND materialized_bytes=0 AND held_bytes=0 AND disk_reserved_bytes=0 AND inode_reserved=0 AND settlement='released'))
);
CREATE TABLE thread_guests (
                guest_id TEXT PRIMARY KEY,
                thread_id TEXT NOT NULL REFERENCES threads(id),
                app_id TEXT NOT NULL CHECK (app_id IN ('codex_desktop', 'claude_desktop')),
                label_ordinal INTEGER NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('invited', 'joined', 'ended')),
                ended_cause TEXT CHECK (ended_cause IN ('revoked', 'expired', 'thread_archived', 'invite_lapsed')),
                read_from_seq INTEGER NOT NULL DEFAULT 0,
                invite_sha256 TEXT,
                invite_expires_at TEXT,
                invite_wrong_count INTEGER NOT NULL DEFAULT 0,
                token_sha256 TEXT,
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                joined_at TEXT,
                expires_at TEXT NOT NULL,
                ended_at TEXT,
                last_seen_at TEXT,
                last_read_seq INTEGER NOT NULL DEFAULT 0,
                client_info TEXT
            );
CREATE TABLE thread_invocation_dispatches (
                id INTEGER PRIMARY KEY,
                invocation_token TEXT NOT NULL,
                task_id TEXT NOT NULL UNIQUE,
                request_digest TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(invocation_token, request_digest)
            );
CREATE TABLE thread_invocations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id TEXT NOT NULL,
                agent_name TEXT NOT NULL,
                invocation_token TEXT NOT NULL UNIQUE,
                triggering_seq INTEGER NOT NULL,
                purpose TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                enqueued_at TEXT NOT NULL,
                started_at TEXT,
                consumed_at TEXT,
                session_id TEXT,
                executor TEXT,
                model TEXT,
                reply_message_seq INTEGER,
                dispatched_task_id TEXT,
                decline_reason TEXT,
                FOREIGN KEY (thread_id) REFERENCES threads(id)
            );
CREATE TABLE thread_message_attachments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id TEXT NOT NULL,
                message_seq INTEGER NOT NULL,
                ordinal INTEGER NOT NULL,
                artifact_name TEXT NOT NULL,
                display_name TEXT NOT NULL,
                size_bytes INTEGER,
                content_type TEXT,
                uploaded_by TEXT NOT NULL,
                created_at TEXT NOT NULL, thread_attachment_id TEXT,
                FOREIGN KEY (thread_id) REFERENCES threads(id),
                UNIQUE(thread_id, message_seq, ordinal)
            );
CREATE TABLE thread_message_operations_v1 (
        actor_id TEXT NOT NULL, send_id TEXT NOT NULL, owner_json TEXT NOT NULL,
        control_json TEXT NOT NULL, operation_ids_json TEXT NOT NULL,
        request_digest TEXT, state TEXT NOT NULL CHECK(state IN ('checking','committing','committed','failed','held')),
        thread_id TEXT, message_seq INTEGER, result_json TEXT, error_json TEXT, http_status INTEGER,
        PRIMARY KEY(actor_id,send_id),
        CHECK((state='committed' AND request_digest IS NOT NULL AND thread_id IS NOT NULL
            AND message_seq IS NOT NULL AND result_json IS NOT NULL AND http_status=200) OR state!='committed'));
CREATE TABLE thread_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                speaker TEXT NOT NULL,
                kind TEXT NOT NULL,
                body_markdown TEXT,
                addressed_to_json TEXT,
                decline_reason TEXT,
                system_payload_json TEXT,
                sent_from_task_id TEXT,
                mentions_json TEXT,
                created_at TEXT NOT NULL, addresses_founder INTEGER,
                FOREIGN KEY (thread_id) REFERENCES threads(id)
            );
CREATE TABLE thread_participants (
                thread_id TEXT NOT NULL,
                agent_name TEXT NOT NULL,
                added_at TEXT NOT NULL,
                added_by TEXT NOT NULL,
                agent_session_id TEXT,
                last_resumed_seq INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (thread_id, agent_name),
                FOREIGN KEY (thread_id) REFERENCES threads(id)
            );
CREATE TABLE thread_reply_breaker_episodes (
                thread_id TEXT NOT NULL,
                agent_name TEXT NOT NULL,
                executor_key TEXT NOT NULL,
                episode_id TEXT NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('closed','open','probe')),
                consecutive_failures INTEGER NOT NULL DEFAULT 0
                    CHECK (consecutive_failures >= 0),
                opened_at TEXT,
                cooldown_until TEXT,
                probe_lease_id TEXT,
                last_failure_category TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (thread_id, agent_name, executor_key),
                UNIQUE (episode_id),
                FOREIGN KEY (thread_id) REFERENCES threads(id)
            );
CREATE TABLE thread_reply_breaker_receipts (
                invocation_token TEXT PRIMARY KEY,
                episode_id TEXT NOT NULL,
                outcome TEXT NOT NULL CHECK (outcome IN ('failure','success')),
                failure_category TEXT,
                recorded_at TEXT NOT NULL
            );
CREATE TABLE thread_reply_delivery_state (
                thread_id TEXT NOT NULL,
                agent_name TEXT NOT NULL,
                acknowledged_through_seq INTEGER NOT NULL DEFAULT 0,
                required_through_seq INTEGER NOT NULL DEFAULT 0,
                queued_invocation_token TEXT,
                running_invocation_token TEXT,
                running_from_seq INTEGER,
                running_through_seq INTEGER,
                last_terminal_reason TEXT,
                last_terminal_at TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (thread_id, agent_name),
                FOREIGN KEY (thread_id) REFERENCES threads(id)
            );
CREATE TABLE thread_reply_exchange (
                thread_id        TEXT NOT NULL,
                exchange_id      INTEGER NOT NULL,
                state            TEXT NOT NULL CHECK (state IN ('open','released','suppressed')),
                open_seq         INTEGER NOT NULL,
                close_seq        INTEGER NOT NULL,
                opened_at        TEXT NOT NULL,
                last_activity_at TEXT NOT NULL,
                closed_at        TEXT,
                close_reason     TEXT CHECK (close_reason IN
                    ('quiescence','max_priority_wait','founder_aborted',
                     'thread_archived','participant_removed','corrupt')),
                deferred_count   INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (thread_id, exchange_id),
                FOREIGN KEY (thread_id) REFERENCES threads(id)
            );
CREATE TABLE thread_scoped_attachments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                attachment_id TEXT NOT NULL UNIQUE,
                thread_id TEXT NOT NULL,
                display_name TEXT NOT NULL,
                size_bytes INTEGER,
                content_type TEXT,
                uploaded_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (thread_id) REFERENCES threads(id)
            );
CREATE TABLE threads (
                id TEXT PRIMARY KEY,
                subject TEXT NOT NULL,
                started_at TEXT NOT NULL,
                archived_at TEXT,
                status TEXT NOT NULL DEFAULT 'open',
                forwarded_from_id TEXT,
                forwarded_from_kind TEXT,
                turn_cap INTEGER NOT NULL DEFAULT 500,
                turns_used INTEGER NOT NULL DEFAULT 0,
                summary TEXT,
                transcript_path TEXT,
                pinned_at TEXT,
                mention_routing_enabled INTEGER NOT NULL DEFAULT 1
            , composed_by TEXT NOT NULL DEFAULT 'founder', composed_from_task_id TEXT, composed_from_dream_id TEXT, resolved_seq INTEGER, resolved_by TEXT, resolved_at TEXT, resolved_from_task_id TEXT, resolution_next_owner TEXT);
CREATE TABLE work_hours (
                id TEXT PRIMARY KEY,
                agent_name TEXT NOT NULL,
                local_date TEXT NOT NULL,
                slot TEXT NOT NULL,
                mode TEXT NOT NULL,
                scheduled_for TEXT NOT NULL,
                started_at TEXT,
                ended_at TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                routine_count INTEGER NOT NULL DEFAULT 0,
                dropped_count INTEGER NOT NULL DEFAULT 0,
                spawned_task_ids TEXT,
                spawned_task_count INTEGER NOT NULL DEFAULT 0,
                summary TEXT,
                transcript_path TEXT,
                session_id TEXT,
                error TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(agent_name, local_date, slot)
            );
CREATE TABLE workflow_activation_operations (org_slug TEXT NOT NULL, principal TEXT NOT NULL, operation_key TEXT NOT NULL, request_digest TEXT NOT NULL, activation_id TEXT NOT NULL REFERENCES workflow_activations(id), PRIMARY KEY(org_slug,principal,operation_key));
CREATE TABLE workflow_activations (id TEXT PRIMARY KEY, instance_id TEXT NOT NULL REFERENCES workflow_instances(id), activation_revision INTEGER NOT NULL CHECK(activation_revision>0), template_identity_id TEXT NOT NULL REFERENCES workflow_template_identities(id), template_version_id TEXT NOT NULL REFERENCES workflow_template_versions(id), authority_namespace TEXT NOT NULL, authority_generation INTEGER NOT NULL CHECK(authority_generation>0), authority_digest TEXT NOT NULL, request_digest TEXT NOT NULL, activated_by TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('active','superseded')), created_at TEXT NOT NULL, UNIQUE(instance_id,activation_revision));
CREATE TABLE workflow_active_activations (instance_id TEXT PRIMARY KEY REFERENCES workflow_instances(id), activation_id TEXT NOT NULL UNIQUE REFERENCES workflow_activations(id), activation_revision INTEGER NOT NULL CHECK(activation_revision>0));
CREATE TABLE workflow_active_authorizations (namespace TEXT PRIMARY KEY, authorization_revision_id TEXT NOT NULL REFERENCES workflow_authorization_revisions(id));
CREATE TABLE workflow_adapter_versions (version INTEGER PRIMARY KEY CHECK(version=1));
INSERT INTO "workflow_adapter_versions" VALUES(1);
CREATE TABLE workflow_admission_records (id TEXT PRIMARY KEY, namespace TEXT NOT NULL, generation INTEGER NOT NULL CHECK(generation>0), request_digest TEXT NOT NULL, admitted_by TEXT NOT NULL, UNIQUE(namespace,id), FOREIGN KEY(namespace) REFERENCES workflow_authority_pointers(namespace));
CREATE TABLE workflow_author_handoffs (
  id TEXT NOT NULL PRIMARY KEY CHECK(typeof(id)='text' AND length(id) BETWEEN 1 AND 128),
  intent_id TEXT NOT NULL UNIQUE REFERENCES workflow_draft_dispatch_intents(id),
  instance_id TEXT NOT NULL REFERENCES workflow_instances(id),
  org_slug TEXT NOT NULL CHECK(typeof(org_slug)='text' AND length(org_slug) BETWEEN 1 AND 40),
  principal TEXT NOT NULL CHECK(typeof(principal)='text' AND length(principal) BETWEEN 1 AND 128),
  source_task_id TEXT NOT NULL REFERENCES tasks(id),
  source_session_id TEXT NOT NULL CHECK(typeof(source_session_id)='text' AND length(source_session_id) BETWEEN 1 AND 128),
  operation_key TEXT NOT NULL CHECK(typeof(operation_key)='text' AND length(operation_key) BETWEEN 1 AND 128),
  revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision=1),
  submission_id TEXT NOT NULL UNIQUE CHECK(typeof(submission_id)='text' AND length(submission_id) BETWEEN 1 AND 128),
  candidate_bytes BLOB NOT NULL CHECK(typeof(candidate_bytes)='blob' AND length(candidate_bytes) BETWEEN 1 AND 1048576),
  candidate_digest TEXT NOT NULL CHECK(typeof(candidate_digest)='text' AND length(candidate_digest)=64 AND candidate_digest NOT GLOB '*[^0-9a-f]*'),
  request_bytes BLOB NOT NULL CHECK(typeof(request_bytes)='blob' AND length(request_bytes) BETWEEN 1 AND 2097152),
  request_digest TEXT NOT NULL CHECK(typeof(request_digest)='text' AND length(request_digest)=64 AND request_digest NOT GLOB '*[^0-9a-f]*'),
  admission_bytes BLOB NOT NULL CHECK(typeof(admission_bytes)='blob' AND length(admission_bytes) BETWEEN 1 AND 16777216),
  admission_digest TEXT NOT NULL UNIQUE CHECK(typeof(admission_digest)='text' AND length(admission_digest)=64 AND admission_digest NOT GLOB '*[^0-9a-f]*'),
  created_at TEXT NOT NULL CHECK(typeof(created_at)='text' AND length(created_at)=27),
  UNIQUE(org_slug,principal,operation_key),
  UNIQUE(instance_id,revision)
);
CREATE TABLE workflow_authority_pointers (namespace TEXT PRIMARY KEY, current_generation INTEGER NOT NULL CHECK(current_generation>=0), journal_id TEXT, snapshot_digest TEXT, state TEXT NOT NULL CHECK(state IN ('ready','fenced')), profile_fence INTEGER NOT NULL DEFAULT 0 CHECK(profile_fence>=0), CHECK((current_generation=0 AND journal_id IS NULL AND snapshot_digest IS NULL) OR (current_generation>0 AND journal_id IS NOT NULL AND snapshot_digest IS NOT NULL)));
INSERT INTO "workflow_authority_pointers" VALUES('org/scratch',1,'WAJ-7f48dd3f9aa744fb951b9bccd3a05ffb','c4762f80c5b26a6eae40f5e843c3181bf78c831a6a4ea7dade094df4c9007194','ready',0);
CREATE TABLE workflow_authorization_revisions (id TEXT PRIMARY KEY, namespace TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0), authority_bytes BLOB NOT NULL, authority_digest TEXT NOT NULL UNIQUE, source_pin TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(namespace,revision));
CREATE TABLE workflow_binding_snapshots (id TEXT PRIMARY KEY, template_version_id TEXT NOT NULL REFERENCES workflow_template_versions(id), authorization_revision_id TEXT NOT NULL REFERENCES workflow_authorization_revisions(id), binding_bytes BLOB NOT NULL, binding_digest TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL);
CREATE TABLE workflow_coding_attempts (
  id TEXT PRIMARY KEY,
  instance_id TEXT NOT NULL REFERENCES workflow_coding_runs(instance_id),
  revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision BETWEEN 1 AND 3),
  stage TEXT NOT NULL CHECK(stage IN ('development','code_review','qa','manager_closeout')),
  attempt_sequence INTEGER NOT NULL CHECK(typeof(attempt_sequence)='integer' AND attempt_sequence>0),
  assignment_generation INTEGER NOT NULL CHECK(typeof(assignment_generation)='integer' AND assignment_generation>0),
  predecessor_id TEXT REFERENCES workflow_coding_attempts(id),
  task_id TEXT NOT NULL UNIQUE REFERENCES tasks(id),
  principal TEXT NOT NULL,
  session_id TEXT,
  result_id INTEGER UNIQUE REFERENCES task_results(id),
  submission_id TEXT REFERENCES workflow_submissions(id),
  review_request_id TEXT UNIQUE REFERENCES workflow_review_requests(id),
  state TEXT NOT NULL CHECK(state IN ('queued','claimed','running','uncertain','blocked','failed','completed','cancelled','superseded')),
  scope_bytes BLOB NOT NULL CHECK(typeof(scope_bytes)='blob' AND length(scope_bytes) BETWEEN 1 AND 1048576),
  scope_digest TEXT NOT NULL UNIQUE,
  UNIQUE(instance_id,revision,stage,attempt_sequence),
  UNIQUE(instance_id,stage,assignment_generation),
  CHECK(predecessor_id IS NULL OR predecessor_id!=id)
);
CREATE TABLE workflow_coding_events (
  id TEXT PRIMARY KEY,
  instance_id TEXT NOT NULL REFERENCES workflow_coding_runs(instance_id),
  event_seq INTEGER NOT NULL CHECK(typeof(event_seq)='integer' AND event_seq>0),
  attempt_id TEXT REFERENCES workflow_coding_attempts(id),
  org_slug TEXT NOT NULL,
  principal TEXT NOT NULL,
  operation_key TEXT NOT NULL,
  request_digest TEXT NOT NULL,
  event_kind TEXT NOT NULL CHECK(event_kind IN ('run_started','stage_queued','session_bound','launch_reserved','launch_observed','artifact_staged','review_staged','callback_recorded','terminal_recorded','advance','return','replacement','held','paused','resumed','cancelled','ci_observed','merge_reserved','merge_observed','contribution_recorded','host_reconciled','cleanup_settled','manager_completed','manager_control_queued','manager_control_session_bound','manager_control_launch_reserved','manager_control_launch_observed','manager_control_selected','manager_control_callback_recorded','manager_control_terminal_recorded','manager_control_cleanup_settled','manager_control_settled')),
  previous_digest TEXT,
  event_bytes BLOB NOT NULL CHECK(typeof(event_bytes)='blob' AND length(event_bytes) BETWEEN 1 AND 16777216),
  event_digest TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  UNIQUE(instance_id,event_seq),
  UNIQUE(org_slug,principal,operation_key)
);
CREATE TABLE workflow_coding_mappings (
  id TEXT PRIMARY KEY,
  org_slug TEXT NOT NULL,
  release_identity TEXT NOT NULL CHECK(release_identity='release/happyranch/coding'),
  generation INTEGER NOT NULL CHECK(typeof(generation)='integer' AND generation>0),
  principal TEXT NOT NULL,
  operation_key TEXT NOT NULL,
  request_digest TEXT NOT NULL,
  mapping_bytes BLOB NOT NULL CHECK(typeof(mapping_bytes)='blob' AND length(mapping_bytes) BETWEEN 1 AND 1048576),
  mapping_digest TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  UNIQUE(org_slug,release_identity,generation),
  UNIQUE(org_slug,principal,operation_key)
);
CREATE TABLE workflow_coding_runs (
  instance_id TEXT PRIMARY KEY REFERENCES workflow_instances(id),
  mapping_id TEXT NOT NULL REFERENCES workflow_coding_mappings(id),
  cas_version INTEGER NOT NULL CHECK(typeof(cas_version)='integer' AND cas_version>0),
  current_revision INTEGER NOT NULL CHECK(typeof(current_revision)='integer' AND current_revision BETWEEN 0 AND 3),
  state TEXT NOT NULL CHECK(state IN ('development','code_review','qa','manager_closeout','held','complete','cancelled')),
  current_attempt_id TEXT REFERENCES workflow_coding_attempts(id),
  last_event_id TEXT REFERENCES workflow_coding_events(id),
  UNIQUE(instance_id,current_attempt_id)
);
CREATE TABLE workflow_contexts (id TEXT PRIMARY KEY, binding_snapshot_id TEXT NOT NULL REFERENCES workflow_binding_snapshots(id), context_bytes BLOB NOT NULL, context_digest TEXT NOT NULL UNIQUE, source_kind TEXT NOT NULL, source_id TEXT NOT NULL);
CREATE TABLE workflow_current_assignments (instance_id TEXT NOT NULL REFERENCES workflow_instances(id), role_key TEXT NOT NULL, principal TEXT NOT NULL, task_id TEXT NOT NULL, session_id TEXT NOT NULL, result_id TEXT NOT NULL, generation INTEGER NOT NULL CHECK(generation>0), lifecycle TEXT NOT NULL CHECK(lifecycle='completed'), PRIMARY KEY(instance_id,role_key), FOREIGN KEY(instance_id,task_id,session_id,result_id) REFERENCES workflow_task_results(instance_id,task_id,session_id,id));
CREATE TABLE workflow_cutover_events (id TEXT PRIMARY KEY, event_seq INTEGER NOT NULL UNIQUE CHECK(event_seq>0), state_before TEXT, state_after TEXT NOT NULL, operation_key TEXT, event_digest TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL);
INSERT INTO "workflow_cutover_events" VALUES('cutover-event-1',1,NULL,'installed_legacy_only',NULL,'6d92b1079a7c1edb8697449b956fa77b2b5a89dcafc24ec3782c601653a82aab','2026-12-12T07:09:10.116378+00:00');
CREATE TABLE workflow_cutover_state (singleton INTEGER PRIMARY KEY CHECK(singleton=1), schema_version INTEGER NOT NULL CHECK(schema_version=1), state TEXT NOT NULL CHECK(state IN ('installed_legacy_only','enable_requested','compatibility_verified','enabled','disable_requested','draining','drained')), recovery_owner TEXT NOT NULL CHECK(recovery_owner='workflow_cutover_reconciler'), generation INTEGER NOT NULL CHECK(generation>=1), operation_key TEXT, disable_reason TEXT, updated_at TEXT NOT NULL);
INSERT INTO "workflow_cutover_state" VALUES(1,1,'installed_legacy_only','workflow_cutover_reconciler',1,NULL,NULL,'2026-12-12T07:09:10.116378+00:00');
CREATE TABLE workflow_dispatch_callbacks (id TEXT PRIMARY KEY, outbox_id TEXT NOT NULL REFERENCES workflow_dispatch_outbox(id), task_id TEXT NOT NULL, session_id TEXT NOT NULL, result_id TEXT NOT NULL UNIQUE, result_digest TEXT NOT NULL, observed_revision INTEGER NOT NULL CHECK(observed_revision>0), accepted INTEGER NOT NULL CHECK(accepted IN (0,1)), disposition TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(outbox_id,task_id,session_id,result_id,result_digest));
CREATE TABLE workflow_dispatch_effects (id TEXT PRIMARY KEY, outbox_id TEXT NOT NULL REFERENCES workflow_dispatch_outbox(id), effect_key TEXT NOT NULL UNIQUE, effect_kind TEXT NOT NULL CHECK(effect_kind='host_launch_observed'), task_id TEXT NOT NULL, session_id TEXT NOT NULL, host_execution_id TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE workflow_dispatch_events (id TEXT PRIMARY KEY, operation_id TEXT NOT NULL REFERENCES workflow_dispatch_operations(id), event_seq INTEGER NOT NULL CHECK(event_seq>0), event_kind TEXT NOT NULL, state_before TEXT, state_after TEXT NOT NULL, event_bytes BLOB NOT NULL, event_digest TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(operation_id,event_seq), UNIQUE(operation_id,event_digest));
CREATE TABLE workflow_dispatch_operations (id TEXT PRIMARY KEY, org_slug TEXT NOT NULL, principal TEXT NOT NULL, operation_key TEXT NOT NULL, request_digest TEXT NOT NULL, instance_id TEXT NOT NULL REFERENCES workflow_instances(id), round_id TEXT NOT NULL REFERENCES workflow_rounds(id), request_id TEXT NOT NULL UNIQUE REFERENCES workflow_review_requests(id), state TEXT NOT NULL CHECK(state IN ('admitted','cancelled','completed')), created_at TEXT NOT NULL, UNIQUE(org_slug,principal,operation_key));
CREATE TABLE workflow_dispatch_outbox (id TEXT PRIMARY KEY, operation_id TEXT NOT NULL UNIQUE REFERENCES workflow_dispatch_operations(id), request_id TEXT NOT NULL UNIQUE REFERENCES workflow_review_requests(id), effect_key TEXT NOT NULL UNIQUE, authority_namespace TEXT NOT NULL, authority_generation INTEGER NOT NULL CHECK(authority_generation>0), authority_digest TEXT NOT NULL, artifact_revision INTEGER NOT NULL CHECK(artifact_revision>0), state TEXT NOT NULL CHECK(state IN ('queued','claimed','running','cancelled','uncertain','completed')), claim_token TEXT, claim_owner TEXT, host_launch_started INTEGER NOT NULL DEFAULT 0 CHECK(host_launch_started IN (0,1)), host_execution_key TEXT NOT NULL UNIQUE, host_execution_id TEXT, recovery_owner TEXT NOT NULL, last_error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, CHECK((state IN ('claimed','running','uncertain') AND claim_token IS NOT NULL) OR state NOT IN ('claimed','running','uncertain')), CHECK((state='running' AND host_execution_id IS NOT NULL) OR state!='running'));
CREATE TABLE workflow_document_revision_operations (
  id TEXT NOT NULL PRIMARY KEY CHECK(typeof(id)='text' AND length(id) BETWEEN 1 AND 128),
  instance_id TEXT NOT NULL REFERENCES workflow_instances(id),
  org_slug TEXT NOT NULL CHECK(typeof(org_slug)='text' AND length(org_slug) BETWEEN 1 AND 40),
  principal TEXT NOT NULL CHECK(principal='human:founder'),
  operation_key TEXT NOT NULL CHECK(typeof(operation_key)='text' AND length(operation_key) BETWEEN 1 AND 128),
  predecessor_submission_id TEXT NOT NULL UNIQUE REFERENCES workflow_submissions(id),
  predecessor_round_id TEXT NOT NULL UNIQUE REFERENCES workflow_rounds(id),
  expected_revision INTEGER NOT NULL CHECK(typeof(expected_revision)='integer' AND expected_revision=1),
  target_revision INTEGER NOT NULL CHECK(typeof(target_revision)='integer' AND target_revision=2),
  draft_intent_id TEXT NOT NULL UNIQUE REFERENCES workflow_draft_dispatch_intents(id),
  activation_id TEXT NOT NULL REFERENCES workflow_activations(id),
  binding_snapshot_id TEXT NOT NULL REFERENCES workflow_binding_snapshots(id),
  context_id TEXT NOT NULL UNIQUE REFERENCES workflow_contexts(id),
  authorization_revision_id TEXT NOT NULL REFERENCES workflow_authorization_revisions(id),
  request_bytes BLOB NOT NULL CHECK(typeof(request_bytes)='blob' AND length(request_bytes) BETWEEN 1 AND 1048576),
  request_digest TEXT NOT NULL CHECK(typeof(request_digest)='text' AND length(request_digest)=64 AND request_digest NOT GLOB '*[^0-9a-f]*'),
  admission_bytes BLOB NOT NULL CHECK(typeof(admission_bytes)='blob' AND length(admission_bytes) BETWEEN 1 AND 16777216),
  admission_digest TEXT NOT NULL UNIQUE CHECK(typeof(admission_digest)='text' AND length(admission_digest)=64 AND admission_digest NOT GLOB '*[^0-9a-f]*'),
  created_at TEXT NOT NULL CHECK(typeof(created_at)='text' AND length(created_at)=27),
  UNIQUE(org_slug,principal,operation_key),
  UNIQUE(instance_id,target_revision)
);
CREATE TABLE workflow_draft_adapter_versions (
  version INTEGER PRIMARY KEY CHECK(version=1)
);
INSERT INTO "workflow_draft_adapter_versions" VALUES(1);
CREATE TABLE workflow_draft_dispatch_events (
  id TEXT NOT NULL PRIMARY KEY,
  intent_id TEXT NOT NULL REFERENCES workflow_draft_dispatch_intents(id),
  event_seq INTEGER NOT NULL CHECK(event_seq>0),
  event_kind TEXT NOT NULL CHECK(event_kind IN
    ('admitted','claimed','requeued','launch_reserved','running','uncertain',
     'host_reconciled','cancel_requested','cancelled','failed','completed',
     'retired','callback_recorded','callback_rejected')),
  state_before TEXT CHECK(state_before IN
    ('queued','claimed','running','uncertain','cancelled','failed','completed')),
  state_after TEXT NOT NULL CHECK(state_after IN
    ('queued','claimed','running','uncertain','cancelled','failed','completed')),
  event_bytes BLOB NOT NULL CHECK(length(event_bytes)>0),
  event_digest TEXT NOT NULL,
  session_id TEXT,
  result_id INTEGER REFERENCES task_results(id),
  result_digest TEXT,
  callback_accepted INTEGER CHECK(callback_accepted IN (0,1)),
  disposition TEXT,
  created_at TEXT NOT NULL,
  UNIQUE(intent_id,event_seq),
  UNIQUE(intent_id,event_digest),
  CHECK((result_id IS NULL AND result_digest IS NULL AND callback_accepted IS NULL)
     OR (result_id IS NOT NULL AND session_id IS NOT NULL AND result_digest IS NOT NULL
         AND callback_accepted IS NOT NULL AND disposition IS NOT NULL)),
  CHECK(event_kind!='callback_recorded' OR (result_id IS NOT NULL AND callback_accepted=1)),
  CHECK(event_seq!=1 OR (event_kind='admitted' AND state_before IS NULL AND state_after='queued')),
  CHECK(event_seq=1 OR state_before IS NOT NULL)
);
CREATE TABLE workflow_draft_dispatch_intents (
  id TEXT NOT NULL PRIMARY KEY,
  instance_id TEXT NOT NULL REFERENCES workflow_instances(id),
  activation_id TEXT NOT NULL REFERENCES workflow_activations(id),
  activation_revision INTEGER NOT NULL CHECK(activation_revision>0),
  attempt_sequence INTEGER NOT NULL CHECK(attempt_sequence>0),
  predecessor_intent_id TEXT,
  admission_kind TEXT NOT NULL
    CHECK(admission_kind IN ('initial','retry','reassignment','reactivation','revision')),
  admission_principal TEXT NOT NULL,
  operation_key TEXT NOT NULL,
  request_bytes BLOB NOT NULL CHECK(length(request_bytes)>0),
  request_digest TEXT NOT NULL,
  task_id TEXT NOT NULL UNIQUE REFERENCES tasks(id),
  context_id TEXT NOT NULL REFERENCES workflow_contexts(id),
  binding_snapshot_id TEXT NOT NULL REFERENCES workflow_binding_snapshots(id),
  assigned_principal TEXT NOT NULL,
  assignment_generation INTEGER NOT NULL CHECK(assignment_generation>0),
  authority_namespace TEXT NOT NULL,
  authority_generation INTEGER NOT NULL CHECK(authority_generation>0),
  authority_digest TEXT NOT NULL,
  task_scope_bytes BLOB NOT NULL CHECK(length(task_scope_bytes)>0),
  task_scope_digest TEXT NOT NULL,
  effect_key TEXT NOT NULL UNIQUE,
  host_execution_key TEXT NOT NULL UNIQUE,
  is_current INTEGER NOT NULL CHECK(is_current IN (0,1)),
  state TEXT NOT NULL
    CHECK(state IN ('queued','claimed','running','uncertain','cancelled','failed','completed')),
  cancellation_requested INTEGER NOT NULL DEFAULT 0 CHECK(cancellation_requested IN (0,1)),
  claim_token TEXT,
  claim_owner TEXT,
  host_launch_started INTEGER NOT NULL DEFAULT 0 CHECK(host_launch_started IN (0,1)),
  host_execution_id TEXT,
  session_id TEXT,
  final_result_id INTEGER REFERENCES task_results(id),
  recovery_owner TEXT NOT NULL CHECK(recovery_owner='workflow_recovery'),
  last_error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(instance_id,attempt_sequence),
  UNIQUE(instance_id,assignment_generation),
  UNIQUE(id,instance_id),
  UNIQUE(instance_id,admission_principal,operation_key),
  FOREIGN KEY(predecessor_intent_id,instance_id)
    REFERENCES workflow_draft_dispatch_intents(id,instance_id),
  CHECK(predecessor_intent_id IS NULL OR predecessor_intent_id!=id),
  CHECK((attempt_sequence=1 AND predecessor_intent_id IS NULL
         AND admission_kind='initial' AND assignment_generation=1 AND activation_revision=1)
     OR (attempt_sequence>1 AND predecessor_intent_id IS NOT NULL AND admission_kind!='initial')),
  CHECK(is_current=1 OR state IN ('cancelled','failed','completed')),
  CHECK(state NOT IN ('claimed','running','uncertain')
        OR (claim_token IS NOT NULL AND claim_owner IS NOT NULL)),
  CHECK(state!='queued' OR (host_launch_started=0 AND host_execution_id IS NULL AND session_id IS NULL)),
  CHECK(state NOT IN ('running','completed')
        OR (host_launch_started=1 AND host_execution_id IS NOT NULL AND session_id IS NOT NULL)),
  CHECK(state!='completed' OR final_result_id IS NOT NULL),
  CHECK(final_result_id IS NULL OR session_id IS NOT NULL)
);
CREATE TABLE workflow_events (id TEXT PRIMARY KEY, instance_id TEXT NOT NULL REFERENCES workflow_instances(id), revision INTEGER NOT NULL CHECK(revision>0), event_kind TEXT NOT NULL CHECK(event_kind IN ('submitted','joined')), event_bytes BLOB NOT NULL, event_digest TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, UNIQUE(instance_id,revision,event_kind));
CREATE TABLE workflow_instance_contributors (instance_id TEXT NOT NULL REFERENCES workflow_instances(id), principal TEXT NOT NULL, source_task_id TEXT NOT NULL, source_session_id TEXT NOT NULL, source_result_id TEXT NOT NULL, contribution_kind TEXT NOT NULL, PRIMARY KEY(instance_id,principal,source_task_id,source_session_id,source_result_id));
CREATE TABLE workflow_instance_tasks (instance_id TEXT NOT NULL REFERENCES workflow_instances(id), task_id TEXT NOT NULL, session_id TEXT NOT NULL, role_key TEXT NOT NULL, generation INTEGER NOT NULL CHECK(generation>0), state TEXT NOT NULL, PRIMARY KEY(instance_id,task_id), UNIQUE(instance_id,task_id,session_id), UNIQUE(instance_id,role_key,generation));
CREATE TABLE workflow_instances (id TEXT PRIMARY KEY, binding_snapshot_id TEXT NOT NULL REFERENCES workflow_binding_snapshots(id), context_id TEXT NOT NULL REFERENCES workflow_contexts(id), root_task_id TEXT NOT NULL UNIQUE, owner_principal TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('draft','reviewing','complete','cancelled')));
CREATE TABLE workflow_operation_replays (org_slug TEXT NOT NULL, principal TEXT NOT NULL, operation_key TEXT NOT NULL, request_digest TEXT NOT NULL, instance_id TEXT NOT NULL REFERENCES workflow_instances(id), effect_id TEXT NOT NULL REFERENCES workflow_events(id), PRIMARY KEY(org_slug,principal,operation_key));
CREATE TABLE workflow_profile_dependencies (org_namespace TEXT NOT NULL, profile_name TEXT NOT NULL, consumer_identity TEXT NOT NULL, bound_generation INTEGER NOT NULL CHECK(bound_generation>=0), state TEXT NOT NULL CHECK(state IN ('active','unbound','removed')), PRIMARY KEY(org_namespace,profile_name,consumer_identity));
CREATE TABLE workflow_profile_leases (profile_name TEXT PRIMARY KEY, owner_token TEXT NOT NULL, owner_pid INTEGER NOT NULL CHECK(owner_pid>0));
CREATE TABLE workflow_profile_operations (id TEXT PRIMARY KEY, profile_name TEXT NOT NULL, operation_kind TEXT NOT NULL CHECK(operation_kind IN ('register','rebind','remove')), captured_members TEXT NOT NULL, target_generation INTEGER NOT NULL CHECK(target_generation>0), state TEXT NOT NULL CHECK(state IN ('captured','fenced','store_committed','published','forward_recovery_required','aborted')), profile_digest TEXT NOT NULL, coordinator_invocation TEXT NOT NULL, compensation_generation INTEGER NOT NULL DEFAULT 0 CHECK(compensation_generation>=0), created_at TEXT NOT NULL);
CREATE TABLE workflow_profile_registry (profile_name TEXT PRIMARY KEY REFERENCES workflow_profile_store(profile_name), published_generation INTEGER NOT NULL CHECK(published_generation>=0));
CREATE TABLE workflow_profile_store (profile_name TEXT PRIMARY KEY, generation INTEGER NOT NULL CHECK(generation>=0), profile_digest TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('active','removed')));
CREATE TABLE workflow_publication_journals (id TEXT PRIMARY KEY, namespace TEXT NOT NULL, generation INTEGER NOT NULL CHECK(generation>0), expected_generation INTEGER NOT NULL CHECK(expected_generation>=0), snapshot_bytes BLOB NOT NULL, snapshot_digest TEXT NOT NULL, publisher TEXT NOT NULL, publisher_invocation TEXT NOT NULL, profile_fence INTEGER NOT NULL CHECK(profile_fence>=0), state TEXT NOT NULL CHECK(state IN ('prepared','file_phase_reserved','canonical_published','forward_recovery_required','pointer_committed','cache_installed','aborted')), recovery_owner TEXT NOT NULL, file_phase_owner TEXT, CHECK(generation=expected_generation+1), CHECK((state='file_phase_reserved' AND file_phase_owner IS NOT NULL) OR state!='file_phase_reserved'));
INSERT INTO "workflow_publication_journals" VALUES('WAJ-7f48dd3f9aa744fb951b9bccd3a05ffb','org/scratch',1,0,X'7B226163746976655F706F6C6963795F73656C6563746F7273223A5B7B2273656C6563746F72223A6E756C6C2C227465616D223A22656E67696E656572696E67227D2C7B2273656C6563746F72223A6E756C6C2C227465616D223A226F74686572227D5D2C226167656E7473223A5B7B22616C6C6F775F72756C6573223A5B5D2C226465736372697074696F6E5F646967657374223A2265336230633434323938666331633134396166626634633839393666623932343237616534316534363439623933346361343935393931623738353262383535222C226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F616C74222C22726561736F6E696E675F6566666F7274223A2268696768222C227265706F73223A7B7D2C22726F6C65223A22776F726B6572222C22737461747573223A22616374697665222C2273797374656D5F70726F6D70745F646967657374223A2232373063373932643965626161646134353737653535353835323133343130616639653439656565626534643230353639643835373132646665323130613837222C227465616D223A22656E67696E656572696E67227D2C7B22616C6C6F775F72756C6573223A5B5D2C226465736372697074696F6E5F646967657374223A2265336230633434323938666331633134396166626634633839393666623932343237616534316534363439623933346361343935393931623738353262383535222C226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F617574686F72222C22726561736F6E696E675F6566666F7274223A2268696768222C227265706F73223A7B7D2C22726F6C65223A22776F726B6572222C22737461747573223A22616374697665222C2273797374656D5F70726F6D70745F646967657374223A2232373063373932643965626161646134353737653535353835323133343130616639653439656565626534643230353639643835373132646665323130613837222C227465616D223A22656E67696E656572696E67227D2C7B22616C6C6F775F72756C6573223A5B5D2C226465736372697074696F6E5F646967657374223A2265336230633434323938666331633134396166626634633839393666623932343237616534316534363439623933346361343935393931623738353262383535222C226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F6D616E61676572222C22726561736F6E696E675F6566666F7274223A2268696768222C227265706F73223A7B7D2C22726F6C65223A226D616E61676572222C22737461747573223A22616374697665222C2273797374656D5F70726F6D70745F646967657374223A2232373063373932643965626161646134353737653535353835323133343130616639653439656565626534643230353639643835373132646665323130613837222C227465616D223A22656E67696E656572696E67227D2C7B22616C6C6F775F72756C6573223A5B5D2C226465736372697074696F6E5F646967657374223A2265336230633434323938666331633134396166626634633839393666623932343237616534316534363439623933346361343935393931623738353262383535222C226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F6F74686572222C22726561736F6E696E675F6566666F7274223A2268696768222C227265706F73223A7B7D2C22726F6C65223A22776F726B6572222C22737461747573223A22616374697665222C2273797374656D5F70726F6D70745F646967657374223A2232373063373932643965626161646134353737653535353835323133343130616639653439656565626534643230353639643835373132646665323130613837222C227465616D223A226F74686572227D2C7B22616C6C6F775F72756C6573223A5B5D2C226465736372697074696F6E5F646967657374223A2265336230633434323938666331633134396166626634633839393666623932343237616534316534363439623933346361343935393931623738353262383535222C226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F6F746865725F6D616E61676572222C22726561736F6E696E675F6566666F7274223A2268696768222C227265706F73223A7B7D2C22726F6C65223A226D616E61676572222C22737461747573223A22616374697665222C2273797374656D5F70726F6D70745F646967657374223A2232373063373932643965626161646134353737653535353835323133343130616639653439656565626534643230353639643835373132646665323130613837222C227465616D223A226F74686572227D2C7B22616C6C6F775F72756C6573223A5B5D2C226465736372697074696F6E5F646967657374223A2265336230633434323938666331633134396166626634633839393666623932343237616534316534363439623933346361343935393931623738353262383535222C226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F726576696577222C22726561736F6E696E675F6566666F7274223A2268696768222C227265706F73223A7B7D2C22726F6C65223A22776F726B6572222C22737461747573223A22616374697665222C2273797374656D5F70726F6D70745F646967657374223A2232373063373932643965626161646134353737653535353835323133343130616639653439656565626534643230353639643835373132646665323130613837222C227465616D223A22656E67696E656572696E67227D5D2C2264656661756C745F7465616D223A22656E67696E656572696E67222C226D616368696E655F676C6F62616C5F70726F66696C6573223A5B5D2C226F72675F736C7567223A2273637261746368222C2272657669657765725F6167656E7473223A5B5D2C22736368656D615F76657273696F6E223A322C227461736B5F64656661756C745F7465616D223A22656E67696E656572696E67222C227465616D73223A5B7B226D616E61676572223A7B226B696E64223A226167656E74222C227072696E636970616C223A2273335F6D616E61676572227D2C226E616D65223A22656E67696E656572696E67222C22776F726B657273223A5B2273335F616C74222C2273335F617574686F72222C2273335F726576696577225D7D2C7B226D616E61676572223A7B226B696E64223A226167656E74222C227072696E636970616C223A2273335F6F746865725F6D616E61676572227D2C226E616D65223A226F74686572222C22776F726B657273223A5B2273335F6F74686572225D7D5D7D','c4762f80c5b26a6eae40f5e843c3181bf78c831a6a4ea7dade094df4c9007194','org-startup','workflow-writer:org-startup:feaa0c14f1924e609d45d5f1cbdf70f4',0,'cache_installed','workflow-recovery','org-startup:91674f4b5978495db5909d6b0649d8c8');
CREATE TABLE workflow_publication_leases (namespace TEXT PRIMARY KEY, owner_token TEXT NOT NULL, owner_pid INTEGER NOT NULL CHECK(owner_pid>0));
CREATE TABLE workflow_receipt_evidence (receipt_id TEXT PRIMARY KEY REFERENCES workflow_review_receipts(id), signer_principal TEXT NOT NULL, task_id TEXT NOT NULL, session_id TEXT NOT NULL, result_id TEXT NOT NULL REFERENCES workflow_task_results(id), context_id TEXT NOT NULL REFERENCES workflow_contexts(id), binding_snapshot_id TEXT NOT NULL REFERENCES workflow_binding_snapshots(id), round_revision INTEGER NOT NULL CHECK(round_revision>0), proof_bytes BLOB NOT NULL, proof_digest TEXT NOT NULL UNIQUE);
CREATE TABLE workflow_recovery_claims (record_id TEXT PRIMARY KEY, record_class TEXT NOT NULL CHECK(record_class IN ('legacy_task','workflow_task')), recovery_owner TEXT NOT NULL CHECK(recovery_owner IN ('legacy_recovery','workflow_recovery')), claim_token TEXT NOT NULL UNIQUE, effect_key TEXT NOT NULL UNIQUE, state TEXT NOT NULL CHECK(state IN ('claimed','effect_recorded')), created_at TEXT NOT NULL);
CREATE TABLE workflow_request_task_bridges (request_id TEXT PRIMARY KEY REFERENCES workflow_review_requests(id), operation_id TEXT NOT NULL UNIQUE REFERENCES workflow_dispatch_operations(id), instance_id TEXT NOT NULL REFERENCES workflow_instances(id), task_id TEXT NOT NULL UNIQUE, assigned_principal TEXT NOT NULL, assignment_generation INTEGER NOT NULL CHECK(assignment_generation>0), session_id TEXT, result_id TEXT, state TEXT NOT NULL CHECK(state IN ('queued','claimed','running','cancelled','uncertain','completed')), created_at TEXT NOT NULL, CHECK((state IN ('running','completed') AND session_id IS NOT NULL) OR state NOT IN ('running','completed')), CHECK((state='completed' AND result_id IS NOT NULL) OR state!='completed'));
CREATE TABLE workflow_review_receipts (id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES workflow_review_requests(id), submission_id TEXT NOT NULL, submission_digest TEXT NOT NULL, assignment_generation INTEGER NOT NULL CHECK(assignment_generation>0), request_scope_digest TEXT NOT NULL, proof_bytes BLOB NOT NULL, proof_digest TEXT NOT NULL UNIQUE, outcome TEXT NOT NULL CHECK(outcome IN ('approved','changes_requested')), supersedes_receipt_id TEXT REFERENCES workflow_review_receipts(id), created_at TEXT NOT NULL, FOREIGN KEY(submission_id,submission_digest) REFERENCES workflow_submissions(id,submission_digest), UNIQUE(request_id,assignment_generation));
CREATE TABLE workflow_review_requests (id TEXT PRIMARY KEY, round_id TEXT NOT NULL REFERENCES workflow_rounds(id), principal TEXT NOT NULL, assignment_generation INTEGER NOT NULL CHECK(assignment_generation>0), request_scope_bytes BLOB NOT NULL, request_scope_digest TEXT NOT NULL UNIQUE, status TEXT NOT NULL CHECK(status IN ('pending','approved','changes_requested','superseded')), supersedes_request_id TEXT REFERENCES workflow_review_requests(id), UNIQUE(round_id,principal,assignment_generation));
CREATE TABLE workflow_rounds (id TEXT PRIMARY KEY, instance_id TEXT NOT NULL REFERENCES workflow_instances(id), submission_id TEXT NOT NULL REFERENCES workflow_submissions(id), current_revision INTEGER NOT NULL CHECK(current_revision>0), state TEXT NOT NULL CHECK(state IN ('reviewing','closed','superseded')), UNIQUE(instance_id,current_revision));
CREATE TABLE workflow_seq_assignments (
  id TEXT NOT NULL PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES workflow_seq_runs(id),
  node_id TEXT NOT NULL,
  generation INTEGER NOT NULL CHECK(typeof(generation)='integer' AND generation BETWEEN 1 AND 64),
  principal TEXT NOT NULL,
  snapshot_bytes BLOB NOT NULL CHECK(typeof(snapshot_bytes)='blob'),
  snapshot_digest TEXT NOT NULL,
  predecessor_id TEXT,
  FOREIGN KEY(predecessor_id,run_id) REFERENCES workflow_seq_assignments(id,run_id),
  UNIQUE(run_id,node_id,generation),
  UNIQUE(id,run_id)
);
INSERT INTO "workflow_seq_assignments" VALUES('seq-assignment-e141ed784f17d54b7bd346b7dd23cde975963f4c317a64b056b9e6548ce409e8','seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c','develop',1,'s3_author',X'7B22656666656374697665223A7B226D6F64656C223A226770742D352D746172676574222C22726561736F6E696E675F6566666F7274223A2268696768227D2C226578656375746F72223A7B22636F6D6D616E645F616461707465725F6964223A22636F646578222C226B696E64223A226275696C74696E222C226E616D65223A22636F646578222C22776F726B73706163655F616461707465725F6964223A22636F646578227D2C226E6F6465223A22646576656C6F70222C226F726967696E73223A7B226D6F64656C223A226167656E745F64656661756C74222C22726561736F6E696E675F6566666F7274223A226167656E745F64656661756C74227D2C227072696E636970616C223A2273335F617574686F72222C22726571756573746564223A7B7D2C22726F6C65223A22646576656C6F706572222C2273656C656374696F6E223A7B226D6F64656C5F6F76657272696465223A6E756C6C2C226F766572726964655F736F75726365223A6E756C6C2C22726561736F6E696E675F6566666F72745F6F76657272696465223A6E756C6C7D7D','db6ec83d227eab52c291d6056ddb5740e9360e8877d14f54699c319dcc835f6f',NULL);
INSERT INTO "workflow_seq_assignments" VALUES('seq-assignment-533bac229c4ac4c29aa4e4b9e720536a4a818b25612e4d1104c297e6d41b7b3a','seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c','review',1,'s3_review',X'7B22656666656374697665223A7B226D6F64656C223A226770742D352D746172676574222C22726561736F6E696E675F6566666F7274223A2268696768227D2C226578656375746F72223A7B22636F6D6D616E645F616461707465725F6964223A22636F646578222C226B696E64223A226275696C74696E222C226E616D65223A22636F646578222C22776F726B73706163655F616461707465725F6964223A22636F646578227D2C226E6F6465223A22726576696577222C226F726967696E73223A7B226D6F64656C223A226167656E745F64656661756C74222C22726561736F6E696E675F6566666F7274223A226167656E745F64656661756C74227D2C227072696E636970616C223A2273335F726576696577222C22726571756573746564223A7B7D2C22726F6C65223A227265766965776572222C2273656C656374696F6E223A7B226D6F64656C5F6F76657272696465223A6E756C6C2C226F766572726964655F736F75726365223A6E756C6C2C22726561736F6E696E675F6566666F72745F6F76657272696465223A6E756C6C7D7D','10dad572aebf5ddfdbe9c7c40c14222b3245bd4981b08d2805f1e6520604ae80',NULL);
INSERT INTO "workflow_seq_assignments" VALUES('seq-assignment-7d8972b1ea72d90b12f04ba442b83a9f2565220e9ae1f2fb9d9a468b927943b8','seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c','final',1,'s3_manager',X'7B22656666656374697665223A7B226D6F64656C223A226770742D352D746172676574222C22726561736F6E696E675F6566666F7274223A2268696768227D2C226578656375746F72223A7B22636F6D6D616E645F616461707465725F6964223A22636F646578222C226B696E64223A226275696C74696E222C226E616D65223A22636F646578222C22776F726B73706163655F616461707465725F6964223A22636F646578227D2C226E6F6465223A2266696E616C222C226F726967696E73223A7B226D6F64656C223A226167656E745F64656661756C74222C22726561736F6E696E675F6566666F7274223A226167656E745F64656661756C74227D2C227072696E636970616C223A2273335F6D616E61676572222C22726571756573746564223A7B7D2C22726F6C65223A226D616E61676572222C2273656C656374696F6E223A7B226D6F64656C5F6F76657272696465223A6E756C6C2C226F766572726964655F736F75726365223A6E756C6C2C22726561736F6E696E675F6566666F72745F6F76657272696465223A6E756C6C7D7D','0c57b705e9302155e5b639e238b9f2e49502b7a8ac3ff0e324da5e336b15f409',NULL);
INSERT INTO "workflow_seq_assignments" VALUES('seq-assignment-7b90de6e8a192c6626ae4847e36294adeaaa909ccbc45af7e1f16639114f671c','seq-run-e812a225f440d9d3dd5e72475bf76290e10e9326728cbabfee364d018f7421d1','develop',1,'s3_author',X'7B22656666656374697665223A7B226D6F64656C223A226770742D352D746172676574222C22726561736F6E696E675F6566666F7274223A2268696768227D2C226578656375746F72223A7B22636F6D6D616E645F616461707465725F6964223A22636F646578222C226B696E64223A226275696C74696E222C226E616D65223A22636F646578222C22776F726B73706163655F616461707465725F6964223A22636F646578227D2C226E6F6465223A22646576656C6F70222C226F726967696E73223A7B226D6F64656C223A226167656E745F64656661756C74222C22726561736F6E696E675F6566666F7274223A226167656E745F64656661756C74227D2C227072696E636970616C223A2273335F617574686F72222C22726571756573746564223A7B7D2C22726F6C65223A22646576656C6F706572222C2273656C656374696F6E223A7B226D6F64656C5F6F76657272696465223A6E756C6C2C226F766572726964655F736F75726365223A6E756C6C2C22726561736F6E696E675F6566666F72745F6F76657272696465223A6E756C6C7D7D','db6ec83d227eab52c291d6056ddb5740e9360e8877d14f54699c319dcc835f6f',NULL);
INSERT INTO "workflow_seq_assignments" VALUES('seq-assignment-1dd4bbae9e3fdad1588cf1cbd7b0be0dcaf3fde16e46d05c40d25670adc2c0ce','seq-run-e812a225f440d9d3dd5e72475bf76290e10e9326728cbabfee364d018f7421d1','review',1,'s3_review',X'7B22656666656374697665223A7B226D6F64656C223A226770742D352D746172676574222C22726561736F6E696E675F6566666F7274223A2268696768227D2C226578656375746F72223A7B22636F6D6D616E645F616461707465725F6964223A22636F646578222C226B696E64223A226275696C74696E222C226E616D65223A22636F646578222C22776F726B73706163655F616461707465725F6964223A22636F646578227D2C226E6F6465223A22726576696577222C226F726967696E73223A7B226D6F64656C223A226167656E745F64656661756C74222C22726561736F6E696E675F6566666F7274223A226167656E745F64656661756C74227D2C227072696E636970616C223A2273335F726576696577222C22726571756573746564223A7B7D2C22726F6C65223A227265766965776572222C2273656C656374696F6E223A7B226D6F64656C5F6F76657272696465223A6E756C6C2C226F766572726964655F736F75726365223A6E756C6C2C22726561736F6E696E675F6566666F72745F6F76657272696465223A6E756C6C7D7D','10dad572aebf5ddfdbe9c7c40c14222b3245bd4981b08d2805f1e6520604ae80',NULL);
INSERT INTO "workflow_seq_assignments" VALUES('seq-assignment-59d6a9f98caf2616f104d083461793e3bc2619c382a5910bc532bdee883d7757','seq-run-e812a225f440d9d3dd5e72475bf76290e10e9326728cbabfee364d018f7421d1','final',1,'s3_manager',X'7B22656666656374697665223A7B226D6F64656C223A226770742D352D746172676574222C22726561736F6E696E675F6566666F7274223A2268696768227D2C226578656375746F72223A7B22636F6D6D616E645F616461707465725F6964223A22636F646578222C226B696E64223A226275696C74696E222C226E616D65223A22636F646578222C22776F726B73706163655F616461707465725F6964223A22636F646578227D2C226E6F6465223A2266696E616C222C226F726967696E73223A7B226D6F64656C223A226167656E745F64656661756C74222C22726561736F6E696E675F6566666F7274223A226167656E745F64656661756C74227D2C227072696E636970616C223A2273335F6D616E61676572222C22726571756573746564223A7B7D2C22726F6C65223A226D616E61676572222C2273656C656374696F6E223A7B226D6F64656C5F6F76657272696465223A6E756C6C2C226F766572726964655F736F75726365223A6E756C6C2C22726561736F6E696E675F6566666F72745F6F76657272696465223A6E756C6C7D7D','0c57b705e9302155e5b639e238b9f2e49502b7a8ac3ff0e324da5e336b15f409',NULL);
CREATE TABLE workflow_seq_consumed_notifications (
  initiator_task_id TEXT NOT NULL,
  notification_id TEXT NOT NULL,
  session_id TEXT NOT NULL,
  receipt_id TEXT NOT NULL,
  FOREIGN KEY(initiator_task_id,session_id,notification_id)
    REFERENCES workflow_seq_inbox_deliveries(initiator_task_id,session_id,notification_id),
  FOREIGN KEY(receipt_id,initiator_task_id,session_id)
    REFERENCES workflow_seq_consumption_receipts(id,initiator_task_id,session_id),
  PRIMARY KEY(initiator_task_id,notification_id)
);
INSERT INTO "workflow_seq_consumed_notifications" VALUES('s3-source','seq-wake-c0be99a58724539859d31814d8bb5fe7d228dd0523822462597db604531045a4','s6-historical-consume','seq-receipt-1f3beb11e520ada5b49b634c1f600010ed92cccc57a73e316a69b4f373b6da52');
CREATE TABLE workflow_seq_consumption_receipts (
  id TEXT NOT NULL PRIMARY KEY,
  initiator_task_id TEXT NOT NULL REFERENCES tasks(id),
  principal TEXT NOT NULL,
  session_id TEXT NOT NULL,
  result_id INTEGER NOT NULL UNIQUE REFERENCES task_results(id) CHECK(typeof(result_id)='integer' AND result_id>0),
  decision_bytes BLOB NOT NULL CHECK(typeof(decision_bytes)='blob'),
  decision_digest TEXT NOT NULL,
  receipt_bytes BLOB NOT NULL CHECK(typeof(receipt_bytes)='blob'),
  receipt_digest TEXT NOT NULL,
  UNIQUE(id,initiator_task_id,session_id)
);
INSERT INTO "workflow_seq_consumption_receipts" VALUES('seq-receipt-1f3beb11e520ada5b49b634c1f600010ed92cccc57a73e316a69b4f373b6da52','s3-source','s3_manager','s6-historical-consume',2,X'7B22616374696F6E223A22776F726B666C6F775F77616974222C22636F6E73756D655F6E6F74696669636174696F6E73223A5B227365712D77616B652D63306265393961353837323435333938353964333138313464386262356665376432323864643035323338323234363235393764623630343533313034356134225D7D','bd5b1c085b639a6948be98ef77e09e9a661919d968acdc7a95db812cef7f7cb4',X'7B22636F6E73756D655F6E6F74696669636174696F6E73223A5B227365712D77616B652D63306265393961353837323435333938353964333138313464386262356665376432323864643035323338323234363235393764623630343533313034356134225D2C2265666665637473223A7B22616374696F6E223A22776F726B666C6F775F77616974227D2C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D6465636973696F6E2D726563656970744032222C22696E69746961746F725F7461736B5F6964223A2273332D736F75726365222C227072696E636970616C223A2273335F6D616E61676572222C22726573756C745F6964223A322C2273657373696F6E5F6964223A2273362D686973746F726963616C2D636F6E73756D65227D','bb9305764ccf40ddf4e71409f9ebbe8b090dff85891f68b1e74369f2f3aeaf9a');
CREATE TABLE workflow_seq_controls (
  id TEXT NOT NULL PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES workflow_seq_runs(id),
  operation_key TEXT NOT NULL,
  actor_task_id TEXT NOT NULL REFERENCES tasks(id),
  actor_principal TEXT NOT NULL,
  actor_session_id TEXT NOT NULL,
  actor_result_id INTEGER NOT NULL REFERENCES task_results(id) CHECK(typeof(actor_result_id)='integer' AND actor_result_id>0),
  expected_cas INTEGER NOT NULL CHECK(typeof(expected_cas)='integer' AND expected_cas>=0),
  expected_held_event_id TEXT,
  action TEXT NOT NULL CHECK(action IN ('retry','rebrief','reassign','cancel')),
  request_bytes BLOB NOT NULL CHECK(typeof(request_bytes)='blob'),
  request_digest TEXT NOT NULL,
  event_id TEXT NOT NULL,
  new_visit_id TEXT,
  receipt_bytes BLOB NOT NULL CHECK(typeof(receipt_bytes)='blob'),
  receipt_digest TEXT NOT NULL,
  FOREIGN KEY(expected_held_event_id,run_id) REFERENCES workflow_seq_events(id,run_id),
  FOREIGN KEY(event_id,run_id) REFERENCES workflow_seq_events(id,run_id),
  FOREIGN KEY(new_visit_id,run_id) REFERENCES workflow_seq_visits(id,run_id),
  UNIQUE(run_id,operation_key)
);
CREATE TABLE workflow_seq_definitions (
  id TEXT NOT NULL PRIMARY KEY,
  identity TEXT NOT NULL,
  version INTEGER NOT NULL CHECK(typeof(version)='integer' AND version>0),
  definition_bytes BLOB NOT NULL CHECK(typeof(definition_bytes)='blob'),
  definition_digest TEXT NOT NULL UNIQUE,
  source_digest TEXT NOT NULL,
  compiler_pin TEXT NOT NULL,
  validator_pin TEXT NOT NULL,
  interpreter_pin TEXT NOT NULL,
  capability_pin TEXT NOT NULL,
  UNIQUE(identity,version)
);
INSERT INTO "workflow_seq_definitions" VALUES('seq-definition-7efafce7a092edb7b10a7a04029df5bd639a3e7aa909957cc1cc78e12e9d1361','release/happyranch/coding',2,X'7B226465736372697074696F6E223A2250726F6475636520616E20696E646570656E64656E746C7920726576696577656420616E64205141206173736573736564207265706F7369746F7279206368616E676520616E64206F627365727665206974732067756172646564206D657267652E222C22656E7472795F6E6F6465223A22646576656C6F70222C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D646566696E6974696F6E4031222C226964656E74697479223A2272656C656173652F686170707972616E63682F636F64696E67222C226C696D697473223A7B22636F6E74656E745F72657475726E73223A322C226D61785F636F6E74656E745F65706F636873223A332C226D61785F6576656E7473223A343039362C226D61785F766973697473223A31367D2C226E6F646573223A5B7B22636F6D706C6574696F6E5F636865636B73223A5B227265706F7369746F72792D7072652D656469744031222C22636F64652D6368616E67654031225D2C226964223A22646576656C6F70222C22696E70757473223A5B7B226E616D65223A2272657175657374222C22736F75726365223A2272756E2E72657175657374227D2C7B226E616D65223A2266696E64696E6773222C227265717569726564223A66616C73652C22736F75726365223A2272657475726E65645F66696E64696E6773227D5D2C226F7574636F6D6573223A7B22424C4F434B223A7B22616374696F6E223A22686F6C64222C226F776E6572223A226163636F756E7461626C655F6D616E61676572222C2272656D656479223A226E6F5F6175746F6D617469635F7265747279227D2C2270726F6475636564223A7B22616374696F6E223A226E657874222C226E6F6465223A22726576696577227D7D2C226F75747075745F636F6E7472616374223A7B22736C6F74223A226368616E6765222C2274797065223A22636F64652D6368616E67654031227D2C22726573706F6E736962696C6974696573223A5B225265736F6C7665207468652061637475616C207265706F7369746F727920616E6420617574686F72697A6564206368616E67652073636F70652066726F6D207468652072657175657374206265666F72652065646974696E672E222C224F627461696E2061207265636F7264656420616C6C2D666F75722D726F6C65207265706F7369746F72792D647574792061636365737320616E64205348413120707265666C69676874206265666F72652074686520666972737420656469742E222C2250726F647563652074686520626F756E646564206368616E676520616E642061637475616C207265706F7369746F72792F626173652F686561642F50522065766964656E63653B206164647265737320616C6C2072657475726E65642066696E64696E67732E225D2C22726F6C65223A22646576656C6F706572227D2C7B22636F6D706C6574696F6E5F636865636B73223A5B22696E646570656E64656E742D636F64652D7265766965774031225D2C226964223A22726576696577222C22696E70757473223A5B7B226E616D65223A226368616E6765222C22736F75726365223A2263757272656E742E6368616E6765227D5D2C226F7574636F6D6573223A7B22415050524F5645223A7B22616374696F6E223A226E657874222C226E6F6465223A227161227D2C22424C4F434B223A7B22616374696F6E223A22686F6C64222C226F776E6572223A226163636F756E7461626C655F6D616E61676572222C2272656D656479223A226E6F5F6175746F6D617469635F7265747279227D2C22524551554553545F4348414E474553223A7B22616374696F6E223A226E657874222C22636F6E73756D655F636F756E746572223A22636F6E74656E745F72657475726E73222C22696E76616C69646174655F646570656E64656E7473223A747275652C226E6F6465223A22646576656C6F70227D7D2C226F75747075745F636F6E7472616374223A7B22736C6F74223A22726576696577222C2274797065223A22696E646570656E64656E742D636F64652D7265766965774031227D2C22726573706F6E736962696C6974696573223A5B22496E646570656E64656E746C7920617373657373207468652065786163742073656C6563746564206368616E676520616E6420616C6C20636F6E7472696275746F72732E222C225265636F726420617474726962757465642066696E64696E677320616E6420616E206578706C69636974206465636973696F6E2E225D2C22726F6C65223A227265766965776572227D2C7B22636F6D706C6574696F6E5F636865636B73223A5B22636F64652D71614031225D2C226964223A227161222C22696E70757473223A5B7B226E616D65223A2272657175657374222C22736F75726365223A2272756E2E72657175657374227D2C7B226E616D65223A226368616E6765222C22736F75726365223A2263757272656E742E6368616E6765227D2C7B226E616D65223A22726576696577222C22736F75726365223A2263757272656E742E726576696577227D5D2C226F7574636F6D6573223A7B22424C4F434B223A7B22616374696F6E223A22686F6C64222C226F776E6572223A226163636F756E7461626C655F6D616E61676572222C2272656D656479223A226E6F5F6175746F6D617469635F7265747279227D2C2250415353223A7B22616374696F6E223A226E657874222C226E6F6465223A2266696E616C697A65227D2C22524556495345223A7B22616374696F6E223A226E657874222C22636F6E73756D655F636F756E746572223A22636F6E74656E745F72657475726E73222C22696E76616C69646174655F646570656E64656E7473223A747275652C226E6F6465223A22646576656C6F70227D7D2C226F75747075745F636F6E7472616374223A7B22736C6F74223A227161222C2274797065223A22636F64652D71614031227D2C22726573706F6E736962696C6974696573223A5B22496E646570656E64656E746C7920617373657373207468652065786163742063757272656E74207265706F7369746F72792F6865616420616761696E737420746865207265717565737420616E6420616363657074616E63652063617365732E222C225265706F7274207468652061637475616C2073636F706520616E64206C696D697473206F662065766964656E63652E225D2C22726F6C65223A227161227D2C7B22636F6D706C6574696F6E5F636865636B73223A5B22677561726465642D7265706F7369746F72792D6D657267654031225D2C226964223A2266696E616C697A65222C22696E70757473223A5B7B226E616D65223A226368616E6765222C22736F75726365223A2263757272656E742E6368616E6765227D5D2C226F7574636F6D6573223A7B2268656C64223A7B22616374696F6E223A22686F6C64222C226F776E6572223A226163636F756E7461626C655F6D616E61676572222C2272656D656479223A226E6F5F6175746F6D617469635F7265747279227D2C226D6572676564223A7B22616374696F6E223A227465726D696E616C222C22636F6E646974696F6E223A2272656D6F74655F6D6572676564227D2C22756E6365727461696E223A7B22616374696F6E223A22686F6C64222C226F776E6572223A226163636F756E7461626C655F6D616E61676572222C2272656D656479223A226E6F5F6175746F6D617469635F7265747279227D7D2C226F75747075745F636F6E7472616374223A7B22736C6F74223A226D65726765222C2274797065223A22677561726465642D7265706F7369746F72792D6D657267654031227D2C22726573706F6E736962696C6974696573223A5B22496E20746869732067656E75696E65206C697665206D616E61676572207461736B2C20726576616C6964617465206578616374207375626A6563742C20617574686F726974792C20696E646570656E64656E742072657669657720616E642051412E222C2252756E2074686520617574686F72697A6564206C6F63616C2067756172646564206D6572676520616E64207072657365727665207468652061637475616C20616374696F6E20616E6420696E646570656E64656E742072656D6F7465206F62736572766174696F6E2E225D2C22726F6C65223A2266696E616C5F6D616E61676572227D5D2C2272657175697265645F696E70757473223A5B7B22636F6E7472616374223A22626F756E6465642D746578744031222C226E616D65223A2272657175657374222C227265717569726564223A747275657D5D2C22726F6C6573223A7B22646576656C6F706572223A7B22656C69676962696C697479223A22776F726B6572222C2265786563757461626C65223A747275652C22696E646570656E64656E745F6F66223A5B227265766965776572222C227161222C2266696E616C5F6D616E61676572225D2C226B696E64223A226167656E74227D2C2266696E616C5F6D616E61676572223A7B22656C69676962696C697479223A22726567697374657265642D7465616D2D6D616E61676572222C2265786563757461626C65223A747275652C22696E646570656E64656E745F6F66223A5B22646576656C6F706572222C227265766965776572222C227161225D2C226B696E64223A226167656E74227D2C227161223A7B22656C69676962696C697479223A22776F726B6572222C2265786563757461626C65223A747275652C22696E646570656E64656E745F6F66223A5B22646576656C6F706572222C227265766965776572222C2266696E616C5F6D616E61676572225D2C226B696E64223A226167656E74227D2C227265766965776572223A7B22656C69676962696C697479223A22776F726B6572222C2265786563757461626C65223A747275652C22696E646570656E64656E745F6F66223A5B22646576656C6F706572222C227161222C2266696E616C5F6D616E61676572225D2C226B696E64223A226167656E74227D7D2C227465726D696E616C5F636F6E646974696F6E73223A7B2272656D6F74655F6D6572676564223A7B226F7574707574223A226D65726765222C227265717569726573223A5B22677561726465642D7265706F7369746F72792D6D657267654031222C226E61746976652D737563636573732D616E642D706F7369746976652D6F757465722D736574746C656D656E744031225D7D7D2C2276657273696F6E223A327D','a3b012d117c5905a1bac3c67a3158a8b1afa5a571acdba73c876ac7de24f790c','5039e9eb60a03f8de110b40123a123d25962fbff48c39af5271a0666d679d065','workflow-sequential-compiler@1','workflow-sequential-validator@1','workflow-sequential-interpreter@1','workflow-sequential-capabilities@1');
INSERT INTO "workflow_seq_definitions" VALUES('seq-definition-001b948193862a20fff81ef5633866b6c1e80b5946970eb31e9a68e5510a2ae0','release/happyranch/coding',3,X'7B226465736372697074696F6E223A22436F64696E6720726F6C65207265706F72747320756E646572207468652067656E65726963204142493B207265706F7369746F727920616E64206D6572676520747275746820617265206167656E7420726573706F6E736962696C69746965732E20526567697374726174696F6E2D6F6E6C7920756E74696C2053386220636174616C6F67206375746F7665722E222C22656E7472795F6E6F6465223A22646576656C6F70222C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D646566696E6974696F6E4032222C226964656E74697479223A2272656C656173652F686170707972616E63682F636F64696E67222C226C696D697473223A7B226D61785F6576656E7473223A343039362C226D61785F7265636F766572696573223A342C226D61785F766973697473223A31367D2C226E6F646573223A5B7B226964223A22646576656C6F70222C22696E70757473223A5B7B226E616D65223A2272657175657374222C22736F75726365223A2272756E2E72657175657374227D2C7B226E616D65223A2266696E64696E6773222C227265717569726564223A66616C73652C22736F75726365223A2272657475726E65645F66696E64696E6773227D5D2C226C696D697473223A7B22617474656D707473223A332C227265636F766572696573223A312C227265766973696F6E73223A327D2C226F7574636F6D6573223A7B22424C4F434B223A7B22616374696F6E223A22686F6C64222C226F776E6572223A22696E69746961746F72222C2272656D656479223A226E6F5F6175746F6D617469635F7265747279227D2C2270726F6475636564223A7B22616374696F6E223A226E657874222C226E6F6465223A22726576696577227D7D2C226F75747075745F636F6E7472616374223A7B22736C6F74223A226368616E6765222C2274797065223A2263616E6F6E6963616C2D6A736F6E2D6F626A6563744031227D2C22726573706F6E736962696C6974696573223A5B225265736F6C7665207468652061637475616C20617574686F72697A6564207265706F7369746F72792C206261736520534841312C20776F726B7472656520616E64206368616E67652073636F7065206265666F72652065646974696E673B20706572666F726D20746865207265706F7369746F72792F626173652F776F726B7472656520707265666C6967687420796F757273656C66207573696E6720617574686F72697A656420746F6F6C732E222C2250726F64756365207468652073636F706564206368616E67652C2061637475616C206272616E63682F686561642F50522C20737570706F7274656420766572696669636174696F6E2065766964656E636520616E64207370656E7420616C6C6F77616E6365733B20616464726573732072657475726E65642066696E64696E677320776974686F757420726573657474696E6720627564676574732E222C225265706F727420612063616E6F6E6963616C204A534F4E206F626A6563742077697468207265706F7369746F72792C20626173652C20686561642C2070722C2065766964656E636520616E64207370656E745F616C6C6F77616E6365732E205573652070726F647563656420666F7220746865206368616E6765206F7220424C4F434B207769746820796F75722063617573616C2066696E64696E67732E225D2C22726F6C65223A22646576656C6F706572227D2C7B226964223A22726576696577222C22696E70757473223A5B7B226E616D65223A2272657175657374222C22736F75726365223A2272756E2E72657175657374227D2C7B226E616D65223A226368616E6765222C22736F75726365223A2263757272656E742E6368616E6765227D5D2C226C696D697473223A7B22617474656D707473223A332C227265636F766572696573223A312C227265766973696F6E73223A327D2C226F7574636F6D6573223A7B22415050524F5645223A7B22616374696F6E223A226E657874222C226E6F6465223A227161227D2C22424C4F434B223A7B22616374696F6E223A22686F6C64222C226F776E6572223A22696E69746961746F72222C2272656D656479223A226E6F5F6175746F6D617469635F7265747279227D2C22524551554553545F4348414E474553223A7B22616374696F6E223A226E657874222C22636F6E73756D655F636F756E746572223A226E6F64655F7265766973696F6E73222C22696E76616C69646174655F646570656E64656E7473223A747275652C226E6F6465223A22646576656C6F70227D7D2C226F75747075745F636F6E7472616374223A7B22736C6F74223A22726576696577222C2274797065223A2263616E6F6E6963616C2D6A736F6E2D6F626A6563744031227D2C22726573706F6E736962696C6974696573223A5B224665746368207468652065786163742073656C6563746564206865616420796F757273656C6620616E642076657269667920617574686F722F636F6E7472696275746F7220696E646570656E64656E6365206265666F726520726576696577696E673B207265636F726420746865207265766965776564206865616420616E642066696E64696E67732E222C22417373657373207468652073636F706564206368616E676520616E64207265706F727420616E206578706C6963697420415050524F56452C20524551554553545F4348414E474553206F7220424C4F434B2E20446F206E6F7420617070726F766520796F7572206F776E20636F6E747269627574696F6E206F7220696E6665722065786163742D68656164207265766965772066726F6D20616E6F74686572206167656E74207265706F72742E222C225265706F727420612063616E6F6E6963616C204A534F4E206F626A6563742077697468207265706F7369746F72792C20626173652C20686561642C2070722C20766572646963742C20636F6E7472696275746F72732C20696E646570656E64656E63652C2066696E64696E677320616E642065766964656E63653B206964656E746966792065766964656E6365206C696D6974732E225D2C22726F6C65223A227265766965776572227D2C7B226964223A227161222C22696E70757473223A5B7B226E616D65223A2272657175657374222C22736F75726365223A2272756E2E72657175657374227D2C7B226E616D65223A226368616E6765222C22736F75726365223A2263757272656E742E6368616E6765227D2C7B226E616D65223A22726576696577222C22736F75726365223A2263757272656E742E726576696577227D5D2C226C696D697473223A7B22617474656D707473223A332C227265636F766572696573223A312C227265766973696F6E73223A327D2C226F7574636F6D6573223A7B22424C4F434B223A7B22616374696F6E223A22686F6C64222C226F776E6572223A22696E69746961746F72222C2272656D656479223A226E6F5F6175746F6D617469635F7265747279227D2C2250415353223A7B22616374696F6E223A226E657874222C226E6F6465223A2266696E616C697A65227D2C22524556495345223A7B22616374696F6E223A226E657874222C22636F6E73756D655F636F756E746572223A226E6F64655F7265766973696F6E73222C22696E76616C69646174655F646570656E64656E7473223A747275652C226E6F6465223A22646576656C6F70227D7D2C226F75747075745F636F6E7472616374223A7B22736C6F74223A227161222C2274797065223A2263616E6F6E6963616C2D6A736F6E2D6F626A6563744031227D2C22726573706F6E736962696C6974696573223A5B224665746368207468652073616D652073656C6563746564206865616420796F757273656C6620616E6420696E646570656E64656E746C792072756E20746865207265706F7369746F72792D737570706F7274656420766572696669636174696F6E20616761696E737420746865207265717565737420616E6420616363657074616E63652063617365732E222C225265706F727420504153532C20524556495345206F7220424C4F434B2061742074686174206865616420776974682061637475616C20636F6D6D616E64732C2065786974732C2065766964656E636520616E642065766964656E6365206C696D6974733B206C6162656C206D697373696E67206F7220756E657865637574656420636865636B73204E4F542052554E2C206E6576657220504153532E222C225265706F727420612063616E6F6E6963616C204A534F4E206F626A6563742077697468207265706F7369746F72792C20626173652C20686561642C2070722C20766572646963742C2065766964656E636520616E642065766964656E63655F6C696D6974732E225D2C22726F6C65223A227161227D2C7B226964223A2266696E616C697A65222C22696E70757473223A5B7B226E616D65223A226368616E6765222C22736F75726365223A2263757272656E742E6368616E6765227D2C7B226E616D65223A22726576696577222C22736F75726365223A2263757272656E742E726576696577227D2C7B226E616D65223A227161222C22736F75726365223A2263757272656E742E7161227D5D2C226C696D697473223A7B22617474656D707473223A332C227265636F766572696573223A312C227265766973696F6E73223A327D2C226F7574636F6D6573223A7B2268656C64223A7B22616374696F6E223A22686F6C64222C226F776E6572223A22696E69746961746F72222C2272656D656479223A226E6F5F6175746F6D617469635F7265747279227D2C226D6572676564223A7B22616374696F6E223A227465726D696E616C222C22636F6E646974696F6E223A227265706F727465645F6D65726765227D2C22756E6365727461696E223A7B22616374696F6E223A22686F6C64222C226F776E6572223A22696E69746961746F72222C2272656D656479223A226E6F5F6175746F6D617469635F7265747279227D7D2C226F75747075745F636F6E7472616374223A7B22736C6F74223A226D65726765222C2274797065223A2263616E6F6E6963616C2D6A736F6E2D6F626A6563744031227D2C22726573706F6E736962696C6974696573223A5B22496E20796F75722067656E75696E6520617574686F72697A6564206C6976652046696E616C207461736B2C20636F6D706172652074686520646576656C6F7065722C20726576696577657220616E64205141207265706F7369746F72792F626173652F686561642F5052207265706F7274733B2072657175697265206D61746368696E672068656164732C20696E646570656E64656E7420415050524F564520616E642073616D652D6865616420504153532E222C22526571756972652061637475616C207375636365737366756C206C69746572616C20536F7572636520426F756E64617279204C696E7420616E6420576562204C696E7420284E6F646520323429206174207468617420657861637420686561643B2070656E64696E672C206D697373696E672C20736B69707065642C206E65757472616C206F7220616D626967756F757320636865636B73206361757365206120686F6C642E222C2255736520746865206578697374696E672067756172646564206E6F6E2D61646D696E2065787065637465642D68656164206D6572676520756E64657220796F75722061637475616C20617574686F72697A6174696F6E2C207468656E2073657061726174656C79206F6273657276652072656D6F7465204D45524745442C2066756C6C206D6572676520636F6D6D697420616E64206177617265206F62736572766174696F6E2074696D653B206F7468657277697365207265706F727420612063617573616C20686F6C642E222C22507265736572766520746865206F726967696E616C20636F6D6D616E6420616E64207265636569707420756E6365727461696E74793B206E65766572207265697373756520616E20756E6365727461696E206D65726765206F72206D6F766520697420696E746F2061206A6F622C206461656D6F6E2061646170746572206F72207265636F766572792072756E6E65722E222C225265706F727420612063616E6F6E6963616C204A534F4E206F626A6563742077697468207265706F7369746F72792C20626173652C20686561642C2070722C2065766964656E63652C2068656164732C206C696E74732C20636F6D6D616E6420616E642072656D6F74652E205468657365206172652061747472696275746564206167656E74207265706F7274732C206E6F7420656E67696E652D7665726966696564207265706F7369746F7279206F72206D65726765206361706162696C69746965732E225D2C22726F6C65223A2266696E616C5F6D616E61676572227D5D2C2272657175697265645F696E70757473223A5B7B22636F6E7472616374223A22626F756E6465642D746578744031222C226E616D65223A2272657175657374222C227265717569726564223A747275657D5D2C22726F6C6573223A7B22646576656C6F706572223A7B22656C69676962696C697479223A22776F726B6572222C2265786563757461626C65223A747275652C22696E646570656E64656E745F6F66223A5B227265766965776572222C227161222C2266696E616C5F6D616E61676572225D2C226B696E64223A226167656E74227D2C2266696E616C5F6D616E61676572223A7B22656C69676962696C697479223A22726567697374657265642D7465616D2D6D616E61676572222C2265786563757461626C65223A747275652C22696E646570656E64656E745F6F66223A5B22646576656C6F706572222C227265766965776572222C227161225D2C226B696E64223A226167656E74227D2C227161223A7B22656C69676962696C697479223A22776F726B6572222C2265786563757461626C65223A747275652C22696E646570656E64656E745F6F66223A5B22646576656C6F706572222C227265766965776572222C2266696E616C5F6D616E61676572225D2C226B696E64223A226167656E74227D2C227265766965776572223A7B22656C69676962696C697479223A22776F726B6572222C2265786563757461626C65223A747275652C22696E646570656E64656E745F6F66223A5B22646576656C6F706572222C227161222C2266696E616C5F6D616E61676572225D2C226B696E64223A226167656E74227D7D2C227465726D696E616C5F636F6E646974696F6E73223A7B227265706F727465645F6D65726765223A7B226F7574707574223A226D65726765227D7D2C2276657273696F6E223A337D','65b1045adf4f204f918a70a281b5a3c8cae7eaa7d9b603a3e7f3bd6242581dae','ee1e8f6d3d8117c8c0f9b1b551c166e58944ae3ef137e89b68b30f6fd08f7c36','workflow-sequential-compiler@2','workflow-sequential-validator@2','workflow-sequential-interpreter@2','workflow-sequential-capabilities@2');
INSERT INTO "workflow_seq_definitions" VALUES('seq-definition-354d40d35291a577fd9bda8dbd5671ed279d3085b9d963984cf5049d41a81242','release/happyranch/draft-review',1,X'7B226465736372697074696F6E223A22447261667420616E6420696E646570656E64656E7420726576696577206F66206120626F756E64656420726571756573743B20646F63756D656E74207175616C69747920616E64207265766965772065766964656E636520617265206167656E7420726573706F6E736962696C69746965732E222C22656E7472795F6E6F6465223A226472616674222C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D646566696E6974696F6E4032222C226964656E74697479223A2272656C656173652F686170707972616E63682F64726166742D726576696577222C226C696D697473223A7B226D61785F6576656E7473223A343039362C226D61785F7265636F766572696573223A322C226D61785F766973697473223A31367D2C226E6F646573223A5B7B226964223A226472616674222C22696E70757473223A5B7B226E616D65223A2272657175657374222C22736F75726365223A2272756E2E72657175657374227D2C7B226E616D65223A2266696E64696E6773222C227265717569726564223A66616C73652C22736F75726365223A2272657475726E65645F66696E64696E6773227D5D2C226C696D697473223A7B22617474656D707473223A332C227265636F766572696573223A312C227265766973696F6E73223A327D2C226F7574636F6D6573223A7B22424C4F434B223A7B22616374696F6E223A22686F6C64222C226F776E6572223A22696E69746961746F72222C2272656D656479223A226E6F5F6175746F6D617469635F7265747279227D2C2270726F6475636564223A7B22616374696F6E223A226E657874222C226E6F6465223A22726576696577227D7D2C226F75747075745F636F6E7472616374223A7B22736C6F74223A22646F63756D656E74222C2274797065223A22696D6D757461626C652D646F63756D656E744031227D2C22726573706F6E736962696C6974696573223A5B224472616674206F6E6C792074686520626F756E64656420617574686F72697A65642072657175657374207573696E67207468652061646472657373656420696E7075747320616E64207265706F72742074686520696D6D757461626C65205554462D3820646F63756D656E742E222C2252657669736520616761696E737420617474726962757465642072657475726E65645F66696E64696E677320776974686F757420657870616E64696E672074686520676F616C206F7220726573657474696E67207370656E7420616C6C6F77616E6365733B207573652070726F6475636564206F7220424C4F434B20776974682063617573616C2066696E64696E67732E225D2C22726F6C65223A22617574686F72227D2C7B226964223A22726576696577222C22696E70757473223A5B7B226E616D65223A2272657175657374222C22736F75726365223A2272756E2E72657175657374227D2C7B226E616D65223A22646F63756D656E74222C22736F75726365223A2263757272656E742E646F63756D656E74227D5D2C226C696D697473223A7B22617474656D707473223A332C227265636F766572696573223A312C227265766973696F6E73223A327D2C226F7574636F6D6573223A7B22415050524F5645223A7B22616374696F6E223A227465726D696E616C222C22636F6E646974696F6E223A22646F63756D656E745F617070726F766564227D2C22424C4F434B223A7B22616374696F6E223A22686F6C64222C226F776E6572223A22696E69746961746F72222C2272656D656479223A226E6F5F6175746F6D617469635F7265747279227D2C22524551554553545F4348414E474553223A7B22616374696F6E223A226E657874222C22636F6E73756D655F636F756E746572223A226E6F64655F7265766973696F6E73222C22696E76616C69646174655F646570656E64656E7473223A747275652C226E6F6465223A226472616674227D7D2C226F75747075745F636F6E7472616374223A7B22736C6F74223A22646F63756D656E745F726576696577222C2274797065223A2263616E6F6E6963616C2D6A736F6E2D6F626A6563744031227D2C22726573706F6E736962696C6974696573223A5B22496E646570656E64656E746C792072656164207468652073656C65637465642061646472657373656420696D6D757461626C6520646F63756D656E7420616E6420746865206F726967696E616C20726571756573743B20646F206E6F742072657669657720796F7572206F776E20636F6E747269627574696F6E2E222C225265706F727420612063616E6F6E6963616C204A534F4E206F626A656374207769746820766572646963742C2073656C656374656420646F63756D656E74207265666572656E636520616E64206469676573742C2063617573616C2066696E64696E67732C2065766964656E636520616E642065766964656E63655F6C696D6974732E205468657365206172652061747472696275746564207265706F7274732C206E6F7420656E67696E652D766572696669656420646F63756D656E74207175616C6974792E222C2255736520415050524F56452C20524551554553545F4348414E474553206F7220424C4F434B2E2050757420636F7272656374696F6E2066696E64696E677320696E207468652067656E657269632063616C6C6261636B2066696E64696E6773206669656C642061732077656C6C20617320746865207265706F727420736F2074686520656E67696E652061747472696275746573207468656D20746F2074686520726576697365642064726166742E20524556495345206973206E6F742061206465636C61726564206F7574636F6D652E225D2C22726F6C65223A227265766965776572227D5D2C2272657175697265645F696E70757473223A5B7B22636F6E7472616374223A22626F756E6465642D746578744031222C226E616D65223A2272657175657374222C227265717569726564223A747275657D5D2C22726F6C6573223A7B22617574686F72223A7B22656C69676962696C697479223A22776F726B6572222C2265786563757461626C65223A747275652C22696E646570656E64656E745F6F66223A5B227265766965776572225D2C226B696E64223A226167656E74227D2C227265766965776572223A7B22656C69676962696C697479223A22776F726B6572222C2265786563757461626C65223A747275652C22696E646570656E64656E745F6F66223A5B22617574686F72225D2C226B696E64223A226167656E74227D7D2C227465726D696E616C5F636F6E646974696F6E73223A7B22646F63756D656E745F617070726F766564223A7B226F7574707574223A22646F63756D656E745F726576696577227D7D2C2276657273696F6E223A317D','f56b57b3ef688a2e1130cf970c98757033bcb2230dc2885e633f1e43ac7c1a65','7e89d8ce22c1b7a8e462911fabce17845f67b298a7288b81c94b02831c7afcf2','workflow-sequential-compiler@2','workflow-sequential-validator@2','workflow-sequential-interpreter@2','workflow-sequential-capabilities@2');
INSERT INTO "workflow_seq_definitions" VALUES('s3-definition','release/synthetic/assignments',1,X'7B226465736372697074696F6E223A2250726976617465205333206E6F2D6C61756E63682070726F6F66222C22656E7472795F6E6F6465223A22646576656C6F70222C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D646566696E6974696F6E4032222C226964656E74697479223A2272656C656173652F73796E7468657469632F61737369676E6D656E7473222C226C696D697473223A7B226D61785F6576656E7473223A382C226D61785F7265636F766572696573223A302C226D61785F766973697473223A337D2C226E6F646573223A5B7B226964223A22646576656C6F70222C22696E70757473223A5B7B226E616D65223A2272657175657374222C227265717569726564223A747275652C22736F75726365223A2272756E2E72657175657374227D5D2C226C696D697473223A7B22617474656D707473223A312C227265636F766572696573223A302C227265766973696F6E73223A307D2C226F7574636F6D6573223A7B2266696E697368223A7B22616374696F6E223A227465726D696E616C222C22636F6E646974696F6E223A226561726C79227D2C227061757365223A7B22616374696F6E223A22686F6C64222C226F776E6572223A22696E69746961746F72222C2272656D656479223A226E6F5F6175746F6D617469635F7265747279227D2C227265616479223A7B22616374696F6E223A226E657874222C226E6F6465223A22726576696577227D2C2272656A656374223A7B22616374696F6E223A226661696C222C22636F6465223A226465636C617265645F6661696C757265227D7D2C226F75747075745F636F6E7472616374223A7B22736C6F74223A22646576656C6F705F6F7574707574222C2274797065223A2263616E6F6E6963616C2D6A736F6E2D6F626A6563744031227D2C22726573706F6E736962696C6974696573223A5B225265706F727420626F756E64656420707269766174652061737369676E6D656E742065766964656E6365225D2C22726F6C65223A22646576656C6F706572227D2C7B226964223A22726576696577222C22696E70757473223A5B7B226E616D65223A2272657175657374222C227265717569726564223A747275652C22736F75726365223A2272756E2E72657175657374227D5D2C226C696D697473223A7B22617474656D707473223A312C227265636F766572696573223A302C227265766973696F6E73223A307D2C226F7574636F6D6573223A7B227265616479223A7B22616374696F6E223A226E657874222C226E6F6465223A2266696E616C227D7D2C226F75747075745F636F6E7472616374223A7B22736C6F74223A227265766965775F6F7574707574222C2274797065223A2263616E6F6E6963616C2D6A736F6E2D6F626A6563744031227D2C22726573706F6E736962696C6974696573223A5B225265706F727420626F756E64656420707269766174652061737369676E6D656E742065766964656E6365225D2C22726F6C65223A227265766965776572227D2C7B226964223A2266696E616C222C22696E70757473223A5B7B226E616D65223A2272657175657374222C227265717569726564223A747275652C22736F75726365223A2272756E2E72657175657374227D5D2C226C696D697473223A7B22617474656D707473223A312C227265636F766572696573223A302C227265766973696F6E73223A307D2C226F7574636F6D6573223A7B227265616479223A7B22616374696F6E223A227465726D696E616C222C22636F6E646974696F6E223A22646F6E65227D7D2C226F75747075745F636F6E7472616374223A7B22736C6F74223A2266696E616C5F6F7574707574222C2274797065223A2263616E6F6E6963616C2D6A736F6E2D6F626A6563744031227D2C22726573706F6E736962696C6974696573223A5B225265706F727420626F756E64656420707269766174652061737369676E6D656E742065766964656E6365225D2C22726F6C65223A226D616E61676572227D5D2C2272657175697265645F696E70757473223A5B7B22636F6E7472616374223A22626F756E6465642D746578744031222C226E616D65223A2272657175657374222C227265717569726564223A747275657D5D2C22726F6C6573223A7B22646576656C6F706572223A7B22656C69676962696C697479223A22776F726B6572222C2265786563757461626C65223A747275652C22696E646570656E64656E745F6F66223A5B5D2C226B696E64223A226167656E74227D2C226D616E61676572223A7B22656C69676962696C697479223A22726567697374657265642D7465616D2D6D616E61676572222C2265786563757461626C65223A747275652C22696E646570656E64656E745F6F66223A5B5D2C226B696E64223A226167656E74227D2C227265766965776572223A7B22656C69676962696C697479223A22776F726B6572222C2265786563757461626C65223A747275652C22696E646570656E64656E745F6F66223A5B22646576656C6F706572225D2C226B696E64223A226167656E74227D7D2C227465726D696E616C5F636F6E646974696F6E73223A7B22646F6E65223A7B226F7574707574223A2266696E616C5F6F7574707574227D2C226561726C79223A7B226F7574707574223A22646576656C6F705F6F7574707574227D7D2C2276657273696F6E223A317D','ac5873b24a043a685d8f06c8d8bdf13d8ab0fcb222fab13b417b4444e831633b','ac5873b24a043a685d8f06c8d8bdf13d8ab0fcb222fab13b417b4444e831633b','workflow-sequential-compiler@2','workflow-sequential-validator@2','workflow-sequential-interpreter@2','workflow-sequential-capabilities@2');
CREATE TABLE workflow_seq_events (
  id TEXT NOT NULL PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES workflow_seq_runs(id),
  engine_version INTEGER NOT NULL DEFAULT 1 CHECK(typeof(engine_version)='integer' AND engine_version IN (1,2)),
  sequence INTEGER NOT NULL CHECK(typeof(sequence)='integer' AND sequence BETWEEN 1 AND 4096),
  operation_key TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('admitted','transition','cancelled','returned','held','control','failed','cancellation_finished','failure_observed')),
  prior_digest TEXT NOT NULL,
  event_bytes BLOB NOT NULL CHECK(typeof(event_bytes)='blob'),
  event_digest TEXT NOT NULL,
  source_visit_id TEXT,
  source_result_id INTEGER REFERENCES task_results(id)
    CHECK(source_result_id IS NULL OR (typeof(source_result_id)='integer' AND source_result_id>0)),
  FOREIGN KEY(source_visit_id,run_id) REFERENCES workflow_seq_visits(id,run_id),
  CHECK((kind='transition' AND source_visit_id IS NOT NULL AND source_result_id IS NOT NULL) OR
        (kind!='transition' AND ((engine_version=1 AND source_visit_id IS NULL AND source_result_id IS NULL) OR
         (engine_version=2 AND (source_result_id IS NULL OR source_visit_id IS NOT NULL))))),
  FOREIGN KEY(run_id,engine_version) REFERENCES workflow_seq_runs(id,engine_version),
  UNIQUE(run_id,sequence),
  UNIQUE(run_id,operation_key),
  UNIQUE(source_visit_id),
  UNIQUE(source_result_id),
  UNIQUE(id,run_id)
);
INSERT INTO "workflow_seq_events" VALUES('seq-event-48ef5c5a0196d83070cb39f3b9e70039adf52ff5e3d91b3cc388f9a0315fca0f','seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c',2,1,'s5-start-A','admitted','0000000000000000000000000000000000000000000000000000000000000000',X'7B2261737369676E6D656E745F736E617073686F745F646967657374223A2235653635396433316362383861653736306332646666373432336364643130383830373038323038666563383265323335343962303932636538346437326230222C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D73746F726167652D6576656E744032222C226B696E64223A2261646D6974746564222C226F7065726174696F6E5F6B6579223A2273352D73746172742D41222C227072696F725F646967657374223A2230303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030222C2272756E5F6964223A227365712D72756E2D66313064396433343037656665313133386363346437323136396532333635373334613435663332313063616533363161353437326237346133323730363063222C2273657175656E6365223A317D','550e95405e3980979def50396033a8bb304c72043848ea11401b11ba9361f8a9',NULL,NULL);
INSERT INTO "workflow_seq_events" VALUES('seq-event-05be6c3438bae449231eb6be3e941361ed010075ba5e69e5ce5fe4e54f4f9ec7','seq-run-e812a225f440d9d3dd5e72475bf76290e10e9326728cbabfee364d018f7421d1',2,1,'s5-start-B','admitted','0000000000000000000000000000000000000000000000000000000000000000',X'7B2261737369676E6D656E745F736E617073686F745F646967657374223A2235653635396433316362383861653736306332646666373432336364643130383830373038323038666563383265323335343962303932636538346437326230222C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D73746F726167652D6576656E744032222C226B696E64223A2261646D6974746564222C226F7065726174696F6E5F6B6579223A2273352D73746172742D42222C227072696F725F646967657374223A2230303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030303030222C2272756E5F6964223A227365712D72756E2D65383132613232356634343064396433646435653732343735626637363239306531306539333236373238636261626665653336346430313866373432316431222C2273657175656E6365223A317D','550154e86853c15a577fc04c1354d392a8505206ca16c56fb2cff79cc819837e',NULL,NULL);
INSERT INTO "workflow_seq_events" VALUES('seq-event-155745b337c5edeca70a0cb8066b2fd3e547d184c3d7cf43ca75e98b277b8b7b','seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c',2,2,'hold-seq-visit-48ef5c5a0196d83070cb39f3b9e70039adf52ff5e3d91b3cc388f9a0315fca0f','held','550e95405e3980979def50396033a8bb304c72043848ea11401b11ba9361f8a9',X'7B226361757365223A227461736B5F74696D65645F6F75745F776974686F75745F726573756C74222C22636C6F73757265223A7B226B696E64223A22736574746C6564222C226F757465725F646967657374223A2239353962313337363363343731383932663535336135616464363331386433343032363263653830636531343034623063623966366561653038303835386230222C22726573756C745F6964223A6E756C6C2C227465726D696E616C5F646967657374223A2235383739343464313965653334663362643139643639306161346338353766396363393364316539633131363533643563313630326432623630616638646230227D2C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D73746F726167652D6576656E744032222C226B696E64223A2268656C64222C226E6F6465223A22646576656C6F70222C226F7065726174696F6E5F6B6579223A22686F6C642D7365712D76697369742D34386566356335613031393664383330373063623339663362396537303033396164663532666635653364393162336363333838663961303331356663613066222C227072696F725F646967657374223A2235353065393534303565333938303937396465663530333936303333613862623330346337323034333834386561313134303162313162613933363166386139222C2272756E5F6964223A227365712D72756E2D66313064396433343037656665313133386363346437323136396532333635373334613435663332313063616533363161353437326237346133323730363063222C2273657175656E6365223A322C2276697369745F6964223A227365712D76697369742D34386566356335613031393664383330373063623339663362396537303033396164663532666635653364393162336363333838663961303331356663613066227D','e9c96fa7a8e7033b5fc66d76d175abcb40c31f4bd59b25f60f88044294f674f9','seq-visit-48ef5c5a0196d83070cb39f3b9e70039adf52ff5e3d91b3cc388f9a0315fca0f',NULL);
CREATE TABLE workflow_seq_evidence (
  id TEXT NOT NULL PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES workflow_seq_runs(id),
  visit_id TEXT,
  kind TEXT NOT NULL CHECK(kind IN ('preflight','review','qa','intent','action','observation','terminal','outer')),
  evidence_bytes BLOB NOT NULL CHECK(typeof(evidence_bytes)='blob'),
  evidence_digest TEXT NOT NULL,
  task_id TEXT REFERENCES tasks(id),
  principal TEXT,
  session_id TEXT,
  result_id INTEGER REFERENCES task_results(id)
    CHECK(result_id IS NULL OR (typeof(result_id)='integer' AND result_id>0)),
  FOREIGN KEY(visit_id,run_id) REFERENCES workflow_seq_visits(id,run_id),
  CHECK((task_id IS NULL AND principal IS NULL AND session_id IS NULL AND result_id IS NULL) OR
        (task_id IS NOT NULL AND principal IS NOT NULL AND session_id IS NOT NULL AND result_id IS NOT NULL))
);
INSERT INTO "workflow_seq_evidence" VALUES('d31dcef15aa8274efa67f093d3471b4cafd0f13c5af6e4e4b46dabc0018556fe','seq-run-e812a225f440d9d3dd5e72475bf76290e10e9326728cbabfee364d018f7421d1',NULL,'outer',X'7B226361757365223A6E756C6C2C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D736F757263652D6F757465724032222C22696E766F636174696F6E5F6964223A2273352D736F757263652D696E766F636174696F6E2D73332D736F757263652D73657373696F6E222C22706F736974697665223A747275652C227072696E636970616C223A2273335F6D616E61676572222C22726573756C745F6964223A312C2273657373696F6E5F6964223A2273332D736F757263652D73657373696F6E222C227461736B5F6964223A2273332D736F75726365227D','8ee6c035956225bd79a21ecc68ebbacee86afb8fe1de627a0d2d9b4c91162204',NULL,NULL,NULL,NULL);
INSERT INTO "workflow_seq_evidence" VALUES('7085dfee3842aaa44af47d64b0157bf937b5c87a1dfa8e466d3f876d43911150','seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c',NULL,'outer',X'7B226361757365223A6E756C6C2C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D736F757263652D6F757465724032222C22696E766F636174696F6E5F6964223A2273352D736F757263652D696E766F636174696F6E2D73332D736F757263652D73657373696F6E222C22706F736974697665223A747275652C227072696E636970616C223A2273335F6D616E61676572222C22726573756C745F6964223A312C2273657373696F6E5F6964223A2273332D736F757263652D73657373696F6E222C227461736B5F6964223A2273332D736F75726365227D','8ee6c035956225bd79a21ecc68ebbacee86afb8fe1de627a0d2d9b4c91162204',NULL,NULL,NULL,NULL);
INSERT INTO "workflow_seq_evidence" VALUES('c81104f4a5ac5aff95b2df21ad6d9fb32d8684003f918a5eda7b0aab9444c597','seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c','seq-visit-48ef5c5a0196d83070cb39f3b9e70039adf52ff5e3d91b3cc388f9a0315fca0f','terminal',X'7B2263616C6C6261636B223A6E756C6C2C22636C617373696669636174696F6E223A22756E6B6E6F776E222C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D7465726D696E616C4031222C2268616E646C655F646967657374223A2231313131313131313131313131313131313131313131313131313131313131313131313131313131313131313131313131313131313131313131313131313131222C22696E766F636174696F6E5F6964223A22707269766174652D696E766F636174696F6E2D31222C227072696E636970616C223A2273335F617574686F72222C2272656365697074223A7B226261636B656E64223A226C696E75782D73797374656D642D6367726F75702D7632222C22636C65616E75705F737461747573223A22636C65616E222C22717569657363656E74223A747275652C227375727669766F7273223A5B5D2C227465726D696E616C5F726561736F6E223A2274696D656F7574227D2C2272657175657374223A7B226167656E745F6964223A2273335F617574686F72222C226C6F676963616C5F6964223A225441534B2D303032222C226F7267223A2273637261746368222C2272657472795F617474656D7074223A307D2C2273657373696F6E5F6964223A22707269766174652D73657373696F6E2D31222C227461736B5F6964223A225441534B2D303032227D','587944d19ee34f3bd19d690aa4c857f9cc93d1e9c11653d5c1602d2b60af8db0',NULL,NULL,NULL,NULL);
INSERT INTO "workflow_seq_evidence" VALUES('1003afa5933cd3bc9046bdd2dd6aa7b237c33c53a510c7421feef4816f16078a','seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c','seq-visit-48ef5c5a0196d83070cb39f3b9e70039adf52ff5e3d91b3cc388f9a0315fca0f','outer',X'7B2263616C6C6261636B223A6E756C6C2C22636C6F73655F72656D6F766564223A747275652C22657865637574696F6E5F756E6B6E6F776E223A66616C73652C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D6F757465724031222C22696E766F636174696F6E5F6964223A22707269766174652D696E766F636174696F6E2D31222C226E61746976655F7068617365223A22726573756C745F70726F63657373696E67222C22706F736974697665223A747275652C227072696E636970616C223A2273335F617574686F72222C2272656C656173655F6F776E6572223A22707269766174652D696E766F636174696F6E2D31222C2272656C656173655F72656D6F766564223A747275652C2273657373696F6E5F6964223A22707269766174652D73657373696F6E2D31222C227461736B5F6964223A225441534B2D303032222C22747261636B65725F636C656172223A747275657D','959b13763c471892f553a5add6318d340262ce80ce1404b0cb9f6eae080858b0',NULL,NULL,NULL,NULL);
CREATE TABLE workflow_seq_inbox (
  initiator_task_id TEXT NOT NULL REFERENCES tasks(id),
  notification_id TEXT NOT NULL,
  initiator_principal TEXT NOT NULL,
  run_id TEXT NOT NULL REFERENCES workflow_seq_runs(id),
  event_id TEXT NOT NULL,
  notification_bytes BLOB NOT NULL CHECK(typeof(notification_bytes)='blob' AND length(notification_bytes)<=16384),
  notification_digest TEXT NOT NULL,
  FOREIGN KEY(event_id,run_id) REFERENCES workflow_seq_events(id,run_id),
  FOREIGN KEY(run_id,initiator_task_id,initiator_principal) REFERENCES workflow_seq_runs(id,source_task_id,source_principal),
  PRIMARY KEY(initiator_task_id,notification_id),
  UNIQUE(event_id)
);
INSERT INTO "workflow_seq_inbox" VALUES('s3-source','seq-wake-c0be99a58724539859d31814d8bb5fe7d228dd0523822462597db604531045a4','s3_manager','seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c','seq-event-155745b337c5edeca70a0cb8066b2fd3e547d184c3d7cf43ca75e98b277b8b7b',X'7B2261737369676E6D656E745F67656E65726174696F6E223A312C226361757365223A227461736B5F74696D65645F6F75745F776974686F75745F726573756C74222C22646961676E6F73746963223A227461736B5F74696D65645F6F75745F776974686F75745F726573756C74222C226566666563745F646973706F736974696F6E223A22756E7665726966696564222C226576656E745F6964223A227365712D6576656E742D31353537343562333337633565646563613730613063623830363662326664336535343764313834633364376366343363613735653938623237376238623762222C226576656E745F73657175656E6365223A322C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D696E69746961746F722D77616B654032222C22696E69746961746F725F6167656E745F6964223A2273335F6D616E61676572222C22696E69746961746F725F7461736B5F6964223A2273332D736F75726365222C226B696E64223A2268656C64222C226E6F64655F6964223A22646576656C6F70222C226E6F74696669636174696F6E5F6964223A227365712D77616B652D63306265393961353837323435333938353964333138313464386262356665376432323864643035323338323234363235393764623630343533313034356134222C22726573756C745F6964223A6E756C6C2C22726F6C655F6964223A22646576656C6F706572222C2272756E5F6964223A227365712D72756E2D66313064396433343037656665313133386363346437323136396532333635373334613435663332313063616533363161353437326237346133323730363063222C2273656C65637465645F6F75747075745F72656673223A5B5D2C227374617465223A2268656C64222C22737465705F7461736B5F6964223A225441534B2D303032222C227465726D696E616C5F6F7574636F6D65223A6E756C6C2C2276697369745F6964223A227365712D76697369742D34386566356335613031393664383330373063623339663362396537303033396164663532666635653364393162336363333838663961303331356663613066227D','651b3b3c54a8b2cb58a025eb066856431868622ef50007c741680e8393b115e2');
CREATE TABLE workflow_seq_inbox_deliveries (
  initiator_task_id TEXT NOT NULL,
  session_id TEXT NOT NULL,
  notification_id TEXT NOT NULL,
  FOREIGN KEY(initiator_task_id,notification_id) REFERENCES workflow_seq_inbox(initiator_task_id,notification_id),
  PRIMARY KEY(initiator_task_id,session_id,notification_id)
);
INSERT INTO "workflow_seq_inbox_deliveries" VALUES('s3-source','s6-historical-consume','seq-wake-c0be99a58724539859d31814d8bb5fe7d228dd0523822462597db604531045a4');
CREATE TABLE workflow_seq_node_counters (
  run_id TEXT NOT NULL REFERENCES workflow_seq_runs(id),
  node_id TEXT NOT NULL,
  visits INTEGER NOT NULL CHECK(typeof(visits)='integer' AND visits BETWEEN 0 AND 64),
  revisions INTEGER NOT NULL CHECK(typeof(revisions)='integer' AND revisions BETWEEN 0 AND 64),
  PRIMARY KEY(run_id,node_id)
);
CREATE TABLE workflow_seq_outbox (
  id TEXT NOT NULL PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES workflow_seq_runs(id),
  event_id TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('visit_queued','run_return','initiator_wake')),
  visit_id TEXT,
  task_id TEXT NOT NULL REFERENCES tasks(id),
  notification_bytes BLOB NOT NULL CHECK(typeof(notification_bytes)='blob'),
  notification_digest TEXT NOT NULL,
  FOREIGN KEY(event_id,run_id) REFERENCES workflow_seq_events(id,run_id),
  FOREIGN KEY(visit_id,run_id) REFERENCES workflow_seq_visits(id,run_id),
  CHECK((kind='visit_queued' AND visit_id IS NOT NULL) OR (kind IN ('run_return','initiator_wake') AND visit_id IS NULL)),
  UNIQUE(event_id,kind)
);
INSERT INTO "workflow_seq_outbox" VALUES('seq-outbox-48ef5c5a0196d83070cb39f3b9e70039adf52ff5e3d91b3cc388f9a0315fca0f','seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c','seq-event-48ef5c5a0196d83070cb39f3b9e70039adf52ff5e3d91b3cc388f9a0315fca0f','visit_queued','seq-visit-48ef5c5a0196d83070cb39f3b9e70039adf52ff5e3d91b3cc388f9a0315fca0f','TASK-002',X'7B226576656E745F6964223A227365712D6576656E742D34386566356335613031393664383330373063623339663362396537303033396164663532666635653364393162336363333838663961303331356663613066222C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D6E6F74696669636174696F6E2D73746F726167654031222C226B696E64223A2276697369745F717565756564222C226E6F74696669636174696F6E5F6964223A227365712D6F7574626F782D34386566356335613031393664383330373063623339663362396537303033396164663532666635653364393162336363333838663961303331356663613066222C2272756E5F6964223A227365712D72756E2D66313064396433343037656665313133386363346437323136396532333635373334613435663332313063616533363161353437326237346133323730363063222C227461736B5F6964223A225441534B2D303032222C2276697369745F6964223A227365712D76697369742D34386566356335613031393664383330373063623339663362396537303033396164663532666635653364393162336363333838663961303331356663613066227D','d975f9b146eac89c6f5dd7feb04a81d256a1783d27284446733b503cc7b9027b');
INSERT INTO "workflow_seq_outbox" VALUES('seq-outbox-05be6c3438bae449231eb6be3e941361ed010075ba5e69e5ce5fe4e54f4f9ec7','seq-run-e812a225f440d9d3dd5e72475bf76290e10e9326728cbabfee364d018f7421d1','seq-event-05be6c3438bae449231eb6be3e941361ed010075ba5e69e5ce5fe4e54f4f9ec7','visit_queued','seq-visit-05be6c3438bae449231eb6be3e941361ed010075ba5e69e5ce5fe4e54f4f9ec7','TASK-004',X'7B226576656E745F6964223A227365712D6576656E742D30356265366333343338626165343439323331656236626533653934313336316564303130303735626135653639653563653566653465353466346639656337222C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D6E6F74696669636174696F6E2D73746F726167654031222C226B696E64223A2276697369745F717565756564222C226E6F74696669636174696F6E5F6964223A227365712D6F7574626F782D30356265366333343338626165343439323331656236626533653934313336316564303130303735626135653639653563653566653465353466346639656337222C2272756E5F6964223A227365712D72756E2D65383132613232356634343064396433646435653732343735626637363239306531306539333236373238636261626665653336346430313866373432316431222C227461736B5F6964223A225441534B2D303034222C2276697369745F6964223A227365712D76697369742D30356265366333343338626165343439323331656236626533653934313336316564303130303735626135653639653563653566653465353466346639656337227D','4e9c0b34314ad30bd5d1e23c96c82e0e13b0e374249077cf424348bc95d6d876');
CREATE TABLE workflow_seq_outputs (
  id TEXT NOT NULL PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES workflow_seq_runs(id),
  engine_version INTEGER NOT NULL DEFAULT 1 CHECK(typeof(engine_version)='integer' AND engine_version IN (1,2)),
  visit_id TEXT NOT NULL,
  slot TEXT NOT NULL,
  epoch INTEGER CHECK(epoch IS NULL OR (typeof(epoch)='integer' AND epoch BETWEEN 1 AND 3)),
  contract TEXT NOT NULL,
  task_id TEXT NOT NULL REFERENCES tasks(id),
  session_id TEXT NOT NULL,
  result_id INTEGER NOT NULL REFERENCES task_results(id) CHECK(typeof(result_id)='integer' AND result_id>0),
  content_bytes BLOB NOT NULL CHECK(typeof(content_bytes)='blob'),
  content_digest TEXT NOT NULL,
  recipients_bytes BLOB NOT NULL CHECK(typeof(recipients_bytes)='blob'),
  FOREIGN KEY(visit_id,run_id) REFERENCES workflow_seq_visits(id,run_id),
  FOREIGN KEY(run_id,engine_version) REFERENCES workflow_seq_runs(id,engine_version),
  CHECK((engine_version=1 AND epoch IS NOT NULL) OR (engine_version=2 AND epoch IS NULL)),
  UNIQUE(visit_id,slot)
);
CREATE TABLE workflow_seq_pending (
  initiator_task_id TEXT NOT NULL,
  notification_id TEXT NOT NULL,
  PRIMARY KEY(initiator_task_id,notification_id),
  FOREIGN KEY(initiator_task_id,notification_id)
    REFERENCES workflow_seq_inbox(initiator_task_id,notification_id)
) WITHOUT ROWID;
CREATE TABLE workflow_seq_runs (
  id TEXT NOT NULL PRIMARY KEY,
  org_slug TEXT NOT NULL,
  definition_id TEXT NOT NULL REFERENCES workflow_seq_definitions(id),
  settings_id TEXT NOT NULL REFERENCES workflow_seq_settings(id),
  source_task_id TEXT NOT NULL REFERENCES tasks(id),
  source_principal TEXT NOT NULL,
  source_session_id TEXT NOT NULL,
  source_result_id INTEGER NOT NULL REFERENCES task_results(id)
    CHECK(typeof(source_result_id)='integer' AND source_result_id>0),
  carrier_task_id TEXT NOT NULL UNIQUE REFERENCES tasks(id),
  start_operation_key TEXT NOT NULL,
  start_bytes BLOB NOT NULL CHECK(typeof(start_bytes)='blob'),
  start_digest TEXT NOT NULL,
  original_limits_bytes BLOB NOT NULL CHECK(typeof(original_limits_bytes)='blob'),
  engine_version INTEGER NOT NULL DEFAULT 1 CHECK(typeof(engine_version)='integer' AND engine_version IN (1,2)),
  assignment_snapshot_bytes BLOB,
  assignment_snapshot_digest TEXT,
  assignment_generation INTEGER,
  held_node_id TEXT,
  held_event_id TEXT,
  terminal_outcome TEXT CHECK(terminal_outcome IN ('completed','failed','cancelled')),
  progress TEXT CHECK(progress IN ('queued','executing','result_pending_settlement','cancelling')),
  recovery_count INTEGER NOT NULL DEFAULT 0 CHECK(typeof(recovery_count)='integer' AND recovery_count BETWEEN 0 AND 64),
  active_visit_id TEXT,
  active_visit_selected INTEGER NOT NULL DEFAULT 1 CHECK(typeof(active_visit_selected)='integer' AND active_visit_selected=1),
  state TEXT NOT NULL CHECK(state IN ('active','held','completed','failed','cancelled','running','finished')),
  epoch INTEGER CHECK(epoch IS NULL OR (typeof(epoch)='integer' AND epoch BETWEEN 1 AND 3)),
  content_returns INTEGER CHECK(content_returns IS NULL OR (typeof(content_returns)='integer' AND content_returns BETWEEN 0 AND 2)),
  visit_count INTEGER NOT NULL CHECK(typeof(visit_count)='integer' AND visit_count BETWEEN 0 AND 64),
  event_count INTEGER NOT NULL CHECK(typeof(event_count)='integer' AND event_count BETWEEN 1 AND 4096),
  cas INTEGER NOT NULL CHECK(typeof(cas)='integer' AND cas>=0),
  last_event_id TEXT NOT NULL REFERENCES workflow_seq_events(id) DEFERRABLE INITIALLY DEFERRED,
  CHECK(source_task_id!=carrier_task_id),
  FOREIGN KEY(held_event_id,id) REFERENCES workflow_seq_events(id,run_id) DEFERRABLE INITIALLY DEFERRED,
  FOREIGN KEY(active_visit_id,id,active_visit_selected) REFERENCES workflow_seq_visits(id,run_id,selected) DEFERRABLE INITIALLY DEFERRED,
  CHECK((engine_version=1 AND epoch IS NOT NULL AND content_returns IS NOT NULL
    AND epoch=content_returns+1 AND visit_count>=1 AND state IN ('active','held','completed','failed','cancelled')
    AND assignment_snapshot_bytes IS NULL AND assignment_snapshot_digest IS NULL AND assignment_generation IS NULL
    AND held_node_id IS NULL AND held_event_id IS NULL AND terminal_outcome IS NULL AND progress IS NULL AND recovery_count=0) OR
    (engine_version=2 AND epoch IS NULL AND content_returns IS NULL
    AND typeof(assignment_snapshot_bytes)='blob' AND assignment_snapshot_digest IS NOT NULL
    AND typeof(assignment_generation)='integer' AND assignment_generation>0
    AND ((state='running' AND active_visit_id IS NOT NULL AND held_node_id IS NULL AND held_event_id IS NULL
          AND terminal_outcome IS NULL AND progress IS NOT NULL) OR
         (state='held' AND active_visit_id IS NULL AND held_node_id IS NOT NULL AND held_event_id IS NOT NULL
          AND terminal_outcome IS NULL AND progress IS NULL) OR
         (state='finished' AND active_visit_id IS NULL AND held_node_id IS NULL AND held_event_id IS NULL
          AND terminal_outcome IS NOT NULL AND progress IS NULL)))),
  UNIQUE(source_task_id,source_result_id,start_operation_key),
  UNIQUE(org_slug,source_principal,source_task_id,start_operation_key),
  UNIQUE(id,source_task_id,source_result_id,start_operation_key),
  UNIQUE(id,engine_version),
  UNIQUE(id,source_task_id,source_principal)
);
INSERT INTO "workflow_seq_runs" VALUES('seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c','scratch','s3-definition','s3-settings','s3-source','s3_manager','s3-source-session',1,'TASK-001','s5-start-A',X'7B22646566696E6974696F6E223A7B226361706162696C6974696573223A22776F726B666C6F772D73657175656E7469616C2D6361706162696C69746965734032222C22636F6D70696C6572223A22776F726B666C6F772D73657175656E7469616C2D636F6D70696C65724032222C22646566696E6974696F6E5F646967657374223A2261633538373362323461303433613638356438663036633864386264663133643861623066636232323266616231336234313762343434346538333136333362222C226964656E74697479223A2272656C656173652F73796E7468657469632F61737369676E6D656E7473222C22696E746572707265746572223A22776F726B666C6F772D73657175656E7469616C2D696E7465727072657465724032222C22736F757263655F646967657374223A2261633538373362323461303433613638356438663036633864386264663133643861623066636232323266616231336234313762343434346538333136333362222C2276616C696461746F72223A22776F726B666C6F772D73657175656E7469616C2D76616C696461746F724032222C2276657273696F6E223A317D2C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D73746172744032222C22696E70757473223A5B5D2C226C6F7765725F6C696D697473223A7B226D61785F6576656E7473223A382C226D61785F7265636F766572696573223A302C226D61785F766973697473223A337D2C226F7065726174696F6E5F6B6579223A2273352D73746172742D41222C2272657175657374223A22507269766174652061737369676E6D656E7420676F616C222C22726F6C655F6F7665727269646573223A5B7B227072696E636970616C223A2273335F617574686F72222C22726F6C65223A22646576656C6F706572227D2C7B227072696E636970616C223A2273335F6D616E61676572222C22726F6C65223A226D616E61676572227D2C7B227072696E636970616C223A2273335F726576696577222C22726F6C65223A227265766965776572227D5D2C2273657474696E6773223A7B2267656E65726174696F6E223A312C22736E617073686F745F646967657374223A2261303766336434663434633066643135663765616665386434313165316631346433616631656631353931316531653361376362316236613430383335623362227D2C22737465705F6F7665727269646573223A5B5D7D','3ce345e10750257627a92bd0c8a2c0bd6c4a1c106151158bf59094b019fa94fb',X'7B226D61785F6576656E7473223A382C226D61785F7265636F766572696573223A302C226D61785F766973697473223A332C226E6F64655F7265766973696F6E73223A7B7D7D',2,X'7B22617574686F72697479223A7B226167656E7473223A5B7B226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F616C74222C22726561736F6E696E675F6566666F7274223A2268696768222C22726F6C65223A22776F726B6572222C22737461747573223A22616374697665222C227465616D223A22656E67696E656572696E67227D2C7B226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F617574686F72222C22726561736F6E696E675F6566666F7274223A2268696768222C22726F6C65223A22776F726B6572222C22737461747573223A22616374697665222C227465616D223A22656E67696E656572696E67227D2C7B226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F6D616E61676572222C22726561736F6E696E675F6566666F7274223A2268696768222C22726F6C65223A226D616E61676572222C22737461747573223A22616374697665222C227465616D223A22656E67696E656572696E67227D2C7B226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F6F74686572222C22726561736F6E696E675F6566666F7274223A2268696768222C22726F6C65223A22776F726B6572222C22737461747573223A22616374697665222C227465616D223A226F74686572227D2C7B226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F6F746865725F6D616E61676572222C22726561736F6E696E675F6566666F7274223A2268696768222C22726F6C65223A226D616E61676572222C22737461747573223A22616374697665222C227465616D223A226F74686572227D2C7B226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F726576696577222C22726561736F6E696E675F6566666F7274223A2268696768222C22726F6C65223A22776F726B6572222C22737461747573223A22616374697665222C227465616D223A22656E67696E656572696E67227D5D2C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D61737369676E6D656E742D617574686F726974794032222C226F72675F736C7567223A2273637261746368222C227465616D73223A5B7B226D616E61676572223A7B226B696E64223A226167656E74222C227072696E636970616C223A2273335F6D616E61676572227D2C226E616D65223A22656E67696E656572696E67222C22776F726B657273223A5B2273335F616C74222C2273335F617574686F72222C2273335F726576696577225D7D2C7B226D616E61676572223A7B226B696E64223A226167656E74222C227072696E636970616C223A2273335F6F746865725F6D616E61676572227D2C226E616D65223A226F74686572222C22776F726B657273223A5B2273335F6F74686572225D7D5D7D2C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D7265736F6C7665642D61737369676E6D656E74734032222C226E6F646573223A5B7B22656666656374697665223A7B226D6F64656C223A226770742D352D746172676574222C22726561736F6E696E675F6566666F7274223A2268696768227D2C226578656375746F72223A7B22636F6D6D616E645F616461707465725F6964223A22636F646578222C226B696E64223A226275696C74696E222C226E616D65223A22636F646578222C22776F726B73706163655F616461707465725F6964223A22636F646578227D2C226E6F6465223A22646576656C6F70222C226F726967696E73223A7B226D6F64656C223A226167656E745F64656661756C74222C22726561736F6E696E675F6566666F7274223A226167656E745F64656661756C74227D2C227072696E636970616C223A2273335F617574686F72222C22726571756573746564223A7B7D2C22726F6C65223A22646576656C6F706572222C2273656C656374696F6E223A7B226D6F64656C5F6F76657272696465223A6E756C6C2C226F766572726964655F736F75726365223A6E756C6C2C22726561736F6E696E675F6566666F72745F6F76657272696465223A6E756C6C7D7D2C7B22656666656374697665223A7B226D6F64656C223A226770742D352D746172676574222C22726561736F6E696E675F6566666F7274223A2268696768227D2C226578656375746F72223A7B22636F6D6D616E645F616461707465725F6964223A22636F646578222C226B696E64223A226275696C74696E222C226E616D65223A22636F646578222C22776F726B73706163655F616461707465725F6964223A22636F646578227D2C226E6F6465223A22726576696577222C226F726967696E73223A7B226D6F64656C223A226167656E745F64656661756C74222C22726561736F6E696E675F6566666F7274223A226167656E745F64656661756C74227D2C227072696E636970616C223A2273335F726576696577222C22726571756573746564223A7B7D2C22726F6C65223A227265766965776572222C2273656C656374696F6E223A7B226D6F64656C5F6F76657272696465223A6E756C6C2C226F766572726964655F736F75726365223A6E756C6C2C22726561736F6E696E675F6566666F72745F6F76657272696465223A6E756C6C7D7D2C7B22656666656374697665223A7B226D6F64656C223A226770742D352D746172676574222C22726561736F6E696E675F6566666F7274223A2268696768227D2C226578656375746F72223A7B22636F6D6D616E645F616461707465725F6964223A22636F646578222C226B696E64223A226275696C74696E222C226E616D65223A22636F646578222C22776F726B73706163655F616461707465725F6964223A22636F646578227D2C226E6F6465223A2266696E616C222C226F726967696E73223A7B226D6F64656C223A226167656E745F64656661756C74222C22726561736F6E696E675F6566666F7274223A226167656E745F64656661756C74227D2C227072696E636970616C223A2273335F6D616E61676572222C22726571756573746564223A7B7D2C22726F6C65223A226D616E61676572222C2273656C656374696F6E223A7B226D6F64656C5F6F76657272696465223A6E756C6C2C226F766572726964655F736F75726365223A6E756C6C2C22726561736F6E696E675F6566666F72745F6F76657272696465223A6E756C6C7D7D5D2C226F72675F736C7567223A2273637261746368222C22726F6C6573223A5B7B226F726967696E223A2272756E222C227072696E636970616C223A2273335F617574686F72222C22726F6C65223A22646576656C6F706572227D2C7B226F726967696E223A2272756E222C227072696E636970616C223A2273335F6D616E61676572222C22726F6C65223A226D616E61676572227D2C7B226F726967696E223A2272756E222C227072696E636970616C223A2273335F726576696577222C22726F6C65223A227265766965776572227D5D2C227465616D223A22656E67696E656572696E67227D','5e659d31cb88ae760c2dff7423cdd10880708208fec82e23549b092ce84d72b0',1,'develop','seq-event-155745b337c5edeca70a0cb8066b2fd3e547d184c3d7cf43ca75e98b277b8b7b',NULL,NULL,0,NULL,1,'held',NULL,NULL,1,2,1,'seq-event-155745b337c5edeca70a0cb8066b2fd3e547d184c3d7cf43ca75e98b277b8b7b');
INSERT INTO "workflow_seq_runs" VALUES('seq-run-e812a225f440d9d3dd5e72475bf76290e10e9326728cbabfee364d018f7421d1','scratch','s3-definition','s3-settings','s3-source','s3_manager','s3-source-session',1,'TASK-003','s5-start-B',X'7B22646566696E6974696F6E223A7B226361706162696C6974696573223A22776F726B666C6F772D73657175656E7469616C2D6361706162696C69746965734032222C22636F6D70696C6572223A22776F726B666C6F772D73657175656E7469616C2D636F6D70696C65724032222C22646566696E6974696F6E5F646967657374223A2261633538373362323461303433613638356438663036633864386264663133643861623066636232323266616231336234313762343434346538333136333362222C226964656E74697479223A2272656C656173652F73796E7468657469632F61737369676E6D656E7473222C22696E746572707265746572223A22776F726B666C6F772D73657175656E7469616C2D696E7465727072657465724032222C22736F757263655F646967657374223A2261633538373362323461303433613638356438663036633864386264663133643861623066636232323266616231336234313762343434346538333136333362222C2276616C696461746F72223A22776F726B666C6F772D73657175656E7469616C2D76616C696461746F724032222C2276657273696F6E223A317D2C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D73746172744032222C22696E70757473223A5B5D2C226C6F7765725F6C696D697473223A7B226D61785F6576656E7473223A382C226D61785F7265636F766572696573223A302C226D61785F766973697473223A337D2C226F7065726174696F6E5F6B6579223A2273352D73746172742D42222C2272657175657374223A22507269766174652061737369676E6D656E7420676F616C222C22726F6C655F6F7665727269646573223A5B7B227072696E636970616C223A2273335F617574686F72222C22726F6C65223A22646576656C6F706572227D2C7B227072696E636970616C223A2273335F6D616E61676572222C22726F6C65223A226D616E61676572227D2C7B227072696E636970616C223A2273335F726576696577222C22726F6C65223A227265766965776572227D5D2C2273657474696E6773223A7B2267656E65726174696F6E223A312C22736E617073686F745F646967657374223A2261303766336434663434633066643135663765616665386434313165316631346433616631656631353931316531653361376362316236613430383335623362227D2C22737465705F6F7665727269646573223A5B5D7D','e77ea16f0694599975bf79332f66010b07f3d65389128d4eed4adc6008f1c431',X'7B226D61785F6576656E7473223A382C226D61785F7265636F766572696573223A302C226D61785F766973697473223A332C226E6F64655F7265766973696F6E73223A7B7D7D',2,X'7B22617574686F72697479223A7B226167656E7473223A5B7B226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F616C74222C22726561736F6E696E675F6566666F7274223A2268696768222C22726F6C65223A22776F726B6572222C22737461747573223A22616374697665222C227465616D223A22656E67696E656572696E67227D2C7B226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F617574686F72222C22726561736F6E696E675F6566666F7274223A2268696768222C22726F6C65223A22776F726B6572222C22737461747573223A22616374697665222C227465616D223A22656E67696E656572696E67227D2C7B226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F6D616E61676572222C22726561736F6E696E675F6566666F7274223A2268696768222C22726F6C65223A226D616E61676572222C22737461747573223A22616374697665222C227465616D223A22656E67696E656572696E67227D2C7B226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F6F74686572222C22726561736F6E696E675F6566666F7274223A2268696768222C22726F6C65223A22776F726B6572222C22737461747573223A22616374697665222C227465616D223A226F74686572227D2C7B226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F6F746865725F6D616E61676572222C22726561736F6E696E675F6566666F7274223A2268696768222C22726F6C65223A226D616E61676572222C22737461747573223A22616374697665222C227465616D223A226F74686572227D2C7B226578656375746F72223A22636F646578222C226D6F64656C223A226770742D352D746172676574222C226E616D65223A2273335F726576696577222C22726561736F6E696E675F6566666F7274223A2268696768222C22726F6C65223A22776F726B6572222C22737461747573223A22616374697665222C227465616D223A22656E67696E656572696E67227D5D2C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D61737369676E6D656E742D617574686F726974794032222C226F72675F736C7567223A2273637261746368222C227465616D73223A5B7B226D616E61676572223A7B226B696E64223A226167656E74222C227072696E636970616C223A2273335F6D616E61676572227D2C226E616D65223A22656E67696E656572696E67222C22776F726B657273223A5B2273335F616C74222C2273335F617574686F72222C2273335F726576696577225D7D2C7B226D616E61676572223A7B226B696E64223A226167656E74222C227072696E636970616C223A2273335F6F746865725F6D616E61676572227D2C226E616D65223A226F74686572222C22776F726B657273223A5B2273335F6F74686572225D7D5D7D2C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D7265736F6C7665642D61737369676E6D656E74734032222C226E6F646573223A5B7B22656666656374697665223A7B226D6F64656C223A226770742D352D746172676574222C22726561736F6E696E675F6566666F7274223A2268696768227D2C226578656375746F72223A7B22636F6D6D616E645F616461707465725F6964223A22636F646578222C226B696E64223A226275696C74696E222C226E616D65223A22636F646578222C22776F726B73706163655F616461707465725F6964223A22636F646578227D2C226E6F6465223A22646576656C6F70222C226F726967696E73223A7B226D6F64656C223A226167656E745F64656661756C74222C22726561736F6E696E675F6566666F7274223A226167656E745F64656661756C74227D2C227072696E636970616C223A2273335F617574686F72222C22726571756573746564223A7B7D2C22726F6C65223A22646576656C6F706572222C2273656C656374696F6E223A7B226D6F64656C5F6F76657272696465223A6E756C6C2C226F766572726964655F736F75726365223A6E756C6C2C22726561736F6E696E675F6566666F72745F6F76657272696465223A6E756C6C7D7D2C7B22656666656374697665223A7B226D6F64656C223A226770742D352D746172676574222C22726561736F6E696E675F6566666F7274223A2268696768227D2C226578656375746F72223A7B22636F6D6D616E645F616461707465725F6964223A22636F646578222C226B696E64223A226275696C74696E222C226E616D65223A22636F646578222C22776F726B73706163655F616461707465725F6964223A22636F646578227D2C226E6F6465223A22726576696577222C226F726967696E73223A7B226D6F64656C223A226167656E745F64656661756C74222C22726561736F6E696E675F6566666F7274223A226167656E745F64656661756C74227D2C227072696E636970616C223A2273335F726576696577222C22726571756573746564223A7B7D2C22726F6C65223A227265766965776572222C2273656C656374696F6E223A7B226D6F64656C5F6F76657272696465223A6E756C6C2C226F766572726964655F736F75726365223A6E756C6C2C22726561736F6E696E675F6566666F72745F6F76657272696465223A6E756C6C7D7D2C7B22656666656374697665223A7B226D6F64656C223A226770742D352D746172676574222C22726561736F6E696E675F6566666F7274223A2268696768227D2C226578656375746F72223A7B22636F6D6D616E645F616461707465725F6964223A22636F646578222C226B696E64223A226275696C74696E222C226E616D65223A22636F646578222C22776F726B73706163655F616461707465725F6964223A22636F646578227D2C226E6F6465223A2266696E616C222C226F726967696E73223A7B226D6F64656C223A226167656E745F64656661756C74222C22726561736F6E696E675F6566666F7274223A226167656E745F64656661756C74227D2C227072696E636970616C223A2273335F6D616E61676572222C22726571756573746564223A7B7D2C22726F6C65223A226D616E61676572222C2273656C656374696F6E223A7B226D6F64656C5F6F76657272696465223A6E756C6C2C226F766572726964655F736F75726365223A6E756C6C2C22726561736F6E696E675F6566666F72745F6F76657272696465223A6E756C6C7D7D5D2C226F72675F736C7567223A2273637261746368222C22726F6C6573223A5B7B226F726967696E223A2272756E222C227072696E636970616C223A2273335F617574686F72222C22726F6C65223A22646576656C6F706572227D2C7B226F726967696E223A2272756E222C227072696E636970616C223A2273335F6D616E61676572222C22726F6C65223A226D616E61676572227D2C7B226F726967696E223A2272756E222C227072696E636970616C223A2273335F726576696577222C22726F6C65223A227265766965776572227D5D2C227465616D223A22656E67696E656572696E67227D','5e659d31cb88ae760c2dff7423cdd10880708208fec82e23549b092ce84d72b0',1,NULL,NULL,NULL,'queued',0,'seq-visit-05be6c3438bae449231eb6be3e941361ed010075ba5e69e5ce5fe4e54f4f9ec7',1,'running',NULL,NULL,1,1,0,'seq-event-05be6c3438bae449231eb6be3e941361ed010075ba5e69e5ce5fe4e54f4f9ec7');
CREATE TABLE workflow_seq_schema_versions (
  version INTEGER NOT NULL PRIMARY KEY CHECK(typeof(version)='integer' AND version=2)
);
INSERT INTO "workflow_seq_schema_versions" VALUES(2);
CREATE TABLE workflow_seq_settings (
  id TEXT NOT NULL PRIMARY KEY,
  org_slug TEXT NOT NULL,
  definition_id TEXT NOT NULL REFERENCES workflow_seq_definitions(id),
  definition_identity TEXT NOT NULL,
  generation INTEGER NOT NULL CHECK(typeof(generation)='integer' AND generation>0),
  snapshot_bytes BLOB NOT NULL CHECK(typeof(snapshot_bytes)='blob'),
  snapshot_digest TEXT NOT NULL,
  UNIQUE(org_slug,definition_identity,generation)
);
INSERT INTO "workflow_seq_settings" VALUES('s3-settings','scratch','s3-definition','release/synthetic/assignments',1,X'7B2261646D697373696F6E223A22416C6C6F776564222C2262696E64696E6773223A5B5D2C22646566696E6974696F6E223A7B226361706162696C6974696573223A22776F726B666C6F772D73657175656E7469616C2D6361706162696C69746965734032222C22636F6D70696C6572223A22776F726B666C6F772D73657175656E7469616C2D636F6D70696C65724032222C22646566696E6974696F6E5F646967657374223A2261633538373362323461303433613638356438663036633864386264663133643861623066636232323266616231336234313762343434346538333136333362222C226964656E74697479223A2272656C656173652F73796E7468657469632F61737369676E6D656E7473222C22696E746572707265746572223A22776F726B666C6F772D73657175656E7469616C2D696E7465727072657465724032222C22736F757263655F646967657374223A2261633538373362323461303433613638356438663036633864386264663133643861623066636232323266616231336234313762343434346538333136333362222C2276616C696461746F72223A22776F726B666C6F772D73657175656E7469616C2D76616C696461746F724032222C2276657273696F6E223A317D2C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D73657474696E67732D73746F726167654032222C226C696D697473223A7B226D61785F6576656E7473223A382C226D61785F7265636F766572696573223A302C226D61785F766973697473223A337D7D','a07f3d4f44c0fd15f7eafe8d411e1f14d3af1ef15911e1e3a7cb1b6a40835b3b');
CREATE TABLE workflow_seq_settings_operations (
  id TEXT NOT NULL PRIMARY KEY,
  org_slug TEXT NOT NULL,
  principal TEXT NOT NULL,
  operation_key TEXT NOT NULL,
  request_bytes BLOB NOT NULL CHECK(typeof(request_bytes)='blob'),
  request_digest TEXT NOT NULL,
  settings_id TEXT NOT NULL UNIQUE REFERENCES workflow_seq_settings(id),
  receipt_bytes BLOB NOT NULL CHECK(typeof(receipt_bytes)='blob'),
  receipt_digest TEXT NOT NULL,
  UNIQUE(org_slug,principal,operation_key)
);
INSERT INTO "workflow_seq_settings_operations" VALUES('s3-operation','scratch','founder','s3-save',X'7B2265787065637465645F67656E65726174696F6E223A302C22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D73657474696E67732D6F7065726174696F6E2D73746F726167654031222C226F7065726174696F6E5F6B6579223A2273332D73617665222C227072696E636970616C223A22666F756E646572222C2273657474696E67735F6964223A2273332D73657474696E6773222C22736E617073686F745F646967657374223A2261303766336434663434633066643135663765616665386434313165316631346433616631656631353931316531653361376362316236613430383335623362227D','9181cb909628c1cdeefbdd24851dbc1be60fa56a3b684de4a2620d79a28df0ab','s3-settings',X'7B22666F726D6174223A22776F726B666C6F772D73657175656E7469616C2D73657474696E67732D726563656970742D73746F726167654031222C2267656E65726174696F6E223A312C226F7065726174696F6E5F6964223A2273332D6F7065726174696F6E222C2273657474696E67735F6964223A2273332D73657474696E6773222C22736E617073686F745F646967657374223A2261303766336434663434633066643135663765616665386434313165316631346433616631656631353931316531653361376362316236613430383335623362227D','d7755ed12bddb702830c3153921323b2696c555779e8d1bf6e1f97fb1088478b');
CREATE TABLE workflow_seq_source_memberships (
  wait_set_id TEXT NOT NULL,
  source_task_id TEXT NOT NULL REFERENCES tasks(id),
  run_id TEXT NOT NULL UNIQUE,
  source_result_id INTEGER NOT NULL REFERENCES task_results(id) CHECK(typeof(source_result_id)='integer' AND source_result_id>0),
  start_operation_key TEXT NOT NULL,
  FOREIGN KEY(wait_set_id,source_task_id) REFERENCES workflow_seq_source_wait_sets(id,source_task_id),
  FOREIGN KEY(run_id,source_task_id,source_result_id,start_operation_key)
    REFERENCES workflow_seq_runs(id,source_task_id,source_result_id,start_operation_key),
  PRIMARY KEY(wait_set_id,run_id)
);
INSERT INTO "workflow_seq_source_memberships" VALUES('seq-wait-set-9133809dbc48dcad2e0eb8845db0e46fb3ab3cd2a718ef69d4aa813ccdbcdb13','s3-source','seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c',1,'s5-start-A');
INSERT INTO "workflow_seq_source_memberships" VALUES('seq-wait-set-9133809dbc48dcad2e0eb8845db0e46fb3ab3cd2a718ef69d4aa813ccdbcdb13','s3-source','seq-run-e812a225f440d9d3dd5e72475bf76290e10e9326728cbabfee364d018f7421d1',1,'s5-start-B');
CREATE TABLE workflow_seq_source_wait_sets (
  id TEXT NOT NULL PRIMARY KEY,
  org_slug TEXT NOT NULL,
  source_task_id TEXT NOT NULL UNIQUE REFERENCES tasks(id),
  source_principal TEXT NOT NULL,
  UNIQUE(id,source_task_id)
);
INSERT INTO "workflow_seq_source_wait_sets" VALUES('seq-wait-set-9133809dbc48dcad2e0eb8845db0e46fb3ab3cd2a718ef69d4aa813ccdbcdb13','scratch','s3-source','s3_manager');
CREATE TABLE workflow_seq_visits (
  id TEXT NOT NULL PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES workflow_seq_runs(id),
  engine_version INTEGER NOT NULL DEFAULT 1 CHECK(typeof(engine_version)='integer' AND engine_version IN (1,2)),
  node_id TEXT NOT NULL,
  ordinal INTEGER NOT NULL CHECK(typeof(ordinal)='integer' AND ordinal BETWEEN 1 AND 64),
  epoch INTEGER CHECK(epoch IS NULL OR (typeof(epoch)='integer' AND epoch BETWEEN 1 AND 3)),
  predecessor_event_id TEXT REFERENCES workflow_seq_events(id),
  task_id TEXT NOT NULL UNIQUE REFERENCES tasks(id),
  principal TEXT NOT NULL,
  session_id TEXT,
  result_id INTEGER UNIQUE REFERENCES task_results(id)
    CHECK(result_id IS NULL OR (typeof(result_id)='integer' AND result_id>0)),
  result_bytes BLOB,
  result_digest TEXT,
  verified_checks_bytes BLOB,
  generic_checks_bytes BLOB,
  assignment_id TEXT,
  assignment_generation INTEGER,
  input_selection_bytes BLOB NOT NULL CHECK(typeof(input_selection_bytes)='blob'),
  input_selection_digest TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('queued','running','waiting','held','completed','failed','cancelled')),
  selected INTEGER NOT NULL CHECK(typeof(selected)='integer' AND selected IN (0,1)),
  CHECK(result_id IS NULL OR session_id IS NOT NULL),
  CHECK((result_id IS NULL AND result_bytes IS NULL AND result_digest IS NULL AND verified_checks_bytes IS NULL) OR
        (result_id IS NOT NULL AND typeof(result_bytes)='blob' AND result_digest IS NOT NULL AND ((engine_version=1 AND typeof(verified_checks_bytes)='blob' AND generic_checks_bytes IS NULL) OR
         (engine_version=2 AND verified_checks_bytes IS NULL AND typeof(generic_checks_bytes)='blob')))),
  CHECK(selected=0 OR state IN ('queued','running','waiting') OR (engine_version=1 AND state='held')),
  FOREIGN KEY(run_id,engine_version) REFERENCES workflow_seq_runs(id,engine_version),
  CHECK((engine_version=1 AND epoch IS NOT NULL) OR (engine_version=2 AND epoch IS NULL)),
  CHECK((engine_version=1 AND assignment_id IS NULL AND assignment_generation IS NULL AND generic_checks_bytes IS NULL) OR
        (engine_version=2 AND assignment_id IS NOT NULL AND typeof(assignment_generation)='integer' AND assignment_generation>0)),
  FOREIGN KEY(assignment_id,run_id) REFERENCES workflow_seq_assignments(id,run_id),
  UNIQUE(run_id,ordinal),
  UNIQUE(run_id,predecessor_event_id),
  UNIQUE(id,run_id),
  UNIQUE(id,run_id,selected)
);
INSERT INTO "workflow_seq_visits" VALUES('seq-visit-48ef5c5a0196d83070cb39f3b9e70039adf52ff5e3d91b3cc388f9a0315fca0f','seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c',2,'develop',1,NULL,NULL,'TASK-002','s3_author','private-session-1',NULL,NULL,NULL,NULL,NULL,'seq-assignment-e141ed784f17d54b7bd346b7dd23cde975963f4c317a64b056b9e6548ce409e8',1,X'7B226F757470757473223A5B5D7D','b08492e54429a493c95c96d3ac1f259e3d81e51724193cb998c89a607b3f61ac','held',0);
INSERT INTO "workflow_seq_visits" VALUES('seq-visit-05be6c3438bae449231eb6be3e941361ed010075ba5e69e5ce5fe4e54f4f9ec7','seq-run-e812a225f440d9d3dd5e72475bf76290e10e9326728cbabfee364d018f7421d1',2,'develop',1,NULL,NULL,'TASK-004','s3_author',NULL,NULL,NULL,NULL,NULL,NULL,'seq-assignment-7b90de6e8a192c6626ae4847e36294adeaaa909ccbc45af7e1f16639114f671c',1,X'7B226F757470757473223A5B5D7D','b08492e54429a493c95c96d3ac1f259e3d81e51724193cb998c89a607b3f61ac','queued',1);
CREATE TABLE workflow_submission_contributors (submission_id TEXT NOT NULL REFERENCES workflow_submissions(id), principal TEXT NOT NULL, source_task_id TEXT NOT NULL, source_session_id TEXT NOT NULL, source_result_id TEXT NOT NULL, contribution_kind TEXT NOT NULL, PRIMARY KEY(submission_id,principal,source_task_id,source_session_id,source_result_id));
CREATE TABLE workflow_submission_operations (
    submission_id TEXT PRIMARY KEY REFERENCES workflow_submissions(id),
    instance_id TEXT NOT NULL REFERENCES workflow_instances(id),
    org_slug TEXT NOT NULL,
    principal TEXT NOT NULL,
    source_task_id TEXT NOT NULL,
    source_session_id TEXT NOT NULL,
    operation_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    provenance_bytes BLOB NOT NULL,
    provenance_digest TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    UNIQUE(org_slug,principal,operation_key),
    UNIQUE(submission_id,source_task_id,source_session_id)
);
CREATE TABLE workflow_submission_result_links (
    submission_id TEXT PRIMARY KEY REFERENCES workflow_submission_operations(submission_id),
    source_task_id TEXT NOT NULL,
    source_session_id TEXT NOT NULL,
    task_result_id INTEGER NOT NULL REFERENCES task_results(id),
    result_bytes BLOB NOT NULL,
    result_digest TEXT NOT NULL,
    accepted_at TEXT NOT NULL,
    FOREIGN KEY(submission_id,source_task_id,source_session_id)
        REFERENCES workflow_submission_operations(submission_id,source_task_id,source_session_id)
);
CREATE TABLE workflow_submission_schema_versions (version INTEGER PRIMARY KEY CHECK(version=1));
INSERT INTO "workflow_submission_schema_versions" VALUES(1);
CREATE TABLE workflow_submissions (id TEXT PRIMARY KEY, instance_id TEXT NOT NULL REFERENCES workflow_instances(id), revision INTEGER NOT NULL CHECK(revision>0), submission_bytes BLOB NOT NULL, submission_digest TEXT NOT NULL, storage_ref TEXT, source_task_id TEXT NOT NULL, source_session_id TEXT NOT NULL, source_result_id TEXT, author_principal TEXT NOT NULL, UNIQUE(instance_id,revision), UNIQUE(id,submission_digest), CHECK(storage_ref IS NOT NULL OR length(submission_bytes)>0));
CREATE TABLE workflow_task_ownership (
  task_id TEXT NOT NULL PRIMARY KEY REFERENCES tasks(id),
  org_slug TEXT NOT NULL CHECK(typeof(org_slug)='text' AND length(org_slug)>0),
  version INTEGER NOT NULL CHECK(typeof(version)='integer' AND version IN (1,2,3)),
  kind TEXT NOT NULL CHECK(
    (version=1 AND kind IN ('legacy','draft','f5','document','coding_source_waiting','coding_carrier','coding_attempt')) OR
    (version=2 AND kind IN ('seq_source_waiting','seq_carrier','seq_visit')) OR (version=3 AND kind='seq_source_wait_set')),
  owner_id TEXT,
  CHECK((kind='legacy' AND owner_id IS NULL) OR
        (kind!='legacy' AND typeof(owner_id)='text' AND length(owner_id)>0))
);
INSERT INTO "workflow_task_ownership" VALUES('s3-source','scratch',3,'seq_source_wait_set','seq-wait-set-9133809dbc48dcad2e0eb8845db0e46fb3ab3cd2a718ef69d4aa813ccdbcdb13');
INSERT INTO "workflow_task_ownership" VALUES('s5-parent','scratch',1,'legacy',NULL);
INSERT INTO "workflow_task_ownership" VALUES('TASK-001','scratch',2,'seq_carrier','seq-run-f10d9d3407efe1138cc4d72169e2365734a45f3210cae361a5472b74a327060c');
INSERT INTO "workflow_task_ownership" VALUES('TASK-002','scratch',2,'seq_visit','seq-visit-48ef5c5a0196d83070cb39f3b9e70039adf52ff5e3d91b3cc388f9a0315fca0f');
INSERT INTO "workflow_task_ownership" VALUES('TASK-003','scratch',2,'seq_carrier','seq-run-e812a225f440d9d3dd5e72475bf76290e10e9326728cbabfee364d018f7421d1');
INSERT INTO "workflow_task_ownership" VALUES('TASK-004','scratch',2,'seq_visit','seq-visit-05be6c3438bae449231eb6be3e941361ed010075ba5e69e5ce5fe4e54f4f9ec7');
CREATE TABLE workflow_task_results (id TEXT PRIMARY KEY, instance_id TEXT NOT NULL, task_id TEXT NOT NULL, session_id TEXT NOT NULL, principal TEXT NOT NULL, generation INTEGER NOT NULL CHECK(generation>0), lifecycle TEXT NOT NULL CHECK(lifecycle='completed'), result_bytes BLOB NOT NULL, result_digest TEXT NOT NULL, FOREIGN KEY(instance_id,task_id,session_id) REFERENCES workflow_instance_tasks(instance_id,task_id,session_id), UNIQUE(instance_id,task_id,session_id,id));
CREATE TABLE workflow_template_drafts (id TEXT PRIMARY KEY, namespace TEXT NOT NULL, template_name TEXT NOT NULL, definition_bytes BLOB NOT NULL, definition_digest TEXT NOT NULL, compiler_pin TEXT NOT NULL, validator_pin TEXT NOT NULL, source_pin TEXT NOT NULL, author_principal TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE workflow_template_identities (id TEXT PRIMARY KEY, namespace TEXT NOT NULL, template_name TEXT NOT NULL, current_version INTEGER NOT NULL CHECK(current_version>=0), status TEXT NOT NULL CHECK(status IN ('active','retired')), created_at TEXT NOT NULL, UNIQUE(namespace,template_name));
CREATE TABLE workflow_template_identity_versions (template_identity_id TEXT NOT NULL REFERENCES workflow_template_identities(id), version INTEGER NOT NULL CHECK(version>0), template_version_id TEXT NOT NULL UNIQUE REFERENCES workflow_template_versions(id), content_digest TEXT NOT NULL, PRIMARY KEY(template_identity_id,version), UNIQUE(template_identity_id,content_digest));
CREATE TABLE workflow_template_publish_operations (org_slug TEXT NOT NULL, principal TEXT NOT NULL, operation_key TEXT NOT NULL, request_digest TEXT NOT NULL, template_identity_id TEXT NOT NULL REFERENCES workflow_template_identities(id), expected_current_version INTEGER NOT NULL CHECK(expected_current_version>=0), result_version INTEGER NOT NULL CHECK(result_version>0), template_version_id TEXT NOT NULL REFERENCES workflow_template_versions(id), PRIMARY KEY(org_slug,principal,operation_key));
CREATE TABLE workflow_template_versions (id TEXT PRIMARY KEY, draft_id TEXT NOT NULL REFERENCES workflow_template_drafts(id), namespace TEXT NOT NULL, template_name TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>0), definition_bytes BLOB NOT NULL, definition_digest TEXT NOT NULL, compiler_pin TEXT NOT NULL, validator_pin TEXT NOT NULL, source_pin TEXT NOT NULL, published_by TEXT NOT NULL, published_at TEXT NOT NULL, UNIQUE(namespace,template_name,version));
CREATE INDEX remote_enrollment_challenge_expiry
          ON remote_runner_enrollment_challenges(org_slug, expires_at)
          WHERE consumed_at IS NULL AND revoked_at IS NULL
    ;
CREATE INDEX idx_shared_artifact_expiry ON shared_artifact_generations(state,expires_at,name,generation);
CREATE INDEX idx_shared_artifact_operation_phase ON shared_artifact_operations(phase,name);
CREATE TRIGGER shared_artifact_reviews_no_update BEFORE UPDATE ON shared_artifact_inventory_reviews BEGIN SELECT RAISE(ABORT,'shared artifact inventory reviews are immutable'); END;
CREATE TRIGGER shared_artifact_activation_no_update BEFORE UPDATE ON shared_artifact_policy_activations BEGIN SELECT RAISE(ABORT,'shared artifact policy activations are immutable'); END;
CREATE TRIGGER shared_artifact_reviews_no_delete BEFORE DELETE ON shared_artifact_inventory_reviews BEGIN SELECT RAISE(ABORT,'shared artifact inventory reviews are immutable'); END;
CREATE TRIGGER shared_artifact_activation_no_delete BEFORE DELETE ON shared_artifact_policy_activations BEGIN SELECT RAISE(ABORT,'shared artifact policy activations are immutable'); END;
CREATE INDEX idx_manager_supersessions_original_root
                ON manager_supersessions(original_root_task_id);
CREATE TRIGGER manager_supersessions_no_update
                BEFORE UPDATE ON manager_supersessions
                BEGIN SELECT RAISE(ABORT, 'manager supersessions are append-only'); END;
CREATE TRIGGER manager_supersessions_no_delete
                BEFORE DELETE ON manager_supersessions
                BEGIN SELECT RAISE(ABORT, 'manager supersessions are append-only'); END;
CREATE INDEX idx_task_completion_recoveries_task
                ON task_completion_recoveries(task_id, agent, origin_session_id);
CREATE INDEX idx_dreams_agent_date
                ON dreams(agent_name, local_date);
CREATE INDEX idx_dreams_status
                ON dreams(status);
CREATE INDEX idx_dream_candidates_dream
                ON dream_kb_candidates(dream_id);
CREATE INDEX idx_dream_candidates_status
                ON dream_kb_candidates(status);
CREATE INDEX idx_work_hours_agent_date
                ON work_hours(agent_name, local_date);
CREATE INDEX idx_work_hours_status
                ON work_hours(status);
CREATE INDEX idx_schedules_agent_status
                ON schedules(agent_name, status);
CREATE INDEX idx_schedules_status_fire_at
                ON schedules(status, fire_at);
CREATE INDEX idx_threads_status ON threads(status);
CREATE INDEX idx_threads_started ON threads(started_at);
CREATE INDEX idx_task_attribute_definitions_active
                ON task_attribute_definitions(archived_at, definition_id);
CREATE INDEX idx_task_attribute_versions_key
                ON task_attribute_definition_versions(key, definition_id, version);
CREATE INDEX idx_task_attribute_keys_owner
                ON task_attribute_key_owners(definition_id, key);
CREATE INDEX idx_task_attribute_values_definition
                ON task_attribute_values(definition_id, task_id);
CREATE INDEX idx_task_attribute_events_task
                ON task_attribute_value_events(task_id, event_id);
CREATE TRIGGER task_attribute_definition_versions_immutable_update
                BEFORE UPDATE ON task_attribute_definition_versions BEGIN
                SELECT RAISE(ABORT, 'immutable task attribute record');
            END;
CREATE TRIGGER task_attribute_definition_versions_immutable_delete
                BEFORE DELETE ON task_attribute_definition_versions BEGIN
                SELECT RAISE(ABORT, 'immutable task attribute record');
            END;
CREATE TRIGGER task_attribute_key_owners_immutable_update
                BEFORE UPDATE ON task_attribute_key_owners BEGIN
                SELECT RAISE(ABORT, 'immutable task attribute record');
            END;
CREATE TRIGGER task_attribute_key_owners_immutable_delete
                BEFORE DELETE ON task_attribute_key_owners BEGIN
                SELECT RAISE(ABORT, 'immutable task attribute record');
            END;
CREATE TRIGGER task_attribute_admissions_immutable_update
                BEFORE UPDATE ON task_attribute_admissions BEGIN
                SELECT RAISE(ABORT, 'immutable task attribute record');
            END;
CREATE TRIGGER task_attribute_admissions_immutable_delete
                BEFORE DELETE ON task_attribute_admissions BEGIN
                SELECT RAISE(ABORT, 'immutable task attribute record');
            END;
CREATE TRIGGER task_attribute_initial_values_immutable_update
                BEFORE UPDATE ON task_attribute_initial_values BEGIN
                SELECT RAISE(ABORT, 'immutable task attribute record');
            END;
CREATE TRIGGER task_attribute_initial_values_immutable_delete
                BEFORE DELETE ON task_attribute_initial_values BEGIN
                SELECT RAISE(ABORT, 'immutable task attribute record');
            END;
CREATE TRIGGER task_attribute_value_events_immutable_update
                BEFORE UPDATE ON task_attribute_value_events BEGIN
                SELECT RAISE(ABORT, 'immutable task attribute record');
            END;
CREATE TRIGGER task_attribute_value_events_immutable_delete
                BEFORE DELETE ON task_attribute_value_events BEGIN
                SELECT RAISE(ABORT, 'immutable task attribute record');
            END;
CREATE INDEX idx_thread_guests_thread_state ON thread_guests(thread_id, state);
CREATE UNIQUE INDEX idx_thread_guests_token ON thread_guests(token_sha256);
CREATE INDEX idx_thread_participants_agent
                ON thread_participants(agent_name);
CREATE UNIQUE INDEX idx_thread_messages_thread_seq
                ON thread_messages(thread_id, seq);
CREATE INDEX idx_thread_message_attachments_message
                ON thread_message_attachments(thread_id, message_seq);
CREATE INDEX idx_thread_scoped_attachments_thread
                ON thread_scoped_attachments(thread_id);
CREATE INDEX idx_task_attachments_task
                ON task_attachments(task_id);
CREATE INDEX idx_thread_invocations_token
                ON thread_invocations(invocation_token);
CREATE INDEX idx_thread_invocations_thread
                ON thread_invocations(thread_id);
CREATE INDEX idx_thread_invocations_pending
                ON thread_invocations(status) WHERE status = 'pending';
CREATE INDEX idx_thread_reply_delivery_state_thread
                ON thread_reply_delivery_state(thread_id);
CREATE INDEX idx_thread_reply_breaker_due
                ON thread_reply_breaker_episodes(state, cooldown_until);
CREATE UNIQUE INDEX idx_thread_reply_breaker_probe_lease
                ON thread_reply_breaker_episodes(probe_lease_id)
                WHERE probe_lease_id IS NOT NULL;
CREATE INDEX idx_thread_reply_breaker_receipts_episode
                ON thread_reply_breaker_receipts(episode_id);
CREATE UNIQUE INDEX idx_trex_open
                ON thread_reply_exchange(thread_id) WHERE state = 'open';
CREATE INDEX idx_trex_state
                ON thread_reply_exchange(state);
CREATE INDEX idx_trex_thread_seq
                ON thread_reply_exchange(thread_id, open_seq);
CREATE INDEX idx_txed_state
                ON thread_exchange_deferrals(state);
CREATE INDEX idx_txed_thread
                ON thread_exchange_deferrals(thread_id, exchange_id);
CREATE INDEX jobs_task_id_idx ON jobs(task_id);
CREATE INDEX jobs_status_idx  ON jobs(status);
CREATE INDEX idx_sve_skill_id
                ON skill_validation_events(skill_id);
CREATE INDEX idx_sve_agent
                ON skill_validation_events(agent);
CREATE UNIQUE INDEX idx_custom_skills_org_slug
                ON custom_skills(org_slug, slug);
CREATE INDEX idx_custom_skills_origin_agent
                ON custom_skills(origin_agent) WHERE origin_agent IS NOT NULL;
CREATE INDEX idx_csv_skill_id ON custom_skill_versions(skill_id);
CREATE UNIQUE INDEX idx_csv_skill_hash ON custom_skill_versions(skill_id, content_hash);
CREATE INDEX idx_cser_skill_current
                ON custom_skill_eligibility_rules(skill_id) WHERE superseded_at IS NULL;
CREATE UNIQUE INDEX idx_cser_current_scope_unique
                ON custom_skill_eligibility_rules(skill_id, scope_type, COALESCE(scope_target, '')) WHERE superseded_at IS NULL;
CREATE INDEX idx_csee_skill_id ON custom_skill_eligibility_events(skill_id);
CREATE INDEX idx_csm_skill_agent ON custom_skill_materializations(skill_id, agent_name);
CREATE INDEX idx_csm_session ON custom_skill_materializations(session_id);
CREATE INDEX idx_cse_skill_id ON custom_skill_events(skill_id);
CREATE UNIQUE INDEX idx_cspe_org_slug
                ON custom_skill_purge_events(org_slug, slug);
CREATE UNIQUE INDEX idx_skill_use_event_identity ON skill_use_events(org_slug, session_id, executor, source_ref, skill_slug);
CREATE INDEX idx_knowledge_distill_source
       ON knowledge_distill_operations(org_slug, source_id, created_at);
CREATE UNIQUE INDEX idx_knowledge_distill_inflight
       ON knowledge_distill_operations(org_slug, source_id)
       WHERE state IN ('Queued','Processing');
CREATE INDEX idx_knowledge_archives_org
       ON knowledge_archives(org_slug, created_at, archive_id);
CREATE TRIGGER knowledge_archives_no_replace
       BEFORE INSERT ON knowledge_archives WHEN EXISTS (
           SELECT 1 FROM knowledge_archives WHERE archive_id=NEW.archive_id
           OR operation_id=NEW.operation_id
           OR (org_slug=NEW.org_slug AND source_id=NEW.source_id AND version=NEW.version)
       ) BEGIN SELECT RAISE(ABORT, 'knowledge_archive_immutable'); END;
CREATE TRIGGER knowledge_archives_no_update
       BEFORE UPDATE ON knowledge_archives BEGIN
       SELECT RAISE(ABORT, 'knowledge_archive_immutable'); END;
CREATE TRIGGER knowledge_archives_no_delete
       BEFORE DELETE ON knowledge_archives BEGIN
       SELECT RAISE(ABORT, 'knowledge_archive_immutable'); END;
CREATE TRIGGER knowledge_distill_terminal_no_update
       BEFORE UPDATE ON knowledge_distill_operations
       WHEN OLD.state IN ('Ready','Failed') BEGIN
       SELECT RAISE(ABORT, 'knowledge_distill_terminal'); END;
CREATE TRIGGER knowledge_distill_no_delete
       BEFORE DELETE ON knowledge_distill_operations BEGIN
       SELECT RAISE(ABORT, 'knowledge_distill_history_immutable'); END;
CREATE TRIGGER knowledge_distill_no_replace
       BEFORE INSERT ON knowledge_distill_operations WHEN EXISTS (
           SELECT 1 FROM knowledge_distill_operations WHERE operation_id=NEW.operation_id
           OR (org_slug=NEW.org_slug AND submission_id=NEW.submission_id)
       ) BEGIN SELECT RAISE(ABORT, 'knowledge_distill_history_immutable'); END;
CREATE UNIQUE INDEX idx_knowledge_import_inflight
       ON knowledge_import_operations(org_slug, recipient_id) WHERE state IN ('Queued','Processing');
CREATE INDEX idx_knowledge_import_recipient
       ON knowledge_import_operations(org_slug, recipient_id, created_at);
CREATE INDEX idx_knowledge_import_items_operation
       ON knowledge_import_items(org_slug, operation_id);
CREATE TRIGGER knowledge_import_confirmation_fixed
       BEFORE UPDATE OF org_slug,submission_id,archive_id,archive_version,source_id,recipient_id,confirmation_json
       ON knowledge_import_operations BEGIN SELECT RAISE(ABORT, 'knowledge_import_confirmation_fixed'); END;
CREATE TRIGGER knowledge_import_intent_fixed
       BEFORE UPDATE OF org_slug,archive_id,archive_version,item_id,recipient_id,operation_id,memory_id,expected_content
       ON knowledge_import_items BEGIN SELECT RAISE(ABORT, 'knowledge_import_intent_fixed'); END;
CREATE TRIGGER knowledge_import_receipt_fixed
       BEFORE UPDATE ON knowledge_import_items WHEN OLD.state='completed'
       BEGIN SELECT RAISE(ABORT, 'knowledge_import_receipt_fixed'); END;
CREATE TRIGGER knowledge_import_items_no_replace
       BEFORE INSERT ON knowledge_import_items WHEN EXISTS (
           SELECT 1 FROM knowledge_import_items WHERE
           (org_slug=NEW.org_slug AND archive_id=NEW.archive_id AND archive_version=NEW.archive_version
            AND item_id=NEW.item_id AND recipient_id=NEW.recipient_id)
           OR (org_slug=NEW.org_slug AND recipient_id=NEW.recipient_id AND memory_id=NEW.memory_id))
       BEGIN SELECT RAISE(ABORT, 'knowledge_import_intent_fixed'); END;
CREATE TRIGGER knowledge_import_items_no_delete
       BEFORE DELETE ON knowledge_import_items BEGIN SELECT RAISE(ABORT, 'knowledge_import_history_fixed'); END;
CREATE INDEX idx_audit_log_task_id ON audit_log(task_id);
CREATE INDEX idx_audit_log_action ON audit_log(action);
CREATE INDEX idx_session_token_usage_task ON session_token_usage (task_id);
CREATE INDEX idx_session_token_usage_agent ON session_token_usage (agent, created_at);
CREATE INDEX idx_session_token_usage_scope ON session_token_usage (scope_type, scope_id);
CREATE INDEX idx_session_token_usage_thread ON session_token_usage (thread_id) WHERE thread_id IS NOT NULL;
CREATE UNIQUE INDEX idx_session_token_usage_scope_unique ON session_token_usage (COALESCE(scope_type, 'task'), COALESCE(scope_id, task_id), agent, session_id);
CREATE UNIQUE INDEX idx_thread_invocations_reply_message ON thread_invocations(thread_id, reply_message_seq) WHERE reply_message_seq IS NOT NULL;
CREATE INDEX idx_tasks_parent ON tasks(parent_task_id);
CREATE INDEX idx_tasks_revisit_of ON tasks(revisit_of_task_id);
CREATE INDEX idx_tasks_dispatched_from_thread_id ON tasks(dispatched_from_thread_id) WHERE dispatched_from_thread_id IS NOT NULL;
CREATE INDEX idx_threads_composed_from_task ON threads(composed_from_task_id) WHERE composed_from_task_id IS NOT NULL;
CREATE INDEX idx_threads_composed_from_dream ON threads(composed_from_dream_id) WHERE composed_from_dream_id IS NOT NULL;
CREATE INDEX idx_cleanup_tasks_agent_created_id ON tasks(assigned_agent,created_at DESC,id DESC);
CREATE INDEX idx_cleanup_trigger_task_agent ON audit_log(task_id,agent) WHERE action='workspace_cleanup_triggered';
CREATE INDEX idx_cleanup_results_task_agent_id ON task_results(task_id,agent,id DESC);
CREATE UNIQUE INDEX remote_one_live_workspace
          ON remote_runner_workspaces(runner_id, runner_generation, agent_name)
          WHERE state <> 'retired'
    ;
CREATE UNIQUE INDEX remote_one_live_attempt_per_job ON remote_job_attempts(job_id)
          WHERE state <> 'terminal'
    ;
CREATE UNIQUE INDEX remote_one_live_attempt_per_runner ON remote_job_attempts(runner_id)
          WHERE state <> 'terminal'
    ;
CREATE INDEX remote_reuse_lookup ON remote_pre_run_observations(
          runner_id, runner_generation, workspace_id, workspace_generation,
          pre_run_digest, exclusions_policy_digest, observation_digest
        ) WHERE complete=1 AND reusable=1
    ;
CREATE INDEX idx_authority_policy_releases_team_version
                ON authority_policy_releases(team, version DESC);
CREATE TRIGGER authority_policy_releases_validate_insert
                BEFORE INSERT ON authority_policy_releases
                BEGIN
                    SELECT RAISE(ABORT, 'authority policy release base/team mismatch')
                    WHERE NEW.based_on_release_id IS NOT NULL AND NOT EXISTS (
                        SELECT 1 FROM authority_policy_releases r
                        WHERE r.id=NEW.based_on_release_id AND r.team=NEW.team);
                END;
CREATE TRIGGER authority_policy_releases_no_update
                BEFORE UPDATE ON authority_policy_releases
                BEGIN SELECT RAISE(ABORT, 'authority policy releases are immutable'); END;
CREATE TRIGGER authority_policy_releases_no_delete
                BEFORE DELETE ON authority_policy_releases
                BEGIN SELECT RAISE(ABORT, 'authority policy releases cannot be deleted'); END;
CREATE INDEX idx_authority_policy_activations_team_epoch
                ON authority_policy_activations(team, epoch DESC);
CREATE TRIGGER authority_policy_activations_no_update
                BEFORE UPDATE ON authority_policy_activations
                BEGIN SELECT RAISE(ABORT, 'authority policy activations are immutable'); END;
CREATE TRIGGER authority_policy_activations_no_delete
                BEFORE DELETE ON authority_policy_activations
                BEGIN SELECT RAISE(ABORT, 'authority policy activations cannot be deleted'); END;
CREATE INDEX idx_authority_candidates_root
                ON authority_candidates(root_task_id);
CREATE INDEX idx_authority_candidates_root_outcome
                ON authority_candidates(root_task_id, disposition);
CREATE TRIGGER authority_candidates_no_delete
                BEFORE DELETE ON authority_candidates
                BEGIN SELECT RAISE(ABORT, 'authority candidates cannot be deleted'); END;
CREATE TRIGGER authority_candidates_identity_immutable
                BEFORE UPDATE ON authority_candidates
                WHEN OLD.claim_key != NEW.claim_key
                  OR OLD.root_task_id != NEW.root_task_id
                  OR OLD.team != NEW.team
                  OR OLD.manager_agent != NEW.manager_agent
                  OR OLD.manager_session_id != NEW.manager_session_id
                  OR OLD.causal_event_id != NEW.causal_event_id
                  OR OLD.causal_event_digest != NEW.causal_event_digest
                  OR OLD.causal_result_id IS NOT NEW.causal_result_id
                  OR OLD.policy_id != NEW.policy_id
                  OR OLD.policy_version != NEW.policy_version
                  OR OLD.policy_digest != NEW.policy_digest
                  OR OLD.prompt_id != NEW.prompt_id
                  OR OLD.prompt_version != NEW.prompt_version
                  OR OLD.prompt_digest != NEW.prompt_digest
                  OR OLD.model_id != NEW.model_id
                  OR OLD.model_version != NEW.model_version
                  OR OLD.model_digest != NEW.model_digest
                  OR OLD.snapshot_digest != NEW.snapshot_digest
                  OR OLD.snapshot_retention_class != NEW.snapshot_retention_class
                  OR OLD.snapshot_redaction_class != NEW.snapshot_redaction_class
                  OR OLD.fence_results_json IS NOT NEW.fence_results_json
                  OR OLD.created_at != NEW.created_at
                BEGIN
                    SELECT RAISE(ABORT, 'authority candidate identity is immutable');
                END;
CREATE TRIGGER authority_candidate_policy_pins_validate_insert
                BEFORE INSERT ON authority_candidate_policy_pins
                BEGIN
                    SELECT RAISE(ABORT, 'authority candidate pin identity mismatch')
                    WHERE NOT EXISTS (
                        SELECT 1 FROM authority_candidates c
                        JOIN authority_policy_releases r ON r.id=NEW.release_id
                        JOIN authority_policy_activations a ON a.id=NEW.activation_id
                        WHERE c.id=NEW.candidate_id AND c.team=r.team
                          AND c.team=a.team AND a.release_id=r.id
                          AND a.epoch=NEW.activation_epoch
                          AND c.policy_id=r.policy_id
                          AND c.policy_version=CAST(r.version AS TEXT)
                          AND c.policy_digest=r.policy_digest
                    );
                END;
CREATE TRIGGER authority_candidate_policy_pins_no_update
                BEFORE UPDATE ON authority_candidate_policy_pins
                BEGIN SELECT RAISE(ABORT, 'authority candidate policy pins are immutable'); END;
CREATE TRIGGER authority_candidate_policy_pins_no_delete
                BEFORE DELETE ON authority_candidate_policy_pins
                BEGIN SELECT RAISE(ABORT, 'authority candidate policy pins cannot be deleted'); END;
CREATE INDEX idx_authority_evaluations_candidate
                ON authority_evaluations(candidate_id);
CREATE TRIGGER authority_evaluations_no_update
                BEFORE UPDATE ON authority_evaluations
                BEGIN SELECT RAISE(ABORT, 'authority evaluations are append-only'); END;
CREATE TRIGGER authority_evaluations_no_delete
                BEFORE DELETE ON authority_evaluations
                BEGIN SELECT RAISE(ABORT, 'authority evaluations are append-only'); END;
CREATE INDEX idx_authority_audit_candidate
                ON authority_audit(candidate_id);
CREATE TRIGGER authority_audit_no_update
                BEFORE UPDATE ON authority_audit
                BEGIN SELECT RAISE(ABORT, 'authority audit is append-only'); END;
CREATE TRIGGER authority_audit_no_delete
                BEFORE DELETE ON authority_audit
                BEGIN SELECT RAISE(ABORT, 'authority audit is append-only'); END;
CREATE INDEX idx_authority_envelopes_root_state
                ON authority_continue_envelopes(root_task_id, state);
CREATE TRIGGER authority_continue_envelopes_no_delete
                BEFORE DELETE ON authority_continue_envelopes
                BEGIN SELECT RAISE(ABORT, 'authority continue envelopes cannot be deleted'); END;
CREATE TRIGGER authority_continue_envelopes_identity_immutable
                BEFORE UPDATE ON authority_continue_envelopes
                WHEN OLD.candidate_id != NEW.candidate_id
                  OR OLD.root_task_id != NEW.root_task_id
                  OR OLD.team != NEW.team
                  OR OLD.manager_agent != NEW.manager_agent
                  OR OLD.manager_session_id != NEW.manager_session_id
                  OR OLD.causal_event_id != NEW.causal_event_id
                  OR OLD.causal_event_digest != NEW.causal_event_digest
                  OR OLD.policy_id != NEW.policy_id
                  OR OLD.policy_version != NEW.policy_version
                  OR OLD.policy_digest != NEW.policy_digest
                  OR OLD.clause_id != NEW.clause_id
                  OR OLD.action != NEW.action
                  OR OLD.created_at != NEW.created_at
                BEGIN
                    SELECT RAISE(ABORT, 'authority continue envelope identity is immutable');
                END;
CREATE TRIGGER authority_continue_envelopes_lifecycle_guard
                BEFORE UPDATE ON authority_continue_envelopes
                WHEN NOT (
                    -- active -> consumed|violated: exactly-once; consumed_at
                    -- is stamped exactly once (NULL -> value).
                    (OLD.state = 'active' AND NEW.state IN ('consumed','violated')
                     AND OLD.consumed_at IS NULL AND NEW.consumed_at IS NOT NULL)
                    -- no-op on the guarded columns (e.g. updated_at-only writes).
                    OR (OLD.state = NEW.state
                        AND NEW.consumed_at IS OLD.consumed_at)
                )
                BEGIN
                    SELECT RAISE(ABORT, 'authority continue envelope lifecycle is restricted');
                END;
CREATE TRIGGER authority_candidates_lifecycle_guard
                BEFORE UPDATE OF lifecycle_state, disposition, consumed_at
                ON authority_candidates
                FOR EACH ROW
                BEGIN
                    SELECT RAISE(ABORT, 'invalid authority candidate lifecycle transition')
                    WHERE NOT (
                        -- created -> evaluated: requires a committed evaluation row
                        -- whose disposition exactly equals the freshly set
                        -- disposition (NULL -> value), so an append-only escalate
                        -- evaluation can never freeze a continue_same_root candidate;
                        -- consumed_at is still NULL.
                        (OLD.lifecycle_state = 'created' AND OLD.disposition IS NULL
                         AND NEW.lifecycle_state = 'evaluated'
                         AND NEW.disposition IS NOT NULL
                         AND NEW.consumed_at IS NULL
                         AND EXISTS (SELECT 1 FROM authority_evaluations e
                                     WHERE e.candidate_id = NEW.id
                                       AND e.disposition = NEW.disposition))
                        OR
                        -- evaluated -> consumed: exactly-once; disposition frozen;
                        -- a committed evaluation row with the SAME frozen
                        -- disposition must exist; consumed_at is stamped exactly
                        -- once (NULL -> value).
                        (OLD.lifecycle_state = 'evaluated'
                         AND NEW.lifecycle_state = 'consumed'
                         AND NEW.disposition IS OLD.disposition
                         AND OLD.consumed_at IS NULL
                         AND NEW.consumed_at IS NOT NULL
                         AND EXISTS (SELECT 1 FROM authority_evaluations e
                                     WHERE e.candidate_id = NEW.id
                                       AND e.disposition = OLD.disposition))
                        OR
                        -- no-op on the guarded columns (e.g. updated_at-only writes).
                        (NEW.lifecycle_state = OLD.lifecycle_state
                         AND NEW.disposition IS OLD.disposition
                         AND NEW.consumed_at IS OLD.consumed_at)
                    );
                END;
CREATE INDEX idx_authority_policy_v2_releases_team_policy_version
                ON authority_policy_v2_releases(team, policy_id, version DESC);
CREATE TRIGGER authority_policy_v2_releases_no_update
                BEFORE UPDATE ON authority_policy_v2_releases
                BEGIN SELECT RAISE(ABORT, 'v2 authority policy releases are immutable'); END;
CREATE TRIGGER authority_policy_v2_releases_no_delete
                BEFORE DELETE ON authority_policy_v2_releases
                BEGIN SELECT RAISE(ABORT, 'v2 authority policy releases cannot be deleted'); END;
CREATE INDEX idx_authority_policy_v2_activations_team_epoch
                ON authority_policy_v2_activations(team, selector_epoch DESC);
CREATE TRIGGER authority_policy_v2_activations_validate_insert
                BEFORE INSERT ON authority_policy_v2_activations
                BEGIN
                    SELECT RAISE(ABORT, 'v2 authority activation release mismatch')
                    WHERE NOT EXISTS (
                        SELECT 1 FROM authority_policy_v2_releases r
                        WHERE r.id=NEW.release_id AND r.team=NEW.team
                          AND r.policy_digest=NEW.release_digest);
                END;
CREATE TRIGGER authority_policy_v2_activations_no_update
                BEFORE UPDATE ON authority_policy_v2_activations
                BEGIN SELECT RAISE(ABORT, 'v2 authority activations are immutable'); END;
CREATE TRIGGER authority_policy_v2_activations_no_delete
                BEFORE DELETE ON authority_policy_v2_activations
                BEGIN SELECT RAISE(ABORT, 'v2 authority activations cannot be deleted'); END;
CREATE INDEX idx_authority_policy_active_selector_history_team_epoch
                ON authority_policy_active_selector_history(team, selector_epoch DESC);
CREATE TRIGGER authority_policy_active_selector_history_no_update
                BEFORE UPDATE ON authority_policy_active_selector_history
                BEGIN SELECT RAISE(ABORT, 'authority selector history is immutable'); END;
CREATE TRIGGER authority_policy_active_selector_history_no_delete
                BEFORE DELETE ON authority_policy_active_selector_history
                BEGIN SELECT RAISE(ABORT, 'authority selector history cannot be deleted'); END;
CREATE UNIQUE INDEX idx_authority_policy_v2_control_audit_request
                ON authority_policy_v2_control_audit(team, kind, request_id)
                WHERE request_id IS NOT NULL;
CREATE INDEX idx_authority_policy_v2_control_audit_team
                ON authority_policy_v2_control_audit(team, id);
CREATE TRIGGER authority_policy_v2_control_audit_no_update
                BEFORE UPDATE ON authority_policy_v2_control_audit
                BEGIN SELECT RAISE(ABORT, 'v2 authority control audit is append-only'); END;
CREATE TRIGGER authority_policy_v2_control_audit_no_delete
                BEFORE DELETE ON authority_policy_v2_control_audit
                BEGIN SELECT RAISE(ABORT, 'v2 authority control audit is append-only'); END;
CREATE INDEX idx_authority_policy_v2_session_bindings_team_selector
                ON authority_policy_v2_session_bindings(team, selector_id);
CREATE TRIGGER authority_policy_v2_session_bindings_no_update
                BEFORE UPDATE ON authority_policy_v2_session_bindings
                BEGIN SELECT RAISE(ABORT, 'v2 authority session bindings are immutable'); END;
CREATE TRIGGER authority_policy_v2_session_bindings_no_delete
                BEFORE DELETE ON authority_policy_v2_session_bindings
                BEGIN SELECT RAISE(ABORT, 'v2 authority session bindings cannot be deleted'); END;
CREATE INDEX idx_authority_policy_v2_attempts_result
                ON authority_policy_v2_attempts(result_id);
CREATE INDEX idx_authority_policy_v2_attempts_team_root
                ON authority_policy_v2_attempts(team, root_task_id);
CREATE TRIGGER authority_policy_v2_attempts_identity_immutable
                BEFORE UPDATE ON authority_policy_v2_attempts
                WHEN OLD.attempt_id IS NOT NEW.attempt_id
                  OR OLD.team IS NOT NEW.team
                  OR OLD.root_task_id IS NOT NEW.root_task_id
                  OR OLD.manager_agent IS NOT NEW.manager_agent
                  OR OLD.manager_session_id IS NOT NEW.manager_session_id
                  OR OLD.result_id IS NOT NEW.result_id
                  OR OLD.binding_id IS NOT NEW.binding_id
                  OR OLD.contract_id IS NOT NEW.contract_id
                  OR OLD.contract_version IS NOT NEW.contract_version
                  OR OLD.contract_digest IS NOT NEW.contract_digest
                  OR OLD.release_id IS NOT NEW.release_id
                  OR OLD.activation_id IS NOT NEW.activation_id
                  OR OLD.activation_epoch IS NOT NEW.activation_epoch
                  OR OLD.selector_id IS NOT NEW.selector_id
                  OR OLD.origin_boot_id IS NOT NEW.origin_boot_id
                  OR OLD.owner_attempt_id IS NOT NEW.owner_attempt_id
                  OR OLD.assessment_digest IS NOT NEW.assessment_digest
                BEGIN SELECT RAISE(ABORT, 'v2 attempt identity is immutable'); END;
CREATE TRIGGER authority_policy_v2_attempts_no_delete
                BEFORE DELETE ON authority_policy_v2_attempts
                BEGIN SELECT RAISE(ABORT, 'v2 attempt journal cannot be deleted'); END;
CREATE TRIGGER authority_policy_v2_attempts_finalization_guard
                BEFORE UPDATE ON authority_policy_v2_attempts
                WHEN NOT (
                    (OLD.finalization_state IS NOT 'unfinalized'
                     AND NEW.stage IS OLD.stage
                     AND NEW.finalization_state IS OLD.finalization_state
                     AND NEW.refusal_code IS OLD.refusal_code)
                    OR
                    (OLD.finalization_state IS 'unfinalized' AND (
                        (NEW.finalization_state IS 'unfinalized'
                         AND NEW.refusal_code IS NULL
                         AND NEW.stage = CASE OLD.stage
                             WHEN 'admitted' THEN 'claimed'
                             WHEN 'claimed' THEN 'claim_audited'
                             WHEN 'claim_audited' THEN 'evaluated'
                             WHEN 'evaluated' THEN 'evaluation_audited'
                             WHEN 'evaluation_audited' THEN 'consumed'
                             WHEN 'consumed' THEN 'consumed_audited'
                             ELSE NULL END)
                        OR
                        (NEW.finalization_state IS 'inert_closed'
                         AND OLD.stage IS 'admitted' AND NEW.stage IS OLD.stage
                         AND NEW.refusal_code IS NULL)
                        OR
                        (NEW.finalization_state IN ('continued','refused','owner_lost')
                         AND NEW.stage IS OLD.stage
                         AND (NEW.finalization_state IS 'continued'
                              OR NEW.refusal_code IS NOT NULL))
                    ))
                )
                BEGIN SELECT RAISE(ABORT, 'v2 attempt finalization is terminal'); END;
CREATE INDEX idx_authority_policy_v2_candidates_result
                ON authority_policy_v2_candidates(result_id);
CREATE INDEX idx_authority_policy_v2_candidates_team_root
                ON authority_policy_v2_candidates(team, root_task_id);
CREATE TRIGGER authority_policy_v2_candidates_lifecycle_guard
                BEFORE UPDATE ON authority_policy_v2_candidates
                WHEN (
                    OLD.candidate_id IS NOT NEW.candidate_id
                 OR OLD.claim_key IS NOT NEW.claim_key
                 OR OLD.team IS NOT NEW.team
                 OR OLD.root_task_id IS NOT NEW.root_task_id
                 OR OLD.manager_agent IS NOT NEW.manager_agent
                 OR OLD.manager_session_id IS NOT NEW.manager_session_id
                 OR OLD.attempt_id IS NOT NEW.attempt_id
                 OR OLD.result_id IS NOT NEW.result_id
                 OR OLD.binding_id IS NOT NEW.binding_id
                 OR OLD.contract_id IS NOT NEW.contract_id
                 OR OLD.contract_version IS NOT NEW.contract_version
                 OR OLD.contract_digest IS NOT NEW.contract_digest
                 OR OLD.release_id IS NOT NEW.release_id
                 OR OLD.policy_version IS NOT NEW.policy_version
                 OR OLD.policy_digest IS NOT NEW.policy_digest
                 OR OLD.activation_id IS NOT NEW.activation_id
                 OR OLD.activation_epoch IS NOT NEW.activation_epoch
                 OR OLD.selector_id IS NOT NEW.selector_id
                 OR OLD.provider_id IS NOT NEW.provider_id
                 OR OLD.executor_kind IS NOT NEW.executor_kind
                 OR OLD.model_id IS NOT NEW.model_id
                 OR OLD.causal_result_id IS NOT NEW.causal_result_id
                 OR OLD.causal_result_digest IS NOT NEW.causal_result_digest
                 OR OLD.origin_boot_id IS NOT NEW.origin_boot_id
                 OR OLD.owner_attempt_id IS NOT NEW.owner_attempt_id
                 OR OLD.schema_raw_digest IS NOT NEW.schema_raw_digest
                 OR OLD.schema_inventory_digest IS NOT NEW.schema_inventory_digest
                 OR OLD.schema_object_count IS NOT NEW.schema_object_count
                 OR OLD.permission_surface_digest IS NOT NEW.permission_surface_digest
                 OR OLD.created_at IS NOT NEW.created_at
                 OR NOT (
                        (OLD.lifecycle_stage='created' AND NEW.lifecycle_stage='evaluated')
                     OR (OLD.lifecycle_stage='evaluated' AND NEW.lifecycle_stage='consumed')
                 )
                )
                BEGIN SELECT RAISE(ABORT, 'v2 candidate identity is immutable and lifecycle is forward-only'); END;
CREATE TRIGGER authority_policy_v2_candidates_no_delete
                BEFORE DELETE ON authority_policy_v2_candidates
                BEGIN SELECT RAISE(ABORT, 'v2 candidate cannot be deleted'); END;
CREATE INDEX idx_authority_policy_v2_pins_team_root
                ON authority_policy_v2_pins(team, root_task_id);
CREATE TRIGGER authority_policy_v2_pins_no_update
                BEFORE UPDATE ON authority_policy_v2_pins
                BEGIN SELECT RAISE(ABORT, 'v2 policy pin is immutable'); END;
CREATE TRIGGER authority_policy_v2_pins_no_delete
                BEFORE DELETE ON authority_policy_v2_pins
                BEGIN SELECT RAISE(ABORT, 'v2 policy pin cannot be deleted'); END;
CREATE INDEX idx_authority_policy_v2_candidate_audit_candidate
                ON authority_policy_v2_candidate_audit(candidate_id, id);
CREATE TRIGGER authority_policy_v2_candidate_audit_no_update
                BEFORE UPDATE ON authority_policy_v2_candidate_audit
                BEGIN SELECT RAISE(ABORT, 'v2 candidate audit is append-only'); END;
CREATE TRIGGER authority_policy_v2_candidate_audit_no_delete
                BEFORE DELETE ON authority_policy_v2_candidate_audit
                BEGIN SELECT RAISE(ABORT, 'v2 candidate audit is append-only'); END;
CREATE INDEX idx_authority_policy_v2_evaluations_result
                ON authority_policy_v2_evaluations(result_id);
CREATE INDEX idx_authority_policy_v2_evaluations_team_root
                ON authority_policy_v2_evaluations(team, root_task_id);
CREATE TRIGGER authority_policy_v2_evaluations_no_update
                BEFORE UPDATE ON authority_policy_v2_evaluations
                BEGIN SELECT RAISE(ABORT, 'v2 evaluation is immutable'); END;
CREATE TRIGGER authority_policy_v2_evaluations_no_delete
                BEFORE DELETE ON authority_policy_v2_evaluations
                BEGIN SELECT RAISE(ABORT, 'v2 evaluation cannot be deleted'); END;
CREATE INDEX idx_authority_policy_v2_continue_envelopes_team_root
                ON authority_policy_v2_continue_envelopes(team, root_task_id);
CREATE UNIQUE INDEX idx_authority_policy_v2_continue_envelopes_spending_result
                ON authority_policy_v2_continue_envelopes(spending_result_id)
                WHERE spending_result_id IS NOT NULL;
CREATE TRIGGER authority_policy_v2_continue_envelopes_lifecycle_guard
                BEFORE UPDATE ON authority_policy_v2_continue_envelopes
                WHEN (
                    OLD.envelope_id IS NOT NEW.envelope_id
                 OR OLD.candidate_id IS NOT NEW.candidate_id
                 OR OLD.claim_key IS NOT NEW.claim_key
                 OR OLD.team IS NOT NEW.team
                 OR OLD.root_task_id IS NOT NEW.root_task_id
                 OR OLD.manager_agent IS NOT NEW.manager_agent
                 OR OLD.manager_session_id IS NOT NEW.manager_session_id
                 OR OLD.attempt_id IS NOT NEW.attempt_id
                 OR OLD.result_id IS NOT NEW.result_id
                 OR OLD.binding_id IS NOT NEW.binding_id
                 OR OLD.contract_id IS NOT NEW.contract_id
                 OR OLD.contract_version IS NOT NEW.contract_version
                 OR OLD.contract_digest IS NOT NEW.contract_digest
                 OR OLD.release_id IS NOT NEW.release_id
                 OR OLD.policy_version IS NOT NEW.policy_version
                 OR OLD.policy_digest IS NOT NEW.policy_digest
                 OR OLD.activation_id IS NOT NEW.activation_id
                 OR OLD.activation_epoch IS NOT NEW.activation_epoch
                 OR OLD.selector_id IS NOT NEW.selector_id
                 OR OLD.provider_id IS NOT NEW.provider_id
                 OR OLD.executor_kind IS NOT NEW.executor_kind
                 OR OLD.model_id IS NOT NEW.model_id
                 OR OLD.causal_result_id IS NOT NEW.causal_result_id
                 OR OLD.causal_result_digest IS NOT NEW.causal_result_digest
                 OR OLD.evaluation_outcome IS NOT NEW.evaluation_outcome
                 OR OLD.origin_boot_id IS NOT NEW.origin_boot_id
                 OR OLD.owner_attempt_id IS NOT NEW.owner_attempt_id
                 OR OLD.created_at IS NOT NEW.created_at
                 OR NOT (
                        (OLD.lifecycle_state='active' AND OLD.spending_result_id IS NULL
                         AND OLD.decision_state IS NULL
                         AND NEW.lifecycle_state='active' AND NEW.spending_result_id IS NULL
                         AND NEW.decision_state IS NULL)
                     OR (OLD.lifecycle_state='active' AND OLD.spending_result_id IS NULL
                         AND OLD.decision_state IS NULL
                         AND NEW.lifecycle_state='consumed' AND NEW.spending_result_id IS NOT NULL
                         AND NEW.decision_state='ready')
                     OR (OLD.lifecycle_state='consumed' AND OLD.spending_result_id IS NOT NULL
                         AND OLD.decision_state IS NOT NULL
                         AND NEW.lifecycle_state='consumed'
                         AND NEW.spending_result_id IS OLD.spending_result_id
                         AND (NEW.decision_state IS OLD.decision_state
                              OR (OLD.decision_state='ready'
                                  AND NEW.decision_state IN ('claimed','refused'))
                              OR (OLD.decision_state='claimed'
                                  AND NEW.decision_state IN ('applied','refused'))))
                 )
                )
                BEGIN SELECT RAISE(ABORT, 'v2 continuation envelope identity is immutable and lifecycle is forward-only'); END;
CREATE TRIGGER authority_policy_v2_continue_envelopes_no_delete
                BEFORE DELETE ON authority_policy_v2_continue_envelopes
                BEGIN SELECT RAISE(ABORT, 'v2 continuation envelope cannot be deleted'); END;
CREATE INDEX idx_authority_policy_v2_recovery_notifications_root
                ON authority_policy_v2_recovery_notifications(root_task_id, manager_agent, manager_session_id);
CREATE TRIGGER authority_policy_v2_recovery_notifications_lifecycle_guard
                BEFORE UPDATE ON authority_policy_v2_recovery_notifications
                WHEN (
                    OLD.notification_id IS NOT NEW.notification_id
                 OR OLD.envelope_id IS NOT NEW.envelope_id
                 OR OLD.candidate_id IS NOT NEW.candidate_id
                 OR OLD.result_id IS NOT NEW.result_id
                 OR OLD.root_task_id IS NOT NEW.root_task_id
                 OR OLD.manager_agent IS NOT NEW.manager_agent
                 OR OLD.manager_session_id IS NOT NEW.manager_session_id
                 OR OLD.selector_id IS NOT NEW.selector_id
                 OR OLD.created_at IS NOT NEW.created_at
                 OR NOT (
                        OLD.state IS NEW.state
                     OR (OLD.state='needed' AND NEW.state IN ('publishing','invalidated'))
                     OR (OLD.state='publishing' AND NEW.state IN ('published','needed','admitted','invalidated'))
                     OR (OLD.state='published' AND NEW.state IN ('admitted','publishing','invalidated'))
                     OR (OLD.state='admitted' AND NEW.state IN ('settled','invalidated'))
                 )
                )
                BEGIN SELECT RAISE(ABORT, 'v2 recovery notification identity is immutable and lifecycle is forward-only'); END;
CREATE TRIGGER authority_policy_v2_recovery_notifications_no_delete
                BEFORE DELETE ON authority_policy_v2_recovery_notifications
                BEGIN SELECT RAISE(ABORT, 'v2 recovery notification cannot be deleted'); END;
CREATE INDEX idx_authority_policy_v2_root_dispatch_generation
                ON authority_policy_v2_root_dispatch(generation_id);
CREATE TRIGGER authority_policy_v2_root_dispatch_lifecycle_guard
                BEFORE UPDATE ON authority_policy_v2_root_dispatch
                WHEN (
                    OLD.root_task_id IS NOT NEW.root_task_id
                 OR OLD.created_at IS NOT NEW.created_at
                 OR (
                        OLD.generation_id IS NEW.generation_id
                        AND (
                            OLD.envelope_id IS NOT NEW.envelope_id
                         OR OLD.expected_manager_agent IS NOT NEW.expected_manager_agent
                         OR OLD.expected_manager_session_id IS NOT NEW.expected_manager_session_id
                         OR NOT (
                                (OLD.state='pending' AND NEW.state IN ('pending','admitted','retired'))
                             OR (OLD.state='admitted' AND NEW.state IN ('admitted','retired'))
                             OR (OLD.state='retired' AND NEW.state='retired')
                         )
                        )
                    )
                 OR (
                        OLD.generation_id IS NOT NEW.generation_id
                        AND NOT (OLD.state='retired' AND NEW.state='pending')
                    )
                )
                BEGIN SELECT RAISE(ABORT, 'v2 root dispatch admits one live generation and is forward-only'); END;
CREATE TRIGGER authority_policy_v2_root_dispatch_no_delete
                BEFORE DELETE ON authority_policy_v2_root_dispatch
                BEGIN SELECT RAISE(ABORT, 'v2 root dispatch cannot be deleted'); END;
CREATE TRIGGER authority_policy_activations_validate_insert
BEFORE INSERT ON authority_policy_activations
BEGIN
    SELECT RAISE(ABORT, 'authority activation release/team mismatch')
    WHERE NOT EXISTS (SELECT 1 FROM authority_policy_releases r
                      WHERE r.id=NEW.release_id AND r.team=NEW.team);
    SELECT RAISE(ABORT, 'authority activation predecessor mismatch')
    WHERE (
        (SELECT COUNT(*) FROM authority_policy_activations a
         WHERE a.team=NEW.team)=0
        AND (NEW.epoch!=1 OR NEW.previous_activation_id IS NOT NULL
             OR NEW.expected_previous_epoch NOT IN (0))
    ) OR (
        (SELECT COUNT(*) FROM authority_policy_activations a
         WHERE a.team=NEW.team)>0
        AND NOT EXISTS (
            SELECT 1 FROM authority_policy_activations a
            WHERE a.id=NEW.previous_activation_id AND a.team=NEW.team
              AND a.epoch=NEW.expected_previous_epoch
              AND NEW.epoch=a.epoch+1
              AND a.epoch=(SELECT MAX(last.epoch)
                           FROM authority_policy_activations last
                           WHERE last.team=NEW.team))
    );
    SELECT RAISE(ABORT, 'authority activation action/history mismatch')
    WHERE (
        (SELECT COUNT(*) FROM authority_policy_activations a
         WHERE a.team=NEW.team)=0
        AND NEW.action!='bootstrap'
    ) OR (
        (SELECT COUNT(*) FROM authority_policy_activations a
         WHERE a.team=NEW.team)>0
        AND (
            NEW.action='bootstrap'
            OR (NEW.action='activate' AND EXISTS (
                SELECT 1 FROM authority_policy_activations a
                WHERE a.team=NEW.team AND a.release_id=NEW.release_id
            ))
            OR (NEW.action='reactivate_rollback' AND (
                NOT EXISTS (
                    SELECT 1 FROM authority_policy_activations a
                    WHERE a.team=NEW.team AND a.release_id=NEW.release_id
                )
                OR NEW.release_id=(
                    SELECT a.release_id FROM authority_policy_activations a
                    WHERE a.team=NEW.team ORDER BY a.epoch DESC LIMIT 1
                )
                OR NOT EXISTS (
                    SELECT 1
                    FROM authority_policy_releases target
                    JOIN authority_policy_activations current_activation
                      ON current_activation.team=NEW.team
                     AND current_activation.epoch=(
                         SELECT MAX(last.epoch)
                         FROM authority_policy_activations last
                         WHERE last.team=NEW.team
                     )
                    JOIN authority_policy_releases current
                      ON current.id=current_activation.release_id
                    WHERE target.id=NEW.release_id
                      AND target.policy_id=current.policy_id
                      AND target.version<current.version
                )
            ))
        )
    );
END;
CREATE UNIQUE INDEX idx_task_attachments_storage_key_unique ON task_attachments(storage_key);
CREATE INDEX workflow_instances_root_idx ON workflow_instances(root_task_id);
CREATE INDEX workflow_instance_tasks_state_idx ON workflow_instance_tasks(instance_id,state);
CREATE INDEX workflow_requests_round_idx ON workflow_review_requests(round_id,status);
CREATE INDEX workflow_publication_journals_namespace_state_idx ON workflow_publication_journals(namespace,state,generation);
CREATE INDEX workflow_admission_records_namespace_generation_idx ON workflow_admission_records(namespace,generation);
CREATE INDEX workflow_profile_operations_profile_state_idx ON workflow_profile_operations(profile_name,state,target_generation);
CREATE INDEX workflow_profile_dependencies_profile_idx ON workflow_profile_dependencies(profile_name,state);
CREATE INDEX workflow_profile_dependencies_org_state_idx ON workflow_profile_dependencies(org_namespace,state);
CREATE INDEX workflow_dispatch_outbox_state_idx ON workflow_dispatch_outbox(state,recovery_owner);
CREATE INDEX workflow_dispatch_callbacks_outbox_idx ON workflow_dispatch_callbacks(outbox_id,created_at);
CREATE UNIQUE INDEX workflow_draft_current_idx
  ON workflow_draft_dispatch_intents(instance_id) WHERE is_current=1;
CREATE UNIQUE INDEX workflow_draft_predecessor_idx
  ON workflow_draft_dispatch_intents(predecessor_intent_id)
  WHERE predecessor_intent_id IS NOT NULL;
CREATE UNIQUE INDEX workflow_draft_session_idx
  ON workflow_draft_dispatch_intents(session_id) WHERE session_id IS NOT NULL;
CREATE INDEX workflow_draft_dispatch_state_idx
  ON workflow_draft_dispatch_intents(state,recovery_owner,is_current);
CREATE UNIQUE INDEX workflow_draft_result_idx
  ON workflow_draft_dispatch_events(result_id) WHERE result_id IS NOT NULL;
CREATE INDEX workflow_draft_activation_idx
  ON workflow_draft_dispatch_intents(activation_id,attempt_sequence);
CREATE INDEX workflow_submission_operations_source_idx
    ON workflow_submission_operations(instance_id,source_task_id,source_session_id);
CREATE INDEX workflow_submission_result_links_result_idx
    ON workflow_submission_result_links(task_result_id);
CREATE INDEX workflow_events_instance_idx ON workflow_events(instance_id);
CREATE INDEX workflow_owner_contexts_source_id_idx ON workflow_contexts(source_id);
CREATE INDEX workflow_owner_instance_tasks_task_id_idx ON workflow_instance_tasks(task_id);
CREATE INDEX workflow_owner_task_results_task_id_idx ON workflow_task_results(task_id);
CREATE INDEX workflow_owner_current_assignments_task_id_idx ON workflow_current_assignments(task_id);
CREATE INDEX workflow_owner_receipt_evidence_task_id_idx ON workflow_receipt_evidence(task_id);
CREATE INDEX workflow_owner_submissions_source_task_id_idx ON workflow_submissions(source_task_id);
CREATE INDEX workflow_owner_submission_contributors_source_task_id_idx ON workflow_submission_contributors(source_task_id);
CREATE INDEX workflow_owner_instance_contributors_source_task_id_idx ON workflow_instance_contributors(source_task_id);
CREATE INDEX workflow_owner_dispatch_callbacks_task_id_idx ON workflow_dispatch_callbacks(task_id);
CREATE INDEX workflow_owner_dispatch_effects_task_id_idx ON workflow_dispatch_effects(task_id);
CREATE INDEX workflow_owner_request_task_bridges_result_id_idx ON workflow_request_task_bridges(result_id);
CREATE INDEX workflow_owner_submissions_source_result_id_idx ON workflow_submissions(source_result_id);
CREATE INDEX workflow_owner_submission_contributors_source_result_id_idx ON workflow_submission_contributors(source_result_id);
CREATE INDEX workflow_owner_instance_contributors_source_result_id_idx ON workflow_instance_contributors(source_result_id);
CREATE INDEX workflow_owner_receipt_evidence_result_id_idx ON workflow_receipt_evidence(result_id);
CREATE INDEX workflow_owner_receipt_evidence_context_id_idx ON workflow_receipt_evidence(context_id);
CREATE INDEX workflow_owner_receipt_evidence_binding_snapshot_id_idx ON workflow_receipt_evidence(binding_snapshot_id);
CREATE INDEX workflow_owner_contexts_binding_snapshot_id_idx ON workflow_contexts(binding_snapshot_id);
CREATE INDEX workflow_owner_instances_binding_snapshot_id_idx ON workflow_instances(binding_snapshot_id);
CREATE INDEX workflow_owner_instances_context_id_idx ON workflow_instances(context_id);
CREATE INDEX workflow_owner_activation_operations_activation_id_idx ON workflow_activation_operations(activation_id);
CREATE INDEX workflow_owner_operation_replays_instance_id_idx ON workflow_operation_replays(instance_id);
CREATE INDEX workflow_owner_dispatch_operations_instance_id_idx ON workflow_dispatch_operations(instance_id);
CREATE INDEX workflow_owner_request_task_bridges_instance_id_idx ON workflow_request_task_bridges(instance_id);
CREATE INDEX workflow_owner_dispatch_effects_outbox_id_idx ON workflow_dispatch_effects(outbox_id);
CREATE INDEX workflow_owner_rounds_submission_id_idx ON workflow_rounds(submission_id);
CREATE INDEX workflow_owner_operation_replays_effect_id_idx ON workflow_operation_replays(effect_id);
CREATE INDEX workflow_owner_review_requests_supersedes_request_id_idx ON workflow_review_requests(supersedes_request_id);
CREATE INDEX workflow_owner_review_receipts_supersedes_receipt_id_idx ON workflow_review_receipts(supersedes_receipt_id);
CREATE INDEX workflow_owner_draft_dispatch_intents_context_id_idx ON workflow_draft_dispatch_intents(context_id);
CREATE INDEX workflow_owner_draft_dispatch_intents_binding_snapshot_id_idx ON workflow_draft_dispatch_intents(binding_snapshot_id);
CREATE INDEX workflow_owner_draft_dispatch_intents_final_result_id_idx ON workflow_draft_dispatch_intents(final_result_id);
CREATE INDEX workflow_owner_submission_operations_source_task_id_idx ON workflow_submission_operations(source_task_id);
CREATE INDEX workflow_owner_submission_result_links_source_task_id_idx ON workflow_submission_result_links(source_task_id);
CREATE INDEX workflow_owner_author_handoffs_source_task_id_idx ON workflow_author_handoffs(source_task_id);
CREATE INDEX workflow_owner_document_revision_operations_binding_snapshot_id_idx ON workflow_document_revision_operations(binding_snapshot_id);
CREATE INDEX workflow_owner_document_revision_operations_activation_id_idx ON workflow_document_revision_operations(activation_id);
CREATE INDEX workflow_owner_coding_attempts_submission_id_idx ON workflow_coding_attempts(submission_id);
CREATE INDEX workflow_owner_review_receipts_submission_id_idx ON workflow_review_receipts(submission_id);
CREATE INDEX workflow_owner_current_assignments_result_id_idx ON workflow_current_assignments(result_id);
CREATE UNIQUE INDEX workflow_seq_legacy_source_task ON workflow_seq_runs(source_task_id) WHERE engine_version=1;
CREATE UNIQUE INDEX workflow_seq_legacy_source_result ON workflow_seq_runs(source_result_id) WHERE engine_version=1;
CREATE UNIQUE INDEX workflow_seq_legacy_start_operation ON workflow_seq_runs(org_slug,source_principal,start_operation_key) WHERE engine_version=1;
CREATE UNIQUE INDEX workflow_seq_one_selected_visit ON workflow_seq_visits(run_id) WHERE selected=1;
CREATE TRIGGER workflow_seq_definitions_no_update BEFORE UPDATE ON workflow_seq_definitions BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_definitions_no_delete BEFORE DELETE ON workflow_seq_definitions BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_settings_no_update BEFORE UPDATE ON workflow_seq_settings BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_settings_no_delete BEFORE DELETE ON workflow_seq_settings BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_settings_operations_no_update BEFORE UPDATE ON workflow_seq_settings_operations BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_settings_operations_no_delete BEFORE DELETE ON workflow_seq_settings_operations BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_outputs_no_update BEFORE UPDATE ON workflow_seq_outputs BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_outputs_no_delete BEFORE DELETE ON workflow_seq_outputs BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_evidence_no_update BEFORE UPDATE ON workflow_seq_evidence BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_evidence_no_delete BEFORE DELETE ON workflow_seq_evidence BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_events_no_update BEFORE UPDATE ON workflow_seq_events BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_events_no_delete BEFORE DELETE ON workflow_seq_events BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_outbox_no_update BEFORE UPDATE ON workflow_seq_outbox BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_outbox_no_delete BEFORE DELETE ON workflow_seq_outbox BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_runs_pins_immutable BEFORE UPDATE OF id,org_slug,definition_id,settings_id,source_task_id,source_principal,source_session_id,source_result_id,carrier_task_id,start_operation_key,start_bytes,start_digest,original_limits_bytes,engine_version,assignment_snapshot_bytes,assignment_snapshot_digest ON workflow_seq_runs BEGIN SELECT RAISE(ABORT,'sequential admission is immutable'); END;
CREATE TRIGGER workflow_seq_runs_no_delete BEFORE DELETE ON workflow_seq_runs BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_visits_pins_immutable BEFORE UPDATE OF id,run_id,node_id,ordinal,epoch,predecessor_event_id,task_id,principal,input_selection_bytes,input_selection_digest,engine_version,assignment_id,assignment_generation ON workflow_seq_visits BEGIN SELECT RAISE(ABORT,'sequential visit pins are immutable'); END;
CREATE TRIGGER workflow_seq_visits_no_delete BEFORE DELETE ON workflow_seq_visits BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_visits_selected_insert BEFORE INSERT ON workflow_seq_visits WHEN NEW.engine_version=2 AND NEW.selected=1 AND NOT EXISTS (SELECT 1 FROM workflow_seq_runs WHERE id=NEW.run_id AND engine_version=2 AND state='running' AND active_visit_id=NEW.id) BEGIN SELECT RAISE(ABORT,'sequential outstanding visit is not current'); END;
CREATE TRIGGER workflow_seq_visits_selected_update BEFORE UPDATE ON workflow_seq_visits WHEN NEW.engine_version=2 AND NEW.selected=1 AND NOT EXISTS (SELECT 1 FROM workflow_seq_runs WHERE id=NEW.run_id AND engine_version=2 AND state='running' AND active_visit_id=NEW.id) BEGIN SELECT RAISE(ABORT,'sequential outstanding visit is not current'); END;
CREATE TRIGGER workflow_seq_runs_stopped_unselected BEFORE UPDATE ON workflow_seq_runs WHEN NEW.engine_version=2 AND NEW.state!='running' AND EXISTS (SELECT 1 FROM workflow_seq_visits WHERE run_id=NEW.id AND selected=1) BEGIN SELECT RAISE(ABORT,'sequential stopped run has outstanding visit'); END;
CREATE TRIGGER workflow_seq_visits_result_immutable BEFORE UPDATE ON workflow_seq_visits WHEN OLD.result_id IS NOT NULL AND (NEW.result_id IS NOT OLD.result_id OR NEW.session_id IS NOT OLD.session_id OR NEW.result_bytes IS NOT OLD.result_bytes OR NEW.result_digest IS NOT OLD.result_digest OR NEW.verified_checks_bytes IS NOT OLD.verified_checks_bytes OR NEW.generic_checks_bytes IS NOT OLD.generic_checks_bytes) BEGIN SELECT RAISE(ABORT,'sequential result is immutable'); END;
CREATE INDEX workflow_seq_memberships_source_result ON workflow_seq_source_memberships(source_task_id,source_result_id);
CREATE INDEX workflow_seq_runs_source_result ON workflow_seq_runs(source_task_id,source_result_id);
CREATE TRIGGER workflow_seq_assignments_no_update BEFORE UPDATE ON workflow_seq_assignments BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_assignments_no_delete BEFORE DELETE ON workflow_seq_assignments BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_node_counters_no_delete BEFORE DELETE ON workflow_seq_node_counters BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_controls_no_update BEFORE UPDATE ON workflow_seq_controls BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_controls_no_delete BEFORE DELETE ON workflow_seq_controls BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_source_wait_sets_no_update BEFORE UPDATE ON workflow_seq_source_wait_sets BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_source_wait_sets_no_delete BEFORE DELETE ON workflow_seq_source_wait_sets BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_source_memberships_no_update BEFORE UPDATE ON workflow_seq_source_memberships BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_source_memberships_no_delete BEFORE DELETE ON workflow_seq_source_memberships BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_inbox_no_update BEFORE UPDATE ON workflow_seq_inbox BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_inbox_no_delete BEFORE DELETE ON workflow_seq_inbox BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_inbox_deliveries_no_update BEFORE UPDATE ON workflow_seq_inbox_deliveries BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_inbox_deliveries_no_delete BEFORE DELETE ON workflow_seq_inbox_deliveries BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_consumption_receipts_no_update BEFORE UPDATE ON workflow_seq_consumption_receipts BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_consumption_receipts_no_delete BEFORE DELETE ON workflow_seq_consumption_receipts BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_consumed_notifications_no_update BEFORE UPDATE ON workflow_seq_consumed_notifications BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_consumed_notifications_no_delete BEFORE DELETE ON workflow_seq_consumed_notifications BEGIN SELECT RAISE(ABORT,'sequential history is immutable'); END;
CREATE TRIGGER workflow_seq_node_counters_pins_immutable BEFORE UPDATE OF run_id,node_id ON workflow_seq_node_counters BEGIN SELECT RAISE(ABORT,'sequential counter pins are immutable'); END;
CREATE TRIGGER workflow_seq_node_counters_monotonic BEFORE UPDATE ON workflow_seq_node_counters WHEN NEW.visits<OLD.visits OR NEW.revisions<OLD.revisions BEGIN SELECT RAISE(ABORT,'sequential counters cannot reset'); END;
CREATE VIEW workflow_task_owner_bindings AS SELECT root_task_id AS task_id,'root' AS relation,id AS owner_id,id AS instance_id FROM workflow_instances UNION ALL SELECT task_id,'link',instance_id,instance_id FROM workflow_instance_tasks UNION ALL SELECT task_id,'f5',request_id,instance_id FROM workflow_request_task_bridges UNION ALL SELECT task_id,'draft',id,instance_id FROM workflow_draft_dispatch_intents UNION ALL SELECT a.task_id,'coding_attempt',a.id,a.instance_id FROM workflow_coding_attempts a UNION ALL SELECT i.root_task_id,'coding_carrier',r.instance_id,r.instance_id FROM workflow_coding_runs r JOIN workflow_instances i ON i.id=r.instance_id UNION ALL SELECT t.parent_task_id,'coding_source_waiting',r.instance_id,r.instance_id FROM tasks t JOIN workflow_instances i ON i.root_task_id=t.id JOIN workflow_coding_runs r ON r.instance_id=i.id UNION ALL SELECT source_task_id,'seq_source_waiting',id,id FROM workflow_seq_runs WHERE engine_version=1 UNION ALL SELECT source_task_id,'seq_source_wait_set',id,id FROM workflow_seq_source_wait_sets UNION ALL SELECT carrier_task_id,'seq_carrier',id,id FROM workflow_seq_runs UNION ALL SELECT task_id,'seq_visit',id,run_id FROM workflow_seq_visits;
CREATE TRIGGER workflow_seq_pending_inbox_insert AFTER INSERT ON workflow_seq_inbox BEGIN
  INSERT INTO workflow_seq_pending(initiator_task_id,notification_id)
    VALUES (NEW.initiator_task_id,NEW.notification_id);
END;
CREATE TRIGGER workflow_seq_pending_consumption_insert AFTER INSERT ON workflow_seq_consumed_notifications BEGIN
  DELETE FROM workflow_seq_pending
    WHERE initiator_task_id=NEW.initiator_task_id AND notification_id=NEW.notification_id;
  SELECT CASE WHEN changes()!=1 THEN RAISE(ABORT,'sequential pending key missing') END;
END;
CREATE INDEX workflow_seq_unfinished_org ON workflow_seq_runs(org_slug,id) WHERE state IN ('running','held');
CREATE INDEX workflow_seq_unfinished_source ON workflow_seq_runs(source_task_id) WHERE state IN ('running','held');
CREATE INDEX workflow_seq_evidence_run ON workflow_seq_evidence(run_id);
CREATE INDEX workflow_seq_outputs_run ON workflow_seq_outputs(run_id);
CREATE INDEX workflow_seq_outbox_run ON workflow_seq_outbox(run_id);
CREATE INDEX workflow_seq_inbox_run ON workflow_seq_inbox(run_id);
CREATE INDEX workflow_seq_retained_owners ON workflow_task_ownership(kind,task_id) WHERE version=1 AND kind!='legacy';
CREATE INDEX workflow_seq_live_children ON tasks(parent_task_id,created_at) WHERE status NOT IN ('completed','failed','cancelled','superseded');
CREATE INDEX workflow_seq_source_session_results ON task_results(task_id,agent,session_id);
CREATE INDEX workflow_seq_runs_last_event ON workflow_seq_runs(last_event_id);
CREATE INDEX workflow_seq_visits_predecessor ON workflow_seq_visits(predecessor_event_id);
CREATE INDEX workflow_seq_headroom_runs ON workflow_seq_runs(engine_version) WHERE state IN ('running','held');
CREATE INDEX workflow_seq_controls_actor_task ON workflow_seq_controls(actor_task_id);
CREATE INDEX workflow_seq_outbox_task ON workflow_seq_outbox(task_id);
CREATE INDEX workflow_seq_evidence_task ON workflow_seq_evidence(task_id);
CREATE INDEX workflow_seq_outputs_task ON workflow_seq_outputs(task_id);
CREATE INDEX workflow_seq_receipts_initiator ON workflow_seq_consumption_receipts(initiator_task_id);
CREATE INDEX thread_file_operations_v1_expiry ON thread_file_operations_v1(state,expires_at);
CREATE UNIQUE INDEX thread_file_usage_v1_identity ON thread_file_usage_v1(epoch,device,inode) WHERE kind='object';
CREATE INDEX thread_file_usage_v1_reservations ON thread_file_usage_v1(device,inode) WHERE kind='reservation' AND released=0;
CREATE INDEX idx_thread_send_recovery_v1
        ON thread_message_operations_v1(state,actor_id,send_id);
CREATE INDEX idx_thread_bind_operation_v1
        ON thread_file_bind_intents_v1(operation_id,phase) WHERE phase!='returned' ;
CREATE INDEX idx_thread_bind_attachment_v1
        ON thread_file_bind_intents_v1(attachment_id) WHERE phase!='returned' ;
CREATE INDEX idx_thread_send_number_v1
        ON thread_message_operations_v1(CAST(SUBSTR(thread_id,5) AS INTEGER))
        WHERE thread_id GLOB 'THR-[0-9]*' ;
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('audit_log',9);
INSERT INTO "sqlite_sequence" VALUES('task_results',2);
COMMIT;
