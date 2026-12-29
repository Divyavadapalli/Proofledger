"""Authenticated, organisation-scoped persistent workflow endpoints."""

from __future__ import annotations

import hashlib
import logging
from functools import lru_cache
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from google.api_core.exceptions import GoogleAPIError, NotFound, PreconditionFailed
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import (
    OrganisationContext,
    get_authenticated_user,
    require_organisation_context,
    require_role,
)
from app.api.documents import get_gemini_extractor
from app.api.limits import admit_extraction, release_extraction
from app.config import Settings, get_settings
from app.db.models import (
    AuditEventRecord,
    DocumentRecord,
    ExtractedDocumentRecord,
    MatchingResultRecord,
    Organisation,
    ReconciliationReportRecord,
    ReviewDecisionDBRecord,
    TransactionRun,
    User,
    utcnow,
)
from app.db.session import get_db_session
from app.models.documents import DocumentExtractionResponse
from app.models.matching import MatchingResponse
from app.models.review import (
    ReviewDecisionInput,
    ReviewDecisionRecord,
    ReviewDecisionResponse,
    ReviewerContext,
)
from app.services.evidence_graph_service import EvidenceGraphBuilder
from app.services.evidence_graph_service import EvidenceGraphError
from app.services.gemini_service import (
    GeminiAuthenticationError,
    GeminiConfigurationError,
    GeminiDocumentExtractor,
    GeminiDocumentLimitError,
    GeminiModelError,
    GeminiRateLimitError,
    GeminiResponseError,
    GeminiUpstreamError,
)
from app.services.matching_service import CrossDocumentMatcher
from app.services.normalisation_service import NormalisationError
from app.services.reconciliation_service import EvidenceReconciliationEngine
from app.services.reconciliation_service import ReconciliationError
from app.services.review_service import (
    CandidateNotFoundError,
    EvidenceReviewService,
    InvalidReviewHistoryError,
    ReviewConflictError,
    StaleReviewStateError,
    compute_matching_state_fingerprint,
)
from app.services.storage_service import GcsDocumentStorage
from app.utils.pdf_utils import PdfPageLimitError, PdfValidationError, validate_pdf_bytes

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Persistent Workflow"])
READ_CHUNK_SIZE = 1024 * 1024


class OrganisationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    gstin: str | None = Field(default=None, max_length=32)


class TransactionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    source_mode: str = Field(default="live_upload", pattern="^(live_upload|demo_fixture)$")


class ReviewActionRequest(BaseModel):
    decision: ReviewDecisionInput
    expected_state_fingerprint: str | None = None
    expected_matching_fingerprint: str | None = None


def get_storage(
    settings: Settings = Depends(get_settings),
) -> GcsDocumentStorage:
    try:
        return _cached_storage(settings.gcs_bucket, settings.signed_url_ttl_seconds)
    except (ValueError, GoogleAPIError) as exc:
        logger.error("Private GCS bucket verification failed (type=%s)", type(exc).__name__)
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@lru_cache(maxsize=8)
def _cached_storage(bucket_name: str | None, signed_url_ttl_seconds: int) -> GcsDocumentStorage:
    settings = Settings(
        gcs_bucket=bucket_name,
        signed_url_ttl_seconds=signed_url_ttl_seconds,
    )
    return GcsDocumentStorage(settings)


def _event(
    context: OrganisationContext,
    action: str,
    resource_type: str,
    resource_id: str,
    *,
    transaction_id: UUID | None = None,
    metadata: dict | None = None,
) -> AuditEventRecord:
    payload = {
        "resource_type": resource_type,
        "resource_id": resource_id,
        **(metadata or {}),
    }
    return AuditEventRecord(
        organisation_id=context.organisation.id,
        transaction_run_id=transaction_id,
        actor_user_id=context.user.id,
        event_type=action,
        metadata_payload=payload,
    )


def _transaction_or_404(
    context: OrganisationContext,
    transaction_id: UUID,
) -> TransactionRun:
    transaction = context.db.scalar(
        select(TransactionRun).where(
            TransactionRun.id == transaction_id,
            TransactionRun.organisation_id == context.organisation.id,
        )
    )
    if transaction is None:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    return transaction


