"""Offline automated tests for multi-document POST /documents/extract.

All Gemini interactions are mocked; no real API calls are performed here.
"""

from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from google.genai import errors
from pypdf import PdfReader, PdfWriter

from app.api.documents import get_gemini_extractor
from app.config import Settings
from app.main import create_app
from app.models.documents import (
    CommercialTerms,
    CommunicationDetails,
    CommunicationDirection,
    DeliveryLot,
    DeliveryReceiptDetails,
    DocumentEvidence,
    DocumentExtractionPayload,
    DocumentMetadata,
    DocumentType,
    FieldProvenance,
    LineItem,
    PartyDetails,
    PaymentEvidenceSource,
    PaymentRecord,
    ProvisionalHold,
    RawDocumentSegment,
    RawPdfSegmentation,
    TransactionDetails,
    UncertaintyCategory,
    UncertaintyNote,
)
from app.services.gemini_service import (
    GeminiDocumentExtractor,
    GeminiDocumentLimitError,
    GeminiResponseError,
    validate_and_normalize_segments,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC_CASE_2_PDF = REPO_ROOT / "tests" / "fixtures" / "synthetic_transaction_case_2.pdf"


def _make_valid_pdf_bytes(num_pages: int = 1) -> bytes:
    """Create a valid PDF document in memory using pypdf."""
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_encrypted_pdf_bytes() -> bytes:
    """Create an encrypted PDF document in memory."""
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.encrypt("secret-password")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_zero_page_pdf_bytes() -> bytes:
    """Create a syntactically valid PDF with zero pages."""
    writer = PdfWriter()
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _case_2_segmentation() -> RawPdfSegmentation:
    """Mock Stage 1 segmentation for the 5-page synthetic_transaction_case_2.pdf fixture."""
    return RawPdfSegmentation(
        segments=[
            RawDocumentSegment(
                document_type=DocumentType.PURCHASE_ORDER,
                title_or_heading="PURCHASE ORDER",
                page_numbers=[1],
                confidence=0.99,
                boundary_reason="Standalone purchase order MAS/PO/26-1187 on page 1.",
            ),
            RawDocumentSegment(
                document_type=DocumentType.SUPPLIER_INVOICE,
                title_or_heading="SUPPLIER INVOICE",
                page_numbers=[2],
                confidence=0.99,
                boundary_reason="Standalone supplier invoice DFC/INV/26-204 on page 2.",
            ),
            RawDocumentSegment(
                document_type=DocumentType.DELIVERY_CHALLAN_AND_WAREHOUSE_RECEIPT,
                title_or_heading="DELIVERY CHALLAN AND WAREHOUSE RECEIPT",
                page_numbers=[3],
                confidence=0.98,
                boundary_reason="Combined delivery challan and warehouse receipt DFC/DC/26-091 on page 3.",
            ),
            RawDocumentSegment(
                document_type=DocumentType.PAYMENT_ADVICE,
                title_or_heading="PAYMENT ADVICE RECORDS",
                page_numbers=[4],
                confidence=0.99,
                boundary_reason="Payer-side payment advice records on page 4.",
            ),
            RawDocumentSegment(
                document_type=DocumentType.BUYER_EMAIL,
                title_or_heading="BUYER ACCOUNTS EMAIL",
                page_numbers=[5],
                confidence=0.99,
                boundary_reason="Buyer accounts payable email dated 16 December 2026 on page 5.",
            ),
        ]
    )


def _case_2_stage2_payloads_by_marker() -> dict[str, DocumentExtractionPayload]:
    """Mock Stage 2 payloads keyed by unique text appearing on each sliced page.

    All payloads deliberately report local slice page ``1`` so tests verify
    deterministic remapping back to original PDF pages 1..5.
    """
    return {
        "PURCHASE ORDER": DocumentExtractionPayload(
            document_metadata=DocumentMetadata(
                document_type=DocumentType.PURCHASE_ORDER,
                document_type_label="PURCHASE ORDER",
                document_reference="MAS/PO/26-1187",
                document_date="2026-12-02",
                purchase_order_references=["MAS/PO/26-1187"],
            ),
            parties=PartyDetails(
                buyer_name="Meridian Auto Systems Private Limited",
                supplier_name="Deccan Fasteners and Components",
            ),
            commercial_terms=CommercialTerms(
                delivery_due_date="2026-12-08",
                split_delivery_rule="Split deliveries require written approval.",
                payment_terms="Payment within 30 days after correct invoice and accepted delivery.",
            ),
            transaction=TransactionDetails(
                line_items=[
                    LineItem(
                        item_description="Grade 8.8 hexagonal steel fasteners",
                        quantity=2000.0,
                        unit="units",
                        unit_price=75.0,
                        line_total=150000.0,
                        source_page=1,
                        source_text="Grade 8.8 hexagonal steel fasteners | 2,000 units | INR 75 each | INR 150,000",
                    )
                ],
                subtotal=150000.0,
                tax_amount=None,
                tax_note="before GST",
                total_amount=150000.0,
                currency="INR",
            ),
            evidence=DocumentEvidence(
                source_pages=[1],
                field_provenance=[
                    FieldProvenance(
                        field_path="document_metadata.document_reference",
                        source_page=1,
                        source_text="PO Number MAS/PO/26-1187",
                        confidence=1.0,
                    )
                ],
                confidence=0.99,
                missing_fields=["parties.buyer_address", "parties.supplier_address", "transaction.tax_amount"],
            ),
        ),
        "SUPPLIER INVOICE": DocumentExtractionPayload(
            document_metadata=DocumentMetadata(
                document_type=DocumentType.SUPPLIER_INVOICE,
                document_type_label="SUPPLIER INVOICE",
                document_reference="DFC/INV/26-204",
                document_date="2026-12-09",
                purchase_order_references=["MAS/PO/26-1187"],
                invoice_references=["DFC/INV/26-204"],
                document_disclaimers=[
                    "GST excluded. Synthetic test artefact, not a valid tax invoice."
                ],
            ),
            parties=PartyDetails(
                buyer_name="Meridian Auto Systems Private Limited",
                supplier_name="Deccan Fasteners and Components",
            ),
            transaction=TransactionDetails(
                line_items=[
                    LineItem(
                        item_description="Grade 8.8 hexagonal steel fasteners",
                        quantity=2000.0,
                        unit="units",
                        unit_price=75.0,
                        line_total=150000.0,
                        source_page=1,
                        source_text="Grade 8.8 hexagonal steel fasteners | 2,000 units | INR 75 | INR 150,000",
                    )
                ],
                subtotal=150000.0,
                tax_amount=None,
                tax_note="GST excluded",
                total_amount=150000.0,
                currency="INR",
            ),
            uncertainties=[
                UncertaintyNote(
                    category=UncertaintyCategory.NON_TAX_DOCUMENT_DISCLAIMER,
                    description="Synthetic test artefact, not a valid tax invoice; GST excluded.",
                    is_binding=False,
                    source_page=1,
                    source_text="Notice: GST excluded. Synthetic test artefact, not a valid tax invoice.",
                )
            ],
            evidence=DocumentEvidence(
                source_pages=[1],
                field_provenance=[
                    FieldProvenance(
                        field_path="document_metadata.document_reference",
                        source_page=1,
                        source_text="Invoice Reference DFC/INV/26-204",
                        confidence=1.0,
                    )
                ],
                confidence=0.99,
                missing_fields=["parties.buyer_address", "parties.supplier_address", "transaction.tax_amount"],
            ),
        ),
        "DELIVERY CHALLAN": DocumentExtractionPayload(
            document_metadata=DocumentMetadata(
                document_type=DocumentType.DELIVERY_CHALLAN_AND_WAREHOUSE_RECEIPT,
                document_type_label="DELIVERY CHALLAN AND WAREHOUSE RECEIPT",
                document_reference="DFC/DC/26-091",
                document_date="2026-12-07",
                purchase_order_references=["MAS/PO/26-1187"],
                challan_references=["DFC/DC/26-091"],
            ),
            parties=PartyDetails(
                buyer_name="Meridian Auto Systems Private Limited",
                supplier_name="Deccan Fasteners and Components",
            ),
            delivery=DeliveryReceiptDetails(
                challan_reference="DFC/DC/26-091",
                dispatch_date="2026-12-07",
                receipt_date="2026-12-08",
                dispatched_quantity=2000.0,
                physically_received_quantity=1850.0,
                damaged_quantity=20.0,
                lots=[
                    DeliveryLot(
                        lot_name="Lot A",
                        dispatched_quantity=1200.0,
                        received_quantity=1200.0,
                        status_note="Counted at 1,200 units",
                        source_page=1,
                        source_text="Lot A 1,200 units Counted at 1,200 units",
                    ),
                    DeliveryLot(
                        lot_name="Lot B",
                        dispatched_quantity=800.0,
                        received_quantity=None,
                        status_note="Count pending due to damaged packaging",
                        source_page=1,
                        source_text="Lot B 800 units Count pending due to damaged packaging",
                    ),
                ],
                acceptance_scope_clause=(
                    "Signature confirms package receipt only, not final quantity or quality acceptance."
                ),
                missing_supporting_documents=["quality report", "signed shortage claim"],
            ),
            uncertainties=[
                UncertaintyNote(
                    category=UncertaintyCategory.HANDWRITTEN_ANNOTATION,
                    description="Unsigned and undated handwritten annotation states final count 1,780.",
                    stated_value="1780",
                    is_signed=False,
                    is_dated=False,
                    is_binding=False,
                    source_page=1,
                    source_text="Unsigned and undated handwritten annotation: final count 1,780.",
                ),
                UncertaintyNote(
                    category=UncertaintyCategory.RECEIPT_SCOPE_DISCLAIMER,
                    description="Signature confirms package receipt only, not final quantity or quality acceptance.",
                    is_binding=False,
                    source_page=1,
                    source_text="Signature confirms package receipt only, not final quantity or quality acceptance.",
                ),
            ],
            evidence=DocumentEvidence(
                source_pages=[1],
                field_provenance=[
                    FieldProvenance(
                        field_path="delivery.physically_received_quantity",
                        source_page=1,
                        source_text="On 8 December 2026, warehouse recorded 1,850 physically received.",
                        confidence=0.98,
                    )
                ],
                confidence=0.98,
                missing_fields=["parties.buyer_address", "parties.supplier_address"],
            ),
        ),
        "PAYMENT ADVICE RECORDS": DocumentExtractionPayload(
            document_metadata=DocumentMetadata(
                document_type=DocumentType.PAYMENT_ADVICE,
                document_type_label="PAYMENT ADVICE RECORDS",
                purchase_order_references=["MAS/PO/26-1187"],
                invoice_references=["DFC/INV/26-204"],
                document_disclaimers=[
                    "Both records above are payer-side advice records. No supplier bank confirmation is attached or available."
                ],
            ),
            parties=PartyDetails(
                buyer_name="Meridian Auto Systems Private Limited",
                supplier_name="Deccan Fasteners and Components",
            ),
            payments=[
                PaymentRecord(
                    payment_label="Payment A",
                    payment_reference="MAS-UTR-261210-441",
                    payment_date="2026-12-10",
                    payment_amount=60000.0,
                    currency="INR",
                    stated_status="Successful",
                    evidence_source=PaymentEvidenceSource.PAYER_PAYMENT_ADVICE,
                    is_bank_confirmed=False,
                    confirmation_note="Payer-side advice record only; no supplier bank confirmation.",
                    source_page=1,
                    source_text="Payment A: MAS-UTR-261210-441, dated 10 December 2026, amount INR 60,000, status Successful.",
                ),
                PaymentRecord(
                    payment_label="Payment B",
                    payment_reference="MAS-UTR-261215-908",
                    payment_date="2026-12-15",
                    payment_amount=50000.0,
                    currency="INR",
                    stated_status="Processed",
                    evidence_source=PaymentEvidenceSource.PAYER_PAYMENT_ADVICE,
                    is_bank_confirmed=False,
                    confirmation_note="Payer-side advice record only; no supplier bank confirmation.",
                    source_page=1,
                    source_text="Payment B: MAS-UTR-261215-908, dated 15 December 2026, amount INR 50,000, status Processed.",
                ),
            ],
            uncertainties=[
                UncertaintyNote(
                    category=UncertaintyCategory.UNCONFIRMED_PAYMENT,
                    description="Both payment records are payer-side advice records without supplier bank confirmation.",
                    is_binding=False,
                    source_page=1,
                    source_text="Both records above are payer-side advice records. No supplier bank confirmation is attached or available.",
                )
            ],
            evidence=DocumentEvidence(
                source_pages=[1],
                field_provenance=[
                    FieldProvenance(
                        field_path="payments[0].payment_reference",
                        source_page=1,
                        source_text="MAS-UTR-261210-441",
                        confidence=1.0,
                    ),
                    FieldProvenance(
                        field_path="payments[1].payment_reference",
                        source_page=1,
                        source_text="MAS-UTR-261215-908",
                        confidence=1.0,
                    ),
                ],
                confidence=0.99,
                missing_fields=["document_metadata.document_reference", "document_metadata.document_date"],
            ),
        ),
        "BUYER ACCOUNTS EMAIL": DocumentExtractionPayload(
            document_metadata=DocumentMetadata(
                document_type=DocumentType.BUYER_EMAIL,
                document_type_label="BUYER ACCOUNTS EMAIL",
                document_date="2026-12-16",
                purchase_order_references=["MAS/PO/26-1187"],
                invoice_references=["DFC/INV/26-204"],
                challan_references=["DFC/DC/26-091"],
            ),
            parties=PartyDetails(
                buyer_name="Meridian Auto Systems Private Limited",
                supplier_name="Deccan Fasteners and Components",
                sender_email="accounts.payable@meridian-auto.example",
                recipient_email="accounts@deccan-fasteners.example",
            ),
            communication=CommunicationDetails(
                direction=CommunicationDirection.BUYER_TO_SUPPLIER,
                sender_email="accounts.payable@meridian-auto.example",
                recipient_email="accounts@deccan-fasteners.example",
                sent_date="2026-12-16",
                subject="Provisional INR 12,000 Hold - PO MAS/PO/26-1187 / Invoice DFC/INV/26-204 / Challan DFC/DC/26-091",
                stated_facts=[
                    "Warehouse receipt record shows 1,850 units physically received vs unsigned undated handwritten 1,780.",
                    "No signed final count, quality report, debit note, or approved deduction calculation on file.",
                ],
                provisional_holds=[
                    ProvisionalHold(
                        amount=12000.0,
                        currency="INR",
                        reason="Shortage and damage pending resolution",
                        is_provisional=True,
                        is_agreed_deduction=False,
                        missing_supporting_documents=[
                            "signed final count",
                            "quality report",
                            "debit note",
                            "approved deduction calculation",
                        ],
                        source_page=1,
                        source_text="this INR 12,000 hold is provisional and is not an agreed deduction.",
                    )
                ],
            ),
            uncertainties=[
                UncertaintyNote(
                    category=UncertaintyCategory.PROVISIONAL_HOLD,
                    description="INR 12,000 hold is explicitly provisional and not an agreed deduction.",
                    stated_value="12000",
                    is_binding=False,
                    source_page=1,
                    source_text="Please note explicitly that this INR 12,000 hold is provisional and is not an agreed deduction.",
                )
            ],
            evidence=DocumentEvidence(
                source_pages=[1],
                field_provenance=[
                    FieldProvenance(
                        field_path="communication.sender_email",
                        source_page=1,
                        source_text="From accounts.payable@meridian-auto.example",
                        confidence=1.0,
                    )
                ],
                confidence=0.99,
                missing_fields=["document_metadata.document_reference"],
            ),
        ),
    }


def _build_test_app(
    *,
    settings: Settings | None = None,
    mock_client: MagicMock | None = None,
) -> TestClient:
    """Create a TestClient with isolated settings and optional mocked GenAI client."""
    test_settings = settings or Settings(
        _env_file=None,
        gemini_api_key="test-fake-api-key-never-real",
        gemini_model="gemini-3.5-flash",
        gemini_retry_delay_seconds=0.0,
    )
    app = create_app(test_settings)
    if mock_client is not None:
        app.dependency_overrides[get_gemini_extractor] = lambda: GeminiDocumentExtractor(
            settings=test_settings,
            client=mock_client,
        )
    return TestClient(app)


# ---------------------------------------------------------------------------
# Upload & PDF Validation Tests
# ---------------------------------------------------------------------------


def test_reject_unsupported_extension() -> None:
    """Non-.pdf file extensions should be rejected with 415."""
    client = _build_test_app()
    response = client.post(
        "/documents/extract",
        files={"file": ("invoice.txt", b"hello world", "application/pdf")},
    )
    assert response.status_code == 415
    assert ".pdf" in response.json()["detail"].lower()


def test_reject_unsupported_mime_type() -> None:
    """Files with non-PDF MIME types should be rejected with 415."""
    client = _build_test_app()
    response = client.post(
        "/documents/extract",
        files={"file": ("invoice.pdf", _make_valid_pdf_bytes(), "text/plain")},
    )
    assert response.status_code == 415
    assert "application/pdf" in response.json()["detail"]


def test_reject_empty_pdf_upload() -> None:
    """Zero-byte PDF uploads should be rejected with 400."""
    client = _build_test_app()
    response = client.post(
        "/documents/extract",
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()


def test_reject_invalid_pdf_signature() -> None:
    """Files lacking the %PDF- magic header should be rejected with 400."""
    client = _build_test_app()
    response = client.post(
        "/documents/extract",
        files={"file": ("spoofed.pdf", b"NOT_A_PDF_CONTENT", "application/pdf")},
    )
    assert response.status_code == 400
    assert "signature" in response.json()["detail"].lower()


def test_reject_malformed_pdf_structure() -> None:
    """Files with %PDF- header but corrupted structure should be rejected with 400."""
    client = _build_test_app()
    response = client.post(
        "/documents/extract",
        files={"file": ("corrupt.pdf", b"%PDF-1.7\nthis is corrupted garbage", "application/pdf")},
    )
    assert response.status_code == 400
    assert "pdf" in response.json()["detail"].lower()


def test_reject_zero_page_pdf() -> None:
    """PDFs containing zero pages should be rejected with 400."""
    client = _build_test_app()
    response = client.post(
        "/documents/extract",
        files={"file": ("nopages.pdf", _make_zero_page_pdf_bytes(), "application/pdf")},
    )
    assert response.status_code == 400
    assert "no pages" in response.json()["detail"].lower()


def test_reject_encrypted_pdf() -> None:
    """Encrypted PDFs should be rejected with 400."""
    client = _build_test_app()
    response = client.post(
        "/documents/extract",
        files={"file": ("locked.pdf", _make_encrypted_pdf_bytes(), "application/pdf")},
    )
    assert response.status_code == 400
    assert "encrypted" in response.json()["detail"].lower()


def test_reject_oversized_pdf() -> None:
    """Uploads exceeding the configured byte size limit should be rejected with 413."""
    small_limit_settings = Settings(
        _env_file=None,
        max_upload_size_bytes=512,
        gemini_api_key="test-fake-api-key",
        gemini_model="gemini-3.5-flash",
    )
    client = _build_test_app(settings=small_limit_settings)
    oversized_bytes = _make_valid_pdf_bytes(num_pages=2)
    assert len(oversized_bytes) > 512

    response = client.post(
        "/documents/extract",
        files={"file": ("large.pdf", oversized_bytes, "application/pdf")},
    )
    assert response.status_code == 413
    assert "exceeds" in response.json()["detail"].lower()


def test_reject_pdf_exceeding_max_pages_limit() -> None:
    """PDFs exceeding max_pages_per_pdf should be rejected with 422."""
    settings = Settings(
        _env_file=None,
        max_pages_per_pdf=3,
        gemini_api_key="test-fake-api-key",
        gemini_model="gemini-3.5-flash",
    )
    client = _build_test_app(settings=settings)
    response = client.post(
        "/documents/extract",
        files={
            "file": (
                "synthetic_transaction_case_2.pdf",
                SYNTHETIC_CASE_2_PDF.read_bytes(),
                "application/pdf",
            )
        },
    )
    assert response.status_code == 422
    assert "3 pages" in response.json()["detail"]


def test_missing_file_field_returns_422() -> None:
    """Requests without the required multipart file field should return 422."""
    client = _build_test_app()
    response = client.post("/documents/extract")
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Segmentation Validation Unit Tests
# ---------------------------------------------------------------------------


def test_segmentation_rejects_unmarked_overlapping_pages() -> None:
    """Overlapping page assignments without shares_page_with_other_documents=True must fail."""
    raw = RawPdfSegmentation(
        segments=[
            RawDocumentSegment(
                document_type=DocumentType.PURCHASE_ORDER,
                page_numbers=[1, 2],
                shares_page_with_other_documents=False,
            ),
            RawDocumentSegment(
                document_type=DocumentType.SUPPLIER_INVOICE,
                page_numbers=[2],
                shares_page_with_other_documents=False,
            ),
        ]
    )
    with pytest.raises(GeminiResponseError, match="shares_page_with_other_documents=true"):
        validate_and_normalize_segments(raw, page_count=2, max_documents=10)


def test_segmentation_allows_explicit_shared_page_with_contamination_warning() -> None:
    """Explicitly shared pages are allowed, preserve region_hint, and emit a contamination warning."""
    raw = RawPdfSegmentation(
        segments=[
            RawDocumentSegment(
                document_type=DocumentType.DELIVERY_CHALLAN,
                title_or_heading="DELIVERY CHALLAN",
                page_numbers=[1],
                shares_page_with_other_documents=True,
                region_hint="top half of page 1",
            ),
            RawDocumentSegment(
                document_type=DocumentType.WAREHOUSE_RECEIPT,
                title_or_heading="WAREHOUSE RECEIPT",
                page_numbers=[1],
                shares_page_with_other_documents=True,
                region_hint="bottom half of page 1",
            ),
        ]
    )
    segments, unassigned, warnings = validate_and_normalize_segments(
        raw, page_count=1, max_documents=10
    )

    assert len(segments) == 2
    assert unassigned == []
    assert segments[0].shares_page_with_other_documents is True
    assert segments[0].region_hint == "top half of page 1"
    assert segments[1].region_hint == "bottom half of page 1"
    assert any("not guaranteed to prevent cross-document contamination" in w for w in warnings)


def test_segmentation_rejects_duplicate_and_out_of_range_segments() -> None:
    """Duplicate segments and out-of-range page numbers must be rejected."""
    dup = RawPdfSegmentation(
        segments=[
            RawDocumentSegment(
                document_type=DocumentType.SUPPLIER_INVOICE,
                title_or_heading="INVOICE",
                page_numbers=[1],
                shares_page_with_other_documents=True,
                region_hint="top",
            ),
            RawDocumentSegment(
                document_type=DocumentType.SUPPLIER_INVOICE,
                title_or_heading="INVOICE",
                page_numbers=[1],
                shares_page_with_other_documents=True,
                region_hint="top",
            ),
        ]
    )
    with pytest.raises(GeminiResponseError, match="duplicate document segments"):
        validate_and_normalize_segments(dup, page_count=1, max_documents=10)

    out_of_range = RawPdfSegmentation(
        segments=[
            RawDocumentSegment(
                document_type=DocumentType.PURCHASE_ORDER,
                page_numbers=[6],
            )
        ]
    )
    with pytest.raises(GeminiResponseError, match="out-of-range"):
        validate_and_normalize_segments(out_of_range, page_count=5, max_documents=10)


def test_segmentation_records_unassigned_pages_and_creates_fallback_segments() -> None:
    """Unassigned pages must be recorded, warned, and never silently discarded."""
    raw = RawPdfSegmentation(
        segments=[
            RawDocumentSegment(
                document_type=DocumentType.PURCHASE_ORDER,
                page_numbers=[1],
            ),
            RawDocumentSegment(
                document_type=DocumentType.SUPPLIER_INVOICE,
                page_numbers=[2],
            ),
        ]
    )
    segments, unassigned, warnings = validate_and_normalize_segments(
        raw, page_count=3, max_documents=10
    )

    assert unassigned == [3]
    assert len(segments) == 3
    assert segments[2].document_id == "doc_3"
    assert segments[2].document_type == DocumentType.UNKNOWN
    assert segments[2].page_numbers == [3]
    assert any("unassigned" in w.lower() for w in warnings)


def test_segmentation_enforces_max_documents_limit() -> None:
    """Detected documents exceeding max_documents must raise GeminiDocumentLimitError."""
    raw = _case_2_segmentation()
    with pytest.raises(GeminiDocumentLimitError, match="exceeding the maximum allowed limit of 3"):
        validate_and_normalize_segments(raw, page_count=5, max_documents=3)


# ---------------------------------------------------------------------------
# Multi-Document Extraction, Isolation, Provenance & Uncertainty Tests
# ---------------------------------------------------------------------------


def test_multi_document_extraction_on_synthetic_case_2_fixture() -> None:
    """Full 5-document extraction on real synthetic_transaction_case_2.pdf verifies slicing & provenance."""
    segmentation = _case_2_segmentation()
    payloads_by_marker = _case_2_stage2_payloads_by_marker()
    stage2_sliced_texts: list[tuple[int, str]] = []

    def fake_generate_content(*, model: str, contents: list, config):
        schema = config.response_schema
        pdf_part = contents[0]
        pdf_bytes = pdf_part.inline_data.data
        reader = PdfReader(io.BytesIO(pdf_bytes))

        if schema is RawPdfSegmentation:
            assert len(reader.pages) == 5
            return SimpleNamespace(parsed=segmentation, text=segmentation.model_dump_json())

        assert schema is DocumentExtractionPayload
        assert len(reader.pages) == 1  # Physically sliced to 1 page per document!
        page_text = reader.pages[0].extract_text()
        stage2_sliced_texts.append((len(reader.pages), page_text))

        for marker, payload in payloads_by_marker.items():
            if marker in page_text:
                return SimpleNamespace(parsed=payload, text=payload.model_dump_json())

        raise AssertionError(f"Unexpected sliced page text: {page_text[:120]}")

    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = fake_generate_content

    client = _build_test_app(mock_client=mock_client)
    response = client.post(
        "/documents/extract",
        files={
            "file": (
                "fixtures/synthetic_transaction_case_2.pdf",
                SYNTHETIC_CASE_2_PDF.read_bytes(),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["schema_version"] == "2.0"
    assert body["filename"] == "synthetic_transaction_case_2.pdf"
    assert body["page_count"] == 5
    assert body["document_count"] == 5
    assert body["unassigned_pages"] == []
    assert body["warnings"] == []
    assert len(stage2_sliced_texts) == 5
    assert mock_client.models.generate_content.call_count == 6  # 1 segmentation + 5 isolated slices

    # Verify strict order doc_1..doc_5 and deterministic original page remapping (1..5).
    docs = body["documents"]
    assert [d["document_id"] for d in docs] == ["doc_1", "doc_2", "doc_3", "doc_4", "doc_5"]
    assert [d["page_numbers"] for d in docs] == [[1], [2], [3], [4], [5]]

    # Page 1: Purchase Order
    po = docs[0]
    assert po["document_metadata"]["document_reference"] == "MAS/PO/26-1187"
    assert po["transaction"]["line_items"][0]["source_page"] == 1
    assert po["evidence"]["field_provenance"][0]["source_page"] == 1
    assert po["parties"]["buyer_address"] is None

    # Page 2: Supplier Invoice (isolated — zero payment fields leaked from page 4)
    inv = docs[1]
    assert inv["document_metadata"]["document_reference"] == "DFC/INV/26-204"
    assert inv["payments"] == []
    assert inv["transaction"]["line_items"][0]["source_page"] == 2
    assert inv["evidence"]["field_provenance"][0]["source_page"] == 2
    assert inv["uncertainties"][0]["source_page"] == 2

    # Page 3: Delivery Challan & Warehouse Receipt
    dc = docs[2]
    assert dc["delivery"]["challan_reference"] == "DFC/DC/26-091"
    assert dc["delivery"]["dispatched_quantity"] == 2000.0
    assert dc["delivery"]["physically_received_quantity"] == 1850.0
    assert dc["delivery"]["damaged_quantity"] == 20.0
    assert len(dc["delivery"]["lots"]) == 2
    assert all(lot["source_page"] == 3 for lot in dc["delivery"]["lots"])
    assert any(
        u["category"] == "handwritten_annotation"
        and u["stated_value"] == "1780"
        and u["is_signed"] is False
        and u["is_dated"] is False
        and u["source_page"] == 3
        for u in dc["uncertainties"]
    )

    # Page 4: Both Payment Advice Records (payer-side unconfirmed)
    pay = docs[3]
    assert len(pay["payments"]) == 2
    assert pay["payments"][0]["payment_reference"] == "MAS-UTR-261210-441"
    assert pay["payments"][0]["payment_amount"] == 60000.0
    assert pay["payments"][0]["stated_status"] == "Successful"
    assert pay["payments"][0]["evidence_source"] == "payer_payment_advice"
    assert pay["payments"][0]["is_bank_confirmed"] is False
    assert pay["payments"][0]["source_page"] == 4
    assert pay["payments"][1]["payment_reference"] == "MAS-UTR-261215-908"
    assert pay["payments"][1]["payment_amount"] == 50000.0
    assert pay["payments"][1]["stated_status"] == "Processed"
    assert pay["payments"][1]["is_bank_confirmed"] is False
    assert pay["payments"][1]["source_page"] == 4

    # Page 5: Buyer Accounts Email with provisional hold
    email = docs[4]
    assert email["communication"]["sender_email"] == "accounts.payable@meridian-auto.example"
    assert email["communication"]["recipient_email"] == "accounts@deccan-fasteners.example"
    hold = email["communication"]["provisional_holds"][0]
    assert hold["amount"] == 12000.0
    assert hold["is_provisional"] is True
    assert hold["is_agreed_deduction"] is False
    assert hold["source_page"] == 5
    assert email["evidence"]["field_provenance"][0]["source_page"] == 5


def test_payer_payment_advice_guard_overrides_false_bank_confirmation() -> None:
    """Deterministic guard must reset is_bank_confirmed=True to False on payer-side advice."""
    seg = RawPdfSegmentation(
        segments=[
            RawDocumentSegment(
                document_type=DocumentType.PAYMENT_ADVICE,
                page_numbers=[1],
            )
        ]
    )
    overconfident_payload = DocumentExtractionPayload(
        document_metadata=DocumentMetadata(document_type=DocumentType.PAYMENT_ADVICE),
        payments=[
            PaymentRecord(
                payment_reference="MAS-UTR-261210-441",
                payment_amount=60000.0,
                stated_status="Successful",
                evidence_source=PaymentEvidenceSource.PAYER_PAYMENT_ADVICE,
                is_bank_confirmed=True,  # Model erroneously marked advice as bank-confirmed
                source_page=1,
            )
        ],
    )

    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        SimpleNamespace(parsed=None, text=seg.model_dump_json()),  # Also tests JSON text fallback!
        SimpleNamespace(parsed=None, text=overconfident_payload.model_dump_json()),
    ]

    client = _build_test_app(mock_client=mock_client)
    response = client.post(
        "/documents/extract",
        files={"file": ("advice.pdf", _make_valid_pdf_bytes(1), "application/pdf")},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["documents"][0]["payments"][0]["is_bank_confirmed"] is False
    assert any("payer-side payment advice" in w.lower() for w in body["warnings"])
    assert any("payer-side payment advice" in w.lower() for w in body["documents"][0]["extraction_warnings"])


def test_shared_page_extraction_preserves_metadata_and_warns_non_isolation() -> None:
    """Same-page documents must preserve region_hint and warn that contamination is not prevented."""
    seg = RawPdfSegmentation(
        segments=[
            RawDocumentSegment(
                document_type=DocumentType.DELIVERY_CHALLAN,
                title_or_heading="DELIVERY CHALLAN",
                page_numbers=[1],
                shares_page_with_other_documents=True,
                region_hint="top half of page 1",
            ),
            RawDocumentSegment(
                document_type=DocumentType.WAREHOUSE_RECEIPT,
                title_or_heading="WAREHOUSE RECEIPT",
                page_numbers=[1],
                shares_page_with_other_documents=True,
                region_hint="bottom half of page 1",
            ),
        ]
    )
    payload_a = DocumentExtractionPayload(
        document_metadata=DocumentMetadata(
            document_type=DocumentType.DELIVERY_CHALLAN,
            document_reference="DC-1",
        )
    )
    payload_b = DocumentExtractionPayload(
        document_metadata=DocumentMetadata(
            document_type=DocumentType.WAREHOUSE_RECEIPT,
            document_reference="WR-1",
        )
    )

    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        SimpleNamespace(parsed=seg, text=seg.model_dump_json()),
        SimpleNamespace(parsed=payload_a, text=payload_a.model_dump_json()),
        SimpleNamespace(parsed=payload_b, text=payload_b.model_dump_json()),
    ]

    settings = Settings(
        _env_file=None,
        gemini_api_key="test-fake-api-key",
        gemini_model="gemini-3.5-flash",
        gemini_max_concurrency=1,
        gemini_retry_delay_seconds=0.0,
    )
    client = _build_test_app(settings=settings, mock_client=mock_client)
    response = client.post(
        "/documents/extract",
        files={"file": ("shared.pdf", _make_valid_pdf_bytes(1), "application/pdf")},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["document_count"] == 2
    assert any("not guaranteed to prevent cross-document contamination" in w for w in body["warnings"])
    for doc, expected_hint in zip(body["documents"], ["top half of page 1", "bottom half of page 1"]):
        assert doc["shares_page_with_other_documents"] is True
        assert doc["region_hint"] == expected_hint
        assert any(
            "not guaranteed to prevent cross-document contamination" in w
            for w in doc["extraction_warnings"]
        )


# ---------------------------------------------------------------------------
# Failure Handling, Atomic Semantics & Transient 503 Retry Tests
# ---------------------------------------------------------------------------


def test_transient_503_retries_at_most_once_and_recovers() -> None:
    """A transient 503 on the first attempt should retry once and succeed."""
    seg = RawPdfSegmentation(
        segments=[RawDocumentSegment(document_type=DocumentType.PURCHASE_ORDER, page_numbers=[1])]
    )
    payload = DocumentExtractionPayload(
        document_metadata=DocumentMetadata(
            document_type=DocumentType.PURCHASE_ORDER,
            document_reference="PO-1",
        )
    )

    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        errors.ServerError(503, {"error": {"code": 503, "message": "Overloaded", "status": "UNAVAILABLE"}}),
        SimpleNamespace(parsed=seg, text=seg.model_dump_json()),
        SimpleNamespace(parsed=payload, text=payload.model_dump_json()),
    ]

    client = _build_test_app(mock_client=mock_client)
    response = client.post(
        "/documents/extract",
        files={"file": ("po.pdf", _make_valid_pdf_bytes(1), "application/pdf")},
    )

    assert response.status_code == 200
    assert response.json()["documents"][0]["document_metadata"]["document_reference"] == "PO-1"
    assert mock_client.models.generate_content.call_count == 3


def test_persistent_503_stops_after_single_retry() -> None:
    """Persistent 503 must stop after 1 retry (2 total calls) and return HTTP 503."""
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = errors.ServerError(
        503,
        {"error": {"code": 503, "message": "Service unavailable", "status": "UNAVAILABLE"}},
    )

    client = _build_test_app(mock_client=mock_client)
    response = client.post(
        "/documents/extract",
        files={"file": ("invoice.pdf", _make_valid_pdf_bytes(), "application/pdf")},
    )

    assert response.status_code == 503
    assert mock_client.models.generate_content.call_count == 2


def test_atomic_failure_when_one_segment_fails_mid_bundle() -> None:
    """If any document extraction fails in Stage 2, the whole request must fail atomically."""
    seg = RawPdfSegmentation(
        segments=[
            RawDocumentSegment(document_type=DocumentType.PURCHASE_ORDER, page_numbers=[1]),
            RawDocumentSegment(document_type=DocumentType.SUPPLIER_INVOICE, page_numbers=[2]),
        ]
    )
    po_payload = DocumentExtractionPayload(
        document_metadata=DocumentMetadata(document_type=DocumentType.PURCHASE_ORDER)
    )

    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        SimpleNamespace(parsed=seg, text=seg.model_dump_json()),
        SimpleNamespace(parsed=po_payload, text=po_payload.model_dump_json()),
        errors.ClientError(
            429,
            {"error": {"code": 429, "message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}},
        ),
    ]

    settings = Settings(
        _env_file=None,
        gemini_api_key="test-fake-api-key",
        gemini_model="gemini-3.5-flash",
        gemini_max_concurrency=1,
        gemini_retry_delay_seconds=0.0,
    )
    client = _build_test_app(settings=settings, mock_client=mock_client)
    response = client.post(
        "/documents/extract",
        files={"file": ("bundle.pdf", _make_valid_pdf_bytes(2), "application/pdf")},
    )

    assert response.status_code == 429
    assert "documents" not in response.json()


def test_atomic_failure_on_out_of_range_source_page_in_stage2() -> None:
    """Out-of-range source_page from Stage 2 must fail the request with 502."""
    seg = RawPdfSegmentation(
        segments=[RawDocumentSegment(document_type=DocumentType.PURCHASE_ORDER, page_numbers=[1])]
    )
    bad_page_payload = DocumentExtractionPayload(
        document_metadata=DocumentMetadata(document_type=DocumentType.PURCHASE_ORDER),
        evidence=DocumentEvidence(
            field_provenance=[
                FieldProvenance(
                    field_path="document_metadata.document_reference",
                    source_page=9,  # Invalid for a 1-page slice of page 1
                )
            ]
        ),
    )

    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        SimpleNamespace(parsed=seg, text=seg.model_dump_json()),
        SimpleNamespace(parsed=bad_page_payload, text=bad_page_payload.model_dump_json()),
    ]

    client = _build_test_app(mock_client=mock_client)
    response = client.post(
        "/documents/extract",
        files={"file": ("po.pdf", _make_valid_pdf_bytes(1), "application/pdf")},
    )

    assert response.status_code == 502
    assert "source_page" in response.json()["detail"]


def test_missing_api_key_returns_500() -> None:
    """Missing GEMINI_API_KEY should fail cleanly with 500."""
    settings = Settings(
        _env_file=None,
        gemini_api_key=None,
        gemini_model="gemini-3.5-flash",
    )
    client = _build_test_app(settings=settings)
    response = client.post(
        "/documents/extract",
        files={"file": ("invoice.pdf", _make_valid_pdf_bytes(), "application/pdf")},
    )
    assert response.status_code == 500
    assert "GEMINI_API_KEY" in response.json()["detail"]


def test_invalid_model_configuration_returns_500() -> None:
    """Missing or malformed GEMINI_MODEL should fail cleanly with 500."""
    settings = Settings(
        _env_file=None,
        gemini_api_key="test-fake-api-key",
        gemini_model="invalid model name with spaces!",
    )
    client = _build_test_app(settings=settings)
    response = client.post(
        "/documents/extract",
        files={"file": ("invoice.pdf", _make_valid_pdf_bytes(), "application/pdf")},
    )
    assert response.status_code == 500
    assert "GEMINI_MODEL" in response.json()["detail"]


def test_invalid_api_key_from_gemini_returns_502_without_leaking_secret() -> None:
    """Gemini authentication failure should return 502 and never expose the key."""
    secret_key = "SUPER-SECRET-TEST-KEY-98765"
    settings = Settings(
        _env_file=None,
        gemini_api_key=secret_key,
        gemini_model="gemini-3.5-flash",
    )
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = errors.ClientError(
        401,
        {"error": {"code": 401, "message": "API key not valid.", "status": "UNAUTHENTICATED"}},
    )

    client = _build_test_app(settings=settings, mock_client=mock_client)
    response = client.post(
        "/documents/extract",
        files={"file": ("invoice.pdf", _make_valid_pdf_bytes(), "application/pdf")},
    )

    assert response.status_code == 502
    assert "authentication" in response.json()["detail"].lower()
    assert secret_key not in response.text


def test_gemini_model_not_found_returns_502() -> None:
    """Gemini 404 NOT_FOUND for model should return HTTP 502 with clear message."""
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = errors.ClientError(
        404,
        {"error": {"code": 404, "message": "Model not found", "status": "NOT_FOUND"}},
    )

    client = _build_test_app(mock_client=mock_client)
    response = client.post(
        "/documents/extract",
        files={"file": ("invoice.pdf", _make_valid_pdf_bytes(), "application/pdf")},
    )

    assert response.status_code == 502
    assert "model" in response.json()["detail"].lower()


@pytest.mark.parametrize(
    "bad_response",
    [
        SimpleNamespace(parsed=None, text=""),
        SimpleNamespace(parsed=None, text="{not valid json"),
        SimpleNamespace(parsed=None, text='{"segments": "not-a-list"}'),
    ],
)
def test_malformed_gemini_response_returns_502(bad_response: SimpleNamespace) -> None:
    """Empty, non-JSON, or schema-invalid Gemini responses should return 502."""
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = bad_response

    client = _build_test_app(mock_client=mock_client)
    response = client.post(
        "/documents/extract",
        files={"file": ("invoice.pdf", _make_valid_pdf_bytes(), "application/pdf")},
    )

    assert response.status_code == 502
    assert "gemini" in response.json()["detail"].lower()
