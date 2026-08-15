# ADR-0003: Temporal and journal consistency

- Status: Accepted
- Date: 2026-08-15

## Decision

Temporal owns durable business workflow lifecycle. PostgreSQL Execution Journal owns model/agent/tool semantic facts. Artifact storage owns large immutable payloads.

Application state changes and journal/outbox records are committed in one PostgreSQL transaction. Outbox delivery is idempotent. Journal replay never executes side effects. External effects introduced after M0 must use stable idempotency keys and a separate effect journal.

Each record is correlated by tenant, project, task, run, trace, and event identifiers. A crash between database commit and downstream delivery is recovered from the outbox; a crash before commit exposes neither state nor event.
