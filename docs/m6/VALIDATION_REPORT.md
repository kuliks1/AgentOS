# M6.4 Final Validation Report

## Outcome

M6.4 completes the Verification Plane milestone with an executable, replayable adversarial
security matrix. The application version is `0.6.4` and the database head is migration `0013`.

## Delivered

- Immutable, tenant-scoped Verification Plans bound to an owned Run and policy version.
- Required and optional deterministic Gates with typed kind, command, and timeout contracts.
- Append-only Gate Results; a second result cannot replace a persisted outcome.
- Gate Results can only target Gates declared by their immutable Plan.
- Evidence references must resolve to tenant/project-owned Artifacts.
- Structured Findings optionally bound to a Gate Result in the same Plan.
- Contract and database enforcement that HIGH/CRITICAL Findings are blocking.
- Fail-closed summaries: all required Gates must exist and pass, with no blocking Finding.
- OPA-authorized, payload-idempotent plan/result/finding write APIs and read/summary APIs.
- Three PostgreSQL tables with FORCE RLS and insert/read-only runtime grants.
- Server-owned Gate catalog; callers submit change facts, not routing policy or commands.
- Deterministic routing by risk, change kind, untrusted input, cross-tenant impact, external
  writes, and privileged execution.
- Monotonic re-routing retains every Gate required by the predecessor decision.
- Missing mandatory Gate implementations fail closed instead of degrading coverage.
- Routing decisions bind input, policy, predecessor, reasons, and required Gates by hash.
- Routing decisions are tenant-scoped, append-only, and compiled into immutable Plans.
- Deterministic minimum-team Specialist selection from the verified change profile.
- Server-owned, versioned Specialist profiles that cannot decide Gate outcomes, change policy,
  or grant permissions.
- Immutable assignments bound to Run, Verification Plan, Routing Decision, profile, categories,
  reasons, and hash.
- Specialist category allowlists and one-shot advisory submissions.
- Specialist proposals become ordinary governed Findings; high/critical issues remain blocking.
- Typed attack cases for Prompt Injection, cross-tenant IDOR, Gate override, policy tampering,
  Specialist authority escalation, and Finding suppression.
- Required-control observations bound to deterministic evidence hashes.
- Missing evidence is INCONCLUSIVE and blocking; failed controls are BREACHED and blocking.
- A matrix passes only at 100% RESISTED with zero blocking cases.
- Immutable, tenant/run/policy-bound adversarial reports protected by FORCE RLS.

## Security boundaries

- Specialist output is evidence and advice, never a deterministic PASS authority.
- Required Gates cannot be omitted from summary evaluation.
- Plan-external and cross-plan Gate Results are rejected.
- Gate Results and Findings are append-only at the database permission boundary.
- Cross-tenant Plan, Result, Finding, and Artifact references fail closed.

## Verification

- Unit/default suite: **156 passed, 20 integration-disabled skips**.
- Real Docker Compose integration suite: **19 passed, 1 optional sandbox-image skip**.
- Combined executable baseline: **175 passed, 1 environment-dependent skip**.
- Ruff: passed.
- MyPy strict mode: passed.
- PostgreSQL migration round trips through `0010`-`0013`; final head is `0013`.

## Deferred beyond M6

- Independent production attestation of every control evidence hash.
- Live external model Provider bindings for Specialist execution.
- Learned verification routing; deterministic routing remains authoritative.
