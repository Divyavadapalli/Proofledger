"""Two-stage multi-document Gemini PDF extraction service."""

from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any, TypeVar

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.models.documents import (
    DocumentExtractionPayload,
    DocumentSegment,
    DocumentType,
    ExtractedDocument,
    PaymentEvidenceSource,
    RawDocumentSegment,
    RawPdfSegmentation,
)
from app.utils.pdf_utils import PdfSliceError, remap_slice_page, slice_pdf_pages

logger = logging.getLogger(__name__)

MODEL_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")
ModelT = TypeVar("ModelT", bound=BaseModel)

SEGMENTATION_SYSTEM_INSTRUCTION = (
    "You are a neutral document segmentation classifier for ProofLedger.\n"
    "Your ONLY task is to inspect every page of the attached PDF and identify the "
    "boundaries and types of all distinct logical business documents.\n"
    "Strict rules:\n"
    "1. Classify each logical document using the provided DocumentType enum "
    "(purchase_order, supplier_invoice, tax_invoice, delivery_challan, warehouse_receipt, "
    "delivery_challan_and_warehouse_receipt, payment_advice, bank_confirmation, "
    "buyer_email, supplier_email, debit_note, credit_note, quality_report, other, unknown).\n"
    "2. Report 1-indexed page_numbers for each logical document.\n"
    "3. Do NOT merge distinct business documents (such as a Purchase Order on page 1 and "
    "an Invoice on page 2) into a single segment.\n"
    "4. Keep a single document that lists multiple items or multiple payment advice entries "
    "(e.g., a Payment Advice Records page listing Payment A and Payment B) as ONE document segment.\n"
    "5. If two or more separate logical documents appear on the same page, set "
    "shares_page_with_other_documents=true on EVERY segment sharing that page and specify "
    "a clear region_hint (for example, 'top half of page 3' vs 'bottom half of page 3').\n"
    "6. Every page from 1 to the final page must be assigned to at least one segment. "
    "Never silently skip a page.\n"
    "7. Do not draw financial conclusions or invent missing document titles."
)

DOCUMENT_EXTRACTION_SYSTEM_INSTRUCTION = (
    "You are a neutral financial evidence extraction assistant for ProofLedger.\n"
    "Your sole responsibility is to transcribe explicitly stated facts from the attached "
    "PDF document slice into the requested JSON schema.\n"
    "Strict rules:\n"
    "1. Record evidence ONLY. Never determine whether an invoice is payable, whether "
    "delivery is accepted, whether payment has settled, or whether a deduction is valid.\n"
    "2. Extract ONLY information explicitly stated in the attached PDF slice. Use null "
    "for every unavailable field. Never invent, estimate, or infer missing values.\n"
    "3. Extract ALL line items into transaction.line_items and ALL payment entries into "
    "payments (never drop secondary line items or secondary payment records).\n"
    "4. Preserve uncertainty explicitly:\n"
    "   - Never treat payer-side payment advice (even with stated status 'Successful' or "
    "'Processed') as bank-confirmed payment. Set evidence_source='payer_payment_advice' "
    "and is_bank_confirmed=false when no independent supplier bank confirmation is present.\n"
    "   - Record handwritten, unsigned, or undated annotations (and contradictory counts, "
    "pending counts, damaged units, receipt disclaimers, or missing supporting reports) in "
    "uncertainties with accurate is_signed, is_dated, and is_binding flags.\n"
    "   - For provisional holds, preserve is_provisional=true and is_agreed_deduction=false "
    "when the source text states the hold is provisional and not an agreed deduction.\n"
    "5. Populate evidence.field_provenance with 1-indexed source_page (within the attached "
    "PDF slice) and short verbatim source_text for extracted scalar fields, and set "
    "source_page and source_text on every line item, delivery lot, payment record, "
    "provisional hold, and uncertainty note.\n"
    "6. List absent schema fields in evidence.missing_fields.\n"
    "7. Format unambiguous dates as YYYY-MM-DD; otherwise preserve the stated date text."
)


class GeminiServiceError(Exception):
    """Base error for Gemini document extraction failures."""


class GeminiConfigurationError(GeminiServiceError):
    """Raised when GEMINI_API_KEY or GEMINI_MODEL is missing or malformed."""