def _load_matching(context: OrganisationContext, transaction_id: UUID) -> MatchingResultRecord:
    result = context.db.scalar(
        select(MatchingResultRecord).where(
            MatchingResultRecord.transaction_run_id == transaction_id,
            MatchingResultRecord.organisation_id == context.organisation.id,
        )
    )
    if result is None:
        raise HTTPException(status_code=409, detail="Run matching before this operation.")
    return result


def _load_decisions(
    context: OrganisationContext,
    transaction_id: UUID,
) -> list[ReviewDecisionRecord]:
    records = context.db.scalars(
        select(ReviewDecisionDBRecord)
        .where(
            ReviewDecisionDBRecord.transaction_run_id == transaction_id,
            ReviewDecisionDBRecord.organisation_id == context.organisation.id,
        )
        .order_by(ReviewDecisionDBRecord.created_at, ReviewDecisionDBRecord.id)
    )
    return [ReviewDecisionRecord.model_validate(record.record_payload) for record in records]


def _audit_summary(event: AuditEventRecord) -> dict:
    return {
        "id": str(event.id),
        "actor_user_id": str(event.actor_user_id),
        "organisation_id": str(event.organisation_id),
        "action": event.event_type,
        "resource": event.metadata_payload,
        "timestamp": event.created_at.isoformat(),
        "metadata": event.metadata_payload,
    }


@router.get("/organisations")
def list_organisations(
    user: User = Depends(get_authenticated_user),
    db: Session = Depends(get_db_session),
) -> list[dict]:
    rows = db.execute(
        select(Organisation, OrganisationMembership.role)
        .join(OrganisationMembership, OrganisationMembership.organisation_id == Organisation.id)
        .where(OrganisationMembership.user_id == user.id)
        .order_by(Organisation.name)
    ).all()
    return [
        {
            "id": str(org.id),
            "name": org.name,
            "gstin": org.gstin,
            "role": role,
        }
        for org, role in rows
    ]


@router.post("/organisations", status_code=status.HTTP_201_CREATED)
def create_organisation(
    payload: OrganisationCreate,
    user: User = Depends(get_authenticated_user),
    db: Session = Depends(get_db_session),
) -> dict:
    organisation = Organisation(name=payload.name.strip(), gstin=payload.gstin)
    db.add(organisation)
    db.flush()
    membership = OrganisationMembership(
        organisation_id=organisation.id,
        user_id=user.id,
        role="owner",
    )
    db.add(membership)
    db.flush()
    db.add(
        AuditEventRecord(
            organisation_id=organisation.id,
            actor_user_id=user.id,
            event_type="organisation.created",
            metadata_payload={
                "resource_type": "organisation",
                "resource_id": str(organisation.id),
                "membership_role": "owner",
            },
        )
    )
    db.add(
        AuditEventRecord(
            organisation_id=organisation.id,
            actor_user_id=user.id,
            event_type="membership.created",
            metadata_payload={
                "resource_type": "organisation_membership",
                "resource_id": str(membership.id),
                "user_id": str(user.id),
                "role": membership.role,
            },
        )
    )
    db.commit()
    return {
        "id": str(organisation.id),
        "name": organisation.name,
        "gstin": organisation.gstin,
        "role": membership.role,
    }


