"""Offline tests for the deterministic Transaction Evidence Graph and POST /documents/evidence-graph.

Zero Gemini calls, zero database writes.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.models.documents import (
    DeliveryReceiptDetails,
    DocumentEvidence,
    DocumentExtractionResponse,
    DocumentMetadata,
    DocumentType,
    ExtractedDocument,
    PartyDetails,
    PaymentEvidenceSource,
    PaymentRecord,
    TransactionDetails,
)
from app.models.evidence_graph import (
    CandidateEdgeType,
    ConfirmedEdgeType,
    EvidenceAvailabilityStatus,
    EvidenceNodeKind,
    EvidenceOrigin,
)
from app.models.matching import (
    MatchConfidence,
    MatchRule,
)
from app.services.evidence_graph_service import EvidenceGraphBuilder
from app.services.matching_service import CrossDocumentMatcher
from tests.test_matching import _build_synthetic_case_2_extraction


def _build_corrected_case_2_matching(*, email_repeats_warehouse_count: bool = False):
    """Return MatchingResponse for the corrected Synthetic Case 2 (PO+Invoice linked; 3 unmatched)."""
    extraction = _build_synthetic_case_2_extraction(
        delivery_po_refs=[],
        payment_po_refs=[],
        payment_inv_refs=[],
        email_po_refs=[],
        email_inv_refs=[],
        email_challan_refs=[],
    )
    if email_repeats_warehouse_count:
        # Simulate live extraction where buyer email repeats warehouse's 1,850 count.
        email_doc = extraction.documents[4].model_copy(
            update={
                "delivery": DeliveryReceiptDetails(
                    physically_received_quantity=1850.0,
                    damaged_quantity=20.0,
                )
            }
        )
        extraction = extraction.model_copy(
            update={"documents": [*extraction.documents[:4], email_doc]}
        )
    return CrossDocumentMatcher().match_bundles([extraction])


# ---------------------------------------------------------------------------
# Synthetic Case 2 End-to-End Graph Behaviour
# ---------------------------------------------------------------------------


def test_case_2_confirmed_links_vs_unmatched_documents_and_candidate_edges() -> None:
    """PO+Invoice form confirmed txn_1; Delivery, Payment Advice, and Email stay unmatched."""
    matching = _build_corrected_case_2_matching()
    graph = EvidenceGraphBuilder().build(matching)

    assert graph.schema_version == "1.0"
    assert graph.summary.transaction_count == 1
    assert graph.summary.document_count == 5
    assert graph.summary.matched_document_count == 2
    assert graph.summary.unmatched_document_count == 3

    # Transaction node contains ONLY PO and Invoice — never unmatched docs.
    txn_node = graph.transaction_nodes[0]
    assert txn_node.node_id == "node:txn:txn_1"
    assert txn_node.is_complete_evidence_chain is False
    assert txn_node.confirmed_document_ids == ["bundle_1:doc_1", "bundle_1:doc_2"]
    assert "purchase_order:MAS/PO/26-1187" in txn_node.anchor_references

    # Unmatched documents remain first-class visible DocumentNodes with transaction_id=None.
    assert graph.unmatched_document_node_ids == [
        "node:doc:bundle_1:doc_3",
        "node:doc:bundle_1:doc_4",
        "node:doc:bundle_1:doc_5",
    ]
    doc_nodes_by_id = {n.document_id: n for n in graph.document_nodes}
    assert doc_nodes_by_id["bundle_1:doc_1"].match_status == "matched"
    assert doc_nodes_by_id["bundle_1:doc_2"].match_status == "matched"
    for unmatched_id in ("bundle_1:doc_3", "bundle_1:doc_4", "bundle_1:doc_5"):
        node = doc_nodes_by_id[unmatched_id]
        assert node.match_status == "unmatched"
        assert node.transaction_id is None
        assert node.unmatched_reason is not None

    # Confirmed explicit-reference link exists ONLY between PO and Invoice.
    explicit_links = [
        e for e in graph.confirmed_edges if e.edge_type == ConfirmedEdgeType.EXPLICIT_REFERENCE_LINK
    ]
    assert len(explicit_links) == 1
    assert explicit_links[0].source_node_id == "node:doc:bundle_1:doc_1"
    assert explicit_links[0].target_node_id == "node:doc:bundle_1:doc_2"
    assert explicit_links[0].match_rule == MatchRule.EXACT_PO_REFERENCE
    assert explicit_links[0].matched_value == "MAS/PO/26-1187"
    assert explicit_links[0].confidence == MatchConfidence.HIGH_EXPLICIT_REFERENCE
    assert explicit_links[0].is_confirmed is True

    # Transaction membership edges include ONLY doc_1 and doc_2.
    membership_targets = {
        e.target_node_id
        for e in graph.confirmed_edges
        if e.edge_type == ConfirmedEdgeType.TRANSACTION_INCLUDES_DOCUMENT
    }
    assert membership_targets == {"node:doc:bundle_1:doc_1", "node:doc:bundle_1:doc_2"}

    # Candidate edges carry explicit reason, supporting signals, unconfirmed status, and zero membership.
    cand_txn_edges = [
        e
        for e in graph.candidate_edges
        if e.edge_type == CandidateEdgeType.CANDIDATE_TRANSACTION_MEMBERSHIP
    ]
    assert {e.source_node_id for e in cand_txn_edges} == {
        "node:doc:bundle_1:doc_3",
        "node:doc:bundle_1:doc_4",
        "node:doc:bundle_1:doc_5",
    }
    for edge in cand_txn_edges:
        assert edge.target_node_id == "node:txn:txn_1"
        assert edge.status == "candidate_unconfirmed"
        assert edge.is_confirmed is False
        assert edge.auto_merged is False
        assert edge.grants_transaction_membership is False
        assert edge.match_rule == MatchRule.PARTY_SIGNAL_ONLY
        assert "no automatic transaction membership" in edge.reason.lower()
        assert any("matching_buyer_name" in s for s in edge.supporting_signals)
        assert any("matching_supplier_name" in s for s in edge.supporting_signals)


def test_existing_unmatched_delivery_and_payment_evidence_are_not_marked_missing() -> None:
    """Supplied-but-unlinked delivery and payment docs must be available_unlinked, NOT missing."""
    matching = _build_corrected_case_2_matching()
    graph = EvidenceGraphBuilder().build(matching)

    txn = graph.transaction_nodes[0]
    avail_by_cat = {item.category: item for item in txn.evidence_availability}

    assert avail_by_cat["purchase_order"].status == EvidenceAvailabilityStatus.CONFIRMED_LINKED
    assert avail_by_cat["purchase_order"].confirmed_document_ids == ["bundle_1:doc_1"]

    assert avail_by_cat["delivery_receipt"].status == EvidenceAvailabilityStatus.SUPPLIED_BUT_UNLINKED
    assert avail_by_cat["delivery_receipt"].available_unlinked_document_ids == ["bundle_1:doc_3"]

    assert avail_by_cat["payment_evidence"].status == EvidenceAvailabilityStatus.SUPPLIED_BUT_UNLINKED
    assert avail_by_cat["payment_evidence"].available_unlinked_document_ids == ["bundle_1:doc_4"]

    assert avail_by_cat["valid_tax_invoice"].status == EvidenceAvailabilityStatus.NOT_SUPPLIED
    assert avail_by_cat["supplier_bank_confirmation"].status == EvidenceAvailabilityStatus.NOT_SUPPLIED

    # Top-level available_unlinked_evidence captures delivery_receipt and payment_evidence.
    unlinked_by_cat = {item.category: item for item in graph.available_unlinked_evidence}
    assert set(unlinked_by_cat.keys()) == {"delivery_receipt", "payment_evidence"}
    assert unlinked_by_cat["delivery_receipt"].available_document_ids == ["bundle_1:doc_3"]
    assert unlinked_by_cat["delivery_receipt"].availability_status == "supplied_but_unlinked"
    assert unlinked_by_cat["payment_evidence"].available_document_ids == ["bundle_1:doc_4"]
    assert unlinked_by_cat["payment_evidence"].availability_status == "supplied_but_unlinked"

    # Neither delivery_receipt nor payment_evidence may appear in missing_evidence_requirements!
    missing_categories = {r.category for r in graph.missing_evidence_requirements}
    assert "delivery_receipt" not in missing_categories
    assert "payment_evidence" not in missing_categories
    assert "valid_tax_invoice" in missing_categories
    assert "supplier_bank_confirmation" in missing_categories
    assert "quality_report" in missing_categories
    assert "signed_shortage_claim" in missing_categories
    assert all(r.availability_status == "not_supplied" for r in graph.missing_evidence_requirements)


def test_truly_missing_delivery_and_payment_evidence_when_absent_from_input() -> None:
    """When NO delivery or payment doc exists anywhere in input, they MUST be marked not_supplied."""
    full_case_2 = _build_synthetic_case_2_extraction()
    po_and_invoice_only = full_case_2.model_copy(
        update={
            "page_count": 2,
            "document_count": 2,
            "documents": full_case_2.documents[:2],
        }
    )
    matching = CrossDocumentMatcher().match_bundles([po_and_invoice_only])
    graph = EvidenceGraphBuilder().build(matching)

    assert graph.available_unlinked_evidence == []
    avail_by_cat = {item.category: item for item in graph.transaction_nodes[0].evidence_availability}
    assert avail_by_cat["purchase_order"].status == EvidenceAvailabilityStatus.CONFIRMED_LINKED
    assert avail_by_cat["delivery_receipt"].status == EvidenceAvailabilityStatus.NOT_SUPPLIED
    assert avail_by_cat["payment_evidence"].status == EvidenceAvailabilityStatus.NOT_SUPPLIED
    assert avail_by_cat["valid_tax_invoice"].status == EvidenceAvailabilityStatus.NOT_SUPPLIED
    assert avail_by_cat["supplier_bank_confirmation"].status == EvidenceAvailabilityStatus.NOT_SUPPLIED

    missing_categories = {r.category for r in graph.missing_evidence_requirements}
    assert {"valid_tax_invoice", "delivery_receipt", "payment_evidence"}.issubset(missing_categories)


def test_secondary_document_reporting_primary_figure_is_preserved_without_double_counting() -> None:
    """Buyer email repeating 1,850 must be reported_secondary, never counted as an independent receipt."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    graph = EvidenceGraphBuilder().build(matching)

    # Exactly ONE independent primary physical delivery receipt node (on doc_3 only).
    primary_receipt_nodes = [
        n
        for n in graph.evidence_nodes
        if n.kind == EvidenceNodeKind.DELIVERY_RECEIPT_COUNT
    ]
    assert len(primary_receipt_nodes) == 1
    assert primary_receipt_nodes[0].document_id == "bundle_1:doc_3"
    assert primary_receipt_nodes[0].evidence_origin == EvidenceOrigin.DIRECT_PRIMARY
    assert primary_receipt_nodes[0].is_independent_primary_evidence is True
    assert primary_receipt_nodes[0].attributes["physically_received_quantity"] == "1850.0"

    # Email's restated 1,850 figure is preserved intact as REPORTED_DELIVERY_EVIDENCE (not deleted!).
    reported_delivery_nodes = [
        n
        for n in graph.evidence_nodes
        if n.kind == EvidenceNodeKind.REPORTED_DELIVERY_EVIDENCE
    ]
    assert len(reported_delivery_nodes) == 1
    reported = reported_delivery_nodes[0]
    assert reported.document_id == "bundle_1:doc_5"
    assert reported.evidence_origin == EvidenceOrigin.REPORTED_SECONDARY
    assert reported.is_independent_primary_evidence is False
    assert reported.epistemic_status == "reported_secondary_reference"
    assert reported.reported_source_note is not None
    assert "not independent physical warehouse receipt evidence" in reported.reported_source_note.lower()
    assert reported.attributes["physically_received_quantity"] == "1850.0"
    assert reported.attributes["damaged_quantity"] == "20.0"
    assert reported.provenance[0].document_id == "bundle_1:doc_5"
    assert reported.provenance[0].source_pages == [5]

    # Summary tracks direct primary vs secondary reported counts separately.
    assert graph.summary.reported_secondary_evidence_node_count == 1
    assert (
        graph.summary.direct_evidence_node_count
        + graph.summary.reported_secondary_evidence_node_count
        == graph.summary.evidence_node_count
    )


