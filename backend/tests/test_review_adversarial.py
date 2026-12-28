"""Focused adversarial validation tests for Human-in-the-Loop Evidence Review Workflow v1.0.

Tests all 10 adversarial vectors offline (zero Gemini calls, zero DB writes):
1. Confirm -> regenerate queue from returned decision history
2. Reject -> never reappears as pending across repeated replay & subsequent decisions
3. Tampering with decision history (action, candidate_id, reviewer, rationale, timestamps,
   source/target metadata, provenance, stripped prior fingerprint)
4. Reusing old matching-state or review-state fingerprints (HTTP 409)
5. Submitting decisions against a different MatchingResponse (HTTP 409)
6. Confirming one candidate while sibling candidates stay untouched
7. Confirming a document conflicting with an existing transaction assignment or PO (HTTP 409)
8. Automatic links vs human-confirmed links stay distinguishable after multiple decisions
9. Full provenance survival across repeated graph & reconciliation regeneration
10. Malformed and incomplete/truncated decision histories (HTTP 422 / 409)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import create_app
from app.models.documents import (
    DocumentEvidence,
    DocumentExtractionResponse,
    DocumentMetadata,
    DocumentType,
    ExtractedDocument,
    PartyDetails,
    TransactionDetails,
)
from app.models.evidence_graph import ConfirmedEdgeType
from app.models.matching import MatchConfidence, MatchRule, ProvenanceRef
from app.models.review import (
    ReviewAction,
    ReviewDecisionInput,
    ReviewerContext,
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


class _SteppingClock:
    """Deterministic UTC clock that advances by 1 minute per call."""

    def __init__(self) -> None:
        self._base = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
        self._step = 0

    def __call__(self) -> datetime:
        ts = self._base + timedelta(minutes=self._step)
        self._step += 1
        return ts


# ---------------------------------------------------------------------------
# 1 & 2. Replay Idempotency After Confirm & Permanent Suppression After Reject
# ---------------------------------------------------------------------------


def test_adversarial_1_confirm_then_regenerate_queue_matches_returned_state() -> None:
    """Regenerating queue from returned decision_history yields identical fingerprints and queue."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    service = EvidenceReviewService(clock=_SteppingClock())

    q0 = service.build_review_queue(matching)
    dlv_cand = make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1")
    r1 = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(
            candidate_id=dlv_cand,
            action=ReviewAction.CONFIRM,
            rationale="Verified challan against warehouse register.",
        ),
        expected_state_fingerprint=q0.review_state_fingerprint,
    )

    replayed_q1 = service.build_review_queue(matching, existing_decisions=r1.decision_history)
    assert replayed_q1.matching_state_fingerprint == r1.matching_state_fingerprint
    assert replayed_q1.review_state_fingerprint == r1.review_state_fingerprint
    assert replayed_q1.model_dump(mode="json") == r1.review_queue.model_dump(mode="json")
    assert dlv_cand not in {c.candidate_id for c in replayed_q1.pending_candidates}
    assert len(replayed_q1.human_confirmed_links) == 1
    assert len(replayed_q1.automatic_confirmed_links) == 1