@router.post("/transactions", status_code=status.HTTP_201_CREATED)
def create_transaction(
    payload: TransactionCreate,
    context: OrganisationContext = Depends(require_organisation_context),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    require_role(context, "owner", "finance_member")
    key = idempotency_key.strip() if idempotency_key else None
    if key is not None and (not key or len(key) > 128):
        raise HTTPException(status_code=400, detail="Idempotency-Key must contain 1 to 128 characters.")
    if key:
        existing = context.db.scalar(
            select(TransactionRun).where(
                TransactionRun.organisation_id == context.organisation.id,
                TransactionRun.idempotency_key == key,
            )
        )
        if existing:
            return _transaction_summary(existing)
    transaction = TransactionRun(
        organisation_id=context.organisation.id,
        created_by_user_id=context.user.id,
        title=payload.title.strip(),
        source_mode=payload.source_mode,
        idempotency_key=key,
    )
    context.db.add(transaction)
    context.db.flush()
    context.db.add(
        _event(
            context,
            "transaction.created",
            "transaction",
            str(transaction.id),
            transaction_id=transaction.id,
            metadata={"source_mode": transaction.source_mode},
        )
    )
    try:
        context.db.commit()
    except IntegrityError:
        context.db.rollback()
        if key:
            existing = context.db.scalar(
                select(TransactionRun).where(
                    TransactionRun.organisation_id == context.organisation.id,
                    TransactionRun.idempotency_key == key,
                )
            )
            if existing:
                return _transaction_summary(existing)
        raise
    return _transaction_summary(transaction)


def _transaction_summary(transaction: TransactionRun) -> dict:
    return {
        "id": str(transaction.id),
        "title": transaction.title,
        "source_mode": transaction.source_mode,
        "created_at": transaction.created_at.isoformat(),
        "updated_at": transaction.updated_at.isoformat(),
    }


@router.get("/transactions")
def list_transactions(
    context: OrganisationContext = Depends(require_organisation_context),
) -> list[dict]:
    transactions = context.db.scalars(
        select(TransactionRun)
        .where(TransactionRun.organisation_id == context.organisation.id)
        .order_by(TransactionRun.updated_at.desc())
    )
    return [_transaction_summary(item) for item in transactions]


@router.get("/audit-events")
def list_audit_events(
    limit: int = 100,
    context: OrganisationContext = Depends(require_organisation_context),
) -> list[dict]:
    events = context.db.scalars(
        select(AuditEventRecord)
        .where(AuditEventRecord.organisation_id == context.organisation.id)
        .order_by(AuditEventRecord.created_at.desc())
        .limit(min(max(limit, 1), 500))
    )
    return [_audit_summary(event) for event in events]


@router.get("/transactions/{transaction_id}")
def get_transaction(
    transaction_id: UUID,
    context: OrganisationContext = Depends(require_organisation_context),
) -> dict:
    transaction = _transaction_or_404(context, transaction_id)
    documents = context.db.scalars(
        select(DocumentRecord)
        .where(
            DocumentRecord.transaction_run_id == transaction_id,
            DocumentRecord.organisation_id == context.organisation.id,
        )
        .order_by(DocumentRecord.created_at)
    )
    extractions = context.db.scalars(
        select(ExtractedDocumentRecord)
        .where(
            ExtractedDocumentRecord.transaction_run_id == transaction_id,
            ExtractedDocumentRecord.organisation_id == context.organisation.id,
        )
        .order_by(ExtractedDocumentRecord.created_at)
    )
    matching = context.db.scalar(
        select(MatchingResultRecord).where(
            MatchingResultRecord.transaction_run_id == transaction_id,
            MatchingResultRecord.organisation_id == context.organisation.id,
        )
    )
    report = context.db.scalar(
        select(ReconciliationReportRecord).where(
            ReconciliationReportRecord.transaction_run_id == transaction_id,
            ReconciliationReportRecord.organisation_id == context.organisation.id,
        )
    )
    return {
        **_transaction_summary(transaction),
        "documents": [
            {
                "id": str(item.id),
                "filename": item.filename,
                "sha256": item.sha256_hash,
                "page_count": item.page_count,
                "file_size_bytes": item.file_size_bytes,
                "created_at": item.created_at.isoformat(),
            }
            for item in documents
        ],
        "extractions": [item.payload for item in extractions],
        "base_matching": matching.base_payload if matching else None,
        "matching": matching.updated_payload if matching else None,
        "evidence_graph": report.evidence_graph_payload if report else None,
        "reconciliation_report": report.report_payload if report else None,
        "decision_history": [item.model_dump(mode="json") for item in _load_decisions(context, transaction_id)],
    }


@router.post("/transactions/{transaction_id}/demo-fixture")
def save_demo_fixture(
    transaction_id: UUID,
    extraction: DocumentExtractionResponse,
    context: OrganisationContext = Depends(require_organisation_context),
) -> dict[str, str]:
    """Persist the explicitly synthetic extraction fixture without storing a PDF."""
    require_role(context, "owner", "finance_member")
    transaction = _transaction_or_404(context, transaction_id)
    if transaction.source_mode != "demo_fixture":
        raise HTTPException(status_code=409, detail="This transaction is not a demo fixture.")
    payload = extraction.model_dump(mode="json")
    digest = hashlib.sha256(
        str(sorted(payload.items())).encode("utf-8")
    ).hexdigest()
    existing = context.db.scalar(
        select(DocumentRecord).where(
            DocumentRecord.transaction_run_id == transaction_id,
            DocumentRecord.organisation_id == context.organisation.id,
            DocumentRecord.sha256_hash == digest,
        )
    )
    if existing is None:
        record = DocumentRecord(
            organisation_id=context.organisation.id,
            transaction_run_id=transaction_id,
            bundle_id=f"bundle_{uuid4().hex}",
            filename=extraction.filename,
            sha256_hash=digest,
            page_count=extraction.page_count,
            content_type="application/json",
            file_size_bytes=len(str(payload).encode("utf-8")),
        )
        context.db.add(record)
        context.db.flush()
        context.db.add(
            ExtractedDocumentRecord(
                organisation_id=context.organisation.id,
                transaction_run_id=transaction_id,
                document_id=record.id,
                schema_version=extraction.schema_version,
                model=extraction.model,
                payload=payload,
            )
        )
        context.db.add(
            _event(
                context,
                "demo_fixture.loaded",
                "document",
                str(record.id),
                transaction_id=transaction_id,
                metadata={"source_mode": "demo_fixture"},
            )
        )
        context.db.commit()
    return {"status": "saved", "transaction_id": str(transaction_id)}


async def _read_limited(upload: UploadFile, max_bytes: int) -> bytes:
    content = bytearray()
    try:
        while chunk := await upload.read(READ_CHUNK_SIZE):
            content.extend(chunk)
            if len(content) > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"Uploaded file exceeds the maximum allowed size of {max_bytes // (1024 * 1024)} MB.",
                )
    finally:
        await upload.close()
    return bytes(content)


