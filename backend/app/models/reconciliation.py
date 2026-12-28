"""Pydantic models for Evidence-Based Reconciliation Engine v1.0.

Reuses provenance, availability, and requirement primitives from
``app.models.evidence_graph``, ``app.models.matching``, and ``app.models.documents``.

Strict non-goals enforced by this schema:
- No final payable amount, balance due, or net settlement calculation.
- No legal, contractual, or accounting verdict.
- Unmatched documents remain strictly inside ``unresolved_evidence`` and are never
  merged into confirmed transaction-level calculations.
"""

from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from app.models.documents import DocumentType
from app.models.evidence_graph import (
    AvailableUnlinkedEvidence,
    EvidenceAvailabilityStatus,
    MissingEvidenceRequirement,
    TransactionEvidenceStatus,
)
from app.models.matching import (
    HoldAgreementStatus,
    PaymentConfirmationClass,
    ProvenanceRef,
)


class ReconciliationStatus(str, Enum):
    """Evidence-focused reconciliation status (never a legal or settlement verdict)."""

    INCOMPLETE_EVIDENCE = "incomplete_evidence"
    DISCREPANCIES_IDENTIFIED = "discrepancies_identified"
    UNRESOLVED_QUESTIONS_OPEN = "unresolved_questions_open"
    EVIDENCE_ALIGNED = "evidence_aligned"


class InvoiceTaxValidityStatus(str, Enum):
    """Explicit tax-validity status distinct from whether an invoice document is supplied."""

    VALID_TAX_INVOICE = "valid_tax_invoice"
    SUPPLIED_NOT_TAX_VALID = "supplied_not_tax_valid"
    TAX_VALIDITY_UNCONFIRMED = "tax_validity_unconfirmed"
    NO_INVOICE_SUPPLIED = "no_invoice_supplied"


class EvidenceConfidenceLevel(str, Enum):
    """Deterministic epistemic confidence level for reconciled evidence items."""

    DIRECT_CONFIRMED_LINKED = "direct_confirmed_linked"
    DIRECT_UNLINKED = "direct_unlinked"
    UNCONFIRMED_PAYER_ADVICE = "unconfirmed_payer_advice"
    PROVISIONAL_UNAGREED = "provisional_unagreed"
    UNVERIFIED_HANDWRITTEN = "unverified_handwritten"
    REPORTED_SECONDARY = "reported_secondary"


class LineItemMatchBasis(str, Enum):
    """Explicit deterministic rule used to pair PO and invoice line items."""

    EXACT_CANONICAL_DESCRIPTION = "exact_canonical_description"
    UNMATCHED_PO_LINE = "unmatched_po_line"
    UNMATCHED_INVOICE_LINE = "unmatched_invoice_line"
    AMBIGUOUS_DUPLICATE_DESCRIPTION = "ambiguous_duplicate_description"


class DiscrepancyCategory(str, Enum):
    """Traceable factual discrepancy categories."""

    QUANTITY_MISMATCH = "quantity_mismatch"
    UNIT_MISMATCH = "unit_mismatch"
    UNIT_PRICE_MISMATCH = "unit_price_mismatch"
    LINE_TOTAL_MISMATCH = "line_total_mismatch"
    TOTAL_AMOUNT_MISMATCH = "total_amount_mismatch"
    DESCRIPTION_UNMATCHED = "description_unmatched"
    CURRENCY_MISMATCH = "currency_mismatch"
    DISPATCH_VS_RECEIPT_SHORTAGE = "dispatch_vs_receipt_shortage"
    ORDERED_VS_DISPATCHED_MISMATCH = "ordered_vs_dispatched_mismatch"
    ORDERED_VS_RECEIVED_MISMATCH = "ordered_vs_received_mismatch"
    UNVERIFIED_HANDWRITTEN_CONTRADICTION = "unverified_handwritten_contradiction"
    DAMAGED_GOODS = "damaged_goods"
    PENDING_LOT_COUNT = "pending_lot_count"
    DUPLICATE_PAYMENT_UTR = "duplicate_payment_utr"
    NON_TAX_INVOICE_DISCLAIMER = "non_tax_invoice_disclaimer"
    CONFLICTING_REFERENCE = "conflicting_reference"


# ---------------------------------------------------------------------------
# Discrepancies & Unresolved Questions
# ---------------------------------------------------------------------------