def test_secondary_email_mentioning_payment_is_marked_reported_secondary() -> None:
    """A payment referenced inside an email must be reported_secondary, not independent payment evidence."""
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="email_only.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(document_type=DocumentType.BUYER_EMAIL),
                payments=[
                    PaymentRecord(
                        payment_reference="MAS-UTR-261210-441",
                        payment_amount=60000.0,
                        currency="INR",
                        stated_status="Successful",
                        evidence_source=PaymentEvidenceSource.EMAIL_REFERENCE,
                        is_bank_confirmed=False,
                        source_page=1,
                    )
                ],
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )
    matching = CrossDocumentMatcher().match_bundles([bundle])
    graph = EvidenceGraphBuilder().build(matching)

    reported_pays = [
        n for n in graph.evidence_nodes if n.kind == EvidenceNodeKind.REPORTED_PAYMENT_EVIDENCE
    ]
    assert len(reported_pays) == 1
    assert reported_pays[0].evidence_origin == EvidenceOrigin.REPORTED_SECONDARY
    assert reported_pays[0].is_independent_primary_evidence is False
    assert [
        n for n in graph.evidence_nodes if n.kind == EvidenceNodeKind.BANK_CONFIRMED_SETTLEMENT
    ] == []


def test_case_2_preserves_unconfirmed_payments_provisional_hold_discrepancies_and_missing_reqs() -> None:
    """Verify all epistemic evidence, unresolved contradictions, and truly missing requirements."""
    matching = _build_corrected_case_2_matching()
    graph = EvidenceGraphBuilder().build(matching)

    # Two unconfirmed payer-side payment evidence nodes (zero bank settlements).
    unconfirmed_pay_nodes = [
        n for n in graph.evidence_nodes if n.kind == EvidenceNodeKind.UNCONFIRMED_PAYMENT_ADVICE
    ]
    confirmed_pay_nodes = [
        n for n in graph.evidence_nodes if n.kind == EvidenceNodeKind.BANK_CONFIRMED_SETTLEMENT
    ]
    assert len(unconfirmed_pay_nodes) == 2
    assert confirmed_pay_nodes == []
    assert {n.attributes["payment_reference_canonical"] for n in unconfirmed_pay_nodes} == {
        "MAS-UTR-261210-441",
        "MAS-UTR-261215-908",
    }
    assert all(n.transaction_id is None for n in unconfirmed_pay_nodes)
    assert all(n.attributes["is_bank_confirmed"] is False for n in unconfirmed_pay_nodes)

    # Provisional INR 12,000 hold preserved as provisional and unagreed (zero approved deductions).
    hold_nodes = [n for n in graph.evidence_nodes if n.kind == EvidenceNodeKind.PROVISIONAL_HOLD]
    approved_ded_nodes = [
        n for n in graph.evidence_nodes if n.kind == EvidenceNodeKind.APPROVED_DEDUCTION
    ]
    assert len(hold_nodes) == 1
    assert approved_ded_nodes == []
    assert hold_nodes[0].attributes["amount"] == "12000.0"
    assert hold_nodes[0].attributes["is_provisional"] is True
    assert hold_nodes[0].attributes["is_agreed_deduction"] is False
    assert hold_nodes[0].epistemic_status == "provisional_unagreed"
    assert hold_nodes[0].transaction_id is None

    # Contradiction: 2,000 dispatched vs 1,850 recorded received (never auto-resolved).
    discrepancy_nodes = [
        n
        for n in graph.contradiction_and_uncertainty_nodes
        if n.category == "dispatched_vs_received_discrepancy"
    ]
    assert len(discrepancy_nodes) == 1
    assert discrepancy_nodes[0].node_kind == "contradiction"
    assert discrepancy_nodes[0].resolved is False
    assert "2000" in discrepancy_nodes[0].description
    assert "1850" in discrepancy_nodes[0].description

    # Uncertainty: unsigned and undated handwritten 1,780 preserved cleanly.
    handwritten_nodes = [
        n
        for n in graph.contradiction_and_uncertainty_nodes
        if n.category == "handwritten_annotation"
    ]
    assert len(handwritten_nodes) == 1
    assert handwritten_nodes[0].stated_value == "1,780"
    assert handwritten_nodes[0].is_signed is False
    assert handwritten_nodes[0].is_dated is False
    assert handwritten_nodes[0].resolved is False

    # Missing evidence represented as MissingEvidenceRequirement (not fabricated DocumentNodes).
    assert len(graph.document_nodes) == 5
    req_categories = {r.category for r in graph.missing_evidence_requirements}
    assert "valid_tax_invoice" in req_categories
    assert "quality_report" in req_categories
    assert "signed_shortage_claim" in req_categories
    assert "supplier_bank_confirmation" in req_categories
    assert "signed_final_count" in req_categories
    assert "debit_note" in req_categories
    assert "approved_deduction_calculation" in req_categories
    assert "delivery_receipt" not in req_categories
    assert "payment_evidence" not in req_categories

    # Zero payable/balance calculations anywhere in serialized graph.
    serialized = graph.model_dump_json()
    for forbidden in ("payable_amount", "balance_due", "net_payable", "net_settlement"):
        assert forbidden not in serialized


