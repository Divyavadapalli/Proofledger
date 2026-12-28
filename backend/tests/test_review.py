"""Comprehensive offline tests for Human-in-the-Loop Evidence Review Workflow v1.0.

Zero Gemini calls, zero database writes, zero payable/balance calculations.
Covers:
- Unmatched document & candidate listing with rich deterministic signals
- Deterministic, unique, stable candidate IDs across repeated queue generation
- Separation of automatic explicit-reference links vs human-confirmed links
- Single-candidate confirmation without accidental confirmation of sibling candidates
- Graph and reconciliation regeneration after confirmation (doc->txn and doc<->doc)
- Rejection audit preservation and suppression from repeated suggestions
- Duplicate & conflicting review decision rejection (HTTP 409)
- Stale-state protection via SHA-256 fingerprints (HTTP 409)
- Untrusted existing_decisions validation (tampering, forgery, mutation)
- Reviewer identity extension point without fabricated users & UTC timestamps
- Full bundle/document/page/field provenance preservation
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.api.review import get_reviewer_context
from app.main import create_app
from app.models.documents import (
    DocumentEvidence,
    DocumentExtractionResponse,
    DocumentMetadata,
    DocumentType,
    ExtractedDocument,
    LineItem,
    PartyDetails,
    TransactionDetails,
)
from app.models.evidence_graph import ConfirmedEdgeType, EvidenceAvailabilityStatus
from app.models.matching import (
    HoldAgreementStatus,
    MatchConfidence,
    MatchRule,
    PaymentConfirmationClass,
)
from app.models.reconciliation import DiscrepancyCategory
from app.models.review import (
    CandidateTargetType,
    ReviewAction,
    ReviewDecisionInput,
    ReviewerContext,
    SignalCategory,
)
from app.services.matching_service import CrossDocumentMatcher
from app.services.review_service import (
    EvidenceReviewService,
    InvalidReviewHistoryError,
    ReviewConflictError,
    StaleReviewStateError,
    make_doc_to_doc_candidate_id,
    make_doc_to_txn_candidate_id,
)
from tests.test_evidence_graph import _build_corrected_case_2_matching


def _fixed_clock(minute: int = 0):
    return lambda: datetime(2026, 12, 16, 10, minute, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# 1. Queue Listing, Rich Supporting Signals & Deterministic Stable IDs
# ---------------------------------------------------------------------------


def test_review_queue_lists_unmatched_docs_confirmed_vs_candidate_links_and_rich_signals() -> None:
    """Case 2 review queue separates automatic links from candidates and surfaces rich signals."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    service = EvidenceReviewService(clock=_fixed_clock())

    q1 = service.build_review_queue(matching)
    q2 = service.build_review_queue(matching)

    # Deterministic, unique, stable candidate IDs and fingerprints across repeated calls
    ids_1 = [c.candidate_id for c in q1.pending_candidates]
    ids_2 = [c.candidate_id for c in q2.pending_candidates]
    assert ids_1 == ids_2
    assert len(ids_1) == len(set(ids_1))
    assert q1.matching_state_fingerprint == q2.matching_state_fingerprint
    assert q1.review_state_fingerprint == q2.review_state_fingerprint

    # Unmatched documents listed with full original identity and provenance
    assert [u.document_id for u in q1.unmatched_documents] == [
        "bundle_1:doc_3",
        "bundle_1:doc_4",
        "bundle_1:doc_5",
    ]
    assert [u.original_document_id for u in q1.unmatched_documents] == ["doc_3", "doc_4", "doc_5"]
    assert all(u.bundle_id == "bundle_1" for u in q1.unmatched_documents)

    # Automatic confirmed links strictly separated from human confirmed links
    assert len(q1.automatic_confirmed_links) == 1
    auto_link = q1.automatic_confirmed_links[0]
    assert auto_link.link_origin == "automatic_explicit_reference"
    assert auto_link.is_confirmed is True
    assert auto_link.match_rule == MatchRule.EXACT_PO_REFERENCE
    assert auto_link.matched_value == "MAS/PO/26-1187"
    assert auto_link.review_decision_id is None
    assert q1.human_confirmed_links == []

    # Candidate links are strictly unconfirmed and never grant transaction membership
    cand_by_id = {c.candidate_id: c for c in q1.pending_candidates}
    c_dlv = cand_by_id[make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1")]
    c_pay = cand_by_id[make_doc_to_txn_candidate_id("bundle_1:doc_4", "txn_1")]
    c_eml = cand_by_id[make_doc_to_txn_candidate_id("bundle_1:doc_5", "txn_1")]

    for cand in (c_dlv, c_pay, c_eml):
        assert cand.is_confirmed is False
        assert cand.auto_merged is False
        assert cand.grants_transaction_membership is False
        assert cand.link_origin == "candidate_unconfirmed"

    # Rich supporting signals verified across reference, party, date, amount, quantity, currency, other
    dlv_cats = set(c_dlv.signal_categories_present)
    assert {SignalCategory.REFERENCE, SignalCategory.PARTY, SignalCategory.DATE, SignalCategory.QUANTITY}.issubset(
        dlv_cats
    )

    pay_cats = set(c_pay.signal_categories_present)
    assert {
        SignalCategory.REFERENCE,
        SignalCategory.PARTY,
        SignalCategory.DATE,
        SignalCategory.CURRENCY,
        SignalCategory.AMOUNT,
    }.issubset(pay_cats)

    eml_cats = set(c_eml.signal_categories_present)
    assert {
        SignalCategory.REFERENCE,
        SignalCategory.PARTY,
        SignalCategory.DATE,
        SignalCategory.CURRENCY,
        SignalCategory.AMOUNT,
    }.issubset(eml_cats)

    c_dlv_eml = cand_by_id[make_doc_to_doc_candidate_id("bundle_1:doc_3", "bundle_1:doc_5")]
    assert SignalCategory.OTHER in c_dlv_eml.signal_categories_present or SignalCategory.PARTY in c_dlv_eml.signal_categories_present


# ---------------------------------------------------------------------------
# 2. Confirm Candidate -> Traceable Link, Regenerated Graph & Reconciliation,
#    Zero Accidental Sibling Confirmation
# ---------------------------------------------------------------------------


def test_confirm_delivery_candidate_regenerates_graph_and_reconciliation_without_touching_siblings() -> None:
    """Confirming doc_3 -> txn_1 updates ONLY doc_3, keeps doc_4 & doc_5 unmatched, and regenerates reconciliation."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    service = EvidenceReviewService(clock=_fixed_clock(5))

    queue = service.build_review_queue(matching)
    dlv_cand_id = make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1")

    result = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(
            candidate_id=dlv_cand_id,
            action=ReviewAction.CONFIRM,
            rationale="Confirmed delivery challan DFC/DC/26-091 belongs to PO MAS/PO/26-1187.",
        ),
        expected_state_fingerprint=queue.review_state_fingerprint,
    )

    # Decision audit record preserved
    dec = result.applied_decision
    assert dec.decision_id == "revdec:1"
    assert dec.candidate_id == dlv_cand_id
    assert dec.action == ReviewAction.CONFIRM
    assert dec.resulting_transaction_id == "txn_1"
    assert dec.source_document_id == "bundle_1:doc_3"
    assert dec.source_original_document_id == "doc_3"
    assert dec.source_bundle_id == "bundle_1"
    assert dec.source_pages == [3]
    assert result.affected_transaction_ids == ["txn_1"]

    # Automatic link preserved separately from human-confirmed link
    assert len(result.review_queue.automatic_confirmed_links) == 1
    assert len(result.review_queue.human_confirmed_links) == 1
    hlink = result.review_queue.human_confirmed_links[0]
    assert hlink.link_origin == "human_confirmed"
    assert hlink.review_decision_id == "revdec:1"
    assert hlink.match_rule == MatchRule.HUMAN_REVIEW_CONFIRMED
    assert hlink.confidence == MatchConfidence.HUMAN_CONFIRMED

    # Sibling candidates (doc_4, doc_5) were NOT accidentally confirmed!
    assert [u.document_id for u in result.review_queue.unmatched_documents] == [
        "bundle_1:doc_4",
        "bundle_1:doc_5",
    ]
    pending_ids = {c.candidate_id for c in result.review_queue.pending_candidates}
    assert dlv_cand_id not in pending_ids
    assert make_doc_to_txn_candidate_id("bundle_1:doc_4", "txn_1") in pending_ids
    assert make_doc_to_txn_candidate_id("bundle_1:doc_5", "txn_1") in pending_ids
    assert make_doc_to_doc_candidate_id("bundle_1:doc_4", "bundle_1:doc_5") in pending_ids

    # Regenerated Evidence Graph: HUMAN_CONFIRMED_LINK distinct from EXPLICIT_REFERENCE_LINK
    graph = result.evidence_graph
    txn_node = graph.transaction_nodes[0]
    assert txn_node.confirmed_document_ids == ["bundle_1:doc_1", "bundle_1:doc_2", "bundle_1:doc_3"]
    avail_map = {a.category: a.status for a in txn_node.evidence_availability}
    assert avail_map["delivery_receipt"] == EvidenceAvailabilityStatus.CONFIRMED_LINKED
    assert avail_map["payment_evidence"] == EvidenceAvailabilityStatus.SUPPLIED_BUT_UNLINKED

    edge_types = {e.edge_type for e in graph.confirmed_edges}
    assert ConfirmedEdgeType.EXPLICIT_REFERENCE_LINK in edge_types
    assert ConfirmedEdgeType.HUMAN_CONFIRMED_LINK in edge_types
    human_edges = [e for e in graph.confirmed_edges if e.edge_type == ConfirmedEdgeType.HUMAN_CONFIRMED_LINK]
    assert len(human_edges) == 1
    assert human_edges[0].review_decision_id == "revdec:1"

    # Regenerated Reconciliation Report: delivery comparison now runs inside case:txn_1!
    report = result.reconciliation_report
    case = report.transaction_cases[0]
    assert case.confirmed_document_ids == ["bundle_1:doc_1", "bundle_1:doc_2", "bundle_1:doc_3"]
    assert len(case.delivery_comparison.confirmed_delivery_records) == 1
    assert case.delivery_comparison.dispatched_quantity_total == Decimal("2000.0")
    assert case.delivery_comparison.physically_received_quantity_total == Decimal("1850.0")
    assert case.delivery_comparison.damaged_quantity_total == Decimal("20.0")
    assert case.delivery_comparison.quality_acceptance_evidenced is False
    assert case.delivery_comparison.final_quantity_acceptance_evidenced is False

    case_disc_cats = {d.category for d in case.discrepancies}
    assert DiscrepancyCategory.ORDERED_VS_RECEIVED_MISMATCH in case_disc_cats
    assert DiscrepancyCategory.DISPATCH_VS_RECEIPT_SHORTAGE in case_disc_cats
    assert DiscrepancyCategory.DAMAGED_GOODS in case_disc_cats
    assert DiscrepancyCategory.PENDING_LOT_COUNT in case_disc_cats
    assert DiscrepancyCategory.UNVERIFIED_HANDWRITTEN_CONTRADICTION in case_disc_cats

    # Payment advice & buyer email stay strictly in unresolved_evidence
    assert [u.document_id for u in report.unresolved_evidence.unmatched_documents] == [
        "bundle_1:doc_4",
        "bundle_1:doc_5",
    ]
    assert case.payment_evidence.unconfirmed_payment_advices == []
    assert len(report.unresolved_evidence.payment_evidence.unconfirmed_payment_advices) == 2

    # Base matching_response passed in was NEVER mutated in place
    assert matching.transaction_groups[0].document_ids == ["bundle_1:doc_1", "bundle_1:doc_2"]
    assert len(matching.unmatched_documents) == 3


def test_sequential_confirmation_of_payment_and_email_preserves_epistemic_boundaries() -> None:
    """Confirming payment advice and email links them to txn_1 without creating bank confirmation or agreed deductions."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    service = EvidenceReviewService(clock=_fixed_clock(10))

    q0 = service.build_review_queue(matching)
    r1 = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(
            candidate_id=make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1"),
            action=ReviewAction.CONFIRM,
        ),
        expected_state_fingerprint=q0.review_state_fingerprint,
    )
    r2 = service.apply_decision(
        matching=matching,
        existing_decisions=r1.decision_history,
        decision_input=ReviewDecisionInput(
            candidate_id=make_doc_to_txn_candidate_id("bundle_1:doc_4", "txn_1"),
            action=ReviewAction.CONFIRM,
        ),
        expected_state_fingerprint=r1.review_state_fingerprint,
    )
    r3 = service.apply_decision(
        matching=matching,
        existing_decisions=r2.decision_history,
        decision_input=ReviewDecisionInput(
            candidate_id=make_doc_to_txn_candidate_id("bundle_1:doc_5", "txn_1"),
            action=ReviewAction.CONFIRM,
        ),
        expected_state_fingerprint=r2.review_state_fingerprint,
    )

    assert len(r3.decision_history) == 3
    assert r3.review_queue.unmatched_documents == []
    assert r3.review_queue.pending_candidates == []
    assert len(r3.review_queue.automatic_confirmed_links) == 1
    assert len(r3.review_queue.human_confirmed_links) == 3

    case = r3.reconciliation_report.transaction_cases[0]
    # Payment advices remain strictly unconfirmed payer-side advices (zero bank settlements)
    assert case.payment_evidence.confirmed_bank_settlements == []
    assert len(case.payment_evidence.unconfirmed_payment_advices) == 2
    assert all(
        p.confirmation_class == PaymentConfirmationClass.PAYER_ADVICE_UNCONFIRMED
        and p.is_bank_confirmed is False
        for p in case.payment_evidence.unconfirmed_payment_advices
    )

    # Provisional hold remains provisional & unagreed (zero approved deductions)
    assert len(case.holds_and_deductions.provisional_holds) == 1
    assert case.holds_and_deductions.provisional_holds[0].agreement_status == HoldAgreementStatus.PROVISIONAL_UNAGREED
    assert case.holds_and_deductions.approved_deductions == []

    # Email's restated 1,850 remains secondary reported evidence — NOT a 2nd delivery record!
    assert len(case.delivery_comparison.confirmed_delivery_records) == 1
    assert len(case.reported_secondary_evidence) == 1
    assert case.reported_secondary_evidence[0].document_id == "bundle_1:doc_5"

    # Zero payable/balance calculations anywhere
    serialized = r3.reconciliation_report.model_dump_json()
    for forbidden in ("payable_amount", "balance_due", "net_payable", "settlement_verdict"):
        assert forbidden not in serialized


