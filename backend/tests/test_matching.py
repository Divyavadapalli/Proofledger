"""Offline tests for deterministic cross-document matching and POST /documents/match.

Zero Gemini calls, zero database writes.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.models.documents import (
    CommercialTerms,
    CommunicationDetails,
    CommunicationDirection,
    DeliveryLot,
    DeliveryReceiptDetails,
    DocumentEvidence,
    DocumentExtractionResponse,
    DocumentMetadata,
    DocumentType,
    ExtractedDocument,
    FieldProvenance,
    LineItem,
    PartyDetails,
    PaymentEvidenceSource,
    PaymentRecord,
    ProvisionalHold,
    TransactionDetails,
    UncertaintyCategory,
    UncertaintyNote,
)
from app.models.matching import (
    ConflictType,
    HoldAgreementStatus,
    LinkStatus,
    MatchConfidence,
    MatchRule,
    ObservationType,
    PaymentConfirmationClass,
)
from app.services.matching_service import CrossDocumentMatcher


def _build_synthetic_case_2_extraction(
    *,
    delivery_po_refs: list[str] | None = None,
    payment_po_refs: list[str] | None = None,
    payment_inv_refs: list[str] | None = None,
    email_po_refs: list[str] | None = None,
    email_inv_refs: list[str] | None = None,
    email_challan_refs: list[str] | None = None,
) -> DocumentExtractionResponse:
    """Build a schema v2.0 DocumentExtractionResponse for Synthetic Case 2.

    Allows varying which explicit cross-references appear on pages 3, 4, and 5
    so tests verify both incomplete/unmatched scenarios and explicit-reference linking.
    """
    doc_1 = ExtractedDocument(
        document_id="doc_1",
        page_numbers=[1],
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
                    source_text="Grade 8.8 hexagonal steel fasteners 2,000 units INR 75 each INR 150,000",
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
            confidence=1.0,
        ),
    )

    doc_2 = ExtractedDocument(
        document_id="doc_2",
        page_numbers=[2],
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
                    source_page=2,
                    source_text="Grade 8.8 hexagonal steel fasteners 2,000 units INR 75 INR 150,000",
                )
            ],
            subtotal=150000.0,
            tax_amount=None,
            tax_note="Excluded",
            total_amount=150000.0,
            currency="INR",
        ),
        uncertainties=[
            UncertaintyNote(
                category=UncertaintyCategory.NON_TAX_DOCUMENT_DISCLAIMER,
                description="GST excluded. Synthetic test artefact, not a valid tax invoice.",
                source_page=2,
                source_text="Notice: GST excluded. Synthetic test artefact, not a valid tax invoice.",
            )
        ],
        evidence=DocumentEvidence(
            source_pages=[2],
            field_provenance=[
                FieldProvenance(
                    field_path="document_metadata.document_reference",
                    source_page=2,
                    source_text="Invoice Reference DFC/INV/26-204",
                    confidence=1.0,
                )
            ],
            confidence=1.0,
        ),
    )

    doc_3 = ExtractedDocument(
        document_id="doc_3",
        page_numbers=[3],
        document_metadata=DocumentMetadata(
            document_type=DocumentType.DELIVERY_CHALLAN_AND_WAREHOUSE_RECEIPT,
            document_type_label="DELIVERY CHALLAN AND WAREHOUSE RECEIPT",
            document_reference="DFC/DC/26-091",
            purchase_order_references=list(delivery_po_refs or []),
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
                    source_page=3,
                    source_text="Lot A 1,200 units Counted at 1,200 units",
                ),
                DeliveryLot(
                    lot_name="Lot B",
                    dispatched_quantity=800.0,
                    received_quantity=None,
                    status_note="Count pending due to damaged packaging",
                    source_page=3,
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
                description="Unsigned and undated handwritten annotation: final count 1,780.",
                stated_value="1,780",
                is_signed=False,
                is_dated=False,
                source_page=3,
                source_text="Unsigned and undated handwritten annotation: final count 1,780.",
            )
        ],
        evidence=DocumentEvidence(source_pages=[3], confidence=1.0),
    )

    doc_4 = ExtractedDocument(
        document_id="doc_4",
        page_numbers=[4],
        document_metadata=DocumentMetadata(
            document_type=DocumentType.PAYMENT_ADVICE,
            document_type_label="PAYMENT ADVICE RECORDS",
            purchase_order_references=list(payment_po_refs or []),
            invoice_references=list(payment_inv_refs or []),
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
                confirmation_note="Payer-side advice only; no supplier bank confirmation.",
                source_page=4,
                source_text="Payment A MAS-UTR-261210-441 10 December 2026 INR 60,000 Successful",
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
                confirmation_note="Payer-side advice only; no supplier bank confirmation.",
                source_page=4,
                source_text="Payment B MAS-UTR-261215-908 15 December 2026 INR 50,000 Processed",
            ),
        ],
        evidence=DocumentEvidence(source_pages=[4], confidence=1.0),
    )

    doc_5 = ExtractedDocument(
        document_id="doc_5",
        page_numbers=[5],
        document_metadata=DocumentMetadata(
            document_type=DocumentType.BUYER_EMAIL,
            document_type_label="BUYER ACCOUNTS EMAIL",
            document_date="2026-12-16",
            purchase_order_references=list(email_po_refs or []),
            invoice_references=list(email_inv_refs or []),
            challan_references=list(email_challan_refs or []),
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
            subject="Provisional INR 12,000 Hold Notice",
            stated_facts=[
                "Warehouse shows 1,850 physically received versus handwritten 1,780.",
                "Hold is provisional and not an agreed deduction.",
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
                    source_page=5,
                    source_text="this INR 12,000 hold is provisional and is not an agreed deduction.",
                )
            ],
        ),
        evidence=DocumentEvidence(source_pages=[5], confidence=1.0),
    )

    return DocumentExtractionResponse(
        schema_version="2.0",
        filename="synthetic_transaction_case_2.pdf",
        page_count=5,
        model="gemini-3.5-flash",
        document_count=5,
        documents=[doc_1, doc_2, doc_3, doc_4, doc_5],
    )


# ---------------------------------------------------------------------------
# Synthetic Case 2: Incomplete Grouping & Strict Explicit-Reference Tests
# ---------------------------------------------------------------------------


def test_case_2_unreferenced_docs_remain_unmatched_and_never_auto_merge() -> None:
    """When delivery, payment advice, and email lack explicit PO/invoice refs, ONLY PO+Invoice link."""
    extraction = _build_synthetic_case_2_extraction(
        delivery_po_refs=[],
        payment_po_refs=[],
        payment_inv_refs=[],
        email_po_refs=[],
        email_inv_refs=[],
        email_challan_refs=[],
    )

    result = CrossDocumentMatcher().match_bundles([extraction])

    assert result.input_document_count == 5
    assert len(result.transaction_groups) == 1

    txn_1 = result.transaction_groups[0]
    assert txn_1.document_ids == ["bundle_1:doc_1", "bundle_1:doc_2"]
    assert txn_1.purchase_orders == ["bundle_1:doc_1"]
    assert txn_1.invoices == ["bundle_1:doc_2"]
    assert txn_1.delivery_receipts == []
    assert txn_1.payment_advices == []
    assert txn_1.correspondence == []
    assert txn_1.is_complete_evidence_chain is False
    assert txn_1.links[0].match_rule == MatchRule.EXACT_PO_REFERENCE
    assert txn_1.links[0].confidence == MatchConfidence.HIGH_EXPLICIT_REFERENCE

    # Delivery receipt, payment advice, and email MUST remain unmatched with explicit explanations.
    unmatched_ids = [u.document_id for u in result.unmatched_documents]
    assert unmatched_ids == ["bundle_1:doc_3", "bundle_1:doc_4", "bundle_1:doc_5"]
    for u in result.unmatched_documents:
        assert u.candidate_group_ids == ["txn_1"]
        assert "never auto-linked" in u.reason.lower()

    # Party-only signals are recorded strictly as non-auto-linked ambiguous matches.
    party_ambiguities = [
        a for a in result.ambiguous_matches if a.match_rule == MatchRule.PARTY_SIGNAL_ONLY
    ]
    assert {a.document_id for a in party_ambiguities} == {
        "bundle_1:doc_3",
        "bundle_1:doc_4",
        "bundle_1:doc_5",
    }
    assert all(a.auto_linked is False for a in party_ambiguities)
    assert all(a.confidence == MatchConfidence.LOW_PARTY_SIGNAL_ONLY for a in party_ambiguities)


def test_case_2_multiple_incomplete_groups_when_challan_links_email_separately() -> None:
    """PO+Invoice form txn_1, Delivery+Email linked by challan form txn_2, Payment Advice stays unmatched."""
    extraction = _build_synthetic_case_2_extraction(
        delivery_po_refs=[],
        payment_po_refs=[],
        payment_inv_refs=[],
        email_po_refs=[],
        email_inv_refs=[],
        email_challan_refs=["DFC/DC/26-091"],
    )

    result = CrossDocumentMatcher().match_bundles([extraction])

    assert len(result.transaction_groups) == 2

    txn_1, txn_2 = result.transaction_groups
    assert txn_1.document_ids == ["bundle_1:doc_1", "bundle_1:doc_2"]
    assert txn_1.is_complete_evidence_chain is False

    assert txn_2.document_ids == ["bundle_1:doc_3", "bundle_1:doc_5"]
    assert txn_2.delivery_receipts == ["bundle_1:doc_3"]
    assert txn_2.correspondence == ["bundle_1:doc_5"]
    assert txn_2.purchase_orders == []
    assert txn_2.invoices == []
    assert txn_2.is_complete_evidence_chain is False
    assert txn_2.links[0].match_rule == MatchRule.EXACT_CHALLAN_REFERENCE
    assert len(txn_2.provisional_holds) == 1
    assert txn_2.provisional_holds[0].agreement_status == HoldAgreementStatus.PROVISIONAL_UNAGREED
    assert txn_2.approved_deductions == []

    # Payment advice remains unmatched, with both incomplete groups listed as party-only candidates.
    assert [u.document_id for u in result.unmatched_documents] == ["bundle_1:doc_4"]
    assert result.unmatched_documents[0].candidate_group_ids == ["txn_1", "txn_2"]


def test_case_2_explicit_references_on_fixture_link_deterministically_without_payable_math() -> None:
    """When explicit PO/Invoice/Challan refs exist on all 5 pages (as in fixture PDF), link explicitly."""
    extraction = _build_synthetic_case_2_extraction(
        delivery_po_refs=["MAS/PO/26-1187"],
        payment_po_refs=["MAS/PO/26-1187"],
        payment_inv_refs=["DFC/INV/26-204"],
        email_po_refs=["MAS/PO/26-1187"],
        email_inv_refs=["DFC/INV/26-204"],
        email_challan_refs=["DFC/DC/26-091"],
    )

    result = CrossDocumentMatcher().match_bundles([extraction])

    assert len(result.transaction_groups) == 1
    assert result.unmatched_documents == []

    txn = result.transaction_groups[0]
    assert txn.document_ids == [
        "bundle_1:doc_1",
        "bundle_1:doc_2",
        "bundle_1:doc_3",
        "bundle_1:doc_4",
        "bundle_1:doc_5",
    ]
    # Still NOT a complete evidence chain: no bank settlement, non-tax invoice, missing reports.
    assert txn.is_complete_evidence_chain is False

    # Epistemic payment separation
    assert len(txn.unconfirmed_payment_advices) == 2
    assert all(
        p.confirmation_class == PaymentConfirmationClass.PAYER_ADVICE_UNCONFIRMED
        for p in txn.unconfirmed_payment_advices
    )
    assert txn.confirmed_bank_settlements == []

    # Epistemic hold separation
    assert len(txn.provisional_holds) == 1
    assert txn.provisional_holds[0].agreement_status == HoldAgreementStatus.PROVISIONAL_UNAGREED
    assert txn.approved_deductions == []

    # Neutral observations & missing evidence
    obs_types = {o.observation_type for o in txn.observations}
    assert ObservationType.CONTRADICTORY_QUANTITY_EVIDENCE in obs_types
    assert ObservationType.PENDING_LOT_COUNT in obs_types
    assert ObservationType.DAMAGED_GOODS_NOTED in obs_types
    assert ObservationType.UNVERIFIED_HANDWRITTEN_ANNOTATION in obs_types
    assert ObservationType.RECEIPT_SCOPE_LIMITATION in obs_types
    assert ObservationType.NON_TAX_DOCUMENT_DISCLAIMER in obs_types
    assert ObservationType.UNCONFIRMED_PAYER_ADVICE_ONLY in obs_types
    assert ObservationType.PROVISIONAL_HOLD_NOT_AGREED in obs_types

    missing_cats = {m.category for m in txn.missing_evidence}
    assert "supplier_bank_confirmation" in missing_cats
    assert "valid_tax_invoice" in missing_cats
    assert "quality_report" in missing_cats
    assert "signed_shortage_claim" in missing_cats
    assert "debit_note" in missing_cats
    assert "approved_deduction_calculation" in missing_cats

    # Provenance pages 1..5 preserved; zero payable/balance fields in output schema.
    assert txn.source_pages_by_document == {
        "bundle_1:doc_1": [1],
        "bundle_1:doc_2": [2],
        "bundle_1:doc_3": [3],
        "bundle_1:doc_4": [4],
        "bundle_1:doc_5": [5],
    }
    serialized = result.model_dump_json()
    for forbidden_key in ("payable_amount", "balance_due", "net_payable", "net_settlement"):
        assert forbidden_key not in serialized


# ---------------------------------------------------------------------------
# Conflict, Ambiguity, Separator-Drift & Multi-Bundle Tests
# ---------------------------------------------------------------------------


def test_party_mismatch_on_shared_reference_blocks_linking() -> None:
    """Two docs sharing a PO reference with different suppliers must conflict, not link."""
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="party_conflict.pdf",
        page_count=2,
        model="gemini-3.5-flash",
        document_count=2,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-100",
                    purchase_order_references=["PO-100"],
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
                    document_reference="INV-100",
                    purchase_order_references=["PO-100"],
                ),
                parties=PartyDetails(
                    buyer_name="Meridian Auto Systems Private Limited",
                    supplier_name="Completely Different Vendor LLP",
                ),
                evidence=DocumentEvidence(source_pages=[2]),
            ),
        ],
    )

    result = CrossDocumentMatcher().match_bundles([bundle])

    assert result.transaction_groups == []
    assert len(result.unmatched_documents) == 2
    assert any(
        c.conflict_type == ConflictType.PARTY_MISMATCH_ON_SHARED_REFERENCE
        for c in result.conflicts
    )


def test_separator_normalised_reference_is_kept_as_candidate_and_never_merged() -> None:
    """'MAS/PO/26-1187' vs 'MAS-PO-261187' must remain an unmerged candidate."""
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="sep_drift.pdf",
        page_count=2,
        model="gemini-3.5-flash",
        document_count=2,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="MAS/PO/26-1187",
                ),
                parties=PartyDetails(buyer_name="Meridian Auto Systems Private Limited"),
                evidence=DocumentEvidence(source_pages=[1]),
            ),
            ExtractedDocument(
                document_id="doc_2",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.SUPPLIER_INVOICE,
                    document_reference="DFC/INV/26-204",
                    purchase_order_references=["MAS-PO-261187"],  # Different separators!
                ),
                parties=PartyDetails(buyer_name="Meridian Auto Systems Private Limited"),
                evidence=DocumentEvidence(source_pages=[2]),
            ),
        ],
    )

    result = CrossDocumentMatcher().match_bundles([bundle])

    assert result.transaction_groups == []
    assert len(result.unmatched_documents) == 2
    sep_ambs = [
        a for a in result.ambiguous_matches if a.match_rule == MatchRule.SEPARATOR_NORMALIZED_CANDIDATE
    ]
    assert len(sep_ambs) == 1
    assert sep_ambs[0].auto_linked is False
    assert sep_ambs[0].confidence == MatchConfidence.CANDIDATE_SEPARATOR_DRIFT


def test_conflicting_cross_references_quarantine_bridge_document() -> None:
    """A document citing POs from two distinct transactions must NOT force-merge them."""
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="bridge_conflict.pdf",
        page_count=5,
        model="gemini-3.5-flash",
        document_count=5,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-1",
                ),
                evidence=DocumentEvidence(source_pages=[1]),
            ),
            ExtractedDocument(
                document_id="doc_2",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.SUPPLIER_INVOICE,
                    document_reference="INV-1",
                    purchase_order_references=["PO-1"],
                ),
                evidence=DocumentEvidence(source_pages=[2]),
            ),
            ExtractedDocument(
                document_id="doc_3",
                page_numbers=[3],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="PO-2",
                ),
                evidence=DocumentEvidence(source_pages=[3]),
            ),
            ExtractedDocument(
                document_id="doc_4",
                page_numbers=[4],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.SUPPLIER_INVOICE,
                    document_reference="INV-2",
                    purchase_order_references=["PO-2"],
                ),
                evidence=DocumentEvidence(source_pages=[4]),
            ),
            ExtractedDocument(
                document_id="doc_5",
                page_numbers=[5],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PAYMENT_ADVICE,
                    purchase_order_references=["PO-1", "PO-2"],  # Bridges two separate POs!
                ),
                evidence=DocumentEvidence(source_pages=[5]),
            ),
        ],
    )

    result = CrossDocumentMatcher().match_bundles([bundle])

    assert len(result.transaction_groups) == 2
    assert result.transaction_groups[0].document_ids == ["bundle_1:doc_1", "bundle_1:doc_2"]
    assert result.transaction_groups[1].document_ids == ["bundle_1:doc_3", "bundle_1:doc_4"]
    assert [u.document_id for u in result.unmatched_documents] == ["bundle_1:doc_5"]
    assert any(
        c.conflict_type == ConflictType.CONFLICTING_CROSS_REFERENCES for c in result.conflicts
    )


def test_duplicate_invoice_reference_and_currency_conflict_are_flagged() -> None:
    """Duplicate primary invoice references and conflicting currencies must be flagged."""
    bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="conflicts.pdf",
        page_count=2,
        model="gemini-3.5-flash",
        document_count=2,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.SUPPLIER_INVOICE,
                    document_reference="INV-999",
                    purchase_order_references=["PO-999"],
                ),
                transaction=TransactionDetails(total_amount=1000.0, currency="INR"),
                evidence=DocumentEvidence(source_pages=[1]),
            ),
            ExtractedDocument(
                document_id="doc_2",
                page_numbers=[2],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.SUPPLIER_INVOICE,
                    document_reference="INV-999",
                    purchase_order_references=["PO-999"],
                ),
                transaction=TransactionDetails(total_amount=1000.0, currency="USD"),
                evidence=DocumentEvidence(source_pages=[2]),
            ),
        ],
    )

    result = CrossDocumentMatcher().match_bundles([bundle])
    conflict_types = {c.conflict_type for c in result.conflicts}
    assert ConflictType.DUPLICATE_DOCUMENT_REFERENCE in conflict_types
    assert ConflictType.CONFLICTING_CURRENCY in conflict_types


def test_multi_pdf_matching_preserves_unique_ids_filenames_and_bundle_provenance() -> None:
    """Separate PDF bundles with overlapping doc_1 IDs must link cleanly with full provenance."""
    po_bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="purchase_order.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                shares_page_with_other_documents=True,
                region_hint="top half of page 1",
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.PURCHASE_ORDER,
                    document_reference="MAS/PO/26-1187",
                ),
                parties=PartyDetails(buyer_name="Meridian Auto Systems Private Limited"),
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )
    inv_bundle = DocumentExtractionResponse(
        schema_version="2.0",
        filename="supplier_invoice.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
        documents=[
            ExtractedDocument(
                document_id="doc_1",
                page_numbers=[1],
                document_metadata=DocumentMetadata(
                    document_type=DocumentType.SUPPLIER_INVOICE,
                    document_reference="DFC/INV/26-204",
                    purchase_order_references=["MAS/PO/26-1187"],
                ),
                parties=PartyDetails(buyer_name="Meridian Auto Systems Pvt. Ltd."),
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )

    result = CrossDocumentMatcher().match_bundles([po_bundle, inv_bundle])

    assert result.input_bundle_count == 2
    assert len(result.transaction_groups) == 1
    txn = result.transaction_groups[0]
    assert txn.document_ids == ["bundle_1:doc_1", "bundle_2:doc_1"]
    link = txn.links[0]
    assert link.status == LinkStatus.LINKED
    assert {p.bundle_id for p in link.provenance} == {"bundle_1", "bundle_2"}
    assert {p.source_filename for p in link.provenance} == {
        "purchase_order.pdf",
        "supplier_invoice.pdf",
    }
    assert any("cross-document contamination" in w for w in link.warnings)
    assert any(
        o.observation_type == ObservationType.SHARED_PAGE_CONTAMINATION_RISK
        for o in txn.observations
    )


# ---------------------------------------------------------------------------
# POST /documents/match API Endpoint Tests
# ---------------------------------------------------------------------------


def test_post_documents_match_accepts_direct_v2_extraction_response() -> None:
    """POST /documents/match should accept a raw v2.0 DocumentExtractionResponse directly."""
    client = TestClient(app)
    extraction = _build_synthetic_case_2_extraction(
        delivery_po_refs=[],
        payment_po_refs=[],
        payment_inv_refs=[],
        email_po_refs=[],
        email_inv_refs=[],
        email_challan_refs=[],
    )

    response = client.post("/documents/match", json=extraction.model_dump(mode="json"))

    assert response.status_code == 200
    body = response.json()
    assert body["schema_version"] == "1.0"
    assert body["input_bundle_count"] == 1
    assert body["input_document_count"] == 5
    assert len(body["transaction_groups"]) == 1
    assert len(body["unmatched_documents"]) == 3


def test_post_documents_match_accepts_multi_bundle_request_and_rejects_bad_version() -> None:
    """POST /documents/match should support multi-bundle MatchingRequest and reject bad schema_version."""
    client = TestClient(app)
    bundle_1 = _build_synthetic_case_2_extraction().model_copy(
        update={"filename": "part_1.pdf", "documents": _build_synthetic_case_2_extraction().documents[:1], "document_count": 1}
    )
    bundle_2 = _build_synthetic_case_2_extraction().model_copy(
        update={"filename": "part_2.pdf", "documents": _build_synthetic_case_2_extraction().documents[1:2], "document_count": 1}
    )

    ok_resp = client.post(
        "/documents/match",
        json={
            "extractions": [
                bundle_1.model_dump(mode="json"),
                bundle_2.model_dump(mode="json"),
            ]
        },
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["transaction_groups"][0]["document_ids"] == [
        "bundle_1:doc_1",
        "bundle_2:doc_2",
    ]

    bad_bundle = bundle_1.model_copy(update={"schema_version": "1.0"})
    err_resp = client.post("/documents/match", json=bad_bundle.model_dump(mode="json"))
    assert err_resp.status_code == 422
    assert "Unsupported extraction schema_version" in err_resp.json()["detail"]
