"""Document extraction API endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.api.legacy_mode import allow_stateless_workflow
from app.api.limits import admit_extraction, release_extraction
from app.models.documents import DocumentExtractionResponse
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
from app.utils.pdf_utils import PdfPageLimitError, PdfValidationError, validate_pdf_bytes

router = APIRouter(
    prefix="/documents",
    tags=["Documents"],
    dependencies=[Depends(allow_stateless_workflow)],
)

ALLOWED_MIME_TYPES = {"application/pdf"}
READ_CHUNK_SIZE = 1024 * 1024  # 1 MB


def get_gemini_extractor(
    settings: Settings = Depends(get_settings),
) -> GeminiDocumentExtractor:
    """Dependency provider for GeminiDocumentExtractor."""
    return GeminiDocumentExtractor(settings=settings)


async def _read_upload_with_limit(upload: UploadFile, max_bytes: int) -> bytes:
    """Read UploadFile into memory while enforcing a strict maximum byte limit."""
    buffer = bytearray()
    try:
        while True:
            chunk = await upload.read(READ_CHUNK_SIZE)
            if not chunk:
                break
            buffer.extend(chunk)
            if len(buffer) > max_bytes:
                max_mb = max_bytes / (1024 * 1024)
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"Uploaded file exceeds the maximum allowed size of {max_mb:g} MB.",
                )
    finally:
        await upload.close()

    return bytes(buffer)


@router.post(
    "/extract",
    response_model=DocumentExtractionResponse,
    summary="Extract structured financial evidence for one or more documents in a PDF",
    description=(
        "Uploads a PDF document (up to 15 MB), validates its extension, MIME type, "
        "PDF signature, page limits, and structure in memory without permanent storage, "
        "detects logical document boundaries, slices pages per document in memory, and "
        "extracts structured evidence with original source-page provenance using Gemini "
        "without drawing financial conclusions. Uses atomic failure semantics."
    ),
)
async def extract_document(
    file: UploadFile = File(..., description="PDF document to extract (max 15 MB)."),
    settings: Settings = Depends(get_settings),
    extractor: GeminiDocumentExtractor = Depends(get_gemini_extractor),
    request: Request = None,
) -> DocumentExtractionResponse:
    """Validate an uploaded PDF and return multi-document structured extraction output."""
    raw_filename = (file.filename or "").strip()
    safe_filename = Path(raw_filename).name if raw_filename else ""

    if not safe_filename or Path(safe_filename).suffix.lower() != ".pdf":
        await file.close()
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported file type. Only files with a .pdf extension are accepted.",
        )

    mime_type = (file.content_type or "").split(";")[0].strip().lower()
    if mime_type not in ALLOWED_MIME_TYPES:
        await file.close()
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported media type. Expected 'application/pdf'.",
        )

    pdf_bytes = await _read_upload_with_limit(file, settings.max_upload_size_bytes)

    try:
        page_count = await run_in_threadpool(
            validate_pdf_bytes,
            pdf_bytes,
            max_pages=settings.max_pages_per_pdf,
        )
    except PdfPageLimitError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc
    except PdfValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    client_host = request.client.host if request is not None and request.client else "unknown-client"
    admit_extraction(
        f"ip:{id(request.app) if request is not None else 'app'}:{client_host}",
        settings.extraction_requests_per_minute,
    )
    try:
        try:
            result = await run_in_threadpool(
                extractor.extract_documents_from_pdf,
                pdf_bytes,
                page_count=page_count,
            )
        finally:
            release_extraction()
    except GeminiConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except GeminiDocumentLimitError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc
    except GeminiAuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except GeminiModelError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except GeminiRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc
    except GeminiResponseError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except GeminiUpstreamError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc),
        ) from exc

    return DocumentExtractionResponse(
        schema_version="2.0",
        filename=safe_filename,
        page_count=page_count,
        model=result.model,
        document_count=len(result.documents),
        segmentation=result.segmentation,
        documents=result.documents,
        unassigned_pages=result.unassigned_pages,
        warnings=result.warnings,
    )