def test_confirm_unmatched_doc_to_doc_creates_new_transaction_group_independently() -> None:
    """Confirming a candidate between two unmatched docs creates txn_2 without touching txn_1 or other docs."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    service = EvidenceReviewService(clock=_fixed_clock(15))

    pair_cand = make_doc_to_doc_candidate_id("bundle_1:doc_3", "bundle_1:doc_5")
    res = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(
            candidate_id=pair_cand,
            action=ReviewAction.CONFIRM,
            rationale="Email discusses the exact warehouse count from challan DFC/DC/26-091.",
        ),
    )

    assert res.applied_decision.resulting_transaction_id == "txn_2"
    assert res.affected_transaction_ids == ["txn_2"]
    assert len(res.reconciliation_report.transaction_cases) == 2

    case_1, case_2 = res.reconciliation_report.transaction_cases
    assert case_1.confirmed_document_ids == ["bundle_1:doc_1", "bundle_1:doc_2"]
    assert case_2.confirmed_document_ids == ["bundle_1:doc_3", "bundle_1:doc_5"]

    # doc_4 remains strictly unmatched
    assert [u.document_id for u in res.review_queue.unmatched_documents] == ["bundle_1:doc_4"]


# ---------------------------------------------------------------------------
# 3. Rejection Audit History & Suppression from Repeated Suggestions
# ---------------------------------------------------------------------------


def test_reject_candidate_preserves_audit_history_and_suppresses_repeated_suggestion() -> None:
    """Rejected candidate stays in audit history and is not re-suggested even after other confirmations."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    service = EvidenceReviewService(clock=_fixed_clock(20))

    eml_cand = make_doc_to_txn_candidate_id("bundle_1:doc_5", "txn_1")
    rej = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(
            candidate_id=eml_cand,
            action=ReviewAction.REJECT,
            rationale="Email belongs to a different shipment dispute.",
        ),
    )

    assert rej.applied_decision.action == ReviewAction.REJECT
    assert rej.applied_decision.resulting_transaction_id is None
    assert rej.affected_transaction_ids == []

    # Suppressed from pending_candidates, preserved in rejected_candidates & decision_history
    assert eml_cand not in {c.candidate_id for c in rej.review_queue.pending_candidates}
    assert len(rej.review_queue.rejected_candidates) == 1
    assert rej.review_queue.rejected_candidates[0].candidate_id == eml_cand
    assert rej.review_queue.rejected_candidates[0].rationale == "Email belongs to a different shipment dispute."
    assert len(rej.decision_history) == 1

    # Re-generating review queue repeatedly never re-suggests the rejected candidate
    repeated_queue = service.build_review_queue(matching, existing_decisions=rej.decision_history)
    assert eml_cand not in {c.candidate_id for c in repeated_queue.pending_candidates}
    assert len(repeated_queue.rejected_candidates) == 1

    # Even after confirming doc_3 -> txn_1, the rejected doc_5 -> txn_1 candidate remains suppressed
    after_dlv = service.apply_decision(
        matching=matching,
        existing_decisions=rej.decision_history,
        decision_input=ReviewDecisionInput(
            candidate_id=make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1"),
            action=ReviewAction.CONFIRM,
        ),
        expected_state_fingerprint=repeated_queue.review_state_fingerprint,
    )
    assert eml_cand not in {c.candidate_id for c in after_dlv.review_queue.pending_candidates}
    assert len(after_dlv.review_queue.rejected_candidates) == 1
    assert "bundle_1:doc_5" in [
        u.document_id for u in after_dlv.reconciliation_report.unresolved_evidence.unmatched_documents
    ]


