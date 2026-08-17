# M4 Validation Report

## Outcome

M4 establishes the open-world Capability Registry foundation on top of the M0-M3
security and durability baseline. The implementation is versioned as `0.4.0` and the
database head is migration `0008`.

## Delivered

- Immutable, tenant-scoped Capability definitions and Provider bindings.
- Explicit Capability lifecycle from `PROTOTYPE` through `ACTIVE`, deprecation, and revocation.
- Deterministic, policy-bound Registry snapshots with hash-based replay identity.
- Open-world classification: composable, partially supported, novel-buildable, unsupported,
  and policy-blocked outcomes.
- Snapshot-bound Capability DAG compilation with cycle, input provenance, permission,
  effect, sensitivity, residency, and Provider compatibility checks.
- Provider instance lifecycle with generation guards, committed-consumer tracking,
  drain, release, quiescence, and safe stop boundaries.
- Two-stage temporary Capability flow: low-risk/no-network candidate creation followed by
  required test, lint, and secret-scan evidence before a one-time token is returned. Only the
  token hash is persisted.
- PostgreSQL RLS and project ownership constraints for all six M4 persistence tables.
- OPA action authorization and mandatory `Idempotency-Key` headers on M4 write APIs.

## Verification

- Full M0-M4 suite after hardening: **142 passed, 1 environment-dependent skip**.
- Total source coverage after the expanded API safety surface: **88%**.
- M4 repository coverage: **94%**.
- Ruff: passed.
- MyPy strict mode: passed.
- Alembic round trip: `0008 -> 0007 -> 0008`; final head is `0008`.
- Real-stack integration covers JWT, OPA, PostgreSQL RLS, immutable conflicts, Registry replay,
  DAG planning, Provider drain/stop, temporary verification, and cross-tenant invisibility.

## Security boundaries retained

- Temporary Capabilities cannot request permissions, effects, or network access.
- Capability plans cannot exceed caller scope or the snapshot's Provider/data constraints.
- New Provider consumers are rejected outside `ACTIVE`; stop is rejected before committed
  consumers and unsettled effects reach quiescence.
- Registry snapshots include only `ACTIVE` Capability versions and enabled Provider bindings.

## Hardening pass

- Every M4 mutation now performs durable, payload-bound idempotency. The business mutation and
  idempotency response commit in one transaction; concurrent uniqueness races roll back before
  replaying the winning response.
- OPA authorization is evaluated before idempotency lookup, preventing replay from bypassing
  action authorization.
- Temporary verification tokens are deterministically derived from a server secret, temporary
  ID, and canonical verification digest. Only the token hash and digest are stored; replays
  re-check expiry and evidence before returning the same token.
- Provider registration accepts only a clean `REGISTERED`, generation-1 instance, requires its
  exact Provider version in the pinned Registry snapshot, and validates the scoped Run through
  tenant/project ownership.
- Terminal Runs cannot mint temporary Capabilities.
- PostgreSQL checks constrain Capability/Provider/temporary states, positive Provider generation,
  and temporary expiry windows.
- High/critical-risk Capability approval and activation fail closed until the action-bound,
  one-shot approval path is supplied.

## Deferred beyond M4

- Executing generated temporary code in a production-grade remote sandbox and independently
  attesting its verification artifacts.
- Issuing and consuming action-bound approval grants for high/critical-risk Capability versions;
  those transitions currently fail closed.
- SOP mining/promotion, specialist-agent teams, and learned routing (M5+ candidates).
- General production external writes.

M5 development must not start until the M4 result and next-stage scope are confirmed.