def _ensure_pdf_object(
    storage: GcsDocumentStorage,
    organisation_id: UUID,
    transaction_id: UUID,
    object_name: str,
    content: bytes,
    digest: str,
) -> bytes:
    """Create or recover a staged object and verify it matches the persisted hash."""
    try:
        stored = storage.download(object_name)
    except NotFound:
        try:
            storage.put_pdf(
                organisation_id,
                transaction_id,
                content,
                digest,
                object_name=object_name,
            )
            stored = content
        except PreconditionFailed:
            stored = storage.download(object_name)
    if hashlib.sha256(stored).hexdigest() != digest:
        raise HTTPException(status_code=409, detail="Stored object does not match the uploaded document.")
    return stored


@router.post("/transactions/{transaction_id}/documents/extract")
async def upload_and_extract(
    transaction_id: UUID,
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
    context: OrganisationContext = Depends(require_organisation_context),
    storage: GcsDocumentStorage = Depends(get_storage),
    extractor: GeminiDocumentExtractor = Depends(get_gemini_extractor),
) -> DocumentExtractionResponse:
    """Validate, persist privately, extract and persist a PDF for this tenant."""
    require_role(context, "owner", "finance_member")
    transaction = _transaction_or_404(context, transaction_id)
    filename = Path((file.filename or "").strip()).name
    if not filename or Path(filename).suffix.lower() != ".pdf":
        await file.close()
        raise HTTPException(status_code=415, detail="Only files with a .pdf extension are accepted.")
    if (file.content_type or "").split(";")[0].strip().lower() != "application/pdf":
        await file.close()
        raise HTTPException(status_code=415, detail="Expected application/pdf.")
    content = await _read_limited(file, settings.max_upload_size_bytes)
    try:
        page_count = await run_in_threadpool(
            validate_pdf_bytes,
            content,
            max_pages=settings.max_pages_per_pdf,
        )
    except PdfPageLimitError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PdfValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    admit_extraction(f"user:{context.user.id}", settings.extraction_requests_per_minute)

    digest = hashlib.sha256(content).hexdigest()
    existing = context.db.scalar(
        select(DocumentRecord).where(
            DocumentRecord.transaction_run_id == transaction_id,
            DocumentRecord.organisation_id == context.organisation.id,
            DocumentRecord.sha256_hash == digest,
        )
    )
    if existing is not None:
        extraction_record = context.db.scalar(
            select(ExtractedDocumentRecord).where(
                ExtractedDocumentRecord.document_id == existing.id,
                ExtractedDocumentRecord.organisation_id == context.organisation.id,
            )
        )
        if extraction_record is not None:
            context.db.add(
                _event(
                    context,
                    "document.upload.duplicate",
                    "document",
                    str(existing.id),
                    transaction_id=transaction_id,
                )
            )
            context.db.commit()
            return DocumentExtractionResponse.model_validate(extraction_record.payload)
        if not existing.storage_object_name:
            raise HTTPException(status_code=503, detail="Stored document is missing its object identifier.")
        doc_record = existing
        object_name = existing.storage_object_name
    else:
        existing_review = context.db.scalar(
            select(ReviewDecisionDBRecord.id).where(
                ReviewDecisionDBRecord.transaction_run_id == transaction_id,
                ReviewDecisionDBRecord.organisation_id == context.organisation.id,
            ).limit(1)
        )
        if existing_review is not None:
            raise HTTPException(
                status_code=409,
                detail="A transaction with recorded review decisions is immutable; start a new transaction for additional evidence.",
            )
        bucket = settings.gcs_bucket
        if not bucket:
            raise HTTPException(status_code=503, detail="PROOFLEDGER_GCS_BUCKET is not configured.")
        object_name = storage.make_object_name(context.organisation.id, transaction_id)
        doc_record = DocumentRecord(
            organisation_id=context.organisation.id,
            transaction_run_id=transaction_id,
            bundle_id=f"bundle_{uuid4().hex}",
            filename=filename,
            sha256_hash=digest,
            page_count=page_count,
            gcs_uri=f"gs://{bucket}/{object_name}",
            storage_bucket=bucket,
            storage_object_name=object_name,
            content_type="application/pdf",
            file_size_bytes=len(content),
            storage_status="pending",
        )
        context.db.add(doc_record)
        try:
            context.db.flush()
            context.db.commit()
        except IntegrityError:
            context.db.rollback()
            existing = context.db.scalar(
                select(DocumentRecord).where(
                    DocumentRecord.transaction_run_id == transaction_id,
                    DocumentRecord.organisation_id == context.organisation.id,
                    DocumentRecord.sha256_hash == digest,
                )
            )
            if existing is None:
                raise HTTPException(status_code=409, detail="Duplicate upload is being processed.") from None
            extraction_record = context.db.scalar(
                select(ExtractedDocumentRecord).where(
                    ExtractedDocumentRecord.document_id == existing.id,
                    ExtractedDocumentRecord.organisation_id == context.organisation.id,
                )
            )
            if extraction_record is None:
                raise HTTPException(status_code=409, detail="Duplicate upload is being processed.") from None
            return DocumentExtractionResponse.model_validate(extraction_record.payload)
        except SQLAlchemyError:
            context.db.rollback()
            raise

    try:
        stored_bytes = await run_in_threadpool(
            _ensure_pdf_object,
            storage,
            context.organisation.id,
            transaction_id,
            object_name,
            content,
            digest,
        )
    except GoogleAPIError as exc:
        doc_record.storage_status = "failed"
        context.db.add(
            _event(
                context,
                "document.upload.failed",
                "document",
                str(doc_record.id),
                transaction_id=transaction_id,
                metadata={"error_type": type(exc).__name__},
            )
        )
        context.db.commit()
        logger.error("GCS document upload failed (type=%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Secure document storage failed.") from None
    doc_record.storage_status = "stored"
    context.db.add(
        _event(
            context,
            "document.uploaded",
            "document",
            str(doc_record.id),
            transaction_id=transaction_id,
            metadata={
                "sha256": digest,
                "page_count": page_count,
                "file_size_bytes": len(content),
                "storage_object": object_name,
            },
        )
    )
    context.db.commit()

    try:
        try:
            result = await run_in_threadpool(
                extractor.extract_documents_from_pdf,
                stored_bytes,
                page_count=page_count,
            )
        finally:
            release_extraction()
        response = DocumentExtractionResponse(
            schema_version="2.0",
            filename=filename,
            page_count=page_count,
            model=result.model,
            document_count=len(result.documents),
            segmentation=result.segmentation,
            documents=result.documents,
            unassigned_pages=result.unassigned_pages,
            warnings=result.warnings,
        )
    except HTTPException:
        raise
    except (
        GeminiConfigurationError,
        GeminiAuthenticationError,
        GeminiModelError,
        GeminiRateLimitError,
        GeminiDocumentLimitError,
        GeminiResponseError,
        GeminiUpstreamError,
    ) as exc:
        context.db.add(
            _event(
                context,
                "extraction.failed",
                "document",
                str(doc_record.id),
                transaction_id=transaction_id,
                metadata={"error_type": type(exc).__name__},
            )
        )
        context.db.commit()
        raise _gemini_http_error(exc) from exc
    except Exception as exc:
        context.db.add(
            _event(
                context,
                "extraction.failed",
                "document",
                str(doc_record.id),
                transaction_id=transaction_id,
                metadata={"error_type": "unexpected"},
            )
        )
        context.db.commit()
        logger.error("Unexpected document extraction failure (type=%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Document extraction failed.") from None

    extraction_record = ExtractedDocumentRecord(
        organisation_id=context.organisation.id,
        transaction_run_id=transaction_id,
        document_id=doc_record.id,
        schema_version=response.schema_version,
        model=response.model,
        payload=response.model_dump(mode="json"),
    )
    context.db.add(extraction_record)
    context.db.add(
        _event(
            context,
            "extraction.completed",
            "document",
            str(doc_record.id),
            transaction_id=transaction_id,
            metadata={"model": response.model, "document_count": response.document_count},
        )
    )
    transaction.updated_at = utcnow()
    context.db.commit()
    return response


