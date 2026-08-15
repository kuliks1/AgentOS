from datetime import UTC, datetime, timedelta

import jwt
import pytest

from agentos_next.config import Settings
from agentos_next.contracts import Actor, DataPolicy, TenantSecurityContext


@pytest.fixture
def settings() -> Settings:
    return Settings(
        jwt_signing_key="test-key-with-at-least-thirty-two-bytes",
        jwt_issuer="https://issuer.test",
        jwt_audience="agentos-test",
        policy_version="test-policy@1",
    )


@pytest.fixture
def context(settings: Settings) -> TenantSecurityContext:
    now = datetime.now(UTC)
    return TenantSecurityContext(
        tenant_id="tenant-a",
        project_id="project-a",
        actor=Actor(type="user", id="user-a", roles=("developer",)),
        policy_version=settings.policy_version,
        scopes=("artifact.read",),
        data_policy=DataPolicy(max_classification="internal"),
        request_id="request-a",
        trace_id="trace-a",
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
        issued_at=now - timedelta(seconds=1),
        not_before=now - timedelta(seconds=1),
        expires_at=now + timedelta(minutes=5),
    )


def make_token(settings: Settings, **overrides: object) -> str:
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "sub": "user-a",
        "tenant_id": "tenant-a",
        "project_id": "project-a",
        "iat": now,
        "nbf": now - timedelta(seconds=1),
        "exp": now + timedelta(minutes=5),
        "roles": ["developer"],
        "scopes": ["artifact.read"],
        "policy_version": settings.policy_version,
        "data_policy": {"max_classification": "internal", "external_model_allowed": False},
    }
    claims.update(overrides)
    return jwt.encode(claims, settings.jwt_signing_key, algorithm=settings.jwt_algorithm)
