"""Pydantic models for multi-document PDF evidence extraction."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class DocumentType(str, Enum):
    """Supported financial and commercial evidence document classifications."""

    PURCHASE_ORDER = "purchase_order"
    SUPPLIER_INVOICE = "supplier_invoice"
    TAX_INVOICE = "tax_invoice"
    DELIVERY_CHALLAN = "delivery_challan"
    WAREHOUSE_RECEIPT = "warehouse_receipt"
    DELIVERY_CHALLAN_AND_WAREHOUSE_RECEIPT = "delivery_challan_and_warehouse_receipt"
    PAYMENT_ADVICE = "payment_advice"
    BANK_CONFIRMATION = "bank_confirmation"
    BUYER_EMAIL = "buyer_email"
    SUPPLIER_EMAIL = "supplier_email"
    DEBIT_NOTE = "debit_note"
    CREDIT_NOTE = "credit_note"
    QUALITY_REPORT = "quality_report"
    OTHER = "other"
    UNKNOWN = "unknown"


class PaymentEvidenceSource(str, Enum):
    """Origin/strength of a payment record without inferring settlement."""

    PAYER_PAYMENT_ADVICE = "payer_payment_advice"
    SUPPLIER_BANK_CONFIRMATION = "supplier_bank_confirmation"
    BANK_STATEMENT = "bank_statement"
    EMAIL_REFERENCE = "email_reference"
    UNKNOWN = "unknown"


class CommunicationDirection(str, Enum):
    """Direction of an extracted email or correspondence document."""

    BUYER_TO_SUPPLIER = "buyer_to_supplier"
    SUPPLIER_TO_BUYER = "supplier_to_buyer"
    UNKNOWN = "unknown"


class UncertaintyCategory(str, Enum):
    """Categories for ambiguous, provisional, unsigned, or missing evidence."""

    HANDWRITTEN_ANNOTATION = "handwritten_annotation"
    UNSIGNED_OR_UNDATED = "unsigned_or_undated"
    PENDING_COUNT = "pending_count"
    DAMAGED_GOODS = "damaged_goods"
    PROVISIONAL_HOLD = "provisional_hold"
    UNCONFIRMED_PAYMENT = "unconfirmed_payment"
    MISSING_SUPPORTING_DOCUMENT = "missing_supporting_document"
    RECEIPT_SCOPE_DISCLAIMER = "receipt_scope_disclaimer"
    NON_TAX_DOCUMENT_DISCLAIMER = "non_tax_document_disclaimer"
    CONTRADICTORY_FIGURE = "contradictory_figure"
    OTHER = "other"


# ---------------------------------------------------------------------------
# Stage 1: Segmentation Models
# ---------------------------------------------------------------------------


class RawDocumentSegment(BaseModel):
    """Single logical document boundary returned by Stage 1 segmentation."""

    document_type: DocumentType = Field(
        description="Classified document type for this segment.",
    )
    title_or_heading: str | None = Field(
        default=None,
        description="Exact heading or title printed on the document, if visible.",
    )
    page_numbers: list[int] = Field(
        min_length=1,
        description="1-indexed page numbers in the uploaded PDF belonging to this document.",
    )
    shares_page_with_other_documents: bool = Field(
        default=False,
        description="True only if another distinct logical document also appears on any of these pages.",
    )
    region_hint: str | None = Field(
        default=None,
        description="Location hint (e.g. 'top half of page 3') when shares_page_with_other_documents is True.",
    )
    confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Confidence in this document boundary and classification (0.0 to 1.0).",
    )
    boundary_reason: str | None = Field(
        default=None,
        description="Short factual explanation of why this document starts and ends on these pages.",
    )


class RawPdfSegmentation(BaseModel):
    """Structured Stage 1 output listing logical documents inside an uploaded PDF."""

    segments: list[RawDocumentSegment] = Field(
        default_factory=list,
        description="Ordered list of logical documents detected across the PDF pages.",
    )


class DocumentSegment(RawDocumentSegment):
    """Validated document segment with a deterministic document identifier."""

    document_id: str = Field(
        description="Deterministic document identifier within this extraction response (e.g. 'doc_1').",
    )


# ---------------------------------------------------------------------------
# Stage 2: Structured Evidence & Provenance Models
# ---------------------------------------------------------------------------


class FieldProvenance(BaseModel):
    """Page-level provenance entry linking an extracted field to its source page."""

    field_path: str = Field(
        description="Dot-separated path of the extracted field (e.g. 'document_metadata.document_reference').",
    )
    source_page: int = Field(
        ge=1,
        description="1-indexed source page number where this fact appears.",
    )
    source_text: str | None = Field(
        default=None,
        description="Short verbatim excerpt from that page supporting this field.",
    )
    confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Extraction confidence for this field (0.0 to 1.0).",
    )


class DocumentMetadata(BaseModel):
    """Metadata identifying a single logical document."""

    document_type: DocumentType = Field(
        default=DocumentType.UNKNOWN,
        description="Classified type of this document.",
    )
    document_type_label: str | None = Field(
        default=None,
        description="Raw document type heading as printed (e.g. 'PURCHASE ORDER', 'SUPPLIER INVOICE').",
    )
    document_reference: str | None = Field(
        default=None,
        description="Primary document number or reference identifier.",
    )
    document_date: str | None = Field(
        default=None,
        description="Document date as explicitly stated (ISO YYYY-MM-DD when unambiguous).",
    )
    purchase_order_references: list[str] = Field(
        default_factory=list,
        description="Purchase order reference numbers explicitly cited in this document.",
    )
    invoice_references: list[str] = Field(
        default_factory=list,
        description="Invoice reference numbers explicitly cited in this document.",
    )
    challan_references: list[str] = Field(
        default_factory=list,
        description="Delivery challan or receipt reference numbers explicitly cited in this document.",
    )
    document_disclaimers: list[str] = Field(
        default_factory=list,
        description="Explicit notices or disclaimers on the document (e.g. non-tax invoice, synthetic artefact, GST excluded).",
    )


class PartyDetails(BaseModel):
    """Buyer, supplier, and correspondence party details explicitly stated in the document."""

    buyer_name: str | None = Field(default=None, description="Buyer or payer name.")
    supplier_name: str | None = Field(default=None, description="Supplier, vendor, or payee name.")
    buyer_address: str | None = Field(default=None, description="Buyer address, if stated.")
    supplier_address: str | None = Field(default=None, description="Supplier address, if stated.")
    sender_email: str | None = Field(default=None, description="Email sender address, if stated.")
    recipient_email: str | None = Field(default=None, description="Email recipient address, if stated.")


class CommercialTerms(BaseModel):
    """Commercial, delivery, and payment terms explicitly stated in a PO or invoice."""

    delivery_due_date: str | None = Field(
        default=None,
        description="Required delivery deadline as stated.",
    )
    split_delivery_rule: str | None = Field(
        default=None,
        description="Stated rule regarding split or partial deliveries.",
    )
    payment_terms: str | None = Field(
        default=None,
        description="Stated payment terms (e.g. within 30 days after correct invoice and accepted delivery).",
    )


class LineItem(BaseModel):
    """Single commercial line item with page provenance."""

    item_description: str | None = Field(default=None, description="Description of item or service.")
    quantity: float | None = Field(default=None, description="Item quantity.")
    unit: str | None = Field(default=None, description="Unit of measurement (e.g. units, pcs, kg).")
    unit_price: float | None = Field(default=None, description="Price per unit.")
    line_total: float | None = Field(default=None, description="Line total amount.")
    lot_reference: str | None = Field(default=None, description="Lot or batch reference, if stated.")
    source_page: int = Field(ge=1, description="1-indexed source page for this line item.")
    source_text: str | None = Field(default=None, description="Short verbatim excerpt for this line item.")


class TransactionDetails(BaseModel):
    """Commercial transaction totals and line items extracted from a PO or invoice."""

    line_items: list[LineItem] = Field(
        default_factory=list,
        description="Line items listed in the document.",
    )
    subtotal: float | None = Field(default=None, description="Subtotal before taxes, if stated.")
    tax_amount: float | None = Field(default=None, description="Explicit numeric tax amount, if stated.")
    tax_note: str | None = Field(
        default=None,
        description="Explicit tax note (e.g. 'before GST', 'GST excluded').",
    )
    total_amount: float | None = Field(default=None, description="Total amount explicitly stated.")
    currency: str | None = Field(default=None, description="Currency code or symbol (e.g. INR).")


class DeliveryLot(BaseModel):
    """Lot-level dispatch and warehouse receipt observation with page provenance."""

    lot_name: str | None = Field(default=None, description="Lot identifier (e.g. Lot A, Lot B).")
    dispatched_quantity: float | None = Field(default=None, description="Quantity dispatched in this lot.")
    received_quantity: float | None = Field(
        default=None,
        description="Quantity counted/received in this lot, or null if pending.",
    )
    status_note: str | None = Field(
        default=None,
        description="Stated receipt or packaging condition note for this lot.",
    )
    source_page: int = Field(ge=1, description="1-indexed source page for this lot entry.")
    source_text: str | None = Field(default=None, description="Short verbatim excerpt for this lot.")


class DeliveryReceiptDetails(BaseModel):
    """Delivery challan and warehouse receipt details without concluding acceptance."""

    challan_reference: str | None = Field(default=None, description="Delivery challan reference.")
    dispatch_date: str | None = Field(default=None, description="Date goods were dispatched.")
    receipt_date: str | None = Field(default=None, description="Date goods were received at warehouse.")
    dispatched_quantity: float | None = Field(default=None, description="Total dispatched quantity.")
    physically_received_quantity: float | None = Field(
        default=None,
        description="Quantity recorded as physically received by warehouse.",
    )
    damaged_quantity: float | None = Field(
        default=None,
        description="Number of visibly damaged units explicitly noted.",
    )
    lots: list[DeliveryLot] = Field(
        default_factory=list,
        description="Lot-by-lot dispatch and receipt observations.",
    )
    acceptance_scope_clause: str | None = Field(
        default=None,
        description="Explicit clause limiting what a receipt signature confirms.",
    )
    missing_supporting_documents: list[str] = Field(
        default_factory=list,
        description="Supporting documents explicitly noted as absent (e.g. quality report, signed shortage claim).",
    )


class PaymentRecord(BaseModel):
    """Single payment record preserving payer-side advice vs bank confirmation distinction."""

    payment_label: str | None = Field(
        default=None,
        description="Record label if stated (e.g. Payment A, Payment B).",
    )
    payment_reference: str | None = Field(
        default=None,
        description="Payment or UTR reference identifier.",
    )
    payment_date: str | None = Field(
        default=None,
        description="Payment date as stated.",
    )
    payment_amount: float | None = Field(
        default=None,
        description="Payment amount explicitly stated.",
    )
    currency: str | None = Field(default=None, description="Currency code (e.g. INR).")
    stated_status: str | None = Field(
        default=None,
        description="Exact status text stated on the record (e.g. 'Successful', 'Processed'); does not imply bank settlement.",
    )
    evidence_source: PaymentEvidenceSource = Field(
        default=PaymentEvidenceSource.UNKNOWN,
        description="Origin of the payment record (e.g. payer_payment_advice vs supplier_bank_confirmation).",
    )
    is_bank_confirmed: bool | None = Field(
        default=None,
        description="True ONLY if independent supplier bank confirmation is explicitly present; False if payer-side advice without bank confirmation.",
    )
    confirmation_note: str | None = Field(
        default=None,
        description="Explicit caveat regarding confirmation status (e.g. payer-side advice only; no supplier bank confirmation).",
    )
    payment_narration: str | None = Field(default=None, description="Payment remarks or narration.")
    source_page: int = Field(ge=1, description="1-indexed source page for this payment record.")
    source_text: str | None = Field(default=None, description="Short verbatim excerpt for this payment record.")


class ProvisionalHold(BaseModel):
    """Provisional hold or unagreed deduction claim stated in correspondence."""

    amount: float | None = Field(default=None, description="Stated hold or claim amount.")
    currency: str | None = Field(default=None, description="Currency code (e.g. INR).")
    reason: str | None = Field(default=None, description="Stated reason for the hold or claim.")
    is_provisional: bool | None = Field(
        default=None,
        description="True if explicitly described as provisional.",
    )
    is_agreed_deduction: bool | None = Field(
        default=None,
        description="False if explicitly stated not to be an agreed deduction; null if unstated.",
    )
    missing_supporting_documents: list[str] = Field(
        default_factory=list,
        description="Supporting documents explicitly noted as absent (e.g. signed final count, quality report, debit note, approved deduction calculation).",
    )
    source_page: int = Field(ge=1, description="1-indexed source page for this hold claim.")
    source_text: str | None = Field(default=None, description="Short verbatim excerpt for this hold claim.")


class CommunicationDetails(BaseModel):
    """Buyer or supplier email/correspondence evidence."""

    direction: CommunicationDirection = Field(
        default=CommunicationDirection.UNKNOWN,
        description="Direction of correspondence if identifiable from headers/content.",
    )
    sender_email: str | None = Field(default=None, description="Sender email address.")
    recipient_email: str | None = Field(default=None, description="Recipient email address.")
    sent_date: str | None = Field(default=None, description="Date of the email.")
    subject: str | None = Field(default=None, description="Subject line of the email.")
    stated_facts: list[str] = Field(
        default_factory=list,
        description="Key factual statements made in the correspondence without drawing conclusions.",
    )
    provisional_holds: list[ProvisionalHold] = Field(
        default_factory=list,
        description="Provisional holds or unresolved deduction notices mentioned in the email.",
    )


class UncertaintyNote(BaseModel):
    """Explicit record of ambiguity, handwritten notes, caveats, or missing evidence."""

    category: UncertaintyCategory = Field(
        default=UncertaintyCategory.OTHER,
        description="Category of uncertainty or caveat.",
    )
    description: str = Field(
        description="Neutral factual description of the uncertainty, annotation, or caveat.",
    )
    stated_value: str | None = Field(
        default=None,
        description="Specific disputed or unverified figure/text if any (e.g. '1780').",
    )
    is_signed: bool | None = Field(
        default=None,
        description="False if explicitly unsigned; True if explicitly signed; null if unstated.",
    )
    is_dated: bool | None = Field(
        default=None,
        description="False if explicitly undated; True if explicitly dated; null if unstated.",
    )
    is_binding: bool | None = Field(
        default=None,
        description="False if explicitly non-binding, provisional, or not agreed; null if unstated.",
    )
    source_page: int = Field(ge=1, description="1-indexed source page where this caveat appears.")
    source_text: str | None = Field(default=None, description="Short verbatim excerpt supporting this note.")


class DocumentEvidence(BaseModel):
    """Document-level provenance, confidence, and missing-field inventory."""

    source_pages: list[int] = Field(
        default_factory=list,
        description="1-indexed source page numbers for this document.",
    )
    field_provenance: list[FieldProvenance] = Field(
        default_factory=list,
        description="Page-level provenance entries for extracted scalar fields.",
    )
    confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Overall extraction confidence for this document (0.0 to 1.0).",
    )
    missing_fields: list[str] = Field(
        default_factory=list,
        description="Schema fields not present in this document.",
    )


class DocumentExtractionPayload(BaseModel):
    """Structured Stage 2 Gemini output schema for a single document slice."""

    document_metadata: DocumentMetadata = Field(default_factory=DocumentMetadata)
    parties: PartyDetails = Field(default_factory=PartyDetails)
    commercial_terms: CommercialTerms | None = None
    transaction: TransactionDetails | None = None
    delivery: DeliveryReceiptDetails | None = None
    payments: list[PaymentRecord] = Field(default_factory=list)
    communication: CommunicationDetails | None = None
    uncertainties: list[UncertaintyNote] = Field(default_factory=list)
    evidence: DocumentEvidence = Field(default_factory=DocumentEvidence)


class ExtractedDocument(DocumentExtractionPayload):
    """Final per-document extraction object with deterministic boundary metadata."""

    document_id: str = Field(
        description="Deterministic document identifier matching segmentation[].document_id.",
    )
    page_numbers: list[int] = Field(
        min_length=1,
        description="1-indexed page numbers in the uploaded PDF belonging to this document.",
    )
    shares_page_with_other_documents: bool = Field(
        default=False,
        description="True when this document shares one or more pages with another document.",
    )
    region_hint: str | None = Field(
        default=None,
        description="Region hint passed to extraction when shares_page_with_other_documents is True.",
    )
    extraction_warnings: list[str] = Field(
        default_factory=list,
        description="Document-specific provenance or isolation warnings.",
    )


class DocumentExtractionResponse(BaseModel):
    """API response returned by POST /documents/extract."""

    schema_version: str = Field(default="2.0", description="Extraction response schema version.")
    filename: str
    page_count: int = Field(ge=1)
    model: str
    document_count: int = Field(ge=0)
    segmentation: list[DocumentSegment] = Field(default_factory=list)
    documents: list[ExtractedDocument] = Field(default_factory=list)
    unassigned_pages: list[int] = Field(
        default_factory=list,
        description="1-indexed pages not assigned by Stage 1 segmentation (handled via fallback segments).",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="Pipeline-level segmentation, isolation, or evidence-guard warnings.",
    )


__all__ = [
    "CommercialTerms",
    "CommunicationDetails",
    "CommunicationDirection",
    "DeliveryLot",
    "DeliveryReceiptDetails",
    "DocumentEvidence",
    "DocumentExtractionPayload",
    "DocumentExtractionResponse",
    "DocumentMetadata",
    "DocumentSegment",
    "DocumentType",
    "ExtractedDocument",
    "FieldProvenance",
    "LineItem",
    "PartyDetails",
    "PaymentEvidenceSource",
    "PaymentRecord",
    "ProvisionalHold",
    "RawDocumentSegment",
    "RawPdfSegmentation",
    "TransactionDetails",
    "UncertaintyCategory",
    "UncertaintyNote",
]