def _gemini_http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, GeminiConfigurationError):
        return HTTPException(status_code=503, detail="Gemini extraction is not configured.")
    if isinstance(exc, GeminiDocumentLimitError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, GeminiRateLimitError):
        return HTTPException(status_code=429, detail="Gemini rate limit reached. Retry later.")
    if isinstance(exc, GeminiUpstreamError):
        return HTTPException(status_code=exc.status_code, detail="Gemini extraction service failed.")
    return HTTPException(status_code=502, detail="Gemini extraction service failed.")


@router.post("/transactions/{transaction_id}/match")
def match_transaction(
    transaction_id: UUID,
    context: OrganisationContext = Depends(require_organisation_context),
) -> MatchingResponse:
    require_role(context, "owner", "finance_member")
    transaction = _transaction_or_404(context, transaction_id)
    bundles = context.db.scalars(
        select(ExtractedDocumentRecord)
        .where(
            ExtractedDocumentRecord.transaction_run_id == transaction_id,
            ExtractedDocumentRecord.organisation_id == context.organisation.id,
        )
        .order_by(ExtractedDocumentRecord.created_at)
    )
    extracted = [DocumentExtractionResponse.model_validate(item.payload) for item in bundles]
    if not extracted:
        raise HTTPException(status_code=409, detail="Upload and extract at least one PDF first.")
    try:
        matching = CrossDocumentMatcher().match_bundles(extracted)
    except NormalisationError as exc:
        context.db.add(
            _event(context, "matching.failed", "transaction", str(transaction_id),
                   transaction_id=transaction_id, metadata={"error_type": type(exc).__name__})
        )
        context.db.commit()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    fingerprint = compute_matching_state_fingerprint(matching)
    has_decisions = context.db.scalar(
        select(ReviewDecisionDBRecord.id).where(
            ReviewDecisionDBRecord.transaction_run_id == transaction_id,
            ReviewDecisionDBRecord.organisation_id == context.organisation.id,
        ).limit(1)
    )
    if has_decisions:
        if transaction.matching_state_fingerprint != fingerprint:
            raise HTTPException(
                status_code=409,
                detail="Matching cannot be replaced after human review decisions are recorded.",
            )
        return matching
    record = context.db.scalar(
        select(MatchingResultRecord).where(
            MatchingResultRecord.transaction_run_id == transaction_id,
            MatchingResultRecord.organisation_id == context.organisation.id,
        )
    )
    payload = matching.model_dump(mode="json")
    if record is None:
        record = MatchingResultRecord(
            organisation_id=context.organisation.id,
            transaction_run_id=transaction_id,
            matching_state_fingerprint=fingerprint,
            base_payload=payload,
            updated_payload=payload,
        )
        context.db.add(record)
    else:
        record.matching_state_fingerprint = fingerprint
        record.base_payload = payload
        record.updated_payload = payload
    transaction.matching_state_fingerprint = fingerprint
    transaction.updated_at = utcnow()
    context.db.add(
        _event(
            context,
            "matching.completed",
            "transaction",
            str(transaction_id),
            transaction_id=transaction_id,
            metadata={"matching_state_fingerprint": fingerprint},
        )
    )
    context.db.commit()
    return matching