# ---------------------------------------------------------------------------
# 4. Immutability, Duplicate / Conflicting Decisions & Single-Transaction Guard
# ---------------------------------------------------------------------------


def test_duplicate_and_conflicting_decisions_raise_conflict_and_http_409() -> None:
    """Duplicate confirm/reject, confirm-after-reject, and reject-after-confirm all fail with HTTP 409."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    app = create_app()
    client = TestClient(app)

    dlv_cand = make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1")
    eml_cand = make_doc_to_txn_candidate_id("bundle_1:doc_5", "txn_1")

    # Confirm doc_3 -> txn_1
    r_conf = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching.model_dump(mode="json"),
            "existing_decisions": [],
            "decision": {"candidate_id": dlv_cand, "action": "confirm"},
        },
    )
    assert r_conf.status_code == 200
    history_after_conf = r_conf.json()["decision_history"]

    # Duplicate confirmation -> 409
    r_dup_conf = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching.model_dump(mode="json"),
            "existing_decisions": history_after_conf,
            "decision": {"candidate_id": dlv_cand, "action": "confirm"},
        },
    )
    assert r_dup_conf.status_code == 409
    assert "Duplicate confirm" in r_dup_conf.json()["detail"]

    # Reject after confirm (conflicting reversal) -> 409
    r_rev_rej = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching.model_dump(mode="json"),
            "existing_decisions": history_after_conf,
            "decision": {"candidate_id": dlv_cand, "action": "reject"},
        },
    )
    assert r_rev_rej.status_code == 409
    assert "Conflicting review decision" in r_rev_rej.json()["detail"]

    # Reject doc_5 -> txn_1
    r_rej = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching.model_dump(mode="json"),
            "existing_decisions": history_after_conf,
            "decision": {"candidate_id": eml_cand, "action": "reject"},
        },
    )
    assert r_rej.status_code == 200
    history_after_rej = r_rej.json()["decision_history"]

    # Duplicate rejection -> 409
    r_dup_rej = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching.model_dump(mode="json"),
            "existing_decisions": history_after_rej,
            "decision": {"candidate_id": eml_cand, "action": "reject"},
        },
    )
    assert r_dup_rej.status_code == 409
    assert "Duplicate reject" in r_dup_rej.json()["detail"]

    # Confirm after reject (conflicting reversal) -> 409
    r_rev_conf = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching.model_dump(mode="json"),
            "existing_decisions": history_after_rej,
            "decision": {"candidate_id": eml_cand, "action": "confirm"},
        },
    )
    assert r_rev_conf.status_code == 409
    assert "Conflicting review decision" in r_rev_conf.json()["detail"]


def test_confirming_doc_into_txn_1_does_not_confirm_txn_2_and_blocks_reassignment_with_409() -> None:
    """An unmatched doc matching two transactions via party signals can only be confirmed into one."""
    parties = PartyDetails(
        buyer_name="Meridian Auto Systems Private Limited",
        supplier_name="Deccan Fasteners and Components",
    )
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="two_txns_one_unmatched.pdf",
        page_count=5,
        model="gemini-3.5-flash",
        document_count=5,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(document_type=DocumentType.PURCHASE_ORDER, document_reference="PO-1"),
                parties=parties,
                evidence=DocumentEvidence(source_pages=[1]),
            ),
            ExtractedDocument(
                document_id="doc_2",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.TAX_INVOICE,
                    document_reference="INV-1",
                    purchase_order_references=["PO-1"],
                ),
                parties=parties,
                evidence=DocumentEvidence(source_pages=[2]),
            ),
            ExtractedDocument(
                document_id="doc_3",
                page_numbers=[3],
                document_metadata=DocumentMetadata(document_type=DocumentType.PURCHASE_ORDER, document_reference="PO-2"),
                parties=parties,
                evidence=DocumentEvidence(source_pages=[3]),
            ),
            ExtractedDocument(
                document_id="doc_4",
                page_numbers=[4],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.TAX_INVOICE,
                    document_reference="INV-2",
                    purchase_order_references=["PO-2"],
                ),
                parties=parties,
                evidence=DocumentEvidence(source_pages=[4]),
            ),
            ExtractedDocument(
                document_id="doc_5",
                page_numbers=[5],
                document_metadata=DocumentMetadata(document_type=DocumentType.BUYER_EMAIL),
                parties=parties,
                evidence=DocumentEvidence(source_pages=[5]),
            ),
        ],
    )

    matching = CrossDocumentMatcher().match_bundles([bundle])
    service = EvidenceReviewService(clock=_fixed_clock())
    q = service.build_review_queue(matching)

    c_txn1 = make_doc_to_txn_candidate_id("bundle_1:doc_5", "txn_1")
    c_txn2 = make_doc_to_txn_candidate_id("bundle_1:doc_5", "txn_2")
    assert {c.candidate_id for c in q.pending_candidates} == {c_txn1, c_txn2}

    res = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(candidate_id=c_txn1, action=ReviewAction.CONFIRM),
        expected_state_fingerprint=q.review_state_fingerprint,
    )

    # Only txn_1 includes doc_5; txn_2 is strictly untouched
    case_1, case_2 = res.reconciliation_report.transaction_cases
    assert "bundle_1:doc_5" in case_1.confirmed_document_ids
    assert "bundle_1:doc_5" not in case_2.confirmed_document_ids

    # Attempting to also confirm doc_5 into txn_2 raises ReviewConflictError (HTTP 409)
    with pytest.raises(ReviewConflictError, match="already confirmed in transaction 'txn_1'"):
        service.apply_decision(
            matching=matching,
            existing_decisions=res.decision_history,
            decision_input=ReviewDecisionInput(candidate_id=c_txn2, action=ReviewAction.CONFIRM),
        )


# ---------------------------------------------------------------------------
# 5. Stale-State Protection & Untrusted existing_decisions Validation
# ---------------------------------------------------------------------------


def test_stale_state_protection_rejects_outdated_fingerprints_with_http_409() -> None:
    """Outdated review_state_fingerprint or matching_state_fingerprint fails with HTTP 409."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    app = create_app()
    client = TestClient(app)

    q_resp = client.post(
        "/documents/review/queue",
        json={"matching_response": matching.model_dump(mode="json"), "existing_decisions": []},
    )
    assert q_resp.status_code == 200
    initial_fp = q_resp.json()["review_state_fingerprint"]
    initial_match_fp = q_resp.json()["matching_state_fingerprint"]

    # First reviewer confirms doc_3 -> txn_1 using initial_fp
    r1 = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching.model_dump(mode="json"),
            "existing_decisions": [],
            "decision": {
                "candidate_id": make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1"),
                "action": "confirm",
            },
            "expected_state_fingerprint": initial_fp,
        },
    )
    assert r1.status_code == 200
    assert r1.json()["review_state_fingerprint"] != initial_fp

    # Second reviewer submits with STALE initial_fp after history already advanced -> 409
    r_stale_review = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching.model_dump(mode="json"),
            "existing_decisions": r1.json()["decision_history"],
            "decision": {
                "candidate_id": make_doc_to_txn_candidate_id("bundle_1:doc_4", "txn_1"),
                "action": "confirm",
            },
            "expected_state_fingerprint": initial_fp,
        },
    )
    assert r_stale_review.status_code == 409
    assert "Stale review state" in r_stale_review.json()["detail"]

    # Underlying matching data changed -> outdated expected_matching_fingerprint -> 409
    altered_matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=False)
    r_stale_match = client.post(
        "/documents/review/decide",
        json={
            "matching_response": altered_matching.model_dump(mode="json"),
            "existing_decisions": [],
            "decision": {
                "candidate_id": make_doc_to_txn_candidate_id("bundle_1:doc_4", "txn_1"),
                "action": "confirm",
            },
            "expected_matching_fingerprint": initial_match_fp,
        },
    )
    assert r_stale_match.status_code == 409
    assert "Stale matching state" in r_stale_match.json()["detail"]

    # Replaying decisions recorded on old matching against altered matching -> 409
    r_mismatch_history = client.post(
        "/documents/review/queue",
        json={
            "matching_response": altered_matching.model_dump(mode="json"),
            "existing_decisions": r1.json()["decision_history"],
        },
    )
    assert r_mismatch_history.status_code == 409
    assert "matching_state_fingerprint" in r_mismatch_history.json()["detail"]


