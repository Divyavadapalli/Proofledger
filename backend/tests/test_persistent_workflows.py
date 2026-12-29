from __future__ import annotations

import json
import uuid
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from google.api_core.exceptions import NotFound, ServiceUnavailable
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.api.dependencies import get_authenticated_user
from app.api.documents import get_gemini_extractor
from app.api.workflows import get_storage
from app.config import Settings
from app.db.models import (
    AuditEventRecord,
    Base,
    DocumentRecord,
    ExtractedDocumentRecord,
    Organisation,
    OrganisationMembership,
    TransactionRun,
    User,
)
from app.db.session import get_db_session
from app.main import create_app
from app.models.documents import DocumentExtractionResponse
from app.services.storage_service import GcsDocumentStorage
from app.services.gemini_service import GeminiDocumentExtractor, GeminiUpstreamError

REPO_ROOT = Path(__file__).resolve().parents[2]
PDF_BYTES = (REPO_ROOT / "tests" / "fixtures" / "synthetic_transaction_case_2.pdf").read_bytes()
EXTRACTION = DocumentExtractionResponse.model_validate(
    json.loads((REPO_ROOT / "frontend" / "src" / "fixtures" / "synthetic_case_2_extraction.json").read_text())
)


class FakeStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.upload_count = 0

    @staticmethod
    def make_object_name(organisation_id, transaction_id) -> str:
        return f"organisations/{organisation_id}/transactions/{transaction_id}/{uuid4()}.pdf"

    def put_pdf(self, organisation_id, transaction_id, content, sha256_hash, object_name=None):
        del organisation_id, transaction_id, sha256_hash
        self.upload_count += 1
        target = object_name or "unused.pdf"
        self.objects[target] = content
        return "proofledger-private", target

    def download(self, object_name):
        if object_name not in self.objects:
            raise NotFound("missing")
        return self.objects[object_name]

    def create_read_url(self, object_name):
        return f"https://signed.example/{object_name}"


@pytest.fixture
def persistent_client(tmp_path):
    database_path = tmp_path / "workflow.sqlite"
    engine = create_engine(f"sqlite:///{database_path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as db:
        user = User(firebase_uid="firebase-user-1", email="owner@example.test", display_name="Owner")
        organisation = Organisation(name="Northwind")
        other_organisation = Organisation(name="Contoso")
        db.add_all([user, organisation, other_organisation])
        db.flush()
        db.add(
            OrganisationMembership(
                organisation_id=organisation.id,
                user_id=user.id,
                role="owner",
            )
        )
        db.commit()
        user_id = user.id
        organisation_id = organisation.id
        other_organisation_id = other_organisation.id

    storage = FakeStorage()
    extractor = MagicMock()
    extractor.extract_documents_from_pdf.return_value = SimpleNamespace(
        model=EXTRACTION.model,
        documents=EXTRACTION.documents,
        segmentation=EXTRACTION.segmentation,
        unassigned_pages=EXTRACTION.unassigned_pages,
        warnings=EXTRACTION.warnings,
    )
    settings = Settings(
        database_url=f"sqlite:///{database_path}",
        firebase_project_id="proofledger-test",
        gcs_bucket="proofledger-private",
    )
    app = create_app(settings=settings)

    def override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def override_user():
        with SessionLocal() as db:
            return db.get(User, user_id)

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_authenticated_user] = override_user
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_gemini_extractor] = lambda: extractor

    with TestClient(app) as client:
        yield client, SessionLocal, organisation_id, other_organisation_id, storage, extractor
    engine.dispose()


def _org_headers(organisation_id) -> dict[str, str]:
    return {"X-Organisation-Id": str(organisation_id)}


def test_gcs_adapter_uses_private_org_scoped_objects_and_short_signed_urls():
    settings = Settings(gcs_bucket="proofledger-private", signed_url_ttl_seconds=120)
    client = MagicMock()
    client.bucket.return_value.iam_configuration.public_access_prevention = "enforced"
    client.bucket.return_value.iam_configuration.uniform_bucket_level_access_enabled = True
    storage = GcsDocumentStorage(settings, client=client)
    organisation_id = uuid4()
    transaction_id = uuid4()

    bucket, object_name = storage.put_pdf(
        organisation_id,
        transaction_id,
        b"%PDF-1.7",
        "sha256-value",
    )
    assert bucket == "proofledger-private"
    assert object_name.startswith(f"organisations/{organisation_id}/transactions/{transaction_id}/")
    client.bucket.return_value.blob.return_value.upload_from_string.assert_called_once_with(
        b"%PDF-1.7",
        content_type="application/pdf",
        if_generation_match=0,
        checksum="auto",
    )
    assert client.bucket.return_value.blob.return_value.make_public.call_count == 0

    assert storage.create_read_url(object_name) == client.bucket.return_value.blob.return_value.generate_signed_url.return_value
    call = client.bucket.return_value.blob.return_value.generate_signed_url.call_args.kwargs
    assert call["version"] == "v4"
    assert call["method"] == "GET"
    assert call["expiration"] == timedelta(seconds=120)


