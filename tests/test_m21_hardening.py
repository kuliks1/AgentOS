from uuid import uuid4

import pytest
from fastapi import HTTPException

from agentos_next.api import require_action
from agentos_next.contracts import AuthorizationDecision, AuthorizationRequest
from agentos_next.repositories import canonical_request_hash


class StubPolicyClient:
    def __init__(self, allowed: bool) -> None:
        self.allowed = allowed
        self.request: AuthorizationRequest | None = None

    async def authorize(self, context, request: AuthorizationRequest) -> AuthorizationDecision:
        self.request = request
        return AuthorizationDecision(
            allowed=self.allowed,
            reason_code="scope_allowed" if self.allowed else "default_deny",
            policy_version=context.policy_version,
        )


async def test_write_action_is_checked_against_tenant_resource(context) -> None:
    client = StubPolicyClient(True)
    resource_id = uuid4()
    await require_action(
        client, context, action="task.create", resource_type="task", resource_id=resource_id
    )
    assert client.request is not None
    assert client.request.action == "task.create"
    assert client.request.resource.id == resource_id
    assert client.request.resource.tenant_id == context.tenant_id


async def test_write_action_denial_fails_closed(context) -> None:
    client = StubPolicyClient(False)
    with pytest.raises(HTTPException) as denied:
        await require_action(
            client, context, action="run.create", resource_type="task", resource_id=uuid4()
        )
    assert denied.value.status_code == 403
    assert denied.value.detail == "default_deny"


def test_idempotency_hash_is_canonical_and_payload_bound() -> None:
    assert canonical_request_hash({"a": 1, "b": 2}) == canonical_request_hash({"b": 2, "a": 1})
    assert canonical_request_hash({"a": 1}) != canonical_request_hash({"a": 2})