def test_candidate_edges_never_appear_in_confirmed_edges() -> None:
    """Candidate relationships (party-only or separator-drift) must never become confirmed edges."""
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="sep_and_party.pdf",
        page_count=3,
        model="gemini-3.5-flash",
        document_count=3,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="MAS/PO/26-1187",
                ),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Private Limited",
                    supplier_name="Deccan Fasteners and Components",
                ),
                evidence=DocumentEvidence(source_pages=[1]),
            ),
            ExtractedDocument(
                document_id="doc_2",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.SUPPLIER_INVOICE,
                    document_reference="DFC/INV/26-204",
                    purchase_order_references=["MAS-PO-261187"],  # Separator drift!
                ),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Private Limited",
                    supplier_name="Deccan Fasteners and Components",
                ),
                evidence=DocumentEvidence(source_pages=[2]),
            ),
            ExtractedDocument(
                document_id="doc_3",
                page_numbers=[3],
                document_metadata=DocumentMetadata(document_type=DocumentType.BUYER_EMAIL),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Private Limited",
                    supplier_name="Deccan Fasteners and Components",
                ),
                evidence=DocumentEvidence(source_pages=[3]),
            ),
        ],
    )

    matching = CrossDocumentMatcher().match_bundles([bundle])
    graph = EvidenceGraphBuilder().build(matching)

    assert graph.transaction_nodes == []
    assert [
        e
        for e in graph.confirmed_edges
        if e.edge_type
        in (
            ConfirmedEdgeType.EXPLICIT_REFERENCE_LINK,
            ConfirmedEdgeType.TRANSACTION_INCLUDES_DOCUMENT,
        )
    ] == []
    assert len(graph.candidate_edges) >= 1
    assert any(
        e.match_rule == MatchRule.SEPARATOR_NORMALIZED_CANDIDATE
        and any("separator_normalized_alphanumeric_match" in s for s in e.supporting_signals)
        for e in graph.candidate_edges
    )
    for edge in graph.candidate_edges:
        assert edge.is_confirmed is False
        assert edge.auto_merged is False
        assert edge.grants_transaction_membership is False
        assert edge.status in ("candidate_unconfirmed", "conflicting_unconfirmed")
        assert len(edge.supporting_signals) >= 1
        assert bool(edge.reason.strip())