def test_adversarial_2_rejected_candidate_never_reappears_across_multi_step_replay() -> None:
    """Rejected candidate stays suppressed across repeated queue calls and subsequent confirmations."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    service = EvidenceReviewService(clock=_SteppingClock())

    rej_cand = make_doc_to_txn_candidate_id("bundle_1:doc_5", "txn_1")
    r1 = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(
            candidate_id=rej_cand,
            action=ReviewAction.REJECT,
            rationale="Not linked to this PO.",
        ),
    )
    r2 = service.apply_decision(
        matching=matching,
        existing_decisions=r1.decision_history,
        decision_input=ReviewDecisionInput(
            candidate_id=make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1"),
            action=ReviewAction.CONFIRM,
        ),
        expected_state_fingerprint=r1.review_state_fingerprint,
    )
    r3 = service.apply_decision(
        matching=matching,
        existing_decisions=r2.decision_history,
        decision_input=ReviewDecisionInput(
            candidate_id=make_doc_to_txn_candidate_id("bundle_1:doc_4", "txn_1"),
            action=ReviewAction.CONFIRM,
        ),
        expected_state_fingerprint=r2.review_state_fingerprint,
    )

    for _ in range(3):
        q = service.build_review_queue(matching, existing_decisions=r3.decision_history)
        assert rej_cand not in {c.candidate_id for c in q.pending_candidates}
        assert [rc.candidate_id for rc in q.rejected_candidates] == [rej_cand]
        assert q.summary.rejected_candidate_count == 1
        assert [u.document_id for u in q.unmatched_documents] == ["bundle_1:doc_5"]


# ---------------------------------------------------------------------------
# 3. Tampering with Decision History (Action, Candidate ID, Reviewer, Rationale,
#    Timestamps, Metadata, Provenance, Stripped Chain Fingerprint)
# ---------------------------------------------------------------------------


def test_adversarial_3_tampering_chain_fields_detected_via_hash_chain_and_validation() -> None:
    """Mutating action, candidate_id, reviewer, rationale, or timestamp breaks chain validation."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    service = EvidenceReviewService(clock=_SteppingClock())

    r1 = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(
            candidate_id=make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1"),
            action=ReviewAction.CONFIRM,
            rationale="Original rationale",
            reviewer=ReviewerContext(
                reviewer_id="rev_1",
                display_name="Asha",
                identity_source="caller_supplied",
            ),
        ),
    )
    r2 = service.apply_decision(
        matching=matching,
        existing_decisions=r1.decision_history,
        decision_input=ReviewDecisionInput(
            candidate_id=make_doc_to_txn_candidate_id("bundle_1:doc_4", "txn_1"),
            action=ReviewAction.CONFIRM,
            rationale="Second rationale",
        ),
        expected_state_fingerprint=r1.review_state_fingerprint,
    )
    d1, d2 = r2.decision_history

    # A. Tamper action on d1 (CONFIRM -> REJECT) in 2-step chain -> caught by chain & resulting_transaction_id
    tampered_action = d1.model_copy(update={"action": ReviewAction.REJECT, "resulting_transaction_id": None})
    with pytest.raises(InvalidReviewHistoryError, match="prior_review_state_fingerprint"):
        service.build_review_queue(matching, existing_decisions=[tampered_action, d2])

    # B. Tamper candidate_id on d1 -> caught by canonical field mismatch
    tampered_cand = d1.model_copy(
        update={"candidate_id": make_doc_to_txn_candidate_id("bundle_1:doc_5", "txn_1")}
    )
    with pytest.raises(InvalidReviewHistoryError, match="do not match canonical candidate_id"):
        service.build_review_queue(matching, existing_decisions=[tampered_cand, d2])

    # C. Tamper rationale on d1 inside 2-step chain -> caught by prior_review_state_fingerprint!
    tampered_rationale = d1.model_copy(update={"rationale": "Forged retrospective approval"})
    with pytest.raises(InvalidReviewHistoryError, match="prior_review_state_fingerprint"):
        service.build_review_queue(matching, existing_decisions=[tampered_rationale, d2])

    # D. Tamper reviewer on d1 inside 2-step chain -> caught by prior_review_state_fingerprint!
    tampered_reviewer = d1.model_copy(
        update={
            "reviewer": ReviewerContext(
                reviewer_id="spoofed_cfo",
                display_name="Spoofed CFO",
                identity_source="auth_context",
            )
        }
    )
    with pytest.raises(InvalidReviewHistoryError, match="prior_review_state_fingerprint"):
        service.build_review_queue(matching, existing_decisions=[tampered_reviewer, d2])

    # E. Tamper timestamp on d1 inside 2-step chain -> caught by prior_review_state_fingerprint!
    tampered_ts = d1.model_copy(update={"decided_at": d1.decided_at - timedelta(days=5)})
    with pytest.raises(InvalidReviewHistoryError, match="prior_review_state_fingerprint"):
        service.build_review_queue(matching, existing_decisions=[tampered_ts, d2])

    # F. Backdate d2 before d1 (non-monotonic timestamps) -> caught immediately!
    backdated_d2 = d2.model_copy(update={"decided_at": d1.decided_at - timedelta(seconds=1)})
    with pytest.raises(InvalidReviewHistoryError, match="Non-monotonic decided_at"):
        service.build_review_queue(matching, existing_decisions=[d1, backdated_d2])

    # G. Strip prior_review_state_fingerprint=None to try bypassing chain check -> rejected!
    stripped_chain = d2.model_copy(update={"prior_review_state_fingerprint": None})
    with pytest.raises(InvalidReviewHistoryError, match="missing required prior_review_state_fingerprint"):
        service.build_review_queue(matching, existing_decisions=[d1, stripped_chain])

    # H. Tamper single decision's rationale/reviewer AND submit with previously issued expected_state_fingerprint -> 409!
    with pytest.raises(StaleReviewStateError, match="Stale review state"):
        service.apply_decision(
            matching=matching,
            existing_decisions=[tampered_rationale],
            decision_input=ReviewDecisionInput(
                candidate_id=make_doc_to_txn_candidate_id("bundle_1:doc_4", "txn_1"),
                action=ReviewAction.CONFIRM,
            ),
            expected_state_fingerprint=r1.review_state_fingerprint,
        )

    # I. Tamper source metadata (filename / pages) or provenance -> rejected!
    tampered_file = d1.model_copy(update={"source_filename": "forged.pdf"})
    with pytest.raises(InvalidReviewHistoryError, match="source metadata does not match"):
        service.build_review_queue(matching, existing_decisions=[tampered_file])

    tampered_target_docs = d1.model_copy(update={"target_document_ids": ["bundle_1:doc_1"]})
    with pytest.raises(InvalidReviewHistoryError, match="target_document_ids"):
        service.build_review_queue(matching, existing_decisions=[tampered_target_docs])

    forged_prov = d1.model_copy(
        update={
            "provenance": [
                ProvenanceRef(
                    bundle_id="bundle_99",
                    source_filename="forged.pdf",
                    document_id="bundle_1:doc_3",
                    original_document_id="doc_3",
                    source_pages=[3],
                    field_path="document",
                )
            ]
        }
    )
    with pytest.raises(InvalidReviewHistoryError, match="provenance metadata"):
        service.build_review_queue(matching, existing_decisions=[forged_prov])

    # J. Tamper CONFIRM decision by nulling resulting_transaction_id -> rejected!
    nulled_txn = d1.model_copy(update={"resulting_transaction_id": None})
    with pytest.raises(InvalidReviewHistoryError, match="claims resulting_transaction_id"):
        service.build_review_queue(matching, existing_decisions=[nulled_txn])