def test_untrusted_existing_decisions_validation_blocks_tampering_and_forgery() -> None:
    """Tampered, duplicated, forged, or mutated existing_decisions are rejected deterministically."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    service = EvidenceReviewService(clock=_fixed_clock())

    dlv_cand = make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1")
    r1 = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(candidate_id=dlv_cand, action=ReviewAction.CONFIRM),
    )
    valid_dec = r1.applied_decision

    # 1. Duplicate decision_id in existing_decisions -> InvalidReviewHistoryError (422)
    with pytest.raises(InvalidReviewHistoryError, match="Duplicate decision_id"):
        service.build_review_queue(matching, existing_decisions=[valid_dec, valid_dec])

    # 2. Tampered candidate_id vs source_document_id mismatch -> 422
    tampered_src = valid_dec.model_copy(update={"source_document_id": "bundle_1:doc_4"})
    with pytest.raises(InvalidReviewHistoryError, match="do not match canonical candidate_id"):
        service.build_review_queue(matching, existing_decisions=[tampered_src])

    # 3a. Forged decision targeting doc_1 without matching source metadata -> caught early (422)
    forged_meta = valid_dec.model_copy(
        update={
            "candidate_id": make_doc_to_txn_candidate_id("bundle_1:doc_1", "txn_1"),
            "source_document_id": "bundle_1:doc_1",
        }
    )
    with pytest.raises(InvalidReviewHistoryError, match="source metadata does not match"):
        service.build_review_queue(matching, existing_decisions=[forged_meta])

    # 3b. Forged decision targeting doc_1 WITH matching doc_1 metadata -> caught as already confirmed in txn_1 (409)
    forged_assigned = valid_dec.model_copy(
        update={
            "candidate_id": make_doc_to_txn_candidate_id("bundle_1:doc_1", "txn_1"),
            "source_document_id": "bundle_1:doc_1",
            "source_original_document_id": "doc_1",
            "source_pages": [1],
        }
    )
    with pytest.raises(ReviewConflictError, match="already confirmed in transaction 'txn_1'"):
        service.build_review_queue(matching, existing_decisions=[forged_assigned])

    # 4. Conflicting decisions for the same candidate inside existing_decisions -> ReviewConflictError (409)
    conflicting_second = valid_dec.model_copy(
        update={
            "decision_id": "revdec:2",
            "action": ReviewAction.REJECT,
            "resulting_transaction_id": None,
            "prior_review_state_fingerprint": r1.review_state_fingerprint,
        }
    )
    with pytest.raises(ReviewConflictError, match="already decided"):
        service.build_review_queue(matching, existing_decisions=[valid_dec, conflicting_second])

    # 5. Tampered REJECT decision claiming a non-null resulting_transaction_id -> 422
    rej_res = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(candidate_id=dlv_cand, action=ReviewAction.REJECT),
    )
    tampered_rej = rej_res.applied_decision.model_copy(update={"resulting_transaction_id": "txn_1"})
    with pytest.raises(InvalidReviewHistoryError, match="cannot specify resulting_transaction_id"):
        service.build_review_queue(matching, existing_decisions=[tampered_rej])

    # 6. Passing updated_matching (already containing HUMAN_REVIEW_CONFIRMED link) as base -> 422
    with pytest.raises(InvalidReviewHistoryError, match="original automatic matching results only"):
        service.build_review_queue(r1.updated_matching)


# ---------------------------------------------------------------------------
# 6. Reviewer Identity Extension Point, Multi-Bundle Separator Drift & API 404
# ---------------------------------------------------------------------------


def test_reviewer_identity_extension_point_never_invents_users_and_supports_auth_override() -> None:
    """Without auth, reviewer stays null/unrecorded; auth dependency override takes precedence cleanly."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    cand_id = make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1")

    app = create_app()
    client = TestClient(app)

    # Default unauthenticated call -> identity_source == "unrecorded", no fabricated user
    r_anon = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching.model_dump(mode="json"),
            "existing_decisions": [],
            "decision": {"candidate_id": cand_id, "action": "confirm"},
        },
    )
    assert r_anon.status_code == 200
    anon_reviewer = r_anon.json()["applied_decision"]["reviewer"]
    assert anon_reviewer == {
        "reviewer_id": None,
        "display_name": None,
        "role": None,
        "identity_source": "unrecorded",
    }
    decided_at = datetime.fromisoformat(r_anon.json()["applied_decision"]["decided_at"])
    assert decided_at.tzinfo is not None

    # Auth-context dependency override takes precedence cleanly
    app.dependency_overrides[get_reviewer_context] = lambda: ReviewerContext(
        reviewer_id="usr_42",
        display_name="Priya Sharma",
        role="finance_reviewer",
        identity_source="auth_context",
    )
    try:
        r_auth = client.post(
            "/documents/review/decide",
            json={
                "matching_response": matching.model_dump(mode="json"),
                "existing_decisions": [],
                "decision": {
                    "candidate_id": cand_id,
                    "action": "confirm",
                    "reviewer": {"reviewer_id": "spoofed_caller", "identity_source": "caller_supplied"},
                },
            },
        )
        assert r_auth.status_code == 200
        auth_reviewer = r_auth.json()["applied_decision"]["reviewer"]
        assert auth_reviewer["reviewer_id"] == "usr_42"
        assert auth_reviewer["display_name"] == "Priya Sharma"
        assert auth_reviewer["identity_source"] == "auth_context"
    finally:
        app.dependency_overrides.clear()

    # Unknown candidate_id -> HTTP 404
    r_404 = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching.model_dump(mode="json"),
            "existing_decisions": [],
            "decision": {
                "candidate_id": "cand:doc_to_txn:bundle_1:doc_999->txn_1",
                "action": "confirm",
            },
        },
    )
    assert r_404.status_code == 404


