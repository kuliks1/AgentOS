# AgentOS Next — M7.3 Safe Persona Rendering

This repository implements the M0-M7.3 trusted baseline for AgentOS Next v1.4:

- tenant-derived security context and fail-closed enforcement;
- versioned Task, Run, Artifact, Audit, and Runtime Event contracts;
- PostgreSQL tenant isolation with row-level security;
- an append-only execution journal and deterministic model-surface projection;
- artifact metadata and tenant-scoped object keys;
- local infrastructure for PostgreSQL, MinIO, Temporal, and OPA;
- deterministic readiness/gap routing, budgets, replay, and durable workflow waits;
- database-backed publish recovery, action-level authorization, API idempotency,
  and run ownership constraints.
- security-first Context candidate filtering, utility scoring, budget packing, and replay;
- governed Memory candidates, versioned lifecycle, revocation invalidation, and scoped retrieval;
- tenant/policy/sensitivity-keyed Context Cache/Search and compliant model selection.
- immutable, versioned Capability definitions and Provider bindings;
- policy-bound Registry snapshots and replayable Capability DAG plans;
- open-world task classification with explicit unsupported and temporary-build outcomes;
- Provider lifecycle, drain/quiescence, and committed-consumer tracking;
- two-stage, low-risk, no-network temporary Capability verification and token issuance.
- immutable, tenant-scoped SOP definitions and deterministic pattern-mined candidates;
- historical Capability-path replay, permission-expansion checks, and drift gates;
- action-bound one-shot owner approval, deterministic canary selection, activation gates,
  execution outcomes, revocation, and rollback propagation.
- immutable, policy-bound Verification Plans with required and optional deterministic gates;
- append-only Gate Results bound to declared plans and tenant-owned evidence Artifacts;
- structured Findings whose high/critical severity is always release-blocking;
- fail-closed Verification Summaries requiring every mandatory Gate to pass.
- risk/change-driven Verification Routing with a server-owned Gate catalog;
- monotonic re-routing that can add mandatory Gates but never remove prior requirements;
- immutable routing decisions bound to input, policy, predecessor, and compiled Plan hashes.
- deterministic minimum-team dispatch for QA, Security, IAM, and Privacy Specialists;
- immutable, plan/route-bound assignments with server-owned advisory-only profiles;
- category-constrained Specialist submissions converted into governed Findings.
- executable Prompt Injection, cross-tenant, Gate/policy tampering, Specialist escalation,
  and Finding suppression attack cases;
- fail-closed adversarial assessments and immutable, tenant-scoped matrix reports.
- immutable Evidence Reports with key/supporting Claim classification;
- tenant-owned Artifact citations and explicit limitations for uncertain supporting Claims;
- deterministic Verification Summary gates before report verification and publication.
- SOP-bound, IANA-timezone Daily Schedules with bounded missed-window Backfill;
- deterministic occurrence idempotency and database-enforced single active claim;
- explicit FORBID, QUEUE, or SKIP overlap handling and tenant-owned Run completion.
- versioned Personality Packs and two-stage grounded-content/persona rendering;
- hash-locked fact, evidence, code, action, risk, and approval blocks;
- deterministic Serious Mode with mandatory `humor=0` for sensitive scenarios.

M7 is complete: Evidence-first reports, governed Schedule/Backfill, and safe Persona/Serious
Mode are implemented. See `docs/m7/VALIDATION_REPORT.md`.

## Quick start

Prerequisites: Python 3.12+, Docker with Compose, and `uv`.

```powershell
uv sync --all-extras
docker compose up -d
uv run alembic upgrade head
uv run uvicorn agentos_next.api:app --reload
```

Run the local test suite with:

```powershell
uv run pytest
```

The application never accepts `tenant_id`, `project_id`, or actor identity from request bodies
as authorization facts. In development, signed JWT claims are converted into an immutable
`TenantSecurityContext`. Task and Run writes also require an `Idempotency-Key` and an
action-level policy decision.

Database migrations use the local administrative `agentos` role. Runtime code uses the
non-owner, non-superuser `agentos_app` role so PostgreSQL RLS cannot be bypassed by application
queries.