def test_adversarial_3_reviewer_context_rejects_contradictory_identity_source() -> None:
    """ReviewerContext rejects unrecorded with populated fields or auth_context with null fields."""
    with pytest.raises(ValidationError, match="identity_source='unrecorded'"):
        ReviewerContext(reviewer_id="usr_1", identity_source="unrecorded")

    with pytest.raises(ValidationError, match="identity_source='auth_context'"):
        ReviewerContext(identity_source="auth_context")

    with pytest.raises(ValidationError, match="identity_source='caller_supplied'"):
        ReviewerContext(reviewer_id="   ", identity_source="caller_supplied")


# ---------------------------------------------------------------------------
# 4 & 5. Reusing Old Fingerprints & Submitting Against Different MatchingResponse
# ---------------------------------------------------------------------------


def test_adversarial_4_and_5_stale_fingerprints_and_wrong_matching_response_return_409() -> None:
    """Old review/matching fingerprints and cross-MatchingResponse decision replay return HTTP 409."""
    matching_a = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    matching_b = _build_corrected_case_2_matching(email_repeats_warehouse_count=False)

    app = create_app()
    client = TestClient(app)

    q_a = client.post(
        "/documents/review/queue",
        json={"matching_response": matching_a.model_dump(mode="json"), "existing_decisions": []},
    ).json()

    # Step 1 confirm on matching_a
    r1 = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching_a.model_dump(mode="json"),
            "existing_decisions": [],
            "decision": {
                "candidate_id": make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1"),
                "action": "confirm",
            },
            "expected_state_fingerprint": q_a["review_state_fingerprint"],
            "expected_matching_fingerprint": q_a["matching_state_fingerprint"],
        },
    )
    assert r1.status_code == 200
    r1_body = r1.json()

    # Reuse old review_state_fingerprint (q_a) after r1 -> 409
    r_old_review_fp = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching_a.model_dump(mode="json"),
            "existing_decisions": r1_body["decision_history"],
            "decision": {
                "candidate_id": make_doc_to_txn_candidate_id("bundle_1:doc_4", "txn_1"),
                "action": "confirm",
            },
            "expected_state_fingerprint": q_a["review_state_fingerprint"],
        },
    )
    assert r_old_review_fp.status_code == 409

    # Reuse old matching_state_fingerprint (q_a) against matching_b -> 409
    r_old_match_fp = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching_b.model_dump(mode="json"),
            "existing_decisions": [],
            "decision": {
                "candidate_id": make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1"),
                "action": "confirm",
            },
            "expected_matching_fingerprint": q_a["matching_state_fingerprint"],
        },
    )
    assert r_old_match_fp.status_code == 409

    # Submit matching_a's decision history against a different MatchingResponse (matching_b) -> 409
    r_wrong_matching = client.post(
        "/documents/review/decide",
        json={
            "matching_response": matching_b.model_dump(mode="json"),
            "existing_decisions": r1_body["decision_history"],
            "decision": {
                "candidate_id": make_doc_to_txn_candidate_id("bundle_1:doc_4", "txn_1"),
                "action": "confirm",
            },
        },
    )
    assert r_wrong_matching.status_code == 409
    assert "matching_state_fingerprint" in r_wrong_matching.json()["detail"]