class ReconciliationDiscrepancy(BaseModel):
    """Traceable factual discrepancy preserved without automatic resolution."""

    discrepancy_id: str
    category: DiscrepancyCategory
    scope: Literal["transaction", "unresolved_evidence"]
    transaction_id: str | None = None
    document_ids: list[str] = Field(default_factory=list)
    description: str
    expected_or_primary_value: str | None = None
    observed_or_comparing_value: str | None = None
    delta_value: str | None = Field(
        default=None,
        description="Purely factual numeric difference (never a payable or deduction verdict).",
    )
    confidence: EvidenceConfidenceLevel
    epistemic_status: str
    resolved: Literal[False] = False
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class UnresolvedQuestion(BaseModel):
    """Actionable question requiring human review or additional primary evidence."""

    question_id: str
    category: str
    priority: Literal["high", "medium", "low"]
    scope: Literal["transaction", "unresolved_evidence"]
    transaction_id: str | None = None
    related_document_ids: list[str] = Field(default_factory=list)
    question: str
    reason: str
    required_evidence: list[str] = Field(default_factory=list)
    provenance: list[ProvenanceRef] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Commercial Order & Invoice Comparison Models
# ---------------------------------------------------------------------------


class CommercialLineItemEvidence(BaseModel):
    """Grounded PO or invoice line item evidence."""

    evidence_node_id: str
    document_id: str
    document_type: DocumentType
    item_description: str | None = None
    quantity: Decimal | None = None
    unit_raw: str | None = None
    unit_canonical: str | None = None
    unit_price: Decimal | None = None
    line_total: Decimal | None = None
    lot_reference: str | None = None
    confidence: EvidenceConfidenceLevel
    epistemic_status: str
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class LineItemComparison(BaseModel):
    """Deterministic line-item comparison between PO and invoice using exact description rules."""

    comparison_id: str
    match_basis: LineItemMatchBasis
    po_line: CommercialLineItemEvidence | None = None
    invoice_line: CommercialLineItemEvidence | None = None
    description_exact_match: bool
    quantity_matches: bool | None = None
    unit_matches: bool | None = None
    unit_price_matches: bool | None = None
    line_total_matches: bool | None = None
    differences: list[str] = Field(default_factory=list)
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class CommercialDocumentTotal(BaseModel):
    """Stated commercial totals from a PO or invoice document."""

    evidence_node_id: str
    document_id: str
    document_type: DocumentType
    subtotal: Decimal | None = None
    tax_amount: Decimal | None = None
    tax_note: str | None = None
    total_amount: Decimal | None = None
    currency_raw: str | None = None
    currency_iso: str | None = None
    is_valid_tax_invoice: bool | None = None
    disclaimers: list[str] = Field(default_factory=list)
    confidence: EvidenceConfidenceLevel
    epistemic_status: str
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class InvoiceEvidenceAssessment(BaseModel):
    """Distinguishes invoice document presence from tax-invoice validity and requirement satisfaction."""

    invoice_document_supplied: bool = Field(
        description="True when an invoice document is supplied and linked to this transaction.",
    )
    invoice_availability_status: EvidenceAvailabilityStatus = Field(
        description="Whether an invoice document is confirmed_linked, supplied_but_unlinked, or not_supplied.",
    )
    confirmed_invoice_document_ids: list[str] = Field(default_factory=list)
    available_unlinked_invoice_document_ids: list[str] = Field(default_factory=list)
    tax_validity_status: InvoiceTaxValidityStatus
    valid_tax_invoice_requirement_satisfied: bool = Field(
        description="True only when a valid tax invoice without non-tax disclaimers is confirmed linked.",
    )
    non_tax_disclaimers: list[str] = Field(default_factory=list)
    disclaimer_provenance: list[ProvenanceRef] = Field(default_factory=list)
    reason: str
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class CommercialComparison(BaseModel):
    """Commercial comparison across confirmed PO and invoice documents."""

    purchase_order_document_ids: list[str] = Field(default_factory=list)
    invoice_document_ids: list[str] = Field(default_factory=list)
    invoice_assessment: InvoiceEvidenceAssessment
    ordered_totals: list[CommercialDocumentTotal] = Field(default_factory=list)
    invoiced_totals: list[CommercialDocumentTotal] = Field(default_factory=list)
    ordered_quantity_total: Decimal | None = None
    ordered_quantity_unit: str | None = None
    invoiced_quantity_total: Decimal | None = None
    invoiced_quantity_unit: str | None = None
    line_item_comparisons: list[LineItemComparison] = Field(default_factory=list)
    discrepancies: list[ReconciliationDiscrepancy] = Field(default_factory=list)
    provenance: list[ProvenanceRef] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Delivery, Dispatch & Physical Receipt Models
