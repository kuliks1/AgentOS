# M5 Validation Report

## Outcome

M5 implements governed SOP and Procedural Memory foundations on the M0-M4 trusted baseline.
The application version is `0.5.0` and the database head is migration `0009`.

## Delivered

- Executable SOP contracts with trigger, typed input declarations, Capability steps, DAG
  dependencies, guards, verification, rollback, permissions, owner, policy, and snapshot pins.
- Immutable SOP versions and lifecycle:
  `DRAFT -> CANDIDATE -> REPLAY_PASSED -> APPROVED -> CANARY -> ACTIVE` with terminal revocation.
- Deterministic Pattern Miner requiring at least three verified successful samples and at least
  80% stable Capability paths.
- Sample evidence checks against tenant-owned terminal Runs and persisted Capability Plans.
- Deterministic structural/historical Replay with Capability coverage, path consistency,
  output verification, and permission-expansion results.
- Action-bound one-shot Owner Approval tied to SOP hash, Replay hash, permissions, policy,
  target status, and idempotency key.
- Deterministic tenant/project/SOP/Run canary bucketing.
- Canary activation gate requiring a selected, successful, deviation-free execution and a
  compatible persisted Drift report.
- Drift checks for policy and Capability/version availability.
- Immutable final execution outcomes, rollback, SOP revocation, and Outbox propagation.
- Durable payload-bound idempotency with OPA authorization before replay on all M5 mutations.
- Six PostgreSQL tables with FORCE RLS, ownership foreign keys, status constraints, and
  cross-tenant isolation.

## Verification

- Full M0-M5 suite: **153 passed, 1 environment-dependent skip**.
- M5 repository coverage: **91%**.
- SOP algorithm coverage: **91%**.
- M5 contract coverage: **96%**.
- Combined M5 core coverage: **93%**.
- Ruff: passed.
- MyPy strict mode: passed.
- Real-stack path covers JWT, OPA, PostgreSQL RLS, Capability snapshots, three-Run mining,
  Replay, one-shot Approval, Canary, execution completion, Drift, activation, rollback,
  revocation, and cross-tenant invisibility.

## Fail-closed boundaries

- Caller-declared sample IDs are insufficient; owned terminal Runs and persisted plans must exist.
- Mining requires three distinct successful Runs, tenant-owned verification artifacts, and the
  persisted Capability path for every sample.
- Replay must use the complete immutable mining sample set; shrinking or substituting evidence is
  rejected.
- Pattern mining can only create `CANDIDATE` SOPs.
- Replay failure or permission expansion blocks promotion.
- Owner Approval cannot be replaced by a request boolean and is consumed once.
- SOP input validation rejects missing, unknown, and incorrectly typed fields before selection.
- Terminal Runs cannot receive a new SOP selection, and successful execution must report the exact
  ordered SOP step set without unknown or duplicate steps.
- Canary cannot activate without successful execution evidence and a compatible Drift record no
  older than five minutes.
- Repository checks and a partial unique database index permit only one `CANARY`/`ACTIVE`
  deployment for an SOP version.
- Concurrent idempotency write races fail as explicit `409 concurrent_write_conflict` responses.
- Drifted or rolled-back SOP deployments are not selected.
- Revocation emits Outbox invalidation and cannot transition back to service.

## Deferred beyond M5

- Intelligent QA/Security/IAM/Privacy Specialist Agents and Verification Router (M6).
- Independent production attestation for every historical verification result.
- Learned routing and cross-tenant SOP learning.
- General production external writes without the existing guarded effect pipeline.

M6 development must not start until M5 is confirmed.