def test_gcs_adapter_rejects_bucket_that_can_be_public():
    client = MagicMock()
    client.bucket.return_value.iam_configuration.public_access_prevention = "inherited"
    client.bucket.return_value.iam_configuration.uniform_bucket_level_access_enabled = False
    with pytest.raises(ValueError, match="public access prevention"):
        GcsDocumentStorage(Settings(gcs_bucket="insecure"), client=client)


def test_gemini_client_uses_configured_request_timeout(monkeypatch):
    client = MagicMock()
    create_client = MagicMock(return_value=client)
    monkeypatch.setattr("app.services.gemini_service.genai.Client", create_client)
    extractor = GeminiDocumentExtractor(
        Settings(
            gemini_api_key="test-key",
            gemini_model="gemini-helium",
            gemini_timeout_ms=12_000,
        )
    )

    assert extractor._get_client("test-key") is client
    options = create_client.call_args.kwargs["http_options"]
    assert options.timeout == 12_000


def test_persistent_workflow_recovers_state_and_audits_review_decision(persistent_client):
    client, SessionLocal, organisation_id, _, _, extractor = persistent_client
    response = client.post(
        "/transactions",
        headers=_org_headers(organisation_id) | {"Idempotency-Key": "workflow-1"},
        json={"title": "Synthetic Case", "source_mode": "live_upload"},
    )
    assert response.status_code == 201
    transaction_id = response.json()["id"]
    duplicate = client.post(
        "/transactions",
        headers=_org_headers(organisation_id) | {"Idempotency-Key": "workflow-1"},
        json={"title": "Ignored duplicate title", "source_mode": "live_upload"},
    )
    assert duplicate.json()["id"] == transaction_id

    uploaded = client.post(
        f"/transactions/{transaction_id}/documents/extract",
        headers=_org_headers(organisation_id),
        files={"file": ("sample.pdf", PDF_BYTES, "application/pdf")},
    )
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["document_count"] == 5
    duplicate_upload = client.post(
        f"/transactions/{transaction_id}/documents/extract",
        headers=_org_headers(organisation_id),
        files={"file": ("renamed.pdf", PDF_BYTES, "application/pdf")},
    )
    assert duplicate_upload.status_code == 200
    assert extractor.extract_documents_from_pdf.call_count == 1

    matched = client.post(
        f"/transactions/{transaction_id}/match",
        headers=_org_headers(organisation_id),
    )
    assert matched.status_code == 200, matched.text
    reconciled = client.post(
        f"/transactions/{transaction_id}/reconcile",
        headers=_org_headers(organisation_id),
    )
    assert reconciled.status_code == 200, reconciled.text
    queue = client.get(
        f"/transactions/{transaction_id}/review-queue",
        headers=_org_headers(organisation_id),
    )
    assert queue.status_code == 200
    candidate = next(item for item in queue.json()["pending_candidates"] if item["source_document_type"] == "delivery_challan_and_warehouse_receipt")

    decision = client.post(
        f"/transactions/{transaction_id}/review-decisions",
        headers=_org_headers(organisation_id),
        json={
            "decision": {"candidate_id": candidate["candidate_id"], "action": "confirm"},
            "expected_state_fingerprint": queue.json()["review_state_fingerprint"],
            "expected_matching_fingerprint": queue.json()["matching_state_fingerprint"],
        },
    )
    assert decision.status_code == 200, decision.text
    assert decision.json()["applied_decision"]["reviewer"]["identity_source"] == "auth_context"

    recovered = client.get(
        f"/transactions/{transaction_id}",
        headers=_org_headers(organisation_id),
    )
    assert recovered.status_code == 200
    body = recovered.json()
    assert body["base_matching"] is not None
    assert body["matching"] is not None
    assert body["evidence_graph"] is not None
    assert body["reconciliation_report"] is not None
    assert len(body["decision_history"]) == 1
    blocked_upload = client.post(
        f"/transactions/{transaction_id}/documents/extract",
        headers=_org_headers(organisation_id),
        files={"file": ("new-evidence.pdf", PDF_BYTES + b" ", "application/pdf")},
    )
    assert blocked_upload.status_code == 409
    with SessionLocal() as db:
        actions = set(db.scalars(select(AuditEventRecord.event_type)))
        assert {
            "transaction.created",
            "document.uploaded",
            "document.upload.duplicate",
            "extraction.completed",
            "matching.completed",
            "reconciliation.completed",
            "review.decision",
        }.issubset(actions)


