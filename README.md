# AgentOS Next — M4 Open-world Capability Registry Foundation

This repository implements the M0-M4 trusted baseline for AgentOS Next v1.4:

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

M4 still excludes SOP promotion, specialist-agent teams, learned routing, and general
production external writes. See `docs/m4/VALIDATION_REPORT.md`.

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
