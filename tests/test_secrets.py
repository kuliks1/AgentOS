from datetime import timedelta

import pytest

from agentos_next.secrets import SecretBroker


def test_secret_lease_is_scoped_short_lived_and_one_shot() -> None:
    broker = SecretBroker({"github-app": "long-term-secret"})
    action_hash = "a" * 64
    lease = broker.issue(
        "github-app",
        action_hash=action_hash,
        audience="git-publisher",
        ttl=timedelta(seconds=30),
    )
    assert "long-term-secret" not in repr(lease)
    with pytest.raises(PermissionError, match="secret_lease_scope_denied"):
        broker.redeem(
            lease.capability_token, action_hash="b" * 64, audience="git-publisher"
        )
    assert broker.redeem(
        lease.capability_token, action_hash=action_hash, audience="git-publisher"
    ) == "long-term-secret"
    with pytest.raises(PermissionError, match="secret_lease_already_consumed"):
        broker.redeem(
            lease.capability_token, action_hash=action_hash, audience="git-publisher"
        )