def test_document_signed_url_requires_org_membership(persistent_client):
    client, SessionLocal, organisation_id, other_organisation_id, storage, _ = persistent_client
    with SessionLocal() as db:
        transaction = TransactionRun(
            organisation_id=organisation_id,
            created_by_user_id=db.scalar(select(User.id)),
            title="Stored evidence",
            source_mode="live_upload",
        )
        db.add(transaction)
        db.flush()
        document = DocumentRecord(
            organisation_id=organisation_id,
            transaction_run_id=transaction.id,
            bundle_id="bundle",
            filename="private.pdf",
            sha256_hash="abc",
            page_count=1,
            gcs_uri="gs://proofledger-private/org/object.pdf",
            storage_bucket="proofledger-private",
            storage_object_name="organisations/private.pdf",
            content_type="application/pdf",
            file_size_bytes=100,
            storage_status="stored",
        )
        db.add(document)
        db.commit()
        document_id = document.id

    denied = client.get(
        f"/documents/{document_id}/signed-url",
        headers=_org_headers(other_organisation_id),
    )
    assert denied.status_code == 403
    allowed = client.get(
        f"/documents/{document_id}/signed-url",
        headers=_org_headers(organisation_id),
    )
    assert allowed.status_code == 200
    assert allowed.json()["url"].startswith("https://signed.example/")
    assert storage.objects == {}


def test_authentication_required_when_persistent_mode_is_configured(persistent_client):
    client, _, _, _, _, _ = persistent_client
    response = client.post(
        "/documents/extract",
        files={"file": ("sample.pdf", PDF_BYTES, "application/pdf")},
    )
    assert response.status_code == 401


def test_gemini_timeout_failure_is_safe_and_persisted(persistent_client):
    client, SessionLocal, organisation_id, _, _, extractor = persistent_client
    transaction = client.post(
        "/transactions",
        headers=_org_headers(organisation_id),
        json={"title": "Timeout test", "source_mode": "live_upload"},
    ).json()
    extractor.extract_documents_from_pdf.side_effect = GeminiUpstreamError(
        "upstream details must not be sent to the caller",
        status_code=504,
    )
    response = client.post(
        f"/transactions/{transaction['id']}/documents/extract",
        headers=_org_headers(organisation_id),
        files={"file": ("slow.pdf", PDF_BYTES, "application/pdf")},
    )
    assert response.status_code == 504
    assert "upstream details" not in response.text
    with SessionLocal() as db:
        failure = db.scalar(
            select(AuditEventRecord).where(AuditEventRecord.event_type == "extraction.failed")
        )
        assert failure is not None
        assert failure.metadata_payload["error_type"] == "GeminiUpstreamError"


def test_legacy_endpoints_are_rejected_in_production_even_without_database():
    app = create_app(Settings(environment="production"))
    response = TestClient(app).post("/documents/match", json={})
    assert response.status_code == 401


def test_persistent_upload_validation_and_failed_storage_are_audited(persistent_client):
    client, SessionLocal, organisation_id, _, storage, _ = persistent_client
    transaction = client.post(
        "/transactions",
        headers=_org_headers(organisation_id),
        json={"title": "Invalid upload", "source_mode": "live_upload"},
    ).json()
    transaction_id = transaction["id"]
    transaction_uuid = uuid.UUID(transaction_id)
    bad_pdf = client.post(
        f"/transactions/{transaction_id}/documents/extract",
        headers=_org_headers(organisation_id),
        files={"file": ("not-a-pdf.pdf", b"not a PDF", "application/pdf")},
    )
    assert bad_pdf.status_code == 400
    assert storage.upload_count == 0

    def failed_upload(*args, **kwargs):
        raise ServiceUnavailable("storage temporarily unavailable")

    storage.put_pdf = failed_upload
    failed = client.post(
        f"/transactions/{transaction_id}/documents/extract",
        headers=_org_headers(organisation_id),
        files={"file": ("valid.pdf", PDF_BYTES, "application/pdf")},
    )
    assert failed.status_code == 502
    with SessionLocal() as db:
        document = db.scalar(select(DocumentRecord).where(DocumentRecord.transaction_run_id == transaction_uuid))
        assert document is not None
        assert document.storage_status == "failed"
        event = db.scalar(select(AuditEventRecord).where(AuditEventRecord.event_type == "document.upload.failed"))
        assert event is not None
