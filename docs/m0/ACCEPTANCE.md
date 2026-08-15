# M0 Acceptance Matrix

M0 is complete only when every automated row passes.

| ID | Requirement | Evidence |
|---|---|---|
| SEC-01 | Missing, malformed, expired, wrong-issuer, or wrong-audience JWT is denied | API authentication tests |
| SEC-02 | Body/header identity cannot override signed tenant/project/actor claims | API spoofing tests |
| SEC-03 | Missing or invalid internal security context fails closed | kernel tests |
| AUTH-01 | PDP deny or outage denies protected operations | PDP/PEP tests |
| DATA-01 | Tenant A cannot read or mutate Tenant B Task, Run, Artifact, Journal, or Audit | cross-tenant integration matrix |
| DATA-02 | PostgreSQL RLS blocks cross-tenant access even when an application predicate is omitted | database integration test |
| ART-01 | Artifact object keys are tenant/project scoped and downloads are re-authorized | artifact tests |
| JRN-01 | Journal append is idempotent and run sequence is monotonic | concurrency/idempotency tests |
| JRN-02 | Unknown required event or unsupported major version fails closed | compatibility tests |
| JRN-03 | Surface append/hide/replace produces a deterministic projection | projector tests |
| JRN-04 | A recorded model request can be reconstructed from journal, snapshot, and artifact refs | replay test |
| OPS-01 | Task/Run/Journal state survives process restart | persistence integration test |
| AUD-01 | Allow/deny and protected resource operations produce tenant-scoped audit records | audit tests |
| AUD-02 | User-visible denials do not expose sensitive policy internals | API tests |
| LOCAL-01 | Compose services become healthy and migrations apply from a clean volume | compose smoke test |
| CI-01 | contract, unit, integration, RLS, replay, and cross-tenant suites pass | CI workflow |

## M0 security defaults

- No real external writes.
- No long-lived secret is exposed to an agent, prompt, trace, journal payload, or artifact.
- Protected operations fail closed.
- Tenant isolation is enforced twice: at the service boundary and in PostgreSQL.