# ---------------------------------------------------------------------------


class LotEvidenceRecord(BaseModel):
    """Lot-level dispatch and receipt observation."""

    evidence_node_id: str
    document_id: str
    lot_name: str | None = None
    dispatched_quantity: Decimal | None = None
    received_quantity: Decimal | None = None
    is_count_pending: bool
    status_note: str | None = None
    epistemic_status: str
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class UnverifiedQuantityEvidence(BaseModel):
    """Unsigned, undated, or handwritten quantity preserved strictly as unverified evidence."""

    uncertainty_node_id: str
    document_id: str
    stated_value: str
    numeric_value: Decimal | None = None
    description: str
    is_signed: bool | None = None
    is_dated: bool | None = None
    is_binding: bool | None = None
    confidence: EvidenceConfidenceLevel = EvidenceConfidenceLevel.UNVERIFIED_HANDWRITTEN
    epistemic_status: str = "unverified_handwritten"
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class DeliveryEvidenceRecord(BaseModel):
    """Primary delivery challan / warehouse receipt evidence keeping acceptance states separate."""

    document_id: str
    bundle_id: str
    source_filename: str
    page_numbers: list[int] = Field(default_factory=list)
    match_status: Literal["matched", "unmatched"]
    challan_reference: str | None = None
    dispatch_date: str | None = None
    receipt_date: str | None = None
    dispatched_quantity: Decimal | None = None
    physically_received_quantity: Decimal | None = None
    damaged_quantity: Decimal | None = None
    quality_acceptance_status: Literal[
        "not_evidenced", "evidenced", "disclaimed_by_receipt_clause"
    ]
    final_quantity_acceptance_status: Literal[
        "not_evidenced", "evidenced", "disclaimed_by_receipt_clause"
    ]
    acceptance_scope_clause: str | None = None
    lots: list[LotEvidenceRecord] = Field(default_factory=list)
    unverified_quantities: list[UnverifiedQuantityEvidence] = Field(default_factory=list)
    missing_supporting_documents: list[str] = Field(default_factory=list)
    confidence: EvidenceConfidenceLevel
    epistemic_status: str
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class DeliveryComparison(BaseModel):
    """Delivery comparison strictly over confirmed-linked delivery records for a transaction."""

    confirmed_delivery_records: list[DeliveryEvidenceRecord] = Field(default_factory=list)
    dispatched_quantity_total: Decimal | None = None
    physically_received_quantity_total: Decimal | None = None
    damaged_quantity_total: Decimal | None = None
    quality_acceptance_evidenced: bool = False
    final_quantity_acceptance_evidenced: bool = False
    discrepancies: list[ReconciliationDiscrepancy] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Payment Evidence Models
# ---------------------------------------------------------------------------


class PaymentEvidenceItem(BaseModel):
    """Individual payment record keeping payer-side advice distinct from bank settlement."""

    evidence_node_id: str
    document_id: str
    match_status: Literal["matched", "unmatched"]
    payment_label: str | None = None
    payment_reference_raw: str | None = None
    payment_reference_canonical: str | None = None
    payment_date: str | None = None
    amount: Decimal | None = None
    currency_raw: str | None = None
    currency_iso: str | None = None
    stated_status: str | None = None
    evidence_source: str | None = None
    confirmation_class: PaymentConfirmationClass
    is_bank_confirmed: bool | None = None
    confirmation_note: str | None = None
    is_duplicate_utr: bool = False
    duplicate_of_evidence_node_id: str | None = None
    duplicate_of_document_id: str | None = None
    duplicate_of_transaction_id: str | None = None
    confidence: EvidenceConfidenceLevel
    epistemic_status: str
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class DuplicateUtrOccurrence(BaseModel):
    """Single source occurrence of a globally duplicated UTR with full bundle/document provenance."""

    evidence_node_id: str
    document_id: str
    bundle_id: str
    source_filename: str
    page_numbers: list[int] = Field(default_factory=list)
    match_status: Literal["matched", "unmatched"]
    transaction_id: str | None = None
    payment_label: str | None = None
    amount: Decimal | None = None
    currency_iso: str | None = None
    confirmation_class: PaymentConfirmationClass
    is_primary_retained: bool
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class GlobalDuplicateUtrFinding(BaseModel):
    """Request-wide duplicate UTR finding spanning documents, transactions, bundles, or match states."""

    finding_id: str
    utr_canonical: str
    confirmation_bucket: Literal["bank_confirmed", "unconfirmed_advice"]
    occurrence_count: int = Field(ge=2)
    primary_occurrence: DuplicateUtrOccurrence
    duplicate_occurrences: list[DuplicateUtrOccurrence] = Field(min_length=1)
    spans_multiple_documents: bool
    spans_multiple_transactions: bool
    spans_multiple_bundles: bool
    spans_matched_and_unmatched: bool
    description: str
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class PaymentEvidenceSummary(BaseModel):
    """Payment evidence summary with global duplicate UTR protection and zero settlement inference."""

    confirmed_bank_settlements: list[PaymentEvidenceItem] = Field(default_factory=list)
    unconfirmed_payment_advices: list[PaymentEvidenceItem] = Field(default_factory=list)
    duplicate_utr_entries: list[PaymentEvidenceItem] = Field(default_factory=list)
    reported_secondary_payments: list[PaymentEvidenceItem] = Field(default_factory=list)
    distinct_utr_references: list[str] = Field(default_factory=list)
    bank_confirmation_status: Literal[
        "confirmed", "unconfirmed_advice_only", "duplicate_only", "none_present"
    ]


