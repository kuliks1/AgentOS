import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field

from agentos_next.contracts import StrictModel


class SecretLease(StrictModel):
    schema_version: Literal[1] = 1
    lease_id: UUID = Field(default_factory=uuid4)
    capability_token: str = Field(repr=False, min_length=32)
    action_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    audience: str
    expires_at: datetime


class SecretBroker:
    """Issues short-lived, action-bound tokens without exposing stored credentials."""

    def __init__(self, credentials: dict[str, str]) -> None:
        self._credentials = credentials.copy()
        self._leases: dict[str, tuple[SecretLease, str]] = {}
        self._consumed: set[str] = set()

    def issue(
        self,
        credential_id: str,
        *,
        action_hash: str,
        audience: str,
        ttl: timedelta = timedelta(minutes=5),
    ) -> SecretLease:
        if credential_id not in self._credentials:
            raise PermissionError("credential_not_found")
        token = secrets.token_urlsafe(32)
        lease = SecretLease(
            capability_token=token,
            action_hash=action_hash,
            audience=audience,
            expires_at=datetime.now(UTC) + ttl,
        )
        self._leases[token] = (lease, credential_id)
        return lease

    def redeem(self, token: str, *, action_hash: str, audience: str) -> str:
        record = self._leases.get(token)
        if record is None:
            raise PermissionError("secret_lease_not_found")
        lease, credential_id = record
        if token in self._consumed:
            raise PermissionError("secret_lease_already_consumed")
        if lease.expires_at <= datetime.now(UTC):
            raise PermissionError("secret_lease_expired")
        if lease.action_hash != action_hash or lease.audience != audience:
            raise PermissionError("secret_lease_scope_denied")
        self._consumed.add(token)
        return self._credentials[credential_id]