def test_separator_drift_candidate_across_multiple_bundles_preserves_full_provenance() -> None:
    """Separator-drifted PO ref across two PDF bundles surfaces reference signal and full provenance."""
    bundle_1 = DocumentExtractionResponse(
        schema_version="2.0",
        filename="po_bundle.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="MAS/PO/26-999",
                    document_date="2026-12-01",
                ),
                parties=PartyDetails(buyer_name="Meridian Auto", supplier_name="Deccan Fasteners"),
                transaction=TransactionDetails(
                    line_items=[LineItem(item_description="Hex Bolts", quantity=500.0, unit_price=10.0, line_total=5000.0, source_page=1)],
                    total_amount=5000.0,
                    currency="INR",
                ),
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )
    bundle_2 = DocumentExtractionResponse(
        schema_version="2.0",
        filename="invoice_bundle.pdf",
        page_count=2,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.TAX_INVOICE,
                    document_reference="DFC/INV/999",
                    document_date="2026-12-03",
                    purchase_order_references=["MAS-PO-26-999"],  # Separator drift!
                ),
                parties=PartyDetails(buyer_name="Meridian Auto", supplier_name="Deccan Fasteners"),
                transaction=TransactionDetails(
                    line_items=[LineItem(item_description="Hex Bolts", quantity=500.0, unit_price=10.0, line_total=5000.0, source_page=2)],
                    total_amount=5000.0,
                    currency="INR",
                ),
                evidence=DocumentEvidence(source_pages=[2]),
            )
        ],
    )

    matching = CrossDocumentMatcher().match_bundles([bundle_1, bundle_2])
    service = EvidenceReviewService(clock=_fixed_clock())
    queue = service.build_review_queue(matching)

    assert len(queue.pending_candidates) == 1
    cand = queue.pending_candidates[0]
    assert cand.candidate_id == make_doc_to_doc_candidate_id("bundle_1:doc_1", "bundle_2:doc_1")
    assert cand.match_rule == MatchRule.SEPARATOR_NORMALIZED_CANDIDATE
    assert cand.confidence == MatchConfidence.CANDIDATE_SEPARATOR_DRIFT
    assert cand.source_bundle_id == "bundle_1"
    assert cand.source_filename == "po_bundle.pdf"
    assert cand.target_bundle_ids == ["bundle_2"]
    assert cand.target_filenames == ["invoice_bundle.pdf"]
    assert any(s.signal_code == "separator_normalized_reference_match" for s in cand.supporting_signals)
    assert any(s.signal_code == "matching_stated_amount" for s in cand.supporting_signals)
    assert any(s.signal_code == "matching_stated_quantity" for s in cand.supporting_signals)

    res = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(
            candidate_id=cand.candidate_id,
            action=ReviewAction.CONFIRM,
            rationale="Confirmed hyphenated PO reference MAS-PO-26-999 matches MAS/PO/26-999.",
        ),
        expected_state_fingerprint=queue.review_state_fingerprint,
    )
    assert res.applied_decision.resulting_transaction_id == "txn_1"
    assert {p.bundle_id for p in res.applied_decision.provenance} == {"bundle_1", "bundle_2"}
    assert {p.source_filename for p in res.applied_decision.provenance} == {
        "po_bundle.pdf",
        "invoice_bundle.pdf",
    }
    case = res.reconciliation_report.transaction_cases[0]
    assert case.commercial_comparison.ordered_quantity_total == Decimal("500.0")
    assert case.commercial_comparison.invoiced_quantity_total == Decimal("500.0")
    assert case.commercial_comparison.discrepancies == []