class GeminiAuthenticationError(GeminiServiceError):
    """Raised when Gemini rejects the configured API key."""


class GeminiModelError(GeminiServiceError):
    """Raised when the configured Gemini model is invalid or unavailable."""


class GeminiRateLimitError(GeminiServiceError):
    """Raised when Gemini returns a rate limit or quota error."""


class GeminiDocumentLimitError(GeminiServiceError):
    """Raised when detected logical documents exceed max_documents_per_pdf."""


class GeminiUpstreamError(GeminiServiceError):
    """Raised for general upstream Gemini API or transport errors."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class GeminiResponseError(GeminiServiceError):
    """Raised when Gemini returns an empty, invalid, or malformed response."""


@dataclass(frozen=True)
class MultiDocumentExtractionResult:
    """Internal result returned by the two-stage extraction orchestrator."""

    model: str
    segmentation: list[DocumentSegment]
    documents: list[ExtractedDocument]
    unassigned_pages: list[int]
    warnings: list[str]


def validate_and_normalize_segments(
    raw_segmentation: RawPdfSegmentation,
    *,
    page_count: int,
    max_documents: int,
) -> tuple[list[DocumentSegment], list[int], list[str]]:
    """Validate Stage 1 segmentation for ranges, duplicates, overlaps, and page coverage.

    Rules enforced:
    - Every page in each segment must be an integer within ``1..page_count`` with no
      duplicate page numbers inside a single segment.
    - Duplicate identical segments are rejected.
    - Overlapping page assignments are allowed ONLY when every segment assigned to that
      page sets ``shares_page_with_other_documents=True``; an explicit warning is emitted
      noting that full-page extraction with a region hint is not guaranteed to prevent
      cross-document contamination.
    - Any page in ``1..page_count`` not assigned by Stage 1 is recorded in
      ``unassigned_pages``, flagged in ``warnings``, and assigned a fallback ``unknown``
      single-page segment so no page is silently discarded.
    """
    warnings: list[str] = []
    normalized_raw: list[tuple[int, RawDocumentSegment]] = []
    seen_signatures: set[tuple[tuple[int, ...], DocumentType, str, str]] = set()
    page_assignments: dict[int, list[RawDocumentSegment]] = {}

    for idx, seg in enumerate(raw_segmentation.segments):
        if not seg.page_numbers:
            raise GeminiResponseError("Segmentation returned a segment with no page numbers.")

        if len(set(seg.page_numbers)) != len(seg.page_numbers):
            raise GeminiResponseError(
                "Segmentation returned duplicate page numbers within a single document segment."
            )

        for page_num in seg.page_numbers:
            if not isinstance(page_num, int) or page_num < 1 or page_num > page_count:
                raise GeminiResponseError(
                    f"Segmentation returned out-of-range page number {page_num} for a {page_count}-page PDF."
                )

        sorted_pages = sorted(seg.page_numbers)
        normalized_seg = seg.model_copy(update={"page_numbers": sorted_pages})

        signature = (
            tuple(sorted_pages),
            normalized_seg.document_type,
            (normalized_seg.title_or_heading or "").strip().lower(),
            (normalized_seg.region_hint or "").strip().lower(),
        )
        if signature in seen_signatures:
            raise GeminiResponseError(
                "Segmentation returned duplicate document segments with identical page and metadata."
            )
        seen_signatures.add(signature)

        for page_num in sorted_pages:
            page_assignments.setdefault(page_num, []).append(normalized_seg)

        normalized_raw.append((idx, normalized_seg))

    shared_pages: list[int] = []
    for page_num in sorted(page_assignments):
        assigned = page_assignments[page_num]
        if len(assigned) > 1:
            if not all(item.shares_page_with_other_documents for item in assigned):
                raise GeminiResponseError(
                    f"Segmentation assigned page {page_num} to multiple documents without "
                    "marking all overlapping segments with shares_page_with_other_documents=true."
                )
            shared_pages.append(page_num)

    if shared_pages:
        warnings.append(
            f"Page(s) {shared_pages} contain multiple documents sharing a page. "
            "Full-page extraction with a region_hint is not guaranteed to prevent "
            "cross-document contamination."
        )

    unassigned_pages = [
        page_num for page_num in range(1, page_count + 1) if page_num not in page_assignments
    ]
    if unassigned_pages:
        warnings.append(
            f"Segmentation left page(s) {unassigned_pages} unassigned; created fallback "
            "'unknown' single-page segment(s) so no page is silently discarded."
        )
        base_idx = len(normalized_raw)
        for offset, page_num in enumerate(unassigned_pages):
            fallback_seg = RawDocumentSegment(
                document_type=DocumentType.UNKNOWN,
                title_or_heading=None,
                page_numbers=[page_num],
                shares_page_with_other_documents=False,
                region_hint=None,
                confidence=0.0,
                boundary_reason=(
                    "Fallback segment created for unassigned page to avoid silently discarding content."
                ),
            )
            normalized_raw.append((base_idx + offset, fallback_seg))

    if not normalized_raw:
        raise GeminiResponseError("Segmentation returned no document segments.")

    if len(normalized_raw) > max_documents:
        raise GeminiDocumentLimitError(
            f"Detected {len(normalized_raw)} logical documents in the PDF, exceeding the "
            f"maximum allowed limit of {max_documents} documents."
        )

    normalized_raw.sort(key=lambda item: (item[1].page_numbers[0], item[0]))

    validated_segments = [
        DocumentSegment(
            document_id=f"doc_{position}",
            **seg.model_dump(),
        )
        for position, (_, seg) in enumerate(normalized_raw, start=1)
    ]

    return validated_segments, unassigned_pages, warnings


class GeminiDocumentExtractor:
    """Performs two-stage multi-document PDF segmentation and extraction using Gemini."""

    def __init__(
        self,
        settings: Settings,
        client: Any | None = None,
    ) -> None:
        self._settings = settings
        self._client = client

    def _validate_configuration(self) -> tuple[str, str]:
        """Validate and return (api_key, model_name) without logging secrets."""
        secret_key = self._settings.gemini_api_key
        api_key = secret_key.get_secret_value().strip() if secret_key is not None else ""
        if not api_key:
            raise GeminiConfigurationError(
                "Gemini API key is not configured. Set GEMINI_API_KEY in backend/.env."
            )

        model_name = (self._settings.gemini_model or "").strip()
        if not model_name or not MODEL_NAME_PATTERN.match(model_name):
            raise GeminiConfigurationError(
                "Gemini model configuration is missing or invalid. Set a valid GEMINI_MODEL."
            )

        return api_key, model_name

    def _get_client(self, api_key: str) -> Any:
        """Return an injected client or construct a Google Gen AI client."""
        if self._client is not None:
            return self._client
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=self._settings.gemini_timeout_ms),
        )

    def extract_documents_from_pdf(
        self,
        pdf_bytes: bytes,
        *,
        page_count: int,
    ) -> MultiDocumentExtractionResult:
        """Run Stage 1 segmentation and Stage 2 page-sliced extraction atomically."""
        api_key, model_name = self._validate_configuration()
        client = self._get_client(api_key)

        raw_segmentation = self._segment_pdf(
            client=client,
            model_name=model_name,
            pdf_bytes=pdf_bytes,
            page_count=page_count,
        )
        segments, unassigned_pages, pipeline_warnings = validate_and_normalize_segments(
            raw_segmentation,
            page_count=page_count,
            max_documents=self._settings.max_documents_per_pdf,
        )

        max_workers = max(1, min(len(segments), self._settings.gemini_max_concurrency))
        ordered_results: list[tuple[ExtractedDocument, list[str]] | None] = [None] * len(segments)

        if max_workers == 1 or len(segments) == 1:
            for idx, segment in enumerate(segments):
                ordered_results[idx] = self._extract_single_segment(
                    client=client,
                    model_name=model_name,
                    pdf_bytes=pdf_bytes,
                    segment=segment,
                )
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                future_to_idx = {
                    executor.submit(
                        self._extract_single_segment,
                        client,
                        model_name,
                        pdf_bytes,
                        segment,
                    ): idx
                    for idx, segment in enumerate(segments)
                }
                try:
                    for future in as_completed(future_to_idx):
                        idx = future_to_idx[future]
                        ordered_results[idx] = future.result()
                except Exception:
                    for pending in future_to_idx:
                        pending.cancel()
                    raise

        documents: list[ExtractedDocument] = []
        for entry in ordered_results:
            if entry is None:
                raise GeminiUpstreamError(
                    "One or more document extractions did not complete.",
                    status_code=502,
                )
            doc, extra_warnings = entry
            documents.append(doc)
            pipeline_warnings.extend(extra_warnings)

        return MultiDocumentExtractionResult(
            model=model_name,
            segmentation=segments,
            documents=documents,
            unassigned_pages=unassigned_pages,
            warnings=pipeline_warnings,
        )

    def _segment_pdf(
        self,
        *,
        client: Any,
        model_name: str,
        pdf_bytes: bytes,
        page_count: int,
    ) -> RawPdfSegmentation:
        """Stage 1: Identify logical document boundaries and types across all PDF pages."""
        pdf_part = types.Part.from_bytes(
            data=pdf_bytes,
            mime_type="application/pdf",
        )
        user_prompt = (
            f"The attached PDF has {page_count} page(s), numbered 1 through {page_count}. "
            "Identify every logical business document, its DocumentType, its 1-indexed "
            "page_numbers, and whether any page is shared by multiple documents. "
            "Account for every page from 1 to "
            f"{page_count} without omitting any page."
        )
        config = types.GenerateContentConfig(
            system_instruction=SEGMENTATION_SYSTEM_INSTRUCTION,
            temperature=0.0,
            response_mime_type="application/json",
            response_schema=RawPdfSegmentation,
        )

        response = self._call_generate_content_with_retry(
            client=client,
            model_name=model_name,
            contents=[pdf_part, user_prompt],
            config=config,
            stage="segmentation",
        )
        return self._parse_response(response, RawPdfSegmentation)

    def _extract_single_segment(
        self,
        client: Any,
        model_name: str,
        pdf_bytes: bytes,
        segment: DocumentSegment,
    ) -> tuple[ExtractedDocument, list[str]]:
        """Stage 2: Physically slice segment pages in memory and extract structured evidence."""
        try:
            slice_bytes = slice_pdf_pages(pdf_bytes, segment.page_numbers)
        except PdfSliceError as exc:
            raise GeminiResponseError(
                f"Unable to slice PDF pages for segment {segment.document_id}."
            ) from exc

        slice_part = types.Part.from_bytes(
            data=slice_bytes,
            mime_type="application/pdf",
        )
        slice_page_count = len(segment.page_numbers)
        prompt_parts = [
            f"Extract structured evidence for this {segment.document_type.value} document "
            f"({slice_page_count} page(s) in this attached PDF slice).",
            f"Report every source_page as the 1-indexed page number within THIS attached "
            f"slice (1 through {slice_page_count}).",
            "Use null for any field not explicitly present. Do not draw financial conclusions.",
        ]
        if segment.title_or_heading:
            prompt_parts.append(f"Expected document heading: {segment.title_or_heading}.")
        if segment.shares_page_with_other_documents:
            region_detail = (
                f" Focus strictly on region: {segment.region_hint}."
                if segment.region_hint
                else ""
            )
            prompt_parts.append(
                "IMPORTANT: This page contains multiple distinct documents. Extract ONLY "
                f"the {segment.document_type.value} document and ignore unrelated documents "
                f"on the same page.{region_detail}"
            )

        config = types.GenerateContentConfig(
            system_instruction=DOCUMENT_EXTRACTION_SYSTEM_INSTRUCTION,
            temperature=0.0,
            response_mime_type="application/json",
            response_schema=DocumentExtractionPayload,
        )

        response = self._call_generate_content_with_retry(
            client=client,
            model_name=model_name,
            contents=[slice_part, " ".join(prompt_parts)],
            config=config,
            stage=f"extraction:{segment.document_id}",
        )
        payload = self._parse_response(response, DocumentExtractionPayload)
        return self._finalize_extracted_document(payload=payload, segment=segment)

    def _finalize_extracted_document(
        self,
        *,
        payload: DocumentExtractionPayload,
        segment: DocumentSegment,
    ) -> tuple[ExtractedDocument, list[str]]:
        """Remap slice page provenance to original PDF pages and enforce evidence guards."""
        doc_warnings: list[str] = []
        pipeline_warnings: list[str] = []

        if segment.shares_page_with_other_documents:
            shared_msg = (
                f"Document {segment.document_id} shares page(s) {segment.page_numbers} with "
                "another document; full-page extraction with a region_hint is not guaranteed "
                "to prevent cross-document contamination."
            )
            doc_warnings.append(shared_msg)

        try:
            remapped_provenance = [
                item.model_copy(
                    update={"source_page": remap_slice_page(item.source_page, segment.page_numbers)}
                )
                for item in payload.evidence.field_provenance
            ]

            remapped_transaction = payload.transaction
            if remapped_transaction is not None:
                remapped_items = [
                    item.model_copy(
                        update={
                            "source_page": remap_slice_page(item.source_page, segment.page_numbers)
                        }
                    )
                    for item in remapped_transaction.line_items
                ]
                remapped_transaction = remapped_transaction.model_copy(
                    update={"line_items": remapped_items}
                )

            remapped_delivery = payload.delivery
            if remapped_delivery is not None:
                remapped_lots = [
                    lot.model_copy(
                        update={
                            "source_page": remap_slice_page(lot.source_page, segment.page_numbers)
                        }
                    )
                    for lot in remapped_delivery.lots
                ]
                remapped_delivery = remapped_delivery.model_copy(update={"lots": remapped_lots})

            remapped_payments = []
            for payment in payload.payments:
                remapped_page = remap_slice_page(payment.source_page, segment.page_numbers)
                updates: dict[str, Any] = {"source_page": remapped_page}

                # Deterministic guard: payer-side payment advice is never bank-confirmed.
                if (
                    payment.evidence_source == PaymentEvidenceSource.PAYER_PAYMENT_ADVICE
                    and payment.is_bank_confirmed is True
                ):
                    updates["is_bank_confirmed"] = False
                    guard_msg = (
                        f"Document {segment.document_id}: payer-side payment advice cannot be "
                        "marked bank-confirmed without independent supplier bank confirmation; "
                        "reset is_bank_confirmed to false."
                    )
                    doc_warnings.append(guard_msg)
                    pipeline_warnings.append(guard_msg)
                elif (
                    segment.document_type == DocumentType.PAYMENT_ADVICE
                    and payment.evidence_source == PaymentEvidenceSource.UNKNOWN
                    and payment.is_bank_confirmed is True
                ):
                    updates["is_bank_confirmed"] = False
                    guard_msg = (
                        f"Document {segment.document_id}: payment advice record lacked "
                        "independent bank confirmation evidence; reset is_bank_confirmed to false."
                    )
                    doc_warnings.append(guard_msg)
                    pipeline_warnings.append(guard_msg)

                remapped_payments.append(payment.model_copy(update=updates))

            remapped_communication = payload.communication
            if remapped_communication is not None:
                remapped_holds = [
                    hold.model_copy(
                        update={
                            "source_page": remap_slice_page(hold.source_page, segment.page_numbers)
                        }
                    )
                    for hold in remapped_communication.provisional_holds
                ]
                remapped_communication = remapped_communication.model_copy(
                    update={"provisional_holds": remapped_holds}
                )

            remapped_uncertainties = [
                note.model_copy(
                    update={"source_page": remap_slice_page(note.source_page, segment.page_numbers)}
                )
                for note in payload.uncertainties
            ]
        except ValueError as exc:
            logger.warning(
                "Gemini returned out-of-range source_page for %s",
                segment.document_id,
            )
            raise GeminiResponseError(
                f"Gemini returned an invalid source_page for document {segment.document_id}."
            ) from exc

        metadata = payload.document_metadata
        if metadata.document_type == DocumentType.UNKNOWN and segment.document_type != DocumentType.UNKNOWN:
            metadata = metadata.model_copy(update={"document_type": segment.document_type})

        remapped_evidence = payload.evidence.model_copy(
            update={
                "source_pages": list(segment.page_numbers),
                "field_provenance": remapped_provenance,
            }
        )

        extracted = ExtractedDocument(
            document_id=segment.document_id,
            page_numbers=list(segment.page_numbers),
            shares_page_with_other_documents=segment.shares_page_with_other_documents,
            region_hint=segment.region_hint,
            extraction_warnings=doc_warnings,
            document_metadata=metadata,
            parties=payload.parties,
            commercial_terms=payload.commercial_terms,
            transaction=remapped_transaction,
            delivery=remapped_delivery,
            payments=remapped_payments,
            communication=remapped_communication,
            uncertainties=remapped_uncertainties,
            evidence=remapped_evidence,
        )
        return extracted, pipeline_warnings

    def _call_generate_content_with_retry(
        self,
        *,
        client: Any,
        model_name: str,
        contents: list[Any],
        config: types.GenerateContentConfig,
        stage: str,
    ) -> Any:
        """Call Gemini generate_content, retrying transient 503 errors at most once."""
        max_attempts = 2
        for attempt in range(1, max_attempts + 1):
            try:
                return client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
            except errors.APIError as exc:
                code = getattr(exc, "code", None)
                status = str(getattr(exc, "status", "") or "").upper()
                is_transient_503 = code == 503 or status == "UNAVAILABLE"
                if is_transient_503 and attempt < max_attempts:
                    logger.warning(
                        "Transient Gemini 503 during %s (attempt %d/%d); retrying once.",
                        stage,
                        attempt,
                        max_attempts,
                    )
                    if self._settings.gemini_retry_delay_seconds > 0:
                        time.sleep(self._settings.gemini_retry_delay_seconds)
                    continue
                self._handle_api_error(exc, stage=stage)
            except Exception as exc:
                logger.error(
                    "Unexpected error calling Gemini API during %s: %s",
                    stage,
                    type(exc).__name__,
                )
                raise GeminiUpstreamError(
                    "Failed to communicate with the Gemini API.",
                    status_code=502,
                ) from exc

        raise GeminiUpstreamError(
            "Gemini API request failed due to an upstream service error.",
            status_code=503,
        )

    def _handle_api_error(self, exc: errors.APIError, *, stage: str) -> None:
        """Translate google-genai APIError into safe, specific domain exceptions."""
        code = getattr(exc, "code", None)
        status = str(getattr(exc, "status", "") or "").upper()
        message_lower = str(getattr(exc, "message", "") or "").lower()

        logger.warning(
            "Gemini API error encountered during %s (code=%s, status=%s)",
            stage,
            code,
            status or "UNKNOWN",
        )

        if (
            code in (401, 403)
            or status in ("UNAUTHENTICATED", "PERMISSION_DENIED")
            or "api key" in message_lower
            or "api_key_invalid" in message_lower
        ):
            raise GeminiAuthenticationError(
                "Gemini API authentication failed. Verify GEMINI_API_KEY configuration."
            ) from exc

        if code == 429 or status == "RESOURCE_EXHAUSTED":
            raise GeminiRateLimitError(
                "Gemini API rate limit exceeded. Please try again later."
            ) from exc

        if (
            code == 404
            or status == "NOT_FOUND"
            or (code == 400 and "model" in message_lower)
        ):
            raise GeminiModelError(
                "Configured Gemini model is invalid or unavailable. Verify GEMINI_MODEL."
            ) from exc

        upstream_status = 503 if code == 503 else 502
        raise GeminiUpstreamError(
            "Gemini API request failed due to an upstream service error.",
            status_code=upstream_status,
        ) from exc

    def _parse_response(self, response: Any, schema: type[ModelT]) -> ModelT:
        """Validate Gemini's structured JSON output against the expected Pydantic schema."""
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, schema):
            return parsed

        if isinstance(parsed, dict):
            try:
                return schema.model_validate(parsed)
            except ValidationError as exc:
                logger.warning(
                    "Gemini parsed payload failed %s validation.",
                    schema.__name__,
                )
                raise GeminiResponseError(
                    "Gemini returned a response that did not match the extraction schema."
                ) from exc

        raw_text = getattr(response, "text", None)
        if not isinstance(raw_text, str) or not raw_text.strip():
            logger.warning("Gemini returned an empty %s response.", schema.__name__)
            raise GeminiResponseError("Gemini returned an empty response.")

        try:
            return schema.model_validate_json(raw_text)
        except (ValidationError, ValueError) as exc:
            logger.warning(
                "Gemini text payload failed %s JSON/schema validation.",
                schema.__name__,
            )
            raise GeminiResponseError(
                "Gemini returned malformed JSON that could not be validated."
            ) from exc
