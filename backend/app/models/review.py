"""Pydantic models for Human-in-the-Loop Evidence Review Workflow v1.0.

Enforces strict ProofLedger invariants:
- Original automatic matching results are preserved separately from human-confirmed links.
- Candidate links never auto-merge documents or grant transaction membership.
- Review decisions are immutable and append-only; conflicting or stale actions fail loudly.
- Reviewer identity uses a clean nullable extension point without fabricating user accounts.
- No payable amount, balance due, settlement verdict, or legal/accounting conclusion.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.documents import DocumentType, FieldProvenance
from app.models.evidence_graph import TransactionEvidenceGraph
from app.models.matching import (
    MatchConfidence,
    MatchingResponse,
    MatchRule,
    ProvenanceRef,
    ReferenceType,
)
from app.models.reconciliation import ReconciliationReport


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class ReviewAction(str, Enum):
    """Explicit human review action on a candidate link."""

    CONFIRM = "confirm"
    REJECT = "reject"


class CandidateStatus(str, Enum):
    """Lifecycle status of a candidate link."""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class CandidateTargetType(str, Enum):
    """Whether a candidate links a document to an existing transaction or to another document."""

    TRANSACTION = "transaction"
    DOCUMENT = "document"


class LinkOrigin(str, Enum):
    """Distinguishes automatic explicit-reference links from human-confirmed and candidate links."""

    AUTOMATIC_EXPLICIT_REFERENCE = "automatic_explicit_reference"
    HUMAN_CONFIRMED = "human_confirmed"
    CANDIDATE_UNCONFIRMED = "candidate_unconfirmed"


class SignalCategory(str, Enum):
    """Deterministic category of a factual supporting signal on a candidate link."""

    REFERENCE = "reference"
    PARTY = "party"
    DATE = "date"
    AMOUNT = "amount"
    QUANTITY = "quantity"
    CURRENCY = "currency"
    OTHER = "other"


# ---------------------------------------------------------------------------
# Reviewer Identity Extension Point (No Fabricated User Identity)
# ---------------------------------------------------------------------------


class ReviewerContext(BaseModel):
    """Optional reviewer identity context designed for future auth integration.

    Never invents user identity: when no authentication layer or caller identity
    is present, identity fields remain null and ``identity_source`` is ``"unrecorded"``.
    """

    model_config = ConfigDict(frozen=True)

    reviewer_id: str | None = Field(
        default=None,
        description="Authenticated or caller-supplied reviewer identifier (null when unauthenticated).",
    )
    display_name: str | None = Field(
        default=None,
        description="Human-readable reviewer name when available (never fabricated).",
    )
    role: str | None = Field(
        default=None,
        description="Reviewer role when provided by an identity provider (e.g. 'finance_reviewer').",
    )
    identity_source: Literal["auth_context", "caller_supplied", "unrecorded"] = Field(
        default="unrecorded",
        description="Origin of reviewer metadata so downstream audits know if identity was verified.",
    )

    @model_validator(mode="after")
    def _validate_identity_consistency(self) -> ReviewerContext:
        has_any = any(
            v is not None and str(v).strip() != ""
            for v in (self.reviewer_id, self.display_name, self.role)
        )
        if self.identity_source == "unrecorded" and has_any:
            raise ValueError(
                "ReviewerContext with identity_source='unrecorded' must not populate "
                "reviewer_id, display_name, or role."
            )
        if self.identity_source in ("auth_context", "caller_supplied") and not has_any:
            raise ValueError(
                f"ReviewerContext with identity_source='{self.identity_source}' must populate "
                "at least one non-empty identity field."
            )
        return self


# ---------------------------------------------------------------------------
# Supporting Signals & Document Summaries
# ---------------------------------------------------------------------------


class CandidateSupportingSignal(BaseModel):
    """Single deterministic supporting signal observed for a candidate link."""

    category: SignalCategory
    signal_code: str = Field(description="Machine-readable deterministic signal identifier.")
    description: str = Field(description="Plain-language factual description of the signal.")
    source_value: str | None = None
    target_value: str | None = None
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class UnmatchedDocumentReviewItem(BaseModel):
    """Unmatched document surfaced in the review queue with full identity and provenance."""

    document_id: str
    original_document_id: str
    bundle_id: str
    source_filename: str
    document_type: DocumentType
    document_type_label: str | None = None
    page_numbers: list[int] = Field(min_length=1)
    unmatched_reason: str
    explicit_references: list[str] = Field(default_factory=list)
    pending_candidate_ids: list[str] = Field(default_factory=list)
    rejected_candidate_ids: list[str] = Field(default_factory=list)
    provenance: ProvenanceRef
    field_provenance: list[FieldProvenance] = Field(default_factory=list)


class ConfirmedLinkSummary(BaseModel):
    """Confirmed link clearly tagged with its origin (automatic explicit reference vs human review)."""

    link_id: str
    link_origin: Literal["automatic_explicit_reference", "human_confirmed"]
    is_confirmed: Literal[True] = True
    transaction_id: str
    source_document_id: str
    source_original_document_id: str
    source_bundle_id: str
    source_filename: str
    source_pages: list[int] = Field(default_factory=list)
    target_document_id: str
    target_original_document_id: str
    target_bundle_id: str
    target_filename: str
    target_pages: list[int] = Field(default_factory=list)
    match_rule: MatchRule
    matched_reference_type: ReferenceType | None = None
    matched_value: str | None = None
    confidence: MatchConfidence
    rationale: str
    review_decision_id: str | None = None
    decided_at: datetime | None = None
    reviewer: ReviewerContext | None = None
    provenance: list[ProvenanceRef] = Field(default_factory=list)


class CandidateLinkItem(BaseModel):
    """Unconfirmed candidate link presented for explicit human review (never auto-merged)."""

    candidate_id: str = Field(
        description=(
            "Deterministic, unique, stable candidate ID "
            "('cand:doc_to_txn:<doc>-><txn>' or 'cand:doc_to_doc:<doc_a><-><doc_b>')."
        ),
    )
    status: Literal["pending"] = "pending"
    link_origin: Literal["candidate_unconfirmed"] = "candidate_unconfirmed"
    is_confirmed: Literal[False] = False
    auto_merged: Literal[False] = False
    grants_transaction_membership: Literal[False] = False

    source_document_id: str
    source_original_document_id: str
    source_bundle_id: str
    source_filename: str
    source_document_type: DocumentType
    source_pages: list[int] = Field(min_length=1)

    target_type: CandidateTargetType
    target_id: str = Field(description="Target transaction_id or target unique document_id.")
    target_document_ids: list[str] = Field(min_length=1)
    target_bundle_ids: list[str] = Field(default_factory=list)
    target_filenames: list[str] = Field(default_factory=list)
    target_pages: list[int] = Field(default_factory=list)

    match_rule: MatchRule
    confidence: MatchConfidence
    reason: str
    supporting_signals: list[CandidateSupportingSignal] = Field(min_length=1)
    signal_categories_present: list[SignalCategory] = Field(default_factory=list)
    provenance: list[ProvenanceRef] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Immutable Review Decision Records & Audit History
# ---------------------------------------------------------------------------


class ReviewDecisionRecord(BaseModel):
    """Immutable, append-only audit record for a single human confirm/reject decision."""

    model_config = ConfigDict(frozen=True)

    decision_id: str = Field(min_length=1)
    candidate_id: str = Field(min_length=1)
    action: ReviewAction
    source_document_id: str = Field(min_length=1)
    source_original_document_id: str = Field(min_length=1)
    source_bundle_id: str = Field(min_length=1)
    source_filename: str = Field(min_length=1)
    source_pages: list[int] = Field(min_length=1)

    target_type: CandidateTargetType
    target_id: str = Field(min_length=1)
    target_document_ids: list[str] = Field(min_length=1)
    resulting_transaction_id: str | None = Field(
        default=None,
        description="Transaction ID affected when action is 'confirm'; null when 'reject'.",
    )

    rationale: str | None = Field(
        default=None,
        description="Optional human-provided justification for confirming or rejecting the link.",
    )
    reviewer: ReviewerContext = Field(default_factory=ReviewerContext)
    decided_at: datetime = Field(description="UTC timestamp when the review decision was recorded.")
    matching_state_fingerprint: str = Field(
        min_length=1,
        description="SHA-256 fingerprint of the base MatchingResponse this decision applies to.",
    )
    prior_review_state_fingerprint: str | None = Field(
        default=None,
        description="Review state fingerprint immediately before this decision was applied.",
    )
    supporting_signals_snapshot: list[CandidateSupportingSignal] = Field(default_factory=list)
    provenance: list[ProvenanceRef] = Field(default_factory=list)

    @field_validator("decided_at")
    @classmethod
    def _require_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("decided_at must be a timezone-aware UTC datetime.")
        return value


class RejectedCandidateSummary(BaseModel):
    """Rejected candidate preserved in audit history and suppressed from new suggestions."""

    candidate_id: str
    status: Literal["rejected"] = "rejected"
    decision_id: str
    source_document_id: str
    source_original_document_id: str
    source_bundle_id: str
    source_filename: str
    source_pages: list[int] = Field(default_factory=list)
    target_type: CandidateTargetType
    target_id: str
    target_document_ids: list[str] = Field(default_factory=list)
    rationale: str | None = None
    reviewer: ReviewerContext
    decided_at: datetime
    supporting_signals_snapshot: list[CandidateSupportingSignal] = Field(default_factory=list)
    provenance: list[ProvenanceRef] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# API Request & Response Envelopes
# ---------------------------------------------------------------------------


class ReviewSummary(BaseModel):
    """Structural review workflow counts (never financial balances or verdicts)."""

    unmatched_document_count: int = Field(ge=0)
    automatic_confirmed_link_count: int = Field(ge=0)
    human_confirmed_link_count: int = Field(ge=0)
    pending_candidate_count: int = Field(ge=0)
    rejected_candidate_count: int = Field(ge=0)
    total_decision_count: int = Field(ge=0)


class ReviewQueueRequest(BaseModel):
    """Stateless request to inspect unmatched documents, candidates, and audit history."""

    matching_response: MatchingResponse
    existing_decisions: list[ReviewDecisionRecord] = Field(
        default_factory=list,
        description="Untrusted prior review decision history; validated and replayed before queueing.",
    )


class ReviewQueueResponse(BaseModel):
    """Structured review queue separating automatic links, human links, pending & rejected candidates."""

    schema_version: str = Field(default="1.0")
    matching_state_fingerprint: str = Field(
        description="Deterministic SHA-256 fingerprint of the base automatic MatchingResponse.",
    )
    review_state_fingerprint: str = Field(
        description=(
            "Deterministic SHA-256 fingerprint of base matching + current decision history. "
            "Pass as expected_state_fingerprint when submitting a review decision for stale-state protection."
        ),
    )
    summary: ReviewSummary
    unmatched_documents: list[UnmatchedDocumentReviewItem] = Field(default_factory=list)
    automatic_confirmed_links: list[ConfirmedLinkSummary] = Field(default_factory=list)
    human_confirmed_links: list[ConfirmedLinkSummary] = Field(default_factory=list)
    pending_candidates: list[CandidateLinkItem] = Field(default_factory=list)
    rejected_candidates: list[RejectedCandidateSummary] = Field(default_factory=list)
    decision_history: list[ReviewDecisionRecord] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ReviewDecisionInput(BaseModel):
    """Explicit user confirm/reject action targeting one deterministic candidate_id."""

    candidate_id: str = Field(min_length=1)
    action: ReviewAction
    rationale: str | None = Field(
        default=None,
        max_length=1000,
        description="Optional human rationale explaining the confirmation or rejection.",
    )
    reviewer: ReviewerContext | None = Field(
        default=None,
        description="Optional caller-supplied reviewer metadata when no auth layer is configured.",
    )


class ReviewDecisionRequest(BaseModel):
    """Stateless request to apply one immutable review decision and regenerate downstream views."""

    matching_response: MatchingResponse
    existing_decisions: list[ReviewDecisionRecord] = Field(
        default_factory=list,
        description="Untrusted prior review decisions; strictly validated before applying new action.",
    )
    decision: ReviewDecisionInput
    expected_state_fingerprint: str | None = Field(
        default=None,
        description=(
            "Optional optimistic concurrency token (review_state_fingerprint from the review queue). "
            "If the matching data or prior decisions changed, returns HTTP 409 Conflict."
        ),
    )
    expected_matching_fingerprint: str | None = Field(
        default=None,
        description=(
            "Optional base matching_state_fingerprint guard; returns HTTP 409 if underlying matching changed."
        ),
    )


class ReviewDecisionResponse(BaseModel):
    """Result of applying one explicit review decision with regenerated graph and reconciliation."""

    schema_version: str = Field(default="1.0")
    applied_decision: ReviewDecisionRecord
    affected_transaction_ids: list[str] = Field(default_factory=list)
    matching_state_fingerprint: str
    review_state_fingerprint: str
    review_queue: ReviewQueueResponse
    decision_history: list[ReviewDecisionRecord] = Field(default_factory=list)
    updated_matching: MatchingResponse
    evidence_graph: TransactionEvidenceGraph
    reconciliation_report: ReconciliationReport


__all__ = [
    "CandidateLinkItem",
    "CandidateStatus",
    "CandidateSupportingSignal",
    "CandidateTargetType",
    "ConfirmedLinkSummary",
    "LinkOrigin",
    "RejectedCandidateSummary",
    "ReviewAction",
    "ReviewDecisionInput",
    "ReviewDecisionRecord",
    "ReviewDecisionRequest",
    "ReviewDecisionResponse",
    "ReviewQueueRequest",
    "ReviewQueueResponse",
    "ReviewSummary",
    "ReviewerContext",
    "SignalCategory",
    "UnmatchedDocumentReviewItem",
]
