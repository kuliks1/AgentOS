# ADR-0002: Authorization boundaries

- Status: Accepted
- Date: 2026-08-15

## Decision

- OIDC/JWT authentication establishes actor, tenant, and project claims.
- The application creates an immutable `TenantSecurityContext`; request bodies cannot override it.
- OPA is the policy decision point for request/action constraints.
- FastAPI dependencies and service entry points are policy enforcement points.
- PostgreSQL row-level security is the final tenant data boundary.
- Artifact access uses a service PEP plus tenant/project-scoped object keys and short-lived URLs.
- OpenFGA is deferred until relationship authorization requirements justify it.

If identity, context signature, resource ownership, policy version, or PDP availability is missing or invalid, protected operations fail closed.
