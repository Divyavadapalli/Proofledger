"""Pydantic models for deterministic evidence normalisation and cross-document matching.

Strict non-goals enforced by this schema:
- No payable amount, balance due, or net settlement calculations.
- No legal, contractual, or accounting determinations.
- No arbitrary probability scores presented as calibrated confidence.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.models.documents import (
    CommunicationDirection,
    DocumentExtractionResponse,
    DocumentType,
    FieldProvenance,
    PaymentEvidenceSource,
    UncertaintyCategory,
)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class ReferenceType(str, Enum):
    """Explicit commercial or payment reference categories."""

    PURCHASE_ORDER = "purchase_order"
    INVOICE = "invoice"
    CHALLAN = "challan"
    PAYMENT_UTR = "payment_utr"
    DOCUMENT_PRIMARY = "document_primary"


class DateParseStatus(str, Enum):
    """Deterministic date parsing outcome without guessing ambiguous formats."""

    PARSED_ISO = "parsed_iso"
    PARSED_NAMED_MONTH = "parsed_named_month"
    AMBIGUOUS = "ambiguous"
    UNPARSEABLE = "unparseable"


class CurrencyParseStatus(str, Enum):
    """Deterministic currency normalisation outcome without guessing ambiguous symbols."""

    EXACT_ISO = "exact_iso"
    UNAMBIGUOUS_SYMBOL_OR_NAME = "unambiguous_symbol_or_name"
    AMBIGUOUS_SYMBOL = "ambiguous_symbol"
    UNKNOWN = "unknown"


class PaymentConfirmationClass(str, Enum):
    """Epistemic separation between payer-side advice and confirmed bank settlement."""

    PAYER_ADVICE_UNCONFIRMED = "payer_advice_unconfirmed"
    BANK_CONFIRMED_SETTLEMENT = "bank_confirmed_settlement"
    EMAIL_REFERENCE_UNCONFIRMED = "email_reference_unconfirmed"
    UNKNOWN_CONFIRMATION = "unknown_confirmation"


class HoldAgreementStatus(str, Enum):
    """Epistemic separation between provisional holds and approved deductions."""

    PROVISIONAL_UNAGREED = "provisional_unagreed"
    APPROVED_DEDUCTION = "approved_deduction"
    UNSPECIFIED_OR_DISPUTED = "unspecified_or_disputed"


class MatchRule(str, Enum):
    """Explicit deterministic matching rule identifiers."""

    EXACT_PO_REFERENCE = "exact_po_reference"
    EXACT_INVOICE_REFERENCE = "exact_invoice_reference"
    EXACT_CHALLAN_REFERENCE = "exact_challan_reference"
    EXACT_PAYMENT_UTR_REFERENCE = "exact_payment_utr_reference"
    SEPARATOR_NORMALIZED_CANDIDATE = "separator_normalized_candidate"
    PARTY_SIGNAL_ONLY = "party_signal_only"
    HUMAN_REVIEW_CONFIRMED = "human_review_confirmed"


class MatchConfidence(str, Enum):
    """Rule-based deterministic confidence labels (not calibrated probabilities)."""

    HIGH_EXPLICIT_REFERENCE = "high_explicit_reference"
    HUMAN_CONFIRMED = "human_confirmed"
    CANDIDATE_SEPARATOR_DRIFT = "candidate_separator_drift"
    LOW_PARTY_SIGNAL_ONLY = "low_party_signal_only"
    CONFLICTING = "conflicting"


class LinkStatus(str, Enum):
    """Outcome of a pairwise document link evaluation."""

    LINKED = "linked"
    CANDIDATE_AMBIGUOUS = "candidate_ambiguous"
    CONFLICTING = "conflicting"


class ConflictType(str, Enum):
    """Deterministic conflict categories detected during matching."""

    PARTY_MISMATCH_ON_SHARED_REFERENCE = "party_mismatch_on_shared_reference"
    CONFLICTING_CROSS_REFERENCES = "conflicting_cross_references"
    DUPLICATE_DOCUMENT_REFERENCE = "duplicate_document_reference"
    CONFLICTING_CURRENCY = "conflicting_currency"


class ObservationType(str, Enum):
    """Neutral factual observations recorded without making financial determinations."""

    CONTRADICTORY_QUANTITY_EVIDENCE = "contradictory_quantity_evidence"
    PENDING_LOT_COUNT = "pending_lot_count"
    DAMAGED_GOODS_NOTED = "damaged_goods_noted"
    UNVERIFIED_HANDWRITTEN_ANNOTATION = "unverified_handwritten_annotation"
    RECEIPT_SCOPE_LIMITATION = "receipt_scope_limitation"
    NON_TAX_DOCUMENT_DISCLAIMER = "non_tax_document_disclaimer"
    UNCONFIRMED_PAYER_ADVICE_ONLY = "unconfirmed_payer_advice_only"
    PROVISIONAL_HOLD_NOT_AGREED = "provisional_hold_not_agreed"
    SHARED_PAGE_CONTAMINATION_RISK = "shared_page_contamination_risk"
    AMBIGUOUS_DATE = "ambiguous_date"
    AMBIGUOUS_CURRENCY = "ambiguous_currency"
    CURRENCY_DISCREPANCY = "currency_discrepancy"


# ---------------------------------------------------------------------------
# Provenance & Dual-Representation Normalised Primitives
# ---------------------------------------------------------------------------


class ProvenanceRef(BaseModel):
    """Full source provenance identifying bundle, filename, unique doc ID, pages, and field."""

    bundle_id: str = Field(description="Deterministic extraction bundle ID (e.g. 'bundle_1').")
    source_filename: str = Field(description="Original uploaded PDF filename.")
    document_id: str = Field(
        description="Globally unique document ID across bundles (e.g. 'bundle_1:doc_1').",
    )
    original_document_id: str = Field(
        description="Document ID as emitted inside the source extraction bundle (e.g. 'doc_1').",
    )
    source_pages: list[int] = Field(
        default_factory=list,
        description="1-indexed source PDF page number(s) for this fact.",
    )
    field_path: str = Field(description="Dot-path of the extracted field.")
    source_text: str | None = Field(
        default=None,
        description="Verbatim source excerpt if captured during extraction.",
    )


class NormalizedReference(BaseModel):
    """Explicit reference preserving raw text, canonical key, and separator-stripped key."""

    reference_type: ReferenceType
    raw: str
    canonical: str
    alphanumeric_key: str
    provenance: ProvenanceRef


class NormalizedDate(BaseModel):
    """Date preserving raw text and unambiguous ISO parsing outcome."""

    raw: str
    iso_date: date | None = None
    parse_status: DateParseStatus
    provenance: ProvenanceRef


class NormalizedCurrency(BaseModel):
    """Currency preserving raw text and unambiguous ISO code (null when ambiguous)."""

    raw: str
    iso_code: str | None = None
    parse_status: CurrencyParseStatus
    provenance: ProvenanceRef


class NormalizedDecimal(BaseModel):
    """Numeric quantity or amount stored safely via Decimal(str(value))."""

    raw: str
    value: Decimal
    unit_raw: str | None = None
    unit_canonical: str | None = None
    provenance: ProvenanceRef


class NormalizedParty(BaseModel):
    """Buyer or supplier party preserving raw name alongside deterministic comparison key."""

    role: Literal["buyer", "supplier"]
    raw: str
    canonical_name: str
    comparison_key: str
    address_raw: str | None = None
    email_raw: str | None = None
    email_normalized: str | None = None
    email_domain: str | None = None
    provenance: ProvenanceRef


# ---------------------------------------------------------------------------
# Normalised Domain Evidence Models
# ---------------------------------------------------------------------------


class NormalizedLineItem(BaseModel):
    """Normalised commercial line item retaining raw and Decimal values."""

    item_description_raw: str | None = None
    item_description_canonical: str | None = None
    quantity: NormalizedDecimal | None = None
    unit_price: NormalizedDecimal | None = None
    line_total: NormalizedDecimal | None = None
    lot_reference_raw: str | None = None
    provenance: ProvenanceRef


class NormalizedTransactionTotals(BaseModel):
    """Normalised commercial amounts from a PO or invoice without computing balances."""

    line_items: list[NormalizedLineItem] = Field(default_factory=list)
    subtotal: NormalizedDecimal | None = None
    tax_amount: NormalizedDecimal | None = None
    tax_note: str | None = None
    total_amount: NormalizedDecimal | None = None
    currency: NormalizedCurrency | None = None


class NormalizedDeliveryLot(BaseModel):
    """Normalised lot-level dispatch and receipt observation."""

    lot_name_raw: str | None = None
    lot_name_canonical: str | None = None
    dispatched_quantity: NormalizedDecimal | None = None
    received_quantity: NormalizedDecimal | None = None
    status_note: str | None = None
    provenance: ProvenanceRef


class NormalizedDeliveryEvidence(BaseModel):
    """Normalised delivery challan / warehouse receipt evidence without concluding acceptance."""

    challan_reference: NormalizedReference | None = None
    dispatch_date: NormalizedDate | None = None
    receipt_date: NormalizedDate | None = None
    dispatched_quantity: NormalizedDecimal | None = None
    physically_received_quantity: NormalizedDecimal | None = None
    damaged_quantity: NormalizedDecimal | None = None
    lots: list[NormalizedDeliveryLot] = Field(default_factory=list)
    acceptance_scope_clause: str | None = None
    missing_supporting_documents: list[str] = Field(default_factory=list)


class NormalizedPaymentEvidence(BaseModel):
    """Normalised payment record keeping payer-side advice distinct from bank settlement."""

    payment_label: str | None = None
    payment_reference: NormalizedReference | None = None
    payment_date: NormalizedDate | None = None
    amount: NormalizedDecimal | None = None
    currency: NormalizedCurrency | None = None
    stated_status: str | None = None
    evidence_source: PaymentEvidenceSource
    confirmation_class: PaymentConfirmationClass
    is_bank_confirmed: bool | None = None
    confirmation_note: str | None = None
    payment_narration: str | None = None
    provenance: ProvenanceRef


class NormalizedHoldOrDeduction(BaseModel):
    """Normalised provisional hold or deduction notice kept distinct from approved deductions."""

    amount: NormalizedDecimal | None = None
    currency: NormalizedCurrency | None = None
    reason: str | None = None
    agreement_status: HoldAgreementStatus
    is_provisional: bool | None = None
    is_agreed_deduction: bool | None = None
    missing_supporting_documents: list[str] = Field(default_factory=list)
    provenance: ProvenanceRef


class NormalizedCommunication(BaseModel):
    """Normalised buyer/supplier correspondence metadata and provisional holds."""

    direction: CommunicationDirection
    sender_email_raw: str | None = None
    sender_email_normalized: str | None = None
    recipient_email_raw: str | None = None
    recipient_email_normalized: str | None = None
    sent_date: NormalizedDate | None = None
    subject: str | None = None
    stated_facts: list[str] = Field(default_factory=list)
    holds: list[NormalizedHoldOrDeduction] = Field(default_factory=list)


class NormalizedUncertainty(BaseModel):
    """Preserved uncertainty, annotation, or caveat with full bundle/document provenance."""

    category: UncertaintyCategory
    description: str
    stated_value: str | None = None
    is_signed: bool | None = None
    is_dated: bool | None = None
    is_binding: bool | None = None
    provenance: ProvenanceRef


class NormalizedDocument(BaseModel):
    """Normalised internal representation of one ExtractedDocument with full provenance."""

    bundle_id: str
    source_filename: str
    document_id: str = Field(
        description="Globally unique ID across bundles ('<bundle_id>:<original_document_id>').",
    )
    original_document_id: str
    document_type: DocumentType
    document_type_label: str | None = None
    page_numbers: list[int] = Field(min_length=1)
    shares_page_with_other_documents: bool = False
    region_hint: str | None = None
    extraction_warnings: list[str] = Field(default_factory=list)

    primary_reference: NormalizedReference | None = None
    references: list[NormalizedReference] = Field(default_factory=list)
    document_date: NormalizedDate | None = None
    document_disclaimers: list[str] = Field(default_factory=list)

    buyer: NormalizedParty | None = None
    supplier: NormalizedParty | None = None
    delivery_due_date: NormalizedDate | None = None
    split_delivery_rule: str | None = None
    payment_terms: str | None = None

    transaction: NormalizedTransactionTotals | None = None
    delivery: NormalizedDeliveryEvidence | None = None
    payments: list[NormalizedPaymentEvidence] = Field(default_factory=list)
    communication: NormalizedCommunication | None = None
    holds: list[NormalizedHoldOrDeduction] = Field(default_factory=list)
    uncertainties: list[NormalizedUncertainty] = Field(default_factory=list)

    field_provenance: list[FieldProvenance] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    normalisation_warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Cross-Document Matching Models
# ---------------------------------------------------------------------------


class DocumentLink(BaseModel):
    """Explicit, candidate, or human-confirmed link between two normalised documents."""

    link_id: str
    source_document_id: str
    target_document_id: str
    match_rule: MatchRule
    matched_reference_type: ReferenceType | None = None
    matched_value: str | None = None
    status: LinkStatus
    confidence: MatchConfidence
    rule_basis: str
    review_decision_id: str | None = Field(
        default=None,
        description="Immutable human review decision ID when this link was confirmed via review.",
    )
    provenance: list[ProvenanceRef] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class MatchConflict(BaseModel):
    """Conflict preventing or annotating a link between documents."""

    conflict_id: str
    conflict_type: ConflictType
    document_ids: list[str]
    description: str
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class AmbiguousMatch(BaseModel):
    """Non-auto-linked candidate match preserved for review instead of forcing a merge."""

    ambiguity_id: str
    document_id: str
    candidate_document_ids: list[str] = Field(default_factory=list)
    candidate_group_ids: list[str] = Field(default_factory=list)
    match_rule: MatchRule
    confidence: MatchConfidence
    auto_linked: Literal[False] = False
    reason: str
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class UnmatchedDocument(BaseModel):
    """Document not linked into any transaction group, with explicit explanation."""

    document_id: str
    bundle_id: str
    source_filename: str
    document_type: DocumentType
    page_numbers: list[int]
    reason: str
    explicit_references_present: list[str] = Field(default_factory=list)
    candidate_group_ids: list[str] = Field(default_factory=list)
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class EvidenceObservation(BaseModel):
    """Neutral factual observation across linked evidence (no legal/financial conclusions)."""

    observation_type: ObservationType
    description: str
    document_ids: list[str] = Field(default_factory=list)
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class MissingEvidenceItem(BaseModel):
    """Expected or explicitly cited supporting document absent from the matched group."""

    category: str
    description: str
    referenced_by: list[ProvenanceRef] = Field(default_factory=list)


class MatchedTransactionGroup(BaseModel):
    """Group of >=2 documents linked by validated exact explicit references.

    A transaction group may be incomplete. It preserves all evidence neutrally
    without computing payable amounts, balances, or legal determinations.
    """

    transaction_id: str
    is_complete_evidence_chain: bool = Field(
        description=(
            "False when any standard evidence category (PO, valid invoice, delivery receipt, "
            "bank-confirmed settlement) is absent or unconfirmed."
        ),
    )
    anchor_references: list[NormalizedReference] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list)

    purchase_orders: list[str] = Field(default_factory=list)
    invoices: list[str] = Field(default_factory=list)
    delivery_receipts: list[str] = Field(default_factory=list)
    payment_advices: list[str] = Field(default_factory=list)
    bank_confirmations: list[str] = Field(default_factory=list)
    correspondence: list[str] = Field(default_factory=list)
    other_documents: list[str] = Field(default_factory=list)

    unconfirmed_payment_advices: list[NormalizedPaymentEvidence] = Field(default_factory=list)
    confirmed_bank_settlements: list[NormalizedPaymentEvidence] = Field(default_factory=list)
    provisional_holds: list[NormalizedHoldOrDeduction] = Field(default_factory=list)
    approved_deductions: list[NormalizedHoldOrDeduction] = Field(default_factory=list)

    links: list[DocumentLink] = Field(default_factory=list)
    conflicts: list[MatchConflict] = Field(default_factory=list)
    observations: list[EvidenceObservation] = Field(default_factory=list)
    missing_evidence: list[MissingEvidenceItem] = Field(default_factory=list)
    source_pages_by_document: dict[str, list[int]] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# API Request & Response Models
# ---------------------------------------------------------------------------


class MatchingRequest(BaseModel):
    """Input payload accepting either one v2.0 extraction or multiple extraction bundles."""

    extraction: DocumentExtractionResponse | None = Field(
        default=None,
        description="Single schema v2.0 DocumentExtractionResponse.",
    )
    extractions: list[DocumentExtractionResponse] | None = Field(
        default=None,
        description="Multiple schema v2.0 DocumentExtractionResponse bundles (e.g. separate PDFs).",
    )

    @model_validator(mode="after")
    def _validate_one_input_mode(self) -> "MatchingRequest":
        has_single = self.extraction is not None
        has_multi = self.extractions is not None and len(self.extractions) > 0
        if has_single == has_multi:
            raise ValueError(
                "Provide either 'extraction' (single v2.0 response) or a non-empty 'extractions' list, not both."
            )
        return self

    def get_bundles(self) -> list[DocumentExtractionResponse]:
        """Return the ordered list of extraction bundles."""
        if self.extraction is not None:
            return [self.extraction]
        return list(self.extractions or [])


class MatchingResponse(BaseModel):
    """Deterministic response returned by POST /documents/match."""

    schema_version: str = Field(default="1.0")
    input_bundle_count: int = Field(ge=1)
    input_document_count: int = Field(ge=0)
    normalized_documents: list[NormalizedDocument] = Field(default_factory=list)
    transaction_groups: list[MatchedTransactionGroup] = Field(default_factory=list)
    unmatched_documents: list[UnmatchedDocument] = Field(default_factory=list)
    ambiguous_matches: list[AmbiguousMatch] = Field(default_factory=list)
    conflicts: list[MatchConflict] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


__all__ = [
    "AmbiguousMatch",
    "ConflictType",
    "CurrencyParseStatus",
    "DateParseStatus",
    "DocumentLink",
    "EvidenceObservation",
    "HoldAgreementStatus",
    "LinkStatus",
    "MatchConfidence",
    "MatchConflict",
    "MatchRule",
    "MatchedTransactionGroup",
    "MatchingRequest",
    "MatchingResponse",
    "MissingEvidenceItem",
    "NormalizedCommunication",
    "NormalizedCurrency",
    "NormalizedDate",
    "NormalizedDecimal",
    "NormalizedDeliveryEvidence",
    "NormalizedDeliveryLot",
    "NormalizedDocument",
    "NormalizedHoldOrDeduction",
    "NormalizedLineItem",
    "NormalizedParty",
    "NormalizedPaymentEvidence",
    "NormalizedReference",
    "NormalizedTransactionTotals",
    "NormalizedUncertainty",
    "ObservationType",
    "PaymentConfirmationClass",
    "ProvenanceRef",
    "ReferenceType",
    "UnmatchedDocument",
]