# ---------------------------------------------------------------------------
# 6 & 7. Sibling Isolation & Conflicting Existing Transaction Assignment
# ---------------------------------------------------------------------------


def test_adversarial_6_and_7_sibling_isolation_and_conflicting_assignment_in_history() -> None:
    """Confirming one candidate leaves siblings pending; smuggled reassignment in history fails 409."""
    parties = PartyDetails(buyer_name="Meridian Auto", supplier_name="Deccan Fasteners")
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="conflict_assign.pdf",
        page_count=6,
        model="gemini-3.5-flash",
        document_count=6,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(document_type=DocumentType.PURCHASE_ORDER, document_reference="PO-A"),
                parties=parties,
                evidence=DocumentEvidence(source_pages=[1]),
            ),
            ExtractedDocument(
                document_id="doc_2",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.TAX_INVOICE,
                    document_reference="INV-A",
                    purchase_order_references=["PO-A"],
                ),
                parties=parties,
                evidence=DocumentEvidence(source_pages=[2]),
            ),
            ExtractedDocument(
                document_id="doc_3",
                page_numbers=[3],
                document_metadata=DocumentMetadata(document_type=DocumentType.PURCHASE_ORDER, document_reference="PO-B"),
                parties=parties,
                evidence=DocumentEvidence(source_pages=[3]),
            ),
            ExtractedDocument(
                document_id="doc_4",
                page_numbers=[4],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.TAX_INVOICE,
                    document_reference="INV-B",
                    purchase_order_references=["PO-B"],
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
            ExtractedDocument(
                document_id="doc_6",
                page_numbers=[6],
                document_metadata=DocumentMetadata(document_type=DocumentType.PAYMENT_ADVICE),
                parties=parties,
                evidence=DocumentEvidence(source_pages=[6]),
            ),
        ],
    )

    matching = CrossDocumentMatcher().match_bundles([bundle])
    service = EvidenceReviewService(clock=_SteppingClock())

    c_doc5_t1 = make_doc_to_txn_candidate_id("bundle_1:doc_5", "txn_1")
    c_doc5_t2 = make_doc_to_txn_candidate_id("bundle_1:doc_5", "txn_2")
    c_doc6_t1 = make_doc_to_txn_candidate_id("bundle_1:doc_6", "txn_1")
    c_doc6_t2 = make_doc_to_txn_candidate_id("bundle_1:doc_6", "txn_2")

    r1 = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(candidate_id=c_doc5_t1, action=ReviewAction.CONFIRM),
    )

    # Sibling candidates for doc_6 remain untouched and pending!
    pending_ids = {c.candidate_id for c in r1.review_queue.pending_candidates}
    assert c_doc6_t1 in pending_ids
    assert c_doc6_t2 in pending_ids
    assert c_doc5_t1 not in pending_ids
    assert c_doc5_t2 not in pending_ids  # doc_5 is already confirmed in txn_1

    # Confirming doc_5 into txn_2 via apply_decision -> ReviewConflictError (HTTP 409)
    with pytest.raises(ReviewConflictError, match="already confirmed in transaction 'txn_1'"):
        service.apply_decision(
            matching=matching,
            existing_decisions=r1.decision_history,
            decision_input=ReviewDecisionInput(candidate_id=c_doc5_t2, action=ReviewAction.CONFIRM),
        )

    # Smuggling both doc_5->txn_1 AND doc_5->txn_2 inside existing_decisions -> ReviewConflictError (HTTP 409)
    r_alt = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(candidate_id=c_doc5_t2, action=ReviewAction.CONFIRM),
    )
    smuggled_d2 = r_alt.applied_decision.model_copy(
        update={
            "decision_id": "revdec:2",
            "prior_review_state_fingerprint": r1.review_state_fingerprint,
            "decided_at": r1.applied_decision.decided_at + timedelta(minutes=1),
        }
    )
    with pytest.raises(ReviewConflictError, match="already confirmed in transaction 'txn_1'"):
        service.build_review_queue(matching, existing_decisions=[r1.applied_decision, smuggled_d2])