def test_provenance_preserved_across_all_nodes_and_edges() -> None:
    """Every document, evidence, contradiction/uncertainty, requirement, unlinked item, and edge retains provenance."""
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)
    graph = EvidenceGraphBuilder().build(matching)

    for doc_node in graph.document_nodes:
        assert doc_node.provenance.bundle_id == "bundle_1"
        assert doc_node.provenance.source_filename == "synthetic_transaction_case_2.pdf"
        assert doc_node.provenance.source_pages == doc_node.page_numbers

    for ev_node in graph.evidence_nodes:
        assert len(ev_node.provenance) >= 1
        assert all(p.bundle_id == "bundle_1" for p in ev_node.provenance)
        assert all(p.source_filename == "synthetic_transaction_case_2.pdf" for p in ev_node.provenance)
        assert all(len(p.source_pages) >= 1 for p in ev_node.provenance)
        assert all(bool(p.field_path) for p in ev_node.provenance)

    for item in graph.available_unlinked_evidence:
        assert len(item.provenance) >= 1
        assert all(p.bundle_id == "bundle_1" for p in item.provenance)

    for unc_node in graph.contradiction_and_uncertainty_nodes:
        assert len(unc_node.provenance) >= 1
        assert all(p.bundle_id == "bundle_1" for p in unc_node.provenance)

    for req in graph.missing_evidence_requirements:
        assert len(req.provenance) >= 1
        assert all(p.bundle_id == "bundle_1" for p in req.provenance)

    for edge in graph.confirmed_edges:
        assert len(edge.provenance) >= 1

    for edge in graph.candidate_edges:
        assert len(edge.provenance) >= 1


