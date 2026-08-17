# M7.3 Final Validation Report

## Outcome

M7.3 completes M7 with safe two-stage Persona rendering and deterministic Serious Mode. The
application version is `0.7.3`; database head remains migration `0015` because Persona Packs
are immutable runtime configuration contracts rather than tenant business records.

## Delivered

- Immutable, versioned Reports bound to an owned Run and Verification Plan.
- KEY and SUPPORTING Claim classification.
- VERIFIED Claims require at least one evidence Artifact.
- KEY Claims cannot be downgraded to LIMITED.
- LIMITED supporting Claims require an explicit limitation.
- Every evidence Artifact reference must resolve inside the active tenant/project boundary.
- Report lifecycle: `DRAFT -> VERIFIED -> PUBLISHED`, with revocation from any live state.
- VERIFIED/PUBLISHED transitions require a passing deterministic Verification Summary.
- OPA-authorized, payload-idempotent create/transition APIs and tenant-scoped reads.
- PostgreSQL FORCE RLS and ownership foreign keys for Evidence Reports.
- Daily Schedules pinned to an ACTIVE, immutable SOP version.
- Cross-platform IANA timezone support, including platform `tzdata` fallback.
- Missed-window Backfill bounded by both days and maximum occurrence count.
- Deterministic per-window idempotency keys and unique database constraints.
- Database-enforced single CLAIMED occurrence per Schedule.
- Explicit FORBID, QUEUE, and SKIP overlap semantics.
- Occurrence completion requires an owned Run and a terminal outcome.
- OPA-authorized, payload-idempotent Schedule mutation APIs.
- Versioned, hash-bound Personality Packs with bounded style dimensions and humor budget.
- Grounded Response Plans split into locked and renderable blocks.
- Facts, evidence references, code, actions, risks, and approvals are always locked.
- Persona transformations may target only known, unlocked blocks.
- Locked content and evidence references are covered by integrity hashes.
- Production incident, data loss, security, permission, privacy, legal, medical, financial,
  destructive, authentication, payment, and deployment failure risks force Serious Mode.
- Serious Mode always sets humor budget to zero; Persona cannot override it.
- Unknown block injection, forbidden terms, and humor-budget overflow fail closed.

## Verification

- Unit/default suite: **175 passed, 20 integration-disabled skips**.
- Real Docker Compose integration suite: **19 passed, 1 optional sandbox-image skip**.
- Combined executable baseline: **194 passed, 1 environment-dependent skip**.
- Ruff: passed.
- MyPy strict mode: passed.
- PostgreSQL migration round trips through `0014` and `0015`; final head is `0015`.

## Deferred beyond M7

- Persisted tenant-specific Persona preference editing and expiry UI.
- External generative renderer Provider; current renderer is deterministic and contract-bound.
