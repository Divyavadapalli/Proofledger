"""Pydantic models for the deterministic Transaction Evidence Graph.

Reuses provenance and classification primitives from ``app.models.matching`` and
``app.models.documents``. Enforces strict non-goals:
- No payable amount, balance due, or settlement calculations.
- No legal, contractual, or accounting determinations.
- No automatic resolution of contradictory or uncertain evidence.
- Unmatched documents are never placed inside confirmed transaction groups.
- Available but unlinked evidence is never falsely reported as missing.
- Secondary reported figures are never counted as independent primary evidence.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from app.models.documents import DocumentType, FieldProvenance
from app.models.matching import (
    MatchConfidence,
    MatchRule,
    ProvenanceRef,
    ReferenceType,
)


class EvidenceAvailabilityStatus(str, Enum):
    """Distinguishes truly missing evidence from supplied-but-unlinked and linked evidence."""

    NOT_SUPPLIED = "not_supplied"
    SUPPLIED_BUT_UNLINKED = "supplied_but_unlinked"
    CONFIRMED_LINKED = "confirmed_linked"


class EvidenceOrigin(str, Enum):
    """Distinguishes direct primary document records from secondary reported references."""

    DIRECT_PRIMARY = "direct_primary"
    REPORTED_SECONDARY = "reported_secondary"


class EvidenceNodeKind(str, Enum):
    """Typed factual evidence node categories extracted from normalised documents."""

    COMMERCIAL_TOTAL = "commercial_total"
    LINE_ITEM = "line_item"
    DELIVERY_DISPATCH = "delivery_dispatch"
    DELIVERY_RECEIPT_COUNT = "delivery_receipt_count"
    DELIVERY_LOT = "delivery_lot"
    REPORTED_DELIVERY_EVIDENCE = "reported_delivery_evidence"
    UNCONFIRMED_PAYMENT_ADVICE = "unconfirmed_payment_advice"
    BANK_CONFIRMED_SETTLEMENT = "bank_confirmed_settlement"
    REPORTED_PAYMENT_EVIDENCE = "reported_payment_evidence"
    PROVISIONAL_HOLD = "provisional_hold"
    APPROVED_DEDUCTION = "approved_deduction"
    CORRESPONDENCE_STATEMENT = "correspondence_statement"
    DOCUMENT_DISCLAIMER = "document_disclaimer"


class ConfirmedEdgeType(str, Enum):
    """Confirmed structural, explicit-reference, and human-confirmed graph edge types."""

    TRANSACTION_INCLUDES_DOCUMENT = "transaction_includes_document"
    EXPLICIT_REFERENCE_LINK = "explicit_reference_link"
    HUMAN_CONFIRMED_LINK = "human_confirmed_link"
    DOCUMENT_CONTAINS_EVIDENCE = "document_contains_evidence"
    DOCUMENT_HAS_UNCERTAINTY = "document_has_uncertainty"
    EVIDENCE_HAS_UNCERTAINTY = "evidence_has_uncertainty"
    REQUIRES_MISSING_EVIDENCE = "requires_missing_evidence"


class CandidateEdgeType(str, Enum):
    """Non-confirmed candidate or conflicting relationship edge types."""

    CANDIDATE_TRANSACTION_MEMBERSHIP = "candidate_transaction_membership"
    CANDIDATE_DOCUMENT_LINK = "candidate_document_link"
    CONFLICTING_REFERENCE_LINK = "conflicting_reference_link"


# ---------------------------------------------------------------------------
# Graph Nodes & Availability Status
# ---------------------------------------------------------------------------


class TransactionEvidenceStatus(BaseModel):
    """Availability status of an expected evidence category for a transaction."""

    category: str
    status: EvidenceAvailabilityStatus
    confirmed_document_ids: list[str] = Field(default_factory=list)
    available_unlinked_document_ids: list[str] = Field(default_factory=list)
    reason: str
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class AvailableUnlinkedEvidence(BaseModel):
    """Evidence supplied in the input that is NOT explicitly linked to a transaction.

    Distinct from ``MissingEvidenceRequirement`` (which represents truly unsupplied evidence).
    """

    item_id: str = Field(description="Deterministic ID (e.g. 'unlinked:1').")
    category: str = Field(
        description="Evidence category (e.g. 'delivery_receipt', 'payment_evidence').",
    )
    availability_status: Literal["supplied_but_unlinked"] = "supplied_but_unlinked"
    target_transaction_node_id: str
    transaction_id: str
    available_document_ids: list[str] = Field(min_length=1)
    description: str
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class TransactionNode(BaseModel):
    """Confirmed transaction group node containing ONLY explicitly linked documents."""

    node_id: str = Field(description="Deterministic node ID (e.g. 'node:txn:txn_1').")
    transaction_id: str = Field(description="Matching transaction group ID (e.g. 'txn_1').")
    is_complete_evidence_chain: bool
    anchor_references: list[str] = Field(
        default_factory=list,
        description="Explicit canonical references anchoring this transaction group.",
    )
    confirmed_document_ids: list[str] = Field(
        default_factory=list,
        description="Unique document IDs confirmed inside this transaction group.",
    )
    document_roles: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Confirmed document IDs grouped by document role.",
    )
    evidence_availability: list[TransactionEvidenceStatus] = Field(
        default_factory=list,
        description="Per-category status distinguishing confirmed_linked, supplied_but_unlinked, and not_supplied.",
    )
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class DocumentNode(BaseModel):
    """Document node representing either a matched or unmatched normalised document."""

    node_id: str = Field(description="Deterministic node ID (e.g. 'node:doc:bundle_1:doc_1').")
    document_id: str = Field(description="Globally unique document ID across bundles.")
    original_document_id: str = Field(description="Original document ID within its bundle.")
    bundle_id: str
    source_filename: str
    document_type: DocumentType
    document_type_label: str | None = None
    page_numbers: list[int] = Field(min_length=1)
    match_status: Literal["matched", "unmatched"]
    transaction_id: str | None = Field(
        default=None,
        description="Confirmed transaction_id when matched; always null when unmatched.",
    )
    unmatched_reason: str | None = Field(
        default=None,
        description="Explanation of why the document could not be linked when unmatched.",
    )
    primary_reference: str | None = None
    explicit_references: list[str] = Field(default_factory=list)
    shares_page_with_other_documents: bool = False
    region_hint: str | None = None
    provenance: ProvenanceRef
    field_provenance: list[FieldProvenance] = Field(default_factory=list)


class EvidenceNode(BaseModel):
    """Discrete grounded factual evidence item attached to a document node."""

    node_id: str = Field(description="Deterministic evidence node ID.")
    kind: EvidenceNodeKind
    evidence_origin: EvidenceOrigin = Field(
        description=(
            "Whether this fact was recorded directly in a primary source document "
            "(direct_primary) or merely reported/restated by another document (reported_secondary)."
        ),
    )
    is_independent_primary_evidence: bool = Field(
        description=(
            "True for direct primary records; False for secondary reported references so "
            "downstream consumers never double-count reported figures as independent evidence."
        ),
    )
    reported_source_note: str | None = Field(
        default=None,
        description="Explicit provenance note when evidence_origin is reported_secondary.",
    )
    document_id: str = Field(description="Owning unique document ID.")
    transaction_id: str | None = Field(
        default=None,
        description="Confirmed transaction_id of owning document, or null if unmatched.",
    )
    label: str = Field(description="Concise factual summary of this evidence item.")
    epistemic_status: str = Field(
        description=(
            "Epistemic status label (e.g. 'recorded', 'reported_secondary_reference', "
            "'unconfirmed_payer_advice', 'bank_confirmed_settlement', 'provisional_unagreed', "
            "'approved_deduction', 'pending', 'disclaimer')."
        ),
    )
    attributes: dict[str, str | int | float | bool | list[str] | None] = Field(
        default_factory=dict,
        description="Structured factual attributes (original extracted values preserved intact).",
    )
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class ContradictionOrUncertaintyNode(BaseModel):
    """Explicit unresolved contradiction, conflict, or uncertainty node."""

    node_id: str = Field(description="Deterministic node ID (e.g. 'node:contra:1' or 'node:unc:1').")
    node_kind: Literal["contradiction", "uncertainty", "conflict"]
    category: str = Field(description="Machine-readable contradiction/uncertainty category.")
    description: str
    resolved: Literal[False] = False
    related_document_ids: list[str] = Field(default_factory=list)
    related_evidence_node_ids: list[str] = Field(default_factory=list)
    transaction_id: str | None = Field(
        default=None,
        description="Confirmed transaction_id when scoped to a transaction group, else null.",
    )
    stated_value: str | None = None
    is_signed: bool | None = None
    is_dated: bool | None = None
    is_binding: bool | None = None
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class MissingEvidenceRequirement(BaseModel):
    """Truly unsupplied document or supporting artefact (never a fabricated document node)."""

    requirement_id: str = Field(description="Deterministic requirement ID (e.g. 'req:1').")
    category: str = Field(
        description="Missing artefact category (e.g. 'valid_tax_invoice', 'supplier_bank_confirmation', 'quality_report').",
    )
    availability_status: Literal["not_supplied"] = "not_supplied"
    description: str
    scope: Literal["transaction", "document"]
    target_node_id: str = Field(
        description="Transaction node ID or document node ID that requires this missing evidence.",
    )
    transaction_id: str | None = None
    related_document_ids: list[str] = Field(default_factory=list)
    provenance: list[ProvenanceRef] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Graph Edges (Confirmed vs. Candidate Strictly Separated)
# ---------------------------------------------------------------------------


class ConfirmedEdge(BaseModel):
    """Confirmed structural, explicit-reference, or human-confirmed edge in the evidence graph."""

    edge_id: str
    edge_type: ConfirmedEdgeType
    source_node_id: str
    target_node_id: str
    is_confirmed: Literal[True] = True
    match_rule: MatchRule | None = None
    matched_reference_type: ReferenceType | None = None
    matched_value: str | None = None
    confidence: MatchConfidence | None = None
    review_decision_id: str | None = Field(
        default=None,
        description="Immutable human review decision ID when edge_type is human_confirmed_link.",
    )
    rationale: str
    provenance: list[ProvenanceRef] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CandidateEdge(BaseModel):
    """Non-confirmed candidate or conflicting edge kept strictly outside confirmed groups."""

    edge_id: str
    edge_type: CandidateEdgeType
    source_node_id: str
    target_node_id: str
    status: Literal["candidate_unconfirmed", "conflicting_unconfirmed"] = "candidate_unconfirmed"
    is_confirmed: Literal[False] = False
    auto_merged: Literal[False] = False
    grants_transaction_membership: Literal[False] = False
    match_rule: MatchRule | None = None
    confidence: MatchConfidence
    reason: str = Field(description="Clear explanation of why this candidate relationship was considered.")
    supporting_signals: list[str] = Field(
        min_length=1,
        description="Deterministic supporting signals observed without implying confirmed linkage.",
    )
    provenance: list[ProvenanceRef] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Graph Response Envelope
# ---------------------------------------------------------------------------


class EvidenceGraphSummary(BaseModel):
    """Structural counts only (no financial totals or payable balances)."""

    transaction_count: int = Field(ge=0)
    document_count: int = Field(ge=0)
    matched_document_count: int = Field(ge=0)
    unmatched_document_count: int = Field(ge=0)
    evidence_node_count: int = Field(ge=0)
    direct_evidence_node_count: int = Field(ge=0)
    reported_secondary_evidence_node_count: int = Field(ge=0)
    contradiction_and_uncertainty_count: int = Field(ge=0)
    missing_evidence_requirement_count: int = Field(ge=0)
    available_unlinked_evidence_count: int = Field(ge=0)
    confirmed_edge_count: int = Field(ge=0)
    candidate_edge_count: int = Field(ge=0)


class TransactionEvidenceGraph(BaseModel):
    """Deterministic Transaction Evidence Graph returned by POST /documents/evidence-graph."""

    schema_version: str = Field(default="1.0")
    input_bundle_count: int = Field(ge=1)
    input_document_count: int = Field(ge=0)
    summary: EvidenceGraphSummary
    transaction_nodes: list[TransactionNode] = Field(default_factory=list)
    document_nodes: list[DocumentNode] = Field(default_factory=list)
    unmatched_document_node_ids: list[str] = Field(default_factory=list)
    evidence_nodes: list[EvidenceNode] = Field(default_factory=list)
    contradiction_and_uncertainty_nodes: list[ContradictionOrUncertaintyNode] = Field(
        default_factory=list
    )
    missing_evidence_requirements: list[MissingEvidenceRequirement] = Field(
        default_factory=list
    )
    available_unlinked_evidence: list[AvailableUnlinkedEvidence] = Field(
        default_factory=list
    )
    confirmed_edges: list[ConfirmedEdge] = Field(default_factory=list)
    candidate_edges: list[CandidateEdge] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


__all__ = [
    "AvailableUnlinkedEvidence",
    "CandidateEdge",
    "CandidateEdgeType",
    "ConfirmedEdge",
    "ConfirmedEdgeType",
    "ContradictionOrUncertaintyNode",
    "DocumentNode",
    "EvidenceAvailabilityStatus",
    "EvidenceGraphSummary",
    "EvidenceNode",
    "EvidenceNodeKind",
    "EvidenceOrigin",
    "MissingEvidenceRequirement",
    "TransactionEvidenceGraph",
    "TransactionEvidenceStatus",
    "TransactionNode",
]