# ---------------------------------------------------------------------------
# Multiple Groups, Multi-Bundle Identity, Conflicts & No Accidental Merging
# ---------------------------------------------------------------------------


def test_multiple_incomplete_transaction_groups_stay_separate() -> None:
    """Two distinct incomplete transaction groups plus an unmatched doc stay separate."""
    extraction = _build_synthetic_case_2_extraction(
        delivery_po_refs=[],
        payment_po_refs=[],
        payment_inv_refs=[],
        email_po_refs=[],
        email_inv_refs=[],
        email_challan_refs=["DFC/DC/26-091"],
    )
    matching = CrossDocumentMatcher().match_bundles([extraction])
    graph = EvidenceGraphBuilder().build(matching)

    assert graph.summary.transaction_count == 2
    assert graph.summary.matched_document_count == 4
    assert graph.summary.unmatched_document_count == 1

    txn_1, txn_2 = graph.transaction_nodes
    assert txn_1.confirmed_document_ids == ["bundle_1:doc_1", "bundle_1:doc_2"]
    assert txn_2.confirmed_document_ids == ["bundle_1:doc_3", "bundle_1:doc_5"]
    assert graph.unmatched_document_node_ids == ["node:doc:bundle_1:doc_4"]

    cand_targets = {
        e.target_node_id
        for e in graph.candidate_edges
        if e.source_node_id == "node:doc:bundle_1:doc_4"
        and e.edge_type == CandidateEdgeType.CANDIDATE_TRANSACTION_MEMBERSHIP
    }
    assert cand_targets == {"node:txn:txn_1", "node:txn:txn_2"}


