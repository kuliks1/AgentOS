# AgentOS Next — M0 Trusted Foundation

This repository implements the agreed greenfield M0 baseline for AgentOS Next v1.4:

- tenant-derived security context and fail-closed enforcement;
- versioned Task, Run, Artifact, Audit, and Runtime Event contracts;
- PostgreSQL tenant isolation with row-level security;
- an append-only execution journal and deterministic model-surface projection;
- artifact metadata and tenant-scoped object keys;
- local infrastructure for PostgreSQL, MinIO, Temporal, and OPA.

M0 deliberately excludes model calls, coding agents, adaptive routing, memory, SOPs, and real external writes. See `docs/m0/ADR-0001-m0-scope.md` and `docs/m0/ACCEPTANCE.md`.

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

The application never accepts `tenant_id`, `project_id`, or actor identity from request bodies as authorization facts. In development, identity claims arrive through a signed JWT and are converted into an immutable `TenantSecurityContext`.

Database migrations use the local administrative `agentos` role. Runtime code uses the non-owner, non-superuser `agentos_app` role so PostgreSQL RLS cannot be bypassed by application queries.