@router.post("/transactions/{transaction_id}/reconcile")
def reconcile_transaction(
    transaction_id: UUID,
    context: OrganisationContext = Depends(require_organisation_context),
) -> dict:
    require_role(context, "owner", "finance_member")
    transaction = _transaction_or_404(context, transaction_id)
    matching_record = _load_matching(context, transaction_id)
    matching = MatchingResponse.model_validate(matching_record.updated_payload)
    try:
        graph = EvidenceGraphBuilder().build(matching)
        report = EvidenceReconciliationEngine().reconcile(graph)
    except (EvidenceGraphError, ReconciliationError) as exc:
        context.db.add(
            _event(
                context,
                "reconciliation.failed",
                "transaction",
                str(transaction_id),
                transaction_id=transaction_id,
                metadata={"error_type": type(exc).__name__},
            )
        )
        context.db.commit()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    existing = context.db.scalar(
        select(ReconciliationReportRecord).where(
            ReconciliationReportRecord.transaction_run_id == transaction_id,
            ReconciliationReportRecord.organisation_id == context.organisation.id,
        )
    )
    graph_payload = graph.model_dump(mode="json")
    report_payload = report.model_dump(mode="json")
    review_fingerprint = transaction.review_state_fingerprint or matching_record.matching_state_fingerprint
    if existing is None:
        existing = ReconciliationReportRecord(
            organisation_id=context.organisation.id,
            transaction_run_id=transaction_id,
            review_state_fingerprint=review_fingerprint,
            evidence_graph_payload=graph_payload,
            report_payload=report_payload,
        )
        context.db.add(existing)
    else:
        existing.review_state_fingerprint = review_fingerprint
        existing.evidence_graph_payload = graph_payload
        existing.report_payload = report_payload
    transaction.updated_at = utcnow()
    context.db.add(
        _event(
            context,
            "reconciliation.completed",
            "transaction",
            str(transaction_id),
            transaction_id=transaction_id,
            metadata={"review_state_fingerprint": review_fingerprint},
        )
    )
    context.db.commit()
    return {"evidence_graph": graph_payload, "reconciliation_report": report_payload}