def test_multiple_bundles_preserve_unique_identities_and_no_accidental_party_merge() -> None:
    """Separate PDF bundles with identical doc_1 IDs and identical party/amount do not merge."""
    bundle_po_1 = DocumentExtractionResponse(
        schema_version="2.0",
        filename="po_order_a.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-A",
                ),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Private Limited",
                    supplier_name="Deccan Fasteners and Components",
                ),
                transaction=TransactionDetails(total_amount=150000.0, currency="INR"),
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )
    bundle_inv_1 = DocumentExtractionResponse(
        schema_version="2.0",
        filename="invoice_order_a.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.SUPPLIER_INVOICE,
                    document_reference="INV-A",
                    purchase_order_references=["PO-A"],
                ),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Pvt. Ltd.",
                    supplier_name="Deccan Fasteners and Components",
                ),
                transaction=TransactionDetails(total_amount=150000.0, currency="INR"),
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )
    bundle_po_2 = DocumentExtractionResponse(
        schema_version="2.0",
        filename="po_order_b.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-B",
                ),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Private Limited",
                    supplier_name="Deccan Fasteners and Components",
                ),
                transaction=TransactionDetails(total_amount=150000.0, currency="INR"),
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )

    matching = CrossDocumentMatcher().match_bundles([bundle_po_1, bundle_inv_1, bundle_po_2])
    graph = EvidenceGraphBuilder().build(matching)

    assert graph.input_bundle_count == 3
    assert [n.document_id for n in graph.document_nodes] == [
        "bundle_1:doc_1",
        "bundle_2:doc_1",
        "bundle_3:doc_1",
    ]
    assert [n.source_filename for n in graph.document_nodes] == [
        "po_order_a.pdf",
        "invoice_order_a.pdf",
        "po_order_b.pdf",
    ]
    assert len(graph.transaction_nodes) == 1
    assert graph.transaction_nodes[0].confirmed_document_ids == [
        "bundle_1:doc_1",
        "bundle_2:doc_1",
    ]
    assert graph.unmatched_document_node_ids == ["node:doc:bundle_3:doc_1"]