# ---------------------------------------------------------------------------
# 8 & 9. Link Origin Separation & Full Provenance Survival Across Repeated Regeneration
# ---------------------------------------------------------------------------


def test_adversarial_8_and_9_link_origins_and_provenance_survive_repeated_regeneration() -> None:
    """After multiple mixed decisions, automatic vs human links and full provenance remain intact."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    service = EvidenceReviewService(clock=_SteppingClock())

    # Step 1: Reject doc_5 -> txn_1
    r1 = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(
            candidate_id=make_doc_to_txn_candidate_id("bundle_1:doc_5", "txn_1"),
            action=ReviewAction.REJECT,
            rationale="Email hold requires separate review.",
        ),
    )
    # Step 2: Confirm doc_3 -> txn_1
    r2 = service.apply_decision(
        matching=matching,
        existing_decisions=r1.decision_history,
        decision_input=ReviewDecisionInput(
            candidate_id=make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1"),
            action=ReviewAction.CONFIRM,
            rationale="Challan confirmed.",
        ),
        expected_state_fingerprint=r1.review_state_fingerprint,
    )
    # Step 3: Confirm doc_4 -> txn_1
    r3 = service.apply_decision(
        matching=matching,
        existing_decisions=r2.decision_history,
        decision_input=ReviewDecisionInput(
            candidate_id=make_doc_to_txn_candidate_id("bundle_1:doc_4", "txn_1"),
            action=ReviewAction.CONFIRM,
            rationale="Payment advice confirmed.",
        ),
        expected_state_fingerprint=r2.review_state_fingerprint,
    )

    # Automatic vs Human links remain strictly distinguishable in queue AND evidence graph
    assert len(r3.review_queue.automatic_confirmed_links) == 1
    auto_l = r3.review_queue.automatic_confirmed_links[0]
    assert auto_l.link_origin == "automatic_explicit_reference"
    assert auto_l.match_rule == MatchRule.EXACT_PO_REFERENCE
    assert auto_l.confidence == MatchConfidence.HIGH_EXPLICIT_REFERENCE
    assert auto_l.review_decision_id is None

    assert len(r3.review_queue.human_confirmed_links) == 2
    assert all(hl.link_origin == "human_confirmed" for hl in r3.review_queue.human_confirmed_links)
    assert [hl.review_decision_id for hl in r3.review_queue.human_confirmed_links] == [
        "revdec:2",
        "revdec:3",
    ]

    graph = r3.evidence_graph
    explicit_edges = [e for e in graph.confirmed_edges if e.edge_type == ConfirmedEdgeType.EXPLICIT_REFERENCE_LINK]
    human_edges = [e for e in graph.confirmed_edges if e.edge_type == ConfirmedEdgeType.HUMAN_CONFIRMED_LINK]
    assert len(explicit_edges) == 1
    assert explicit_edges[0].review_decision_id is None
    assert len(human_edges) == 2
    assert {e.review_decision_id for e in human_edges} == {"revdec:2", "revdec:3"}

    # Full provenance (bundle_id, source_filename, original_document_id, source_pages, field_path)
    # survives across every regenerated artifact
    for doc_node in graph.document_nodes:
        assert doc_node.bundle_id == "bundle_1"
        assert doc_node.source_filename == "synthetic_transaction_case_2.pdf"
        assert doc_node.original_document_id.startswith("doc_")
        assert len(doc_node.page_numbers) >= 1
        assert doc_node.provenance.bundle_id == "bundle_1"
        assert doc_node.provenance.source_pages == doc_node.page_numbers

    case = r3.reconciliation_report.transaction_cases[0]
    assert len(case.provenance) >= 1
    assert all(p.bundle_id == "bundle_1" and p.source_filename == "synthetic_transaction_case_2.pdf" for p in case.provenance)
    assert case.commercial_comparison.invoice_assessment.disclaimer_provenance[0].source_pages == [2]
    assert case.delivery_comparison.confirmed_delivery_records[0].provenance[0].source_pages == [3]
    assert all(
        p.provenance[0].source_pages == [4]
        for p in case.payment_evidence.unconfirmed_payment_advices
    )
    assert r3.reconciliation_report.unresolved_evidence.holds_and_deductions.provisional_holds[0].provenance[0].source_pages == [5]


# ---------------------------------------------------------------------------
# 10. Malformed & Incomplete / Truncated Decision Histories
# ---------------------------------------------------------------------------


def test_adversarial_10_malformed_and_incomplete_decision_histories_rejected() -> None:
    """Truncated histories, blank IDs, naive datetimes, and corrupted MatchingResponse all fail cleanly."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    service = EvidenceReviewService(clock=_SteppingClock())
    app = create_app()
    client = TestClient(app)

    r1 = service.apply_decision(
        matching=matching,
        decision_input=ReviewDecisionInput(
            candidate_id=make_doc_to_txn_candidate_id("bundle_1:doc_3", "txn_1"),
            action=ReviewAction.CONFIRM,
        ),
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
    d1, d2 = r2.decision_history

    # A. Incomplete / truncated history: dropping d1 and sending only [d2] -> fails hash chain!
    with pytest.raises(InvalidReviewHistoryError, match="prior_review_state_fingerprint"):
        service.build_review_queue(matching, existing_decisions=[d2])

    # B. Blank whitespace decision_id -> 422
    blank_id_dec = d1.model_copy(update={"decision_id": "   "})
    with pytest.raises(InvalidReviewHistoryError, match="blank decision_id"):
        service.build_review_queue(matching, existing_decisions=[blank_id_dec])

    # C. Non-canonical doc_to_doc candidate_id (reversed order) -> 422
    non_canonical = d1.model_copy(
        update={"candidate_id": "cand:doc_to_doc:bundle_1:doc_5<->bundle_1:doc_3"}
    )
    with pytest.raises(InvalidReviewHistoryError, match="Non-canonical doc-to-document candidate_id"):
        service.build_review_queue(matching, existing_decisions=[non_canonical])

    # D. Naive (non-timezone-aware) decided_at via API -> HTTP 422
    bad_payload_dec = d1.model_dump(mode="json")
    bad_payload_dec["decided_at"] = "2026-12-16T12:00:00"  # No timezone offset!
    r_naive = client.post(
        "/documents/review/queue",
        json={
            "matching_response": matching.model_dump(mode="json"),
            "existing_decisions": [bad_payload_dec],
        },
    )
    assert r_naive.status_code == 422

    # E. Malformed decision missing required fields via API -> HTTP 422
    r_missing = client.post(
        "/documents/review/queue",
        json={
            "matching_response": matching.model_dump(mode="json"),
            "existing_decisions": [{"decision_id": "revdec:1", "action": "confirm"}],
        },
    )
    assert r_missing.status_code == 422

    # F. Malformed MatchingResponse with document both matched and unmatched -> 422
    corrupt_matching = matching.model_copy(deep=True)
    corrupt_matching.unmatched_documents.append(
        corrupt_matching.unmatched_documents[0].model_copy(update={"document_id": "bundle_1:doc_1"})
    )
    with pytest.raises(InvalidReviewHistoryError, match="cannot be both unmatched and assigned"):
        service.build_review_queue(corrupt_matching)
