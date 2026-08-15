"""Minimal reference types for propagating tenant security context.

This is intentionally provider-neutral. Production implementations should use
signed tokens or server-side references and must fail closed on missing context.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import FrozenSet


class SecurityContextError(RuntimeError):
    """Raised when the trusted security context is missing or invalid."""


@dataclass(frozen=True, slots=True)
class TenantSecurityContext:
    context_id: str
    tenant_id: str
    project_id: str
    actor_id: str
    policy_version: str
    scopes: FrozenSet[str]
    external_model_allowed: bool
    expires_at: datetime
    signature_verified: bool

    def assert_valid(self, now: datetime | None = None) -> None:
        current = now or datetime.now(timezone.utc)
        if not self.signature_verified:
            raise SecurityContextError("security context signature is invalid")
        if current >= self.expires_at:
            raise SecurityContextError("security context has expired")
        if not self.tenant_id or not self.project_id or not self.actor_id:
            raise SecurityContextError("security context is incomplete")

    def require_scope(self, scope: str) -> None:
        self.assert_valid()
        if scope not in self.scopes:
            raise SecurityContextError(f"required scope is not granted: {scope}")