def test_party_mismatch_conflict_appears_as_conflict_node_and_candidate_edge_only() -> None:
    """Conflicting reference matches must NEVER become confirmed edges."""
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="conflict_case.pdf",
        page_count=2,
        model="gemini-3.5-flash",
        document_count=2,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-777",
                ),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Private Limited",
                    supplier_name="Deccan Fasteners and Components",
                ),
                evidence=DocumentEvidence(source_pages=[1]),
            ),
            ExtractedDocument(
                document_id="doc_2",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.SUPPLIER_INVOICE,
                    document_reference="INV-777",
                    purchase_order_references=["PO-777"],
                ),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Private Limited",
                    supplier_name="Unrelated Supplier Pvt Ltd",
                ),
                evidence=DocumentEvidence(source_pages=[2]),
            ),
        ],
    )

    matching = CrossDocumentMatcher().match_bundles([bundle])
    graph = EvidenceGraphBuilder().build(matching)

    assert graph.transaction_nodes == []
    assert [
        e for e in graph.confirmed_edges if e.edge_type == ConfirmedEdgeType.EXPLICIT_REFERENCE_LINK
    ] == []
    assert any(
        n.node_kind == "conflict" and n.category == "party_mismatch_on_shared_reference"
        for n in graph.contradiction_and_uncertainty_nodes
    )
    assert any(
        e.edge_type == CandidateEdgeType.CONFLICTING_REFERENCE_LINK
        and e.status == "conflicting_unconfirmed"
        and e.confidence == MatchConfidence.CONFLICTING
        and e.is_confirmed is False
        and e.grants_transaction_membership is False
        and len(e.supporting_signals) >= 1
        for e in graph.candidate_edges
    )


# ---------------------------------------------------------------------------
# POST /documents/evidence-graph API Endpoint Tests
# ---------------------------------------------------------------------------


def test_post_documents_evidence_graph_returns_valid_graph() -> None:
    """POST /documents/evidence-graph should accept MatchingResponse and return 200."""
    client = TestClient(app)
    matching = _build_corrected_case_2_matching(email_repeats_warehouse_count=True)

    response = client.post(
        "/documents/evidence-graph",
        json=matching.model_dump(mode="json"),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["schema_version"] == "1.0"
    assert body["summary"]["transaction_count"] == 1
    assert body["summary"]["matched_document_count"] == 2
    assert body["summary"]["unmatched_document_count"] == 3
    assert body["summary"]["available_unlinked_evidence_count"] == 2
    assert body["summary"]["reported_secondary_evidence_node_count"] == 1
    assert body["unmatched_document_node_ids"] == [
        "node:doc:bundle_1:doc_3",
        "node:doc:bundle_1:doc_4",
        "node:doc:bundle_1:doc_5",
    ]


def test_post_documents_evidence_graph_rejects_bad_schema_version_and_dangling_refs() -> None:
    """Invalid matching schema_version or unknown document IDs should return 422."""
    client = TestClient(app)
    matching = _build_corrected_case_2_matching()

    bad_version = matching.model_copy(update={"schema_version": "9.9"})
    resp_ver = client.post(
        "/documents/evidence-graph",
        json=bad_version.model_dump(mode="json"),
    )
    assert resp_ver.status_code == 422
    assert "Unsupported matching response schema_version" in resp_ver.json()["detail"]

    dangling_payload = matching.model_dump(mode="json")
    dangling_payload["transaction_groups"][0]["document_ids"].append("bundle_1:doc_999")
    resp_dangling = client.post("/documents/evidence-graph", json=dangling_payload)
    assert resp_dangling.status_code == 422
    assert "unknown document_id" in resp_dangling.json()["detail"]
