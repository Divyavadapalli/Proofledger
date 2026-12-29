"""Tests for the ProofLedger API health and root endpoints."""

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app, create_app

client = TestClient(app)


def test_health_endpoint_returns_ok() -> None:
    """GET /health should confirm the API is running."""
    response = client.get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "ProofLedger API"
    assert payload["version"] == "0.1.0"
    assert "environment" in payload


def test_root_endpoint_returns_welcome_message() -> None:
    """GET / should return a welcome JSON payload."""
    response = client.get("/")

    assert response.status_code == 200
    payload = response.json()
    assert payload["message"] == "Welcome to the ProofLedger API."
    assert payload["service"] == "ProofLedger API"
    assert payload["version"] == "0.1.0"


def test_health_endpoint_respects_custom_settings() -> None:
    """create_app should reflect injected configuration settings."""
    custom_app = create_app(
        Settings(
            app_name="ProofLedger Test API",
            app_version="0.1.0-test",
            environment="testing",
        )
    )
    custom_client = TestClient(custom_app)

    response = custom_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "ProofLedger Test API",
        "version": "0.1.0-test",
        "environment": "testing",
    }


def test_cors_disabled_when_unset() -> None:
    """CORSMiddleware should not emit allow-origin headers when PROOFLEDGER_CORS_ORIGINS is empty."""
    custom_app = create_app(Settings(_env_file=None, cors_origins=""))
    custom_client = TestClient(custom_app)

    response = custom_client.get("/health", headers={"Origin": "https://example.run.app"})

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


def test_cors_allows_only_configured_origins() -> None:
    """CORSMiddleware should allow only explicitly configured origins."""
    allowed = "https://proofledger-frontend.example.run.app"
    custom_app = create_app(Settings(_env_file=None, cors_origins=f" {allowed}/ , "))
    custom_client = TestClient(custom_app)

    preflight_ok = custom_client.options(
        "/health",
        headers={
            "Origin": allowed,
            "Access-Control-Request-Method": "GET",
        },
    )
    assert preflight_ok.status_code == 200
    assert preflight_ok.headers.get("access-control-allow-origin") == allowed

    blocked = custom_client.get("/health", headers={"Origin": "https://evil.example.com"})
    assert blocked.status_code == 200
    assert "access-control-allow-origin" not in blocked.headers


def test_cors_rejects_wildcard_in_production() -> None:
    """Wildcard CORS origins must be rejected in production."""
    try:
        create_app(Settings(_env_file=None, environment="production", cors_origins="*"))
    except ValueError as exc:
        assert "Wildcard CORS" in str(exc)
    else:
        raise AssertionError("Expected ValueError for wildcard CORS in production")