@router.get("/transactions/{transaction_id}/review-queue")
def get_persistent_review_queue(
    transaction_id: UUID,
    context: OrganisationContext = Depends(require_organisation_context),
) -> dict:
    _transaction_or_404(context, transaction_id)
    matching_record = _load_matching(context, transaction_id)
    matching = MatchingResponse.model_validate(matching_record.base_payload)
    queue = EvidenceReviewService().build_review_queue(
        matching,
        _load_decisions(context, transaction_id),
    )
    return queue.model_dump(mode="json")


@router.post("/transactions/{transaction_id}/review-decisions")
def submit_persistent_review_decision(
    transaction_id: UUID,
    payload: ReviewActionRequest,
    context: OrganisationContext = Depends(require_organisation_context),
) -> ReviewDecisionResponse:
    require_role(context, "owner", "reviewer")
    transaction = _transaction_or_404(context, transaction_id)
    matching_record = _load_matching(context, transaction_id)
    matching = MatchingResponse.model_validate(matching_record.base_payload)
    reviewer = ReviewerContext(
        reviewer_id=str(context.user.id),
        display_name=context.user.display_name or context.user.email,
        role=context.role,
        identity_source="auth_context",
    )
    try:
        result = EvidenceReviewService().apply_decision(
            matching,
            payload.decision.model_copy(update={"reviewer": None}),
            _load_decisions(context, transaction_id),
            expected_state_fingerprint=payload.expected_state_fingerprint,
            expected_matching_fingerprint=payload.expected_matching_fingerprint,
            reviewer_context=reviewer,
        )
    except CandidateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (StaleReviewStateError, ReviewConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InvalidReviewHistoryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    applied = result.applied_decision
    context.db.add(
        ReviewDecisionDBRecord(
            organisation_id=context.organisation.id,
            transaction_run_id=transaction_id,
            decision_id=applied.decision_id,
            candidate_id=applied.candidate_id,
            action=applied.action.value,
            reviewer_user_id=context.user.id,
            matching_state_fingerprint=result.matching_state_fingerprint,
            prior_review_state_fingerprint=applied.prior_review_state_fingerprint or "",
            record_payload=applied.model_dump(mode="json"),
        )
    )
    matching_record.updated_payload = result.updated_matching.model_dump(mode="json")
    transaction.review_state_fingerprint = result.review_state_fingerprint
    transaction.updated_at = utcnow()
    report_record = context.db.scalar(
        select(ReconciliationReportRecord).where(
            ReconciliationReportRecord.transaction_run_id == transaction_id,
            ReconciliationReportRecord.organisation_id == context.organisation.id,
        )
    )
    graph_payload = result.evidence_graph.model_dump(mode="json")
    report_payload = result.reconciliation_report.model_dump(mode="json")
    if report_record is None:
        report_record = ReconciliationReportRecord(
            organisation_id=context.organisation.id,
            transaction_run_id=transaction_id,
            review_state_fingerprint=result.review_state_fingerprint,
            evidence_graph_payload=graph_payload,
            report_payload=report_payload,
        )
        context.db.add(report_record)
    else:
        report_record.review_state_fingerprint = result.review_state_fingerprint
        report_record.evidence_graph_payload = graph_payload
        report_record.report_payload = report_payload
    context.db.add(
        _event(
            context,
            "review.decision",
            "review_decision",
            applied.decision_id,
            transaction_id=transaction_id,
            metadata={
                "candidate_id": applied.candidate_id,
                "action": applied.action.value,
                "reviewer_user_id": str(context.user.id),
            },
        )
    )
    try:
        context.db.commit()
    except IntegrityError as exc:
        context.db.rollback()
        raise HTTPException(status_code=409, detail="This review decision was already recorded.") from exc
    return result


@router.get("/documents/{document_id}/signed-url")
def get_document_signed_url(
    document_id: UUID,
    context: OrganisationContext = Depends(require_organisation_context),
    storage: GcsDocumentStorage = Depends(get_storage),
    settings: Settings = Depends(get_settings),
) -> dict:
    document = context.db.scalar(
        select(DocumentRecord).where(
            DocumentRecord.id == document_id,
            DocumentRecord.organisation_id == context.organisation.id,
        )
    )
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    if not document.storage_object_name or document.storage_status != "stored":
        raise HTTPException(status_code=404, detail="Document has no stored object.")
    if document.storage_bucket != settings.gcs_bucket:
        raise HTTPException(status_code=503, detail="Stored document bucket is not configured.")
    url = storage.create_read_url(document.storage_object_name)
    context.db.add(
        _event(
            context,
            "document.access_url_issued",
            "document",
            str(document_id),
            transaction_id=document.transaction_run_id,
            metadata={"expires_in_seconds": settings.signed_url_ttl_seconds},
        )
    )
    context.db.commit()
    return {
        "url": url,
        "expires_in_seconds": settings.signed_url_ttl_seconds,
    }


__all__ = ["router"]
