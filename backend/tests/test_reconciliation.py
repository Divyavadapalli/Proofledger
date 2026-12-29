"""Offline tests for Evidence-Based Reconciliation Engine v1.0 and POST /documents/reconcile.

Zero Gemini calls, zero database writes.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient

from app.main import app
from app.models.documents import (
    CommunicationDetails,
    CommunicationDirection,
    DeliveryReceiptDetails,
    DocumentEvidence,
    DocumentExtractionResponse,
    DocumentMetadata,
    DocumentType,
    ExtractedDocument,
    LineItem,
    PartyDetails,
    PaymentEvidenceSource,
    PaymentRecord,
    ProvisionalHold,
    TransactionDetails,
)
from app.models.evidence_graph import EvidenceAvailabilityStatus
from app.models.matching import HoldAgreementStatus, PaymentConfirmationClass
from app.models.reconciliation import (
    DiscrepancyCategory,
    EvidenceConfidenceLevel,
    InvoiceTaxValidityStatus,
    LineItemMatchBasis,
    ReconciliationStatus,
)
from app.services.evidence_graph_service import EvidenceGraphBuilder
from app.services.matching_service import CrossDocumentMatcher
from app.services.reconciliation_service import EvidenceReconciliationEngine
from tests.test_evidence_graph import _build_corrected_case_2_matching


def _reconcile_bundles(bundles: list[DocumentExtractionResponse]):
    matching = CrossDocumentMatcher().match_bundles(bundles)
    graph = EvidenceGraphBuilder().build(matching)
    return EvidenceReconciliationEngine().reconcile(graph)


def _build_corrected_case_2_graph(*, email_repeats_warehouse_count: bool = True):
    matching = _build_corrected_case_2_matching(
        email_repeats_warehouse_count=email_repeats_warehouse_count
    )
    return EvidenceGraphBuilder().build(matching)


# ---------------------------------------------------------------------------
# Synthetic Case 2 Full Reconciliation Expectations
# ---------------------------------------------------------------------------


def test_case_2_reconciliation_keeps_unmatched_evidence_separate_and_preserves_all_facts() -> None:
    """Confirmed txn_1 reconciles PO+Invoice only; Delivery, Payment Advice, Email stay unresolved."""
    graph = _build_corrected_case_2_graph(email_repeats_warehouse_count=True)
    report = EvidenceReconciliationEngine().reconcile(graph)

    assert report.schema_version == "1.0"
    assert report.summary.transaction_case_count == 1
    assert report.summary.confirmed_document_count == 2
    assert report.summary.unmatched_document_count == 3
    assert report.global_duplicate_utrs == []

    # Confirmed Transaction Case: ONLY PO (doc_1) and Invoice (doc_2)
    case = report.transaction_cases[0]
    assert case.case_id == "case:txn_1"
    assert case.transaction_id == "txn_1"
    assert case.confirmed_document_ids == ["bundle_1:doc_1", "bundle_1:doc_2"]
    assert case.status == ReconciliationStatus.DISCREPANCIES_IDENTIFIED  # non-tax invoice disclaimer

    # Ordered quantity: 2,000; Invoiced quantity: 2,000; exact line match
    comm = case.commercial_comparison
    assert comm.ordered_quantity_total == Decimal("2000.0")
    assert comm.invoiced_quantity_total == Decimal("2000.0")
    assert len(comm.line_item_comparisons) == 1
    cmp0 = comm.line_item_comparisons[0]
    assert cmp0.match_basis == LineItemMatchBasis.EXACT_CANONICAL_DESCRIPTION
    assert cmp0.description_exact_match is True
    assert cmp0.quantity_matches is True
    assert cmp0.unit_price_matches is True
    assert cmp0.line_total_matches is True
    assert cmp0.differences == []
    assert comm.invoiced_totals[0].is_valid_tax_invoice is False

    # Invoice presence vs tax-validity distinction
    inv_assess = comm.invoice_assessment
    assert inv_assess.invoice_document_supplied is True
    assert inv_assess.invoice_availability_status == EvidenceAvailabilityStatus.CONFIRMED_LINKED
    assert inv_assess.confirmed_invoice_document_ids == ["bundle_1:doc_2"]
    assert inv_assess.tax_validity_status == InvoiceTaxValidityStatus.SUPPLIED_NOT_TAX_VALID
    assert inv_assess.valid_tax_invoice_requirement_satisfied is False
    assert any("not a valid tax invoice" in d.lower() for d in inv_assess.non_tax_disclaimers)
    assert len(inv_assess.disclaimer_provenance) >= 1
    assert inv_assess.disclaimer_provenance[0].document_id == "bundle_1:doc_2"
    assert inv_assess.disclaimer_provenance[0].source_pages == [2]

    # Unmatched documents MUST NOT be included in confirmed transaction delivery/payment/hold calcs!
    assert case.delivery_comparison.confirmed_delivery_records == []
    assert case.delivery_comparison.dispatched_quantity_total is None
    assert case.delivery_comparison.physically_received_quantity_total is None
    assert case.payment_evidence.confirmed_bank_settlements == []
    assert case.payment_evidence.unconfirmed_payment_advices == []
    assert case.payment_evidence.bank_confirmation_status == "none_present"
    assert case.holds_and_deductions.provisional_holds == []
    assert case.holds_and_deductions.approved_deductions == []

    # Availability distinction on confirmed transaction (invoice supplied vs valid_tax_invoice not satisfied)
    avail_by_cat = {a.category: a.status for a in case.evidence_availability}
    assert avail_by_cat["purchase_order"] == EvidenceAvailabilityStatus.CONFIRMED_LINKED
    assert avail_by_cat["invoice"] == EvidenceAvailabilityStatus.CONFIRMED_LINKED
    assert avail_by_cat["delivery_receipt"] == EvidenceAvailabilityStatus.SUPPLIED_BUT_UNLINKED
    assert avail_by_cat["payment_evidence"] == EvidenceAvailabilityStatus.SUPPLIED_BUT_UNLINKED
    assert avail_by_cat["valid_tax_invoice"] == EvidenceAvailabilityStatus.NOT_SUPPLIED
    assert avail_by_cat["supplier_bank_confirmation"] == EvidenceAvailabilityStatus.NOT_SUPPLIED
    assert {u.category for u in case.available_unlinked_evidence} == {
        "delivery_receipt",
        "payment_evidence",
    }

    # Separate Unresolved Evidence Section holds doc_3, doc_4, doc_5 with potential relevance
    unres = report.unresolved_evidence
    assert [u.document_id for u in unres.unmatched_documents] == [
        "bundle_1:doc_3",
        "bundle_1:doc_4",
        "bundle_1:doc_5",
    ]
    assert all(u.candidate_transaction_ids == ["txn_1"] for u in unres.unmatched_documents)

    # Delivery Receipt (doc_3): 2,000 dispatched, 1,850 recorded received, 20 damaged, Lot B pending, handwritten 1,780
    assert len(unres.delivery_records) == 1
    dlv = unres.delivery_records[0]
    assert dlv.document_id == "bundle_1:doc_3"
    assert dlv.match_status == "unmatched"
    assert dlv.confidence == EvidenceConfidenceLevel.DIRECT_UNLINKED
    assert dlv.dispatched_quantity == Decimal("2000.0")
    assert dlv.physically_received_quantity == Decimal("1850.0")
    assert dlv.damaged_quantity == Decimal("20.0")
    assert dlv.quality_acceptance_status == "disclaimed_by_receipt_clause"
    assert dlv.final_quantity_acceptance_status == "disclaimed_by_receipt_clause"
    assert len(dlv.lots) == 2
    assert dlv.lots[0].lot_name == "Lot A" and dlv.lots[0].is_count_pending is False
    assert dlv.lots[1].lot_name == "Lot B" and dlv.lots[1].is_count_pending is True
    assert len(dlv.unverified_quantities) == 1
    uq = dlv.unverified_quantities[0]
    assert uq.stated_value == "1,780"
    assert uq.numeric_value == Decimal("1780")
    assert uq.is_signed is False
    assert uq.is_dated is False
    assert uq.confidence == EvidenceConfidenceLevel.UNVERIFIED_HANDWRITTEN

    # Payment Advice Records (doc_4): A=60,000 Successful, B=50,000 Processed, both unconfirmed
    pays = unres.payment_evidence
    assert pays.bank_confirmation_status == "unconfirmed_advice_only"
    assert pays.confirmed_bank_settlements == []
    assert len(pays.unconfirmed_payment_advices) == 2
    by_utr = {p.payment_reference_canonical: p for p in pays.unconfirmed_payment_advices}
    assert by_utr["MAS-UTR-261210-441"].amount == Decimal("60000.0")
    assert by_utr["MAS-UTR-261210-441"].stated_status == "Successful"
    assert by_utr["MAS-UTR-261210-441"].is_bank_confirmed is False
    assert by_utr["MAS-UTR-261210-441"].confirmation_class == PaymentConfirmationClass.PAYER_ADVICE_UNCONFIRMED
    assert by_utr["MAS-UTR-261215-908"].amount == Decimal("50000.0")
    assert by_utr["MAS-UTR-261215-908"].stated_status == "Processed"
    assert by_utr["MAS-UTR-261215-908"].is_bank_confirmed is False

    # Provisional Hold (doc_5): INR 12,000 provisional & unagreed (zero approved deductions)
    assert len(unres.holds_and_deductions.provisional_holds) == 1
    hold = unres.holds_and_deductions.provisional_holds[0]
    assert hold.amount == Decimal("12000.0")
    assert hold.is_provisional is True
    assert hold.is_agreed_deduction is False
    assert hold.agreement_status == HoldAgreementStatus.PROVISIONAL_UNAGREED
    assert unres.holds_and_deductions.approved_deductions == []

    # Reported secondary evidence (email restating 1,850) preserved without creating a 2nd delivery record
    assert len(unres.reported_secondary_evidence) == 1
    assert unres.reported_secondary_evidence[0].document_id == "bundle_1:doc_5"

    # Unresolved discrepancies include dispatch vs receipt shortage, damaged goods, pending lot, handwritten contradiction
    unres_disc_cats = {d.category for d in unres.discrepancies}
    assert DiscrepancyCategory.DISPATCH_VS_RECEIPT_SHORTAGE in unres_disc_cats
    assert DiscrepancyCategory.DAMAGED_GOODS in unres_disc_cats
    assert DiscrepancyCategory.PENDING_LOT_COUNT in unres_disc_cats
    assert DiscrepancyCategory.UNVERIFIED_HANDWRITTEN_CONTRADICTION in unres_disc_cats

    # All 7 expected missing evidence categories present
    missing_cats = {r.category for r in report.all_missing_evidence_requirements}
    assert {
        "valid_tax_invoice",
        "quality_report",
        "signed_shortage_claim",
        "supplier_bank_confirmation",
        "signed_final_count",
        "debit_note",
        "approved_deduction_calculation",
    }.issubset(missing_cats)
    assert "delivery_receipt" not in missing_cats
    assert "payment_evidence" not in missing_cats

    # Strict non-goal: zero payable/balance/settlement verdict fields in JSON output
    serialized = report.model_dump_json()
    for forbidden in ("payable_amount", "balance_due", "net_payable", "net_settlement", "settlement_verdict"):
        assert forbidden not in serialized
    assert "no payable amount" in report.summary.reconciliation_verdict_withheld_reason.lower()


# ---------------------------------------------------------------------------
# A. Commercial Comparison Discrepancies & Exact Description Rules
# ---------------------------------------------------------------------------


def test_commercial_comparison_flags_qty_price_total_and_does_not_assume_similar_descriptions_match() -> None:
    """PO vs Invoice comparison flags qty/price/total mismatches and refuses fuzzy description pairing."""
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="commercial_diff.pdf",
        page_count=2,
        model="gemini-3.5-flash",
        document_count=2,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-500",
                ),
                transaction=TransactionDetails(
                    line_items=[
                        LineItem(
                            item_description="M10 Steel Bolts",
                            quantity=100.0,
                            unit="pcs",
                            unit_price=10.0,
                            line_total=1000.0,
                            source_page=1,
                        ),
                        LineItem(
                            item_description="Grade 8.8 Hex Nuts",
                            quantity=50.0,
                            unit="pcs",
                            unit_price=5.0,
                            line_total=250.0,
                            source_page=1,
                        ),
                    ],
                    total_amount=1250.0,
                    currency="INR",
                ),
                evidence=DocumentEvidence(source_pages=[1]),
            ),
            ExtractedDocument(
                document_id="doc_2",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.TAX_INVOICE,
                    document_reference="INV-500",
                    purchase_order_references=["PO-500"],
                ),
                transaction=TransactionDetails(
                    line_items=[
                        LineItem(
                            item_description="M10 Steel Bolts",
                            quantity=120.0,  # Quantity mismatch
                            unit="pcs",
                            unit_price=12.0,  # Unit price mismatch
                            line_total=1440.0,  # Line total mismatch
                            source_page=2,
                        ),
                        LineItem(
                            # Similar description — MUST NOT be assumed identical to "Grade 8.8 Hex Nuts"!
                            item_description="Hexagonal Steel Nuts 8.8",
                            quantity=50.0,
                            unit="pcs",
                            unit_price=5.0,
                            line_total=250.0,
                            source_page=2,
                        ),
                    ],
                    total_amount=1690.0,  # Total mismatch
                    currency="INR",
                ),
                evidence=DocumentEvidence(source_pages=[2]),
            ),
        ],
    )

    report = _reconcile_bundles([bundle])
    case = report.transaction_cases[0]
    disc_cats = {d.category for d in case.commercial_comparison.discrepancies}

    assert DiscrepancyCategory.QUANTITY_MISMATCH in disc_cats
    assert DiscrepancyCategory.UNIT_PRICE_MISMATCH in disc_cats
    assert DiscrepancyCategory.LINE_TOTAL_MISMATCH in disc_cats
    assert DiscrepancyCategory.TOTAL_AMOUNT_MISMATCH in disc_cats
    assert DiscrepancyCategory.DESCRIPTION_UNMATCHED in disc_cats

    bases = [c.match_basis for c in case.commercial_comparison.line_item_comparisons]
    assert LineItemMatchBasis.EXACT_CANONICAL_DESCRIPTION in bases
    assert LineItemMatchBasis.UNMATCHED_PO_LINE in bases
    assert LineItemMatchBasis.UNMATCHED_INVOICE_LINE in bases


# ---------------------------------------------------------------------------
# B. Linked Delivery Comparison (Ordered vs Dispatched vs Received)
# ---------------------------------------------------------------------------


def test_confirmed_linked_delivery_compares_ordered_dispatched_and_received() -> None:
    """When delivery receipt IS explicitly linked via PO ref, ordered vs received discrepancies surface."""
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="linked_delivery.pdf",
        page_count=2,
        model="gemini-3.5-flash",
        document_count=2,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-600",
                ),
                transaction=TransactionDetails(
                    line_items=[
                        LineItem(
                            item_description="Fasteners",
                            quantity=1000.0,
                            unit="units",
                            source_page=1,
                        )
                    ]
                ),
                evidence=DocumentEvidence(source_pages=[1]),
            ),
            ExtractedDocument(
                document_id="doc_2",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.DELIVERY_CHALLAN_AND_WAREHOUSE_RECEIPT,
                    document_reference="DC-600",
                    purchase_order_references=["PO-600"],
                ),
                delivery=DeliveryReceiptDetails(
                    challan_reference="DC-600",
                    dispatched_quantity=950.0,
                    physically_received_quantity=900.0,
                ),
                evidence=DocumentEvidence(source_pages=[2]),
            ),
        ],
    )

    report = _reconcile_bundles([bundle])
    case = report.transaction_cases[0]
    dlv_cmp = case.delivery_comparison

    assert len(dlv_cmp.confirmed_delivery_records) == 1
    assert dlv_cmp.dispatched_quantity_total == Decimal("950.0")
    assert dlv_cmp.physically_received_quantity_total == Decimal("900.0")
    assert dlv_cmp.quality_acceptance_evidenced is False
    assert dlv_cmp.final_quantity_acceptance_evidenced is False

    disc_cats = {d.category for d in dlv_cmp.discrepancies}
    assert DiscrepancyCategory.DISPATCH_VS_RECEIPT_SHORTAGE in disc_cats
    assert DiscrepancyCategory.ORDERED_VS_DISPATCHED_MISMATCH in disc_cats
    assert DiscrepancyCategory.ORDERED_VS_RECEIVED_MISMATCH in disc_cats


# ---------------------------------------------------------------------------
# C. Duplicate UTR Protection & Confirmed Bank Settlement Separation
# ---------------------------------------------------------------------------


def test_duplicate_utr_is_flagged_and_never_double_counted() -> None:
    """Duplicate UTR across two payment advice records must not be double-counted."""
    bundle_1 = DocumentExtractionResponse(
        schema_version="2.0",
        filename="advice_copy_1.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(document_type=DocumentType.PAYMENT_ADVICE),
                payments=[
                    PaymentRecord(
                        payment_label="Payment A",
                        payment_reference="MAS-UTR-261210-441",
                        payment_amount=60000.0,
                        currency="INR",
                        stated_status="Successful",
                        evidence_source=PaymentEvidenceSource.PAYER_PAYMENT_ADVICE,
                        is_bank_confirmed=False,
                        source_page=1,
                    )
                ],
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )
    bundle_2 = DocumentExtractionResponse(
        schema_version="2.0",
        filename="advice_copy_2.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(document_type=DocumentType.PAYMENT_ADVICE),
                payments=[
                    PaymentRecord(
                        payment_label="Payment A Duplicate",
                        payment_reference="MAS-UTR-261210-441",  # Exact duplicate UTR!
                        payment_amount=60000.0,
                        currency="INR",
                        stated_status="Successful",
                        evidence_source=PaymentEvidenceSource.PAYER_PAYMENT_ADVICE,
                        is_bank_confirmed=False,
                        source_page=1,
                    )
                ],
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )

    report = _reconcile_bundles([bundle_1, bundle_2])

    # Both bundles matched via exact_payment_utr_reference into txn_1
    case = report.transaction_cases[0]
    pay_summary = case.payment_evidence
    assert len(pay_summary.unconfirmed_payment_advices) == 1
    assert len(pay_summary.duplicate_utr_entries) == 1
    assert pay_summary.duplicate_utr_entries[0].is_duplicate_utr is True
    assert pay_summary.distinct_utr_references == ["MAS-UTR-261210-441"]
    assert report.summary.unconfirmed_payment_advice_count == 1
    assert report.summary.duplicate_utr_count == 1
    assert any(d.category == DiscrepancyCategory.DUPLICATE_PAYMENT_UTR for d in case.discrepancies)


# ---------------------------------------------------------------------------
# D. Provisional Hold vs Approved Deduction
# ---------------------------------------------------------------------------


def test_provisional_hold_kept_separate_from_approved_deduction() -> None:
    """Provisional holds and approved deductions must stay cleanly separated with no net balance."""
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="holds_vs_deductions.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(document_type=DocumentType.BUYER_EMAIL),
                communication=CommunicationDetails(
                    direction=CommunicationDirection.BUYER_TO_SUPPLIER,
                    provisional_holds=[
                        ProvisionalHold(
                            amount=12000.0,
                            currency="INR",
                            reason="Provisional shortage hold",
                            is_provisional=True,
                            is_agreed_deduction=False,
                            source_page=1,
                        ),
                        ProvisionalHold(
                            amount=2500.0,
                            currency="INR",
                            reason="Agreed credit note adjustment",
                            is_provisional=False,
                            is_agreed_deduction=True,
                            source_page=1,
                        ),
                    ],
                ),
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )

    report = _reconcile_bundles([bundle])
    holds = report.unresolved_evidence.holds_and_deductions

    assert len(holds.provisional_holds) == 1
    assert holds.provisional_holds[0].amount == Decimal("12000.0")
    assert holds.provisional_holds[0].agreement_status == HoldAgreementStatus.PROVISIONAL_UNAGREED

    assert len(holds.approved_deductions) == 1
    assert holds.approved_deductions[0].amount == Decimal("2500.0")
    assert holds.approved_deductions[0].agreement_status == HoldAgreementStatus.APPROVED_DEDUCTION


# ---------------------------------------------------------------------------
# E. Multiple Transactions, Multiple Bundles & Complete Provenance
# ---------------------------------------------------------------------------


def test_multiple_transactions_and_multiple_bundles_preserve_complete_provenance() -> None:
    """Two independent transactions across separate PDF bundles stay isolated with full provenance."""
    bundle_a = DocumentExtractionResponse(
        schema_version="2.0",
        filename="txn_alpha.pdf",
        page_count=2,
        model="gemini-3.5-flash",
        document_count=2,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-ALPHA",
                ),
                transaction=TransactionDetails(total_amount=50000.0, currency="INR"),
                evidence=DocumentEvidence(source_pages=[1]),
            ),
            ExtractedDocument(
                document_id="doc_2",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.TAX_INVOICE,
                    document_reference="INV-ALPHA",
                    purchase_order_references=["PO-ALPHA"],
                ),
                transaction=TransactionDetails(total_amount=50000.0, currency="INR"),
                evidence=DocumentEvidence(source_pages=[2]),
            ),
        ],
    )
    bundle_b = DocumentExtractionResponse(
        schema_version="2.0",
        filename="txn_beta.pdf",
        page_count=2,
        model="gemini-3.5-flash",
        document_count=2,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-BETA",
                ),
                transaction=TransactionDetails(total_amount=80000.0, currency="INR"),
                evidence=DocumentEvidence(source_pages=[1]),
            ),
            ExtractedDocument(
                document_id="doc_2",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.TAX_INVOICE,
                    document_reference="INV-BETA",
                    purchase_order_references=["PO-BETA"],
                ),
                transaction=TransactionDetails(total_amount=85000.0, currency="INR"),
                evidence=DocumentEvidence(source_pages=[2]),
            ),
        ],
    )

    report = _reconcile_bundles([bundle_a, bundle_b])

    assert report.input_bundle_count == 2
    assert len(report.transaction_cases) == 2

    case_a, case_b = report.transaction_cases
    assert case_a.confirmed_document_ids == ["bundle_1:doc_1", "bundle_1:doc_2"]
    assert case_a.commercial_comparison.discrepancies == []
    assert all(p.bundle_id == "bundle_1" and p.source_filename == "txn_alpha.pdf" for p in case_a.provenance)

    assert case_b.confirmed_document_ids == ["bundle_2:doc_1", "bundle_2:doc_2"]
    assert any(
        d.category == DiscrepancyCategory.TOTAL_AMOUNT_MISMATCH and d.delta_value == "5000"
        for d in case_b.commercial_comparison.discrepancies
    )
    assert all(p.bundle_id == "bundle_2" and p.source_filename == "txn_beta.pdf" for p in case_b.provenance)


# ---------------------------------------------------------------------------
# API Endpoint Validation Tests (POST /documents/reconcile)
# ---------------------------------------------------------------------------


def test_post_documents_reconcile_returns_200_and_validates_payload() -> None:
    """POST /documents/reconcile should accept TransactionEvidenceGraph and reject malformed graphs."""
    client = TestClient(app)
    graph = _build_corrected_case_2_graph(email_repeats_warehouse_count=True)

    ok_resp = client.post("/documents/reconcile", json=graph.model_dump(mode="json"))
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["schema_version"] == "1.0"
    assert body["summary"]["transaction_case_count"] == 1
    assert body["summary"]["unmatched_document_count"] == 3
    assert body["summary"]["unconfirmed_payment_advice_count"] == 2
    assert body["summary"]["provisional_hold_count"] == 1

    bad_ver = graph.model_copy(update={"schema_version": "9.9"})
    ver_resp = client.post("/documents/reconcile", json=bad_ver.model_dump(mode="json"))
    assert ver_resp.status_code == 422
    assert "Unsupported evidence graph schema_version" in ver_resp.json()["detail"]

    tampered = graph.model_dump(mode="json")
    tampered["transaction_nodes"][0]["confirmed_document_ids"].append("bundle_1:doc_3")
    tampered_resp = client.post("/documents/reconcile", json=tampered)
    assert tampered_resp.status_code == 422
    assert "Unmatched document" in tampered_resp.json()["detail"]


# ---------------------------------------------------------------------------
# F. Invoice Presence vs. Tax Validity Distinction
# ---------------------------------------------------------------------------


def test_invoice_supplied_but_not_tax_valid_distinguishes_presence_from_tax_validity() -> None:
    """Supplied non-tax invoice must NOT mark invoice missing, while flagging valid_tax_invoice unsatisfied."""
    disclaimer_text = "GST excluded. Synthetic test artefact, not a valid tax invoice."
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="non_tax_invoice_case.pdf",
        page_count=2,
        model="gemini-3.5-flash",
        document_count=2,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-TAX-1",
                ),
                transaction=TransactionDetails(total_amount=50000.0, currency="INR"),
                evidence=DocumentEvidence(source_pages=[1]),
            ),
            ExtractedDocument(
                document_id="doc_2",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.SUPPLIER_INVOICE,
                    document_reference="INV-TAX-1",
                    purchase_order_references=["PO-TAX-1"],
                    document_disclaimers=[disclaimer_text],
                ),
                transaction=TransactionDetails(
                    total_amount=50000.0,
                    currency="INR",
                    tax_note="GST excluded",
                ),
                evidence=DocumentEvidence(source_pages=[2]),
            ),
        ],
    )

    report = _reconcile_bundles([bundle])
    case = report.transaction_cases[0]
    assess = case.commercial_comparison.invoice_assessment

    # Invoice document IS supplied and confirmed linked — NOT missing
    assert assess.invoice_document_supplied is True
    assert assess.invoice_availability_status == EvidenceAvailabilityStatus.CONFIRMED_LINKED
    assert assess.confirmed_invoice_document_ids == ["bundle_1:doc_2"]

    # Tax-validity status & valid_tax_invoice requirement explicitly unsatisfied
    assert assess.tax_validity_status == InvoiceTaxValidityStatus.SUPPLIED_NOT_TAX_VALID
    assert assess.valid_tax_invoice_requirement_satisfied is False
    assert disclaimer_text in assess.non_tax_disclaimers
    assert len(assess.disclaimer_provenance) == 1
    disc_prov = assess.disclaimer_provenance[0]
    assert disc_prov.document_id == "bundle_1:doc_2"
    assert disc_prov.source_filename == "non_tax_invoice_case.pdf"
    assert disc_prov.source_pages == [2]
    assert disc_prov.field_path == "document_metadata.document_disclaimers[0]"
    assert disc_prov.source_text == disclaimer_text

    # Availability & missing requirements: "invoice" is CONFIRMED_LINKED, never missing
    avail_by_cat = {a.category: a for a in case.evidence_availability}
    assert avail_by_cat["invoice"].status == EvidenceAvailabilityStatus.CONFIRMED_LINKED
    assert avail_by_cat["valid_tax_invoice"].status == EvidenceAvailabilityStatus.NOT_SUPPLIED
    assert "supplied and linked" in avail_by_cat["valid_tax_invoice"].reason.lower()
    assert avail_by_cat["valid_tax_invoice"].provenance[0].source_text == disclaimer_text

    missing_cats = {r.category for r in case.missing_evidence_requirements}
    assert "invoice" not in missing_cats
    assert "valid_tax_invoice" in missing_cats
    tax_req = next(r for r in case.missing_evidence_requirements if r.category == "valid_tax_invoice")
    assert "supplied and linked" in tax_req.description.lower()
    assert tax_req.provenance[0].source_text == disclaimer_text


def test_invoice_entirely_absent_marks_invoice_missing_and_no_invoice_supplied() -> None:
    """When no invoice exists anywhere in input, invoice itself is missing and NO_INVOICE_SUPPLIED."""
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="no_invoice_case.pdf",
        page_count=2,
        model="gemini-3.5-flash",
        document_count=2,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-NOINV-1",
                ),
                transaction=TransactionDetails(total_amount=75000.0, currency="INR"),
                evidence=DocumentEvidence(source_pages=[1]),
            ),
            ExtractedDocument(
                document_id="doc_2",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.DELIVERY_CHALLAN_AND_WAREHOUSE_RECEIPT,
                    document_reference="DC-NOINV-1",
                    purchase_order_references=["PO-NOINV-1"],
                ),
                delivery=DeliveryReceiptDetails(
                    challan_reference="DC-NOINV-1",
                    dispatched_quantity=500.0,
                    physically_received_quantity=500.0,
                ),
                evidence=DocumentEvidence(source_pages=[2]),
            ),
        ],
    )

    report = _reconcile_bundles([bundle])
    case = report.transaction_cases[0]
    assess = case.commercial_comparison.invoice_assessment

    assert assess.invoice_document_supplied is False
    assert assess.invoice_availability_status == EvidenceAvailabilityStatus.NOT_SUPPLIED
    assert assess.confirmed_invoice_document_ids == []
    assert assess.available_unlinked_invoice_document_ids == []
    assert assess.tax_validity_status == InvoiceTaxValidityStatus.NO_INVOICE_SUPPLIED
    assert assess.valid_tax_invoice_requirement_satisfied is False
    assert assess.non_tax_disclaimers == []
    assert assess.disclaimer_provenance == []

    avail_by_cat = {a.category: a.status for a in case.evidence_availability}
    assert avail_by_cat["invoice"] == EvidenceAvailabilityStatus.NOT_SUPPLIED
    assert avail_by_cat["valid_tax_invoice"] == EvidenceAvailabilityStatus.NOT_SUPPLIED

    missing_cats = {r.category for r in case.missing_evidence_requirements}
    assert "invoice" in missing_cats
    assert any(q.category == "missing_invoice" for q in case.unresolved_questions)


# ---------------------------------------------------------------------------
# G. Global Duplicate UTR Detection Across Transactions, Bundles & Match States
# ---------------------------------------------------------------------------


def test_global_duplicate_utr_across_two_transaction_groups() -> None:
    """Same UTR appearing in two separate transaction groups must be counted once globally."""
    shared_utr = "MAS-UTR-CROSS-TXN-101"
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="two_txns_same_utr.pdf",
        page_count=4,
        model="gemini-3.5-flash",
        document_count=4,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-GROUP-A",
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
                    document_type=DocumentType.PAYMENT_ADVICE,
                    purchase_order_references=["PO-GROUP-A"],
                ),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Private Limited",
                    supplier_name="Deccan Fasteners and Components",
                ),
                payments=[
                    PaymentRecord(
                        payment_label="Payment for Group A",
                        payment_reference=shared_utr,
                        payment_amount=40000.0,
                        currency="INR",
                        stated_status="Successful",
                        evidence_source=PaymentEvidenceSource.PAYER_PAYMENT_ADVICE,
                        is_bank_confirmed=False,
                        source_page=2,
                    )
                ],
                evidence=DocumentEvidence(source_pages=[2]),
            ),
            ExtractedDocument(
                document_id="doc_3",
                page_numbers=[3],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-GROUP-B",
                ),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Private Limited",
                    supplier_name="Deccan Fasteners and Components",
                ),
                evidence=DocumentEvidence(source_pages=[3]),
            ),
            ExtractedDocument(
                document_id="doc_4",
                page_numbers=[4],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PAYMENT_ADVICE,
                    purchase_order_references=["PO-GROUP-B"],
                ),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Private Limited",
                    supplier_name="Deccan Fasteners and Components",
                ),
                payments=[
                    PaymentRecord(
                        payment_label="Payment reusing UTR in Group B",
                        payment_reference=shared_utr,
                        payment_amount=40000.0,
                        currency="INR",
                        stated_status="Successful",
                        evidence_source=PaymentEvidenceSource.PAYER_PAYMENT_ADVICE,
                        is_bank_confirmed=False,
                        source_page=4,
                    )
                ],
                evidence=DocumentEvidence(source_pages=[4]),
            ),
        ],
    )

    report = _reconcile_bundles([bundle])

    # Guard B kept PO-GROUP-A and PO-GROUP-B as two separate confirmed transaction groups
    assert report.summary.transaction_case_count == 2
    case_1, case_2 = report.transaction_cases

    # Primary retained in txn_1; duplicate suppressed in txn_2
    assert len(case_1.payment_evidence.unconfirmed_payment_advices) == 1
    assert case_1.payment_evidence.duplicate_utr_entries == []
    assert case_2.payment_evidence.unconfirmed_payment_advices == []
    assert len(case_2.payment_evidence.duplicate_utr_entries) == 1
    assert case_2.payment_evidence.bank_confirmation_status == "duplicate_only"

    dup_item = case_2.payment_evidence.duplicate_utr_entries[0]
    assert dup_item.is_duplicate_utr is True
    assert dup_item.duplicate_of_document_id == "bundle_1:doc_2"
    assert dup_item.duplicate_of_transaction_id == case_1.transaction_id

    # Globally counted ONCE as an independent payment record
    assert report.summary.unconfirmed_payment_advice_count == 1
    assert report.summary.duplicate_utr_count == 1

    # Global finding records cross-transaction scope and full provenance
    assert len(report.global_duplicate_utrs) == 1
    finding = report.global_duplicate_utrs[0]
    assert finding.utr_canonical == shared_utr
    assert finding.occurrence_count == 2
    assert finding.spans_multiple_transactions is True
    assert finding.spans_multiple_documents is True
    assert finding.spans_multiple_bundles is False
    assert finding.spans_matched_and_unmatched is False
    assert finding.primary_occurrence.transaction_id == case_1.transaction_id
    assert finding.duplicate_occurrences[0].transaction_id == case_2.transaction_id
    assert {p.document_id for p in finding.provenance} == {"bundle_1:doc_2", "bundle_1:doc_4"}
    assert {tuple(p.source_pages) for p in finding.provenance} == {(2,), (4,)}


def test_global_duplicate_utr_across_separate_bundles() -> None:
    """Same UTR uploaded in two separate PDF bundles must be deduplicated with full bundle provenance."""
    shared_utr = "MAS-UTR-BUNDLE-777"
    bundle_1 = DocumentExtractionResponse(
        schema_version="2.0",
        filename="jan_payment_advice.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(document_type=DocumentType.PAYMENT_ADVICE),
                payments=[
                    PaymentRecord(
                        payment_label="Jan Advice Copy",
                        payment_reference=shared_utr,
                        payment_amount=25000.0,
                        currency="INR",
                        stated_status="Successful",
                        evidence_source=PaymentEvidenceSource.PAYER_PAYMENT_ADVICE,
                        is_bank_confirmed=False,
                        source_page=1,
                    )
                ],
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )
    bundle_2 = DocumentExtractionResponse(
        schema_version="2.0",
        filename="feb_reupload_advice.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(document_type=DocumentType.PAYMENT_ADVICE),
                payments=[
                    PaymentRecord(
                        payment_label="Feb Reupload Copy",
                        payment_reference=shared_utr,
                        payment_amount=25000.0,
                        currency="INR",
                        stated_status="Successful",
                        evidence_source=PaymentEvidenceSource.PAYER_PAYMENT_ADVICE,
                        is_bank_confirmed=False,
                        source_page=1,
                    )
                ],
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )

    report = _reconcile_bundles([bundle_1, bundle_2])

    assert report.input_bundle_count == 2
    assert report.summary.unconfirmed_payment_advice_count == 1
    assert report.summary.duplicate_utr_count == 1

    assert len(report.global_duplicate_utrs) == 1
    finding = report.global_duplicate_utrs[0]
    assert finding.utr_canonical == shared_utr
    assert finding.occurrence_count == 2
    assert finding.spans_multiple_bundles is True
    assert finding.spans_multiple_documents is True
    assert finding.primary_occurrence.bundle_id == "bundle_1"
    assert finding.primary_occurrence.source_filename == "jan_payment_advice.pdf"
    assert finding.duplicate_occurrences[0].bundle_id == "bundle_2"
    assert finding.duplicate_occurrences[0].source_filename == "feb_reupload_advice.pdf"
    assert {p.bundle_id for p in finding.provenance} == {"bundle_1", "bundle_2"}
    assert {p.source_filename for p in finding.provenance} == {
        "jan_payment_advice.pdf",
        "feb_reupload_advice.pdf",
    }


def test_global_duplicate_utr_across_matched_and_unmatched_evidence() -> None:
    """Same UTR appearing once in a confirmed transaction and once in unmatched evidence is deduplicated."""
    shared_utr = "MAS-UTR-MIXED-555"
    bundle_1 = DocumentExtractionResponse(
        schema_version="2.0",
        filename="matched_txn_bundle.pdf",
        page_count=2,
        model="gemini-3.5-flash",
        document_count=2,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-MIXED-1",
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
                    document_type=DocumentType.PAYMENT_ADVICE,
                    purchase_order_references=["PO-MIXED-1"],
                ),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Private Limited",
                    supplier_name="Deccan Fasteners and Components",
                ),
                payments=[
                    PaymentRecord(
                        payment_label="Matched Payment Advice",
                        payment_reference=shared_utr,
                        payment_amount=30000.0,
                        currency="INR",
                        stated_status="Successful",
                        evidence_source=PaymentEvidenceSource.PAYER_PAYMENT_ADVICE,
                        is_bank_confirmed=False,
                        source_page=2,
                    )
                ],
                evidence=DocumentEvidence(source_pages=[2]),
            ),
        ],
    )
    # Different supplier blocks linking via Guard A so this document remains strictly unmatched
    bundle_2 = DocumentExtractionResponse(
        schema_version="2.0",
        filename="unmatched_advice_bundle.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(document_type=DocumentType.PAYMENT_ADVICE),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Private Limited",
                    supplier_name="Apex Metals Private Limited",
                ),
                payments=[
                    PaymentRecord(
                        payment_label="Unmatched Duplicate Advice",
                        payment_reference=shared_utr,
                        payment_amount=30000.0,
                        currency="INR",
                        stated_status="Successful",
                        evidence_source=PaymentEvidenceSource.PAYER_PAYMENT_ADVICE,
                        is_bank_confirmed=False,
                        source_page=1,
                    )
                ],
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )

    report = _reconcile_bundles([bundle_1, bundle_2])

    assert report.summary.transaction_case_count == 1
    assert report.summary.unmatched_document_count == 1

    case = report.transaction_cases[0]
    unres = report.unresolved_evidence

    # Matched occurrence in txn_1 is retained as primary
    assert len(case.payment_evidence.unconfirmed_payment_advices) == 1
    assert case.payment_evidence.duplicate_utr_entries == []
    assert case.payment_evidence.unconfirmed_payment_advices[0].document_id == "bundle_1:doc_2"

    # Unmatched occurrence in unresolved_evidence is suppressed as a global duplicate
    assert unres.payment_evidence.unconfirmed_payment_advices == []
    assert len(unres.payment_evidence.duplicate_utr_entries) == 1
    assert unres.payment_evidence.bank_confirmation_status == "duplicate_only"
    dup_unmatched = unres.payment_evidence.duplicate_utr_entries[0]
    assert dup_unmatched.document_id == "bundle_2:doc_1"
    assert dup_unmatched.match_status == "unmatched"
    assert dup_unmatched.is_duplicate_utr is True
    assert dup_unmatched.duplicate_of_document_id == "bundle_1:doc_2"
    assert dup_unmatched.duplicate_of_transaction_id == case.transaction_id

    # Globally counted ONCE across matched + unmatched evidence
    assert report.summary.unconfirmed_payment_advice_count == 1
    assert report.summary.duplicate_utr_count == 1

    assert len(report.global_duplicate_utrs) == 1
    finding = report.global_duplicate_utrs[0]
    assert finding.utr_canonical == shared_utr
    assert finding.occurrence_count == 2
    assert finding.spans_matched_and_unmatched is True
    assert finding.spans_multiple_documents is True
    assert finding.spans_multiple_bundles is True
    assert finding.primary_occurrence.match_status == "matched"
    assert finding.primary_occurrence.transaction_id == case.transaction_id
    assert finding.duplicate_occurrences[0].match_status == "unmatched"
    assert finding.duplicate_occurrences[0].transaction_id is None
    assert {p.document_id for p in finding.provenance} == {"bundle_1:doc_2", "bundle_2:doc_1"}
    assert any(d.category == DiscrepancyCategory.DUPLICATE_PAYMENT_UTR for d in unres.discrepancies)

