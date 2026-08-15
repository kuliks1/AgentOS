# ADR-0001: Consolidated M0 scope

- Status: Accepted
- Date: 2026-08-15

## Decision

The product-roadmap M0 and migration-roadmap V14-M0 are one greenfield milestone.

M0 contains the trusted runtime foundation: identity-derived tenant context, PDP/PEP enforcement, tenant-isolated persistence, Task/Run/Artifact/Audit contracts, the execution-journal contract, deterministic model-surface projection, event-version rejection/migration hooks, and local infrastructure.

M0 does not implement model invocation, OpenHands, LangGraph, multi-agent topology, adaptive routing, memory, SOPs, capability discovery, production credential brokering, or external writes.

## Rationale

There is no legacy implementation to migrate. Implementing the product M0 without the v1.4 journal contract would create incompatible Task, Run, Event, and Artifact persistence that would immediately need replacement.

## Consequences

- M0 is an infrastructure/security milestone, not an agent demo.
- All model-visible data structures are journal-derived from the start.
- Contracts and executable acceptance tests are release gates.
- The runtime begins as a modular monolith; service boundaries remain explicit in code.
