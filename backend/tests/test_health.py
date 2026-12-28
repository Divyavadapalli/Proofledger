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