# ---------------------------------------------------------------------------
# Holds & Deductions Models
# ---------------------------------------------------------------------------


class HoldOrDeductionItem(BaseModel):
    """Provisional hold or approved deduction item (never auto-subtracted from an invoice)."""

    evidence_node_id: str
    document_id: str
    match_status: Literal["matched", "unmatched"]
    amount: Decimal | None = None
    currency_raw: str | None = None
    currency_iso: str | None = None
    reason: str | None = None
    agreement_status: HoldAgreementStatus
    is_provisional: bool | None = None
    is_agreed_deduction: bool | None = None
    missing_supporting_documents: list[str] = Field(default_factory=list)
    confidence: EvidenceConfidenceLevel
    epistemic_status: str
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class HoldsAndDeductionsSummary(BaseModel):
    """Holds and deductions strictly separated by agreement status."""

    provisional_holds: list[HoldOrDeductionItem] = Field(default_factory=list)
    approved_deductions: list[HoldOrDeductionItem] = Field(default_factory=list)
    unspecified_or_disputed_holds: list[HoldOrDeductionItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Unresolved / Unmatched Evidence Section (Strictly Outside Confirmed Cases)
# ---------------------------------------------------------------------------


class ReportedSecondaryEvidenceItem(BaseModel):
    """Secondary reported quantity/payment figure preserved without primary double-counting."""

    evidence_node_id: str
    document_id: str
    kind: str
    label: str
    reported_source_note: str | None = None
    attributes: dict[str, str | int | float | bool | list[str] | None] = Field(default_factory=dict)
    confidence: EvidenceConfidenceLevel = EvidenceConfidenceLevel.REPORTED_SECONDARY
    epistemic_status: str = "reported_secondary_reference"
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class UnmatchedDocumentRelevance(BaseModel):
    """Unmatched document overview showing potential candidate relevance without merging."""

    document_id: str
    bundle_id: str
    source_filename: str
    document_type: DocumentType
    page_numbers: list[int] = Field(default_factory=list)
    unmatched_reason: str | None = None
    explicit_references: list[str] = Field(default_factory=list)
    candidate_transaction_ids: list[str] = Field(default_factory=list)
    candidate_supporting_signals: list[str] = Field(default_factory=list)
    provenance: ProvenanceRef


class UnresolvedEvidenceSection(BaseModel):
    """All unmatched documents and their evidence, strictly separated from confirmed transactions."""

    unmatched_documents: list[UnmatchedDocumentRelevance] = Field(default_factory=list)
    delivery_records: list[DeliveryEvidenceRecord] = Field(default_factory=list)
    payment_evidence: PaymentEvidenceSummary = Field(
        default_factory=lambda: PaymentEvidenceSummary(bank_confirmation_status="none_present")
    )
    holds_and_deductions: HoldsAndDeductionsSummary = Field(
        default_factory=HoldsAndDeductionsSummary
    )
    reported_secondary_evidence: list[ReportedSecondaryEvidenceItem] = Field(default_factory=list)
    discrepancies: list[ReconciliationDiscrepancy] = Field(default_factory=list)
    missing_evidence_requirements: list[MissingEvidenceRequirement] = Field(default_factory=list)
    unresolved_questions: list[UnresolvedQuestion] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Confirmed Reconciliation Case & Top-Level Report
# ---------------------------------------------------------------------------


class TransactionReconciliationCase(BaseModel):
    """Reconciliation case built strictly from explicitly linked confirmed documents."""

    case_id: str
    transaction_id: str
    status: ReconciliationStatus
    is_complete_evidence_chain: bool
    anchor_references: list[str] = Field(default_factory=list)
    confirmed_document_ids: list[str] = Field(default_factory=list)

    commercial_comparison: CommercialComparison
    delivery_comparison: DeliveryComparison
    payment_evidence: PaymentEvidenceSummary
    holds_and_deductions: HoldsAndDeductionsSummary
    reported_secondary_evidence: list[ReportedSecondaryEvidenceItem] = Field(default_factory=list)

    evidence_availability: list[TransactionEvidenceStatus] = Field(default_factory=list)
    available_unlinked_evidence: list[AvailableUnlinkedEvidence] = Field(default_factory=list)
    missing_evidence_requirements: list[MissingEvidenceRequirement] = Field(default_factory=list)

    discrepancies: list[ReconciliationDiscrepancy] = Field(default_factory=list)
    unresolved_questions: list[UnresolvedQuestion] = Field(default_factory=list)
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class ReconciliationSummary(BaseModel):
    """Structural counts only (no payable amounts, balances, or settlement verdicts)."""

    transaction_case_count: int = Field(ge=0)
    confirmed_document_count: int = Field(ge=0)
    unmatched_document_count: int = Field(ge=0)
    transaction_discrepancy_count: int = Field(ge=0)
    unresolved_evidence_discrepancy_count: int = Field(ge=0)
    unresolved_question_count: int = Field(ge=0)
    missing_evidence_requirement_count: int = Field(ge=0)
    available_unlinked_evidence_count: int = Field(ge=0)
    confirmed_bank_settlement_count: int = Field(ge=0)
    unconfirmed_payment_advice_count: int = Field(ge=0)
    duplicate_utr_count: int = Field(ge=0)
    provisional_hold_count: int = Field(ge=0)
    approved_deduction_count: int = Field(ge=0)
    reconciliation_verdict_withheld_reason: str = Field(
        default=(
            "Evidence-Based Reconciliation Engine v1.0 reports traceable evidence comparisons, "
            "discrepancies, and unresolved questions only; no payable amount, balance, or "
            "legal/accounting settlement verdict is computed."
        ),
    )


class ReconciliationReport(BaseModel):
    """Deterministic reconciliation report returned by POST /documents/reconcile."""

    schema_version: str = Field(default="1.0")
    input_bundle_count: int = Field(ge=1)
    input_document_count: int = Field(ge=0)
    summary: ReconciliationSummary
    transaction_cases: list[TransactionReconciliationCase] = Field(default_factory=list)
    unresolved_evidence: UnresolvedEvidenceSection
    global_duplicate_utrs: list[GlobalDuplicateUtrFinding] = Field(
        default_factory=list,
        description=(
            "Duplicate UTR occurrences detected across the entire reconciliation request "
            "(spanning multiple documents, transactions, bundles, and matched/unmatched evidence)."
        ),
    )
    all_missing_evidence_requirements: list[MissingEvidenceRequirement] = Field(
        default_factory=list
    )
    warnings: list[str] = Field(default_factory=list)


__all__ = [
    "CommercialComparison",
    "CommercialDocumentTotal",
    "CommercialLineItemEvidence",
    "DeliveryComparison",
    "DeliveryEvidenceRecord",
    "DiscrepancyCategory",
    "DuplicateUtrOccurrence",
    "EvidenceConfidenceLevel",
    "GlobalDuplicateUtrFinding",
    "HoldOrDeductionItem",
    "HoldsAndDeductionsSummary",
    "InvoiceEvidenceAssessment",
    "InvoiceTaxValidityStatus",
    "LineItemComparison",
    "LineItemMatchBasis",
    "LotEvidenceRecord",
    "PaymentEvidenceItem",
    "PaymentEvidenceSummary",
    "ReconciliationDiscrepancy",
    "ReconciliationReport",
    "ReconciliationStatus",
    "ReconciliationSummary",
    "ReportedSecondaryEvidenceItem",
    "TransactionReconciliationCase",
    "UnmatchedDocumentRelevance",
    "UnresolvedEvidenceSection",
    "UnresolvedQuestion",
    "UnverifiedQuantityEvidence",
]
