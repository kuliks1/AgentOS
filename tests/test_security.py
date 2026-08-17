from datetime import UTC, datetime, timedelta

import pytest

from agentos_next.security import AuthenticationError, context_from_jwt, enforce_resource_boundary
from tests.conftest import make_token


def test_identity_is_derived_from_signed_token(settings):
    context = context_from_jwt(make_token(settings), settings, request_id="req", trace_id="trace")
    assert context.tenant_id == "tenant-a"
    assert context.project_id == "project-a"
    assert context.actor.id == "user-a"


def test_wrong_audience_fails_closed(settings):
    token = make_token(settings, aud="some-other-api")
    with pytest.raises(AuthenticationError, match="invalid_identity_token"):
        context_from_jwt(token, settings, request_id="req", trace_id="trace")


def test_expired_token_fails_closed(settings):
    token = make_token(settings, exp=datetime.now(UTC) - timedelta(seconds=1))
    with pytest.raises(AuthenticationError):
        context_from_jwt(token, settings, request_id="req", trace_id="trace")


def test_cross_tenant_resource_is_denied(context):
    with pytest.raises(PermissionError, match="resource_boundary_denied"):
        enforce_resource_boundary(context, "tenant-b", "project-a")
