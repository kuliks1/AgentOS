from fastapi.testclient import TestClient

from agentos_next.api import app
from agentos_next.config import get_settings
from tests.conftest import make_token


def test_live_endpoint_needs_no_identity() -> None:
    response = TestClient(app).get("/health/live")
    assert response.status_code == 200


def test_protected_endpoint_fails_closed_without_token() -> None:
    response = TestClient(app).get("/v1/context")
    assert response.status_code == 401
    assert response.json()["detail"] == "authentication_required"


def test_context_endpoint_uses_signed_claims(settings) -> None:
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        response = TestClient(app).get(
            "/v1/context",
            headers={"Authorization": f"Bearer {make_token(settings)}"},
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["tenant_id"] == "tenant-a"
    assert response.json()["project_id"] == "project-a"


def test_invalid_token_does_not_expose_decoder_details(settings) -> None:
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        response = TestClient(app).get(
            "/v1/context",
            headers={"Authorization": "Bearer not-a-token"},
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 401
    assert response.json() == {"detail": "invalid_identity_token"}
