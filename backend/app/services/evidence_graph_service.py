"""Deterministic Transaction Evidence Graph builder (zero LLM calls, zero DB writes).

Transforms a ``MatchingResponse`` into a structured graph of transaction nodes,
document nodes (both matched and unmatched), grounded direct and reported evidence
nodes, unresolved contradiction/uncertainty nodes, truly missing evidence
requirements, available-but-unlinked evidence items, confirmed edges, and strictly
separated candidate/conflicting edges with explicit supporting signals.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.models.documents import (
    DocumentType,
    PaymentEvidenceSource,
    UncertaintyCategory,
)
from app.models.evidence_graph import (
    AvailableUnlinkedEvidence,
    CandidateEdge,
    CandidateEdgeType,
    ConfirmedEdge,
    ConfirmedEdgeType,
    ContradictionOrUncertaintyNode,
    DocumentNode,
    EvidenceAvailabilityStatus,
    EvidenceGraphSummary,
    EvidenceNode,
    EvidenceNodeKind,
    EvidenceOrigin,
    MissingEvidenceRequirement,
    TransactionEvidenceGraph,
    TransactionEvidenceStatus,
    TransactionNode,
)
from app.models.matching import (
    ConflictType,
    HoldAgreementStatus,
    LinkStatus,
    MatchConfidence,
    MatchingResponse,
    MatchRule,
    NormalizedDocument,
    ObservationType,
    PaymentConfirmationClass,
    ProvenanceRef,
)

SUPPORTED_MATCHING_SCHEMA_VERSION = "1.0"

PRIMARY_DELIVERY_DOCUMENT_TYPES = {
    DocumentType.DELIVERY_CHALLAN,
    DocumentType.WAREHOUSE_RECEIPT,
    DocumentType.DELIVERY_CHALLAN_AND_WAREHOUSE_RECEIPT,
}

PRIMARY_COMMERCIAL_DOCUMENT_TYPES = {
    DocumentType.PURCHASE_ORDER,
    DocumentType.SUPPLIER_INVOICE,
    DocumentType.TAX_INVOICE,
    DocumentType.DEBIT_NOTE,
    DocumentType.CREDIT_NOTE,
    DocumentType.DELIVERY_CHALLAN,
    DocumentType.WAREHOUSE_RECEIPT,
    DocumentType.DELIVERY_CHALLAN_AND_WAREHOUSE_RECEIPT,
}

SECONDARY_CORRESPONDENCE_DOCUMENT_TYPES = {
    DocumentType.BUYER_EMAIL,
    DocumentType.SUPPLIER_EMAIL,
}

CONTRADICTION_OBSERVATION_TYPES = {
    ObservationType.CONTRADICTORY_QUANTITY_EVIDENCE,
    ObservationType.CURRENCY_DISCREPANCY,
}

OBSERVATION_TO_UNCERTAINTY_CATEGORY_ALIASES: dict[str, str] = {
    ObservationType.NON_TAX_DOCUMENT_DISCLAIMER.value: UncertaintyCategory.NON_TAX_DOCUMENT_DISCLAIMER.value,
    ObservationType.RECEIPT_SCOPE_LIMITATION.value: UncertaintyCategory.RECEIPT_SCOPE_DISCLAIMER.value,
    ObservationType.DAMAGED_GOODS_NOTED.value: UncertaintyCategory.DAMAGED_GOODS.value,
    ObservationType.PENDING_LOT_COUNT.value: UncertaintyCategory.PENDING_COUNT.value,
    ObservationType.UNVERIFIED_HANDWRITTEN_ANNOTATION.value: UncertaintyCategory.HANDWRITTEN_ANNOTATION.value,
    ObservationType.UNCONFIRMED_PAYER_ADVICE_ONLY.value: UncertaintyCategory.UNCONFIRMED_PAYMENT.value,
    ObservationType.PROVISIONAL_HOLD_NOT_AGREED.value: UncertaintyCategory.PROVISIONAL_HOLD.value,
}


class EvidenceGraphError(ValueError):
    """Raised when a MatchingResponse fails structural validation for graph construction."""


def _doc_node_id(document_id: str) -> str:
    return f"node:doc:{document_id}"


def _txn_node_id(transaction_id: str) -> str:
    return f"node:txn:{transaction_id}"


def _doc_provenance(
    doc: NormalizedDocument,
    *,
    field_path: str = "document",
    source_text: str | None = None,
) -> ProvenanceRef:
    return ProvenanceRef(
        bundle_id=doc.bundle_id,
        source_filename=doc.source_filename,
        document_id=doc.document_id,
        original_document_id=doc.original_document_id,
        source_pages=list(doc.page_numbers),
        field_path=field_path,
        source_text=source_text if source_text is not None else doc.document_type_label,
    )


def _normalize_category_key(text: str) -> str:
    return "_".join(text.strip().lower().split())


def _format_decimal(value) -> str:
    """Format a Decimal cleanly in fixed-point notation without scientific notation."""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _doc_has_non_tax_invoice_disclaimer(doc: NormalizedDocument) -> bool:
    return any("not a valid tax invoice" in d.lower() for d in doc.document_disclaimers)


def _doc_satisfies_category(doc: NormalizedDocument, category: str) -> bool:
    """Return True if ``doc`` is a primary document supplying evidence for ``category``."""
    norm_cat = _normalize_category_key(category)
    dt = doc.document_type

    if norm_cat == "purchase_order":
        return dt == DocumentType.PURCHASE_ORDER
    if norm_cat == "invoice":
        return dt in (DocumentType.SUPPLIER_INVOICE, DocumentType.TAX_INVOICE)
    if norm_cat == "valid_tax_invoice":
        return dt == DocumentType.TAX_INVOICE and not _doc_has_non_tax_invoice_disclaimer(doc)
    if norm_cat == "delivery_receipt":
        return dt in PRIMARY_DELIVERY_DOCUMENT_TYPES
    if norm_cat == "payment_evidence":
        if dt in (DocumentType.PAYMENT_ADVICE, DocumentType.BANK_CONFIRMATION):
            return True
        return dt not in SECONDARY_CORRESPONDENCE_DOCUMENT_TYPES and len(doc.payments) > 0
    if norm_cat == "supplier_bank_confirmation":
        return dt == DocumentType.BANK_CONFIRMATION or any(
            p.confirmation_class == PaymentConfirmationClass.BANK_CONFIRMED_SETTLEMENT
            for p in doc.payments
        )
    if norm_cat == "quality_report":
        return dt == DocumentType.QUALITY_REPORT
    if norm_cat == "debit_note":
        return dt == DocumentType.DEBIT_NOTE
    if norm_cat == "credit_note":
        return dt == DocumentType.CREDIT_NOTE
    return False


def _extract_doc_currencies(doc: NormalizedDocument) -> set[str]:
    codes: set[str] = set()
    if doc.transaction and doc.transaction.currency and doc.transaction.currency.iso_code:
        codes.add(doc.transaction.currency.iso_code)
    for pay in doc.payments:
        if pay.currency and pay.currency.iso_code:
            codes.add(pay.currency.iso_code)
    for hold in doc.holds:
        if hold.currency and hold.currency.iso_code:
            codes.add(hold.currency.iso_code)
    return codes


def _build_candidate_signals_and_reason(
    *,
    source_doc: NormalizedDocument,
    target_docs: Sequence[NormalizedDocument],
    match_rule: MatchRule | None,
    fallback_reason: str,
    target_label: str,
) -> tuple[list[str], str]:
    """Compute concrete deterministic supporting signals and an explicit unconfirmed reason."""
    signals: list[str] = []

    if match_rule == MatchRule.SEPARATOR_NORMALIZED_CANDIDATE:
        for ref_a in source_doc.references:
            for target_doc in target_docs:
                for ref_b in target_doc.references:
                    if (
                        ref_a.reference_type == ref_b.reference_type
                        and ref_a.alphanumeric_key
                        and ref_a.alphanumeric_key == ref_b.alphanumeric_key
                        and ref_a.canonical != ref_b.canonical
                    ):
                        signals.append(
                            f"separator_normalized_alphanumeric_match: {ref_a.reference_type.value} "
                            f"'{ref_a.canonical}' vs '{ref_b.canonical}' (key '{ref_a.alphanumeric_key}')"
                        )

    if source_doc.buyer is not None and any(
        t.buyer is not None and t.buyer.comparison_key == source_doc.buyer.comparison_key
        for t in target_docs
    ):
        signals.append(
            f"matching_buyer_name: '{source_doc.buyer.raw}' "
            f"(key '{source_doc.buyer.comparison_key}')"
        )

    if source_doc.supplier is not None and any(
        t.supplier is not None and t.supplier.comparison_key == source_doc.supplier.comparison_key
        for t in target_docs
    ):
        signals.append(
            f"matching_supplier_name: '{source_doc.supplier.raw}' "
            f"(key '{source_doc.supplier.comparison_key}')"
        )

    src_currencies = _extract_doc_currencies(source_doc)
    tgt_currencies: set[str] = set()
    for t in target_docs:
        tgt_currencies.update(_extract_doc_currencies(t))
    shared_currencies = sorted(src_currencies & tgt_currencies)
    if shared_currencies:
        signals.append(
            f"shared_currency_context: {', '.join(shared_currencies)} (not a linking key)"
        )

    if not signals:
        signals.append(
            f"candidate_rule_triggered: {match_rule.value if match_rule else 'unspecified'}"
        )

    if match_rule == MatchRule.SEPARATOR_NORMALIZED_CANDIDATE:
        reason = (
            f"Considered as a candidate link to {target_label} because references match only "
            "after stripping separators. Remains unconfirmed with no automatic transaction membership."
        )
    elif match_rule == MatchRule.PARTY_SIGNAL_ONLY:
        reason = (
            f"Considered as a candidate for {target_label} based on matching party details only; "
            "no explicit PO, invoice, challan, or payment UTR reference connects them. Remains "
            "unconfirmed with no automatic transaction membership."
        )
    else:
        reason = fallback_reason

    return signals, reason


class EvidenceGraphBuilder:
    """Builds a deterministic TransactionEvidenceGraph from a MatchingResponse."""

    def build(self, matching: MatchingResponse) -> TransactionEvidenceGraph:
        """Validate ``matching`` and construct the Transaction Evidence Graph."""
        if matching.schema_version != SUPPORTED_MATCHING_SCHEMA_VERSION:
            raise EvidenceGraphError(
                f"Unsupported matching response schema_version '{matching.schema_version}'. "
                f"Expected '{SUPPORTED_MATCHING_SCHEMA_VERSION}'."
            )

        doc_by_id: dict[str, NormalizedDocument] = {}
        for doc in matching.normalized_documents:
            if doc.document_id in doc_by_id:
                raise EvidenceGraphError(
                    f"Duplicate normalized document_id '{doc.document_id}' in MatchingResponse."
                )
            doc_by_id[doc.document_id] = doc

        doc_to_txn_id: dict[str, str] = {}
        txn_by_id = {}
        for group in matching.transaction_groups:
            if group.transaction_id in txn_by_id:
                raise EvidenceGraphError(
                    f"Duplicate transaction_id '{group.transaction_id}' in MatchingResponse."
                )
            txn_by_id[group.transaction_id] = group
            for doc_id in group.document_ids:
                if doc_id not in doc_by_id:
                    raise EvidenceGraphError(
                        f"Transaction '{group.transaction_id}' references unknown document_id '{doc_id}'."
                    )
                if doc_id in doc_to_txn_id:
                    raise EvidenceGraphError(
                        f"Document '{doc_id}' appears in multiple confirmed transaction groups."
                    )
                doc_to_txn_id[doc_id] = group.transaction_id

        unmatched_by_id = {u.document_id: u for u in matching.unmatched_documents}
        for u_id in unmatched_by_id:
            if u_id not in doc_by_id:
                raise EvidenceGraphError(
                    f"Unmatched document '{u_id}' does not exist in normalized_documents."
                )
            if u_id in doc_to_txn_id:
                raise EvidenceGraphError(
                    f"Document '{u_id}' cannot be both matched in '{doc_to_txn_id[u_id]}' and unmatched."
                )

        unmatched_docs = [
            doc for doc in matching.normalized_documents if doc.document_id not in doc_to_txn_id
        ]

        transaction_nodes: list[TransactionNode] = []
        document_nodes: list[DocumentNode] = []
        unmatched_document_node_ids: list[str] = []
        evidence_nodes: list[EvidenceNode] = []
        contradiction_and_uncertainty_nodes: list[ContradictionOrUncertaintyNode] = []
        missing_evidence_requirements: list[MissingEvidenceRequirement] = []
        available_unlinked_evidence: list[AvailableUnlinkedEvidence] = []
        confirmed_edges: list[ConfirmedEdge] = []
        candidate_edges: list[CandidateEdge] = []

        confirmed_edge_counter = 0
        candidate_edge_counter = 0
        uncertainty_counter = 0
        requirement_counter = 0
        unlinked_item_counter = 0

        seen_confirmed_edge_keys: set[tuple[str, str, str, str]] = set()
        seen_candidate_edge_keys: set[tuple[str, str, str, str]] = set()
        seen_doc_uncertainty_keys: set[tuple[str, str, str]] = set()
        seen_req_keys: set[tuple[str, str]] = set()
        seen_unlinked_keys: set[tuple[str, str]] = set()

        def add_confirmed_edge(
            *,
            edge_type: ConfirmedEdgeType,
            source_node_id: str,
            target_node_id: str,
            rationale: str,
            provenance: Sequence[ProvenanceRef],
            match_rule=None,
            matched_reference_type=None,
            matched_value: str | None = None,
            confidence=None,
            review_decision_id: str | None = None,
            warnings: Sequence[str] = (),
        ) -> None:
            nonlocal confirmed_edge_counter
            dedup_key = (
                edge_type.value,
                source_node_id,
                target_node_id,
                f"{match_rule.value if match_rule else ''}:{matched_value or ''}:{review_decision_id or ''}",
            )
            if dedup_key in seen_confirmed_edge_keys:
                return
            seen_confirmed_edge_keys.add(dedup_key)
            confirmed_edge_counter += 1
            confirmed_edges.append(
                ConfirmedEdge(
                    edge_id=f"edge:conf:{confirmed_edge_counter}",
                    edge_type=edge_type,
                    source_node_id=source_node_id,
                    target_node_id=target_node_id,
                    match_rule=match_rule,
                    matched_reference_type=matched_reference_type,
                    matched_value=matched_value,
                    confidence=confidence,
                    review_decision_id=review_decision_id,
                    rationale=rationale,
                    provenance=list(provenance),
                    warnings=list(warnings),
                )
            )

        def add_candidate_edge(
            *,
            edge_type: CandidateEdgeType,
            source_node_id: str,
            target_node_id: str,
            confidence: MatchConfidence,
            reason: str,
            supporting_signals: Sequence[str],
            provenance: Sequence[ProvenanceRef],
            status: str = "candidate_unconfirmed",
            match_rule=None,
            warnings: Sequence[str] = (),
            undirected: bool = False,
        ) -> None:
            nonlocal candidate_edge_counter
            if undirected:
                a, b = sorted((source_node_id, target_node_id))
            else:
                a, b = source_node_id, target_node_id
            dedup_key = (
                edge_type.value,
                a,
                b,
                match_rule.value if match_rule else "",
            )
            if dedup_key in seen_candidate_edge_keys:
                return
            seen_candidate_edge_keys.add(dedup_key)
            candidate_edge_counter += 1
            candidate_edges.append(
                CandidateEdge(
                    edge_id=f"edge:cand:{candidate_edge_counter}",
                    edge_type=edge_type,
                    source_node_id=source_node_id,
                    target_node_id=target_node_id,
                    status=status,  # type: ignore[arg-type]
                    match_rule=match_rule,
                    confidence=confidence,
                    reason=reason,
                    supporting_signals=list(supporting_signals) or ["unconfirmed_candidate_signal"],
                    provenance=list(provenance),
                    warnings=list(warnings),
                )
            )

        def add_uncertainty_node(
            *,
            node_kind: str,
            category: str,
            description: str,
            related_document_ids: Sequence[str],
            provenance: Sequence[ProvenanceRef],
            related_evidence_node_ids: Sequence[str] = (),
            transaction_id: str | None = None,
            stated_value: str | None = None,
            is_signed: bool | None = None,
            is_dated: bool | None = None,
            is_binding: bool | None = None,
            dedup_doc_id: str | None = None,
        ) -> ContradictionOrUncertaintyNode | None:
            nonlocal uncertainty_counter
            canonical_cat = OBSERVATION_TO_UNCERTAINTY_CATEGORY_ALIASES.get(category, category)
            if dedup_doc_id is not None:
                key = (dedup_doc_id, canonical_cat, (stated_value or "").strip().lower())
                if key in seen_doc_uncertainty_keys:
                    return None
                seen_doc_uncertainty_keys.add(key)

            uncertainty_counter += 1
            prefix = (
                "contra"
                if node_kind == "contradiction"
                else ("conflict" if node_kind == "conflict" else "unc")
            )
            node = ContradictionOrUncertaintyNode(
                node_id=f"node:{prefix}:{uncertainty_counter}",
                node_kind=node_kind,  # type: ignore[arg-type]
                category=category,
                description=description,
                related_document_ids=list(related_document_ids),
                related_evidence_node_ids=list(related_evidence_node_ids),
                transaction_id=transaction_id,
                stated_value=stated_value,
                is_signed=is_signed,
                is_dated=is_dated,
                is_binding=is_binding,
                provenance=list(provenance),
            )
            contradiction_and_uncertainty_nodes.append(node)

            for d_id in related_document_ids:
                if d_id in doc_by_id:
                    add_confirmed_edge(
                        edge_type=ConfirmedEdgeType.DOCUMENT_HAS_UNCERTAINTY,
                        source_node_id=_doc_node_id(d_id),
                        target_node_id=node.node_id,
                        rationale=f"Document {d_id} carries unresolved {node_kind} ({category}).",
                        provenance=provenance or [_doc_provenance(doc_by_id[d_id])],
                    )
            for ev_id in related_evidence_node_ids:
                add_confirmed_edge(
                    edge_type=ConfirmedEdgeType.EVIDENCE_HAS_UNCERTAINTY,
                    source_node_id=ev_id,
                    target_node_id=node.node_id,
                    rationale=f"Evidence item {ev_id} has unresolved {node_kind} ({category}).",
                    provenance=provenance,
                )
            return node

        def add_missing_requirement(
            *,
            category: str,
            description: str,
            scope: str,
            target_node_id: str,
            transaction_id: str | None,
            related_document_ids: Sequence[str],
            provenance: Sequence[ProvenanceRef],
        ) -> None:
            nonlocal requirement_counter
            norm_cat = _normalize_category_key(category)
            req_key = (target_node_id, norm_cat)
            if req_key in seen_req_keys:
                return
            seen_req_keys.add(req_key)

            requirement_counter += 1
            req = MissingEvidenceRequirement(
                requirement_id=f"req:{requirement_counter}",
                category=norm_cat,
                description=description,
                scope=scope,  # type: ignore[arg-type]
                target_node_id=target_node_id,
                transaction_id=transaction_id,
                related_document_ids=list(related_document_ids),
                provenance=list(provenance),
            )
            missing_evidence_requirements.append(req)
            add_confirmed_edge(
                edge_type=ConfirmedEdgeType.REQUIRES_MISSING_EVIDENCE,
                source_node_id=target_node_id,
                target_node_id=req.requirement_id,
                rationale=f"Missing (not_supplied) evidence requirement: {norm_cat}.",
                provenance=provenance,
            )

        def add_available_unlinked_item(
            *,
            category: str,
            transaction_id: str,
            available_docs: Sequence[NormalizedDocument],
        ) -> None:
            nonlocal unlinked_item_counter
            norm_cat = _normalize_category_key(category)
            t_node_id = _txn_node_id(transaction_id)
            key = (t_node_id, norm_cat)
            if key in seen_unlinked_keys:
                return
            seen_unlinked_keys.add(key)

            unlinked_item_counter += 1
            doc_ids = [d.document_id for d in available_docs]
            available_unlinked_evidence.append(
                AvailableUnlinkedEvidence(
                    item_id=f"unlinked:{unlinked_item_counter}",
                    category=norm_cat,
                    target_transaction_node_id=t_node_id,
                    transaction_id=transaction_id,
                    available_document_ids=doc_ids,
                    description=(
                        f"Evidence for '{norm_cat}' is supplied in the input via unmatched "
                        f"document(s) {doc_ids}, but no explicit reference links them to "
                        f"{transaction_id}."
                    ),
                    provenance=[_doc_provenance(d) for d in available_docs],
                )
            )

        # ------------------------------------------------------------------
        # 1. Build Document Nodes (both matched and unmatched remain visible)
        # ------------------------------------------------------------------
        for doc in matching.normalized_documents:
            txn_id = doc_to_txn_id.get(doc.document_id)
            unmatched_rec = unmatched_by_id.get(doc.document_id)
            is_matched = txn_id is not None

            d_node = DocumentNode(
                node_id=_doc_node_id(doc.document_id),
                document_id=doc.document_id,
                original_document_id=doc.original_document_id,
                bundle_id=doc.bundle_id,
                source_filename=doc.source_filename,
                document_type=doc.document_type,
                document_type_label=doc.document_type_label,
                page_numbers=list(doc.page_numbers),
                match_status="matched" if is_matched else "unmatched",
                transaction_id=txn_id,
                unmatched_reason=unmatched_rec.reason if unmatched_rec else None,
                primary_reference=(
                    f"{doc.primary_reference.reference_type.value}:{doc.primary_reference.canonical}"
                    if doc.primary_reference is not None
                    else None
                ),
                explicit_references=[
                    f"{r.reference_type.value}:{r.canonical}" for r in doc.references
                ],
                shares_page_with_other_documents=doc.shares_page_with_other_documents,
                region_hint=doc.region_hint,
                provenance=_doc_provenance(doc),
                field_provenance=list(doc.field_provenance),
            )
            document_nodes.append(d_node)
            if not is_matched:
                unmatched_document_node_ids.append(d_node.node_id)

        # ------------------------------------------------------------------
        # 2. Build Transaction Nodes, Availability Status & Confirmed Links
        # ------------------------------------------------------------------
        standard_categories = (
            "purchase_order",
            "invoice",
            "valid_tax_invoice",
            "delivery_receipt",
            "payment_evidence",
            "supplier_bank_confirmation",
        )

        for group in matching.transaction_groups:
            t_node_id = _txn_node_id(group.transaction_id)
            group_docs = [doc_by_id[d_id] for d_id in group.document_ids]
            anchor_prov = [ref.provenance for ref in group.anchor_references]
            if not anchor_prov:
                anchor_prov = [_doc_provenance(d) for d in group_docs]

            availability_list: list[TransactionEvidenceStatus] = []
            for category in standard_categories:
                confirmed_matching = [
                    d for d in group_docs if _doc_satisfies_category(d, category)
                ]
                if confirmed_matching:
                    availability_list.append(
                        TransactionEvidenceStatus(
                            category=category,
                            status=EvidenceAvailabilityStatus.CONFIRMED_LINKED,
                            confirmed_document_ids=[d.document_id for d in confirmed_matching],
                            available_unlinked_document_ids=[],
                            reason=(
                                f"Confirmed explicitly linked evidence present via "
                                f"{[d.document_id for d in confirmed_matching]}."
                            ),
                            provenance=[_doc_provenance(d) for d in confirmed_matching],
                        )
                    )
                    continue

                available_unmatched = [
                    d for d in unmatched_docs if _doc_satisfies_category(d, category)
                ]
                if available_unmatched:
                    availability_list.append(
                        TransactionEvidenceStatus(
                            category=category,
                            status=EvidenceAvailabilityStatus.SUPPLIED_BUT_UNLINKED,
                            confirmed_document_ids=[],
                            available_unlinked_document_ids=[
                                d.document_id for d in available_unmatched
                            ],
                            reason=(
                                f"Supplied in input via unmatched document(s) "
                                f"{[d.document_id for d in available_unmatched]}, but not "
                                f"explicitly linked to {group.transaction_id}."
                            ),
                            provenance=[_doc_provenance(d) for d in available_unmatched],
                        )
                    )
                    add_available_unlinked_item(
                        category=category,
                        transaction_id=group.transaction_id,
                        available_docs=available_unmatched,
                    )
                else:
                    confirmed_invoices = [
                        d for d in group_docs if _doc_satisfies_category(d, "invoice")
                    ]
                    if category == "valid_tax_invoice" and confirmed_invoices:
                        not_supplied_reason = (
                            f"Invoice document(s) {[d.document_id for d in confirmed_invoices]} "
                            f"are supplied and linked to {group.transaction_id}, but none "
                            "satisfies valid tax invoice status; the valid tax invoice "
                            "requirement is not satisfied."
                        )
                        disclaimer_provs = [
                            _doc_provenance(
                                d,
                                field_path=f"document_metadata.document_disclaimers[{idx}]",
                                source_text=disc,
                            )
                            for d in confirmed_invoices
                            for idx, disc in enumerate(d.document_disclaimers)
                            if "not a valid tax invoice" in disc.lower()
                        ]
                        not_supplied_prov = disclaimer_provs or [
                            _doc_provenance(d) for d in confirmed_invoices
                        ]
                    else:
                        not_supplied_reason = (
                            f"No '{category}' evidence was supplied in the input for "
                            f"{group.transaction_id}."
                        )
                        not_supplied_prov = anchor_prov
                    availability_list.append(
                        TransactionEvidenceStatus(
                            category=category,
                            status=EvidenceAvailabilityStatus.NOT_SUPPLIED,
                            confirmed_document_ids=[],
                            available_unlinked_document_ids=[],
                            reason=not_supplied_reason,
                            provenance=not_supplied_prov,
                        )
                    )

            transaction_nodes.append(
                TransactionNode(
                    node_id=t_node_id,
                    transaction_id=group.transaction_id,
                    is_complete_evidence_chain=group.is_complete_evidence_chain,
                    anchor_references=[
                        f"{ref.reference_type.value}:{ref.canonical}"
                        for ref in group.anchor_references
                    ],
                    confirmed_document_ids=list(group.document_ids),
                    document_roles={
                        "purchase_orders": list(group.purchase_orders),
                        "invoices": list(group.invoices),
                        "delivery_receipts": list(group.delivery_receipts),
                        "payment_advices": list(group.payment_advices),
                        "bank_confirmations": list(group.bank_confirmations),
                        "correspondence": list(group.correspondence),
                        "other_documents": list(group.other_documents),
                    },
                    evidence_availability=availability_list,
                    provenance=anchor_prov,
                )
            )

            auto_linked_doc_ids = {
                d_id
                for link in group.links
                if link.status == LinkStatus.LINKED
                and link.confidence == MatchConfidence.HIGH_EXPLICIT_REFERENCE
                for d_id in (link.source_document_id, link.target_document_id)
            }
            human_decision_by_doc: dict[str, str | None] = {}
            for link in group.links:
                if (
                    link.status == LinkStatus.LINKED
                    and link.confidence == MatchConfidence.HUMAN_CONFIRMED
                ):
                    for d_id in (link.source_document_id, link.target_document_id):
                        if d_id not in auto_linked_doc_ids and d_id not in human_decision_by_doc:
                            human_decision_by_doc[d_id] = link.review_decision_id

            for d_id in group.document_ids:
                if d_id in auto_linked_doc_ids:
                    member_rationale = (
                        f"Confirmed member of {group.transaction_id} via explicit canonical "
                        "reference matching."
                    )
                    member_decision_id = None
                elif d_id in human_decision_by_doc:
                    member_decision_id = human_decision_by_doc[d_id]
                    member_rationale = (
                        f"Confirmed member of {group.transaction_id} via explicit human review "
                        f"decision ({member_decision_id or 'recorded'})."
                    )
                else:
                    member_rationale = (
                        f"Confirmed member of {group.transaction_id} via explicit canonical "
                        "reference matching."
                    )
                    member_decision_id = None
                add_confirmed_edge(
                    edge_type=ConfirmedEdgeType.TRANSACTION_INCLUDES_DOCUMENT,
                    source_node_id=t_node_id,
                    target_node_id=_doc_node_id(d_id),
                    review_decision_id=member_decision_id,
                    rationale=member_rationale,
                    provenance=[_doc_provenance(doc_by_id[d_id])],
                )

            for link in group.links:
                if (
                    link.status == LinkStatus.LINKED
                    and link.confidence == MatchConfidence.HIGH_EXPLICIT_REFERENCE
                ):
                    add_confirmed_edge(
                        edge_type=ConfirmedEdgeType.EXPLICIT_REFERENCE_LINK,
                        source_node_id=_doc_node_id(link.source_document_id),
                        target_node_id=_doc_node_id(link.target_document_id),
                        match_rule=link.match_rule,
                        matched_reference_type=link.matched_reference_type,
                        matched_value=link.matched_value,
                        confidence=link.confidence,
                        rationale=link.rule_basis,
                        provenance=link.provenance,
                        warnings=link.warnings,
                    )
                elif (
                    link.status == LinkStatus.LINKED
                    and link.confidence == MatchConfidence.HUMAN_CONFIRMED
                ):
                    add_confirmed_edge(
                        edge_type=ConfirmedEdgeType.HUMAN_CONFIRMED_LINK,
                        source_node_id=_doc_node_id(link.source_document_id),
                        target_node_id=_doc_node_id(link.target_document_id),
                        match_rule=link.match_rule,
                        matched_reference_type=link.matched_reference_type,
                        matched_value=link.matched_value,
                        confidence=link.confidence,
                        review_decision_id=link.review_decision_id,
                        rationale=link.rule_basis,
                        provenance=link.provenance,
                        warnings=link.warnings,
                    )
                elif link.status == LinkStatus.CONFLICTING:
                    add_candidate_edge(
                        edge_type=CandidateEdgeType.CONFLICTING_REFERENCE_LINK,
                        source_node_id=_doc_node_id(link.source_document_id),
                        target_node_id=_doc_node_id(link.target_document_id),
                        status="conflicting_unconfirmed",
                        match_rule=link.match_rule,
                        confidence=MatchConfidence.CONFLICTING,
                        reason=link.rule_basis,
                        supporting_signals=[
                            f"conflicting_reference: {link.matched_value or 'unspecified'}",
                        ],
                        provenance=link.provenance,
                        warnings=link.warnings,
                        undirected=True,
                    )
                elif link.status == LinkStatus.CANDIDATE_AMBIGUOUS:
                    signals, reason = _build_candidate_signals_and_reason(
                        source_doc=doc_by_id[link.source_document_id],
                        target_docs=[doc_by_id[link.target_document_id]],
                        match_rule=link.match_rule,
                        fallback_reason=link.rule_basis,
                        target_label=link.target_document_id,
                    )
                    add_candidate_edge(
                        edge_type=CandidateEdgeType.CANDIDATE_DOCUMENT_LINK,
                        source_node_id=_doc_node_id(link.source_document_id),
                        target_node_id=_doc_node_id(link.target_document_id),
                        status="candidate_unconfirmed",
                        match_rule=link.match_rule,
                        confidence=link.confidence,
                        reason=reason,
                        supporting_signals=signals,
                        provenance=link.provenance,
                        warnings=link.warnings,
                        undirected=True,
                    )

        # ------------------------------------------------------------------
        # 3. Build Grounded Evidence Nodes (Direct Primary vs Reported Secondary)
        # ------------------------------------------------------------------
        doc_evidence_index: dict[str, dict[str, list[str]]] = {}

        for doc in matching.normalized_documents:
            d_id = doc.document_id
            d_node_id = _doc_node_id(d_id)
            txn_id = doc_to_txn_id.get(d_id)
            is_primary_delivery_doc = doc.document_type in PRIMARY_DELIVERY_DOCUMENT_TYPES
            is_primary_commercial_doc = doc.document_type in PRIMARY_COMMERCIAL_DOCUMENT_TYPES
            is_correspondence_doc = doc.document_type in SECONDARY_CORRESPONDENCE_DOCUMENT_TYPES

            ev_buckets: dict[str, list[str]] = {
                "dispatch": [],
                "receipt": [],
                "lots": [],
                "reported_delivery": [],
                "payments": [],
                "holds": [],
            }
            doc_evidence_index[d_id] = ev_buckets

            def add_evidence(
                *,
                suffix: str,
                kind: EvidenceNodeKind,
                evidence_origin: EvidenceOrigin,
                is_independent_primary_evidence: bool,
                label: str,
                epistemic_status: str,
                attributes: dict[str, str | int | float | bool | list[str] | None],
                provenance: Sequence[ProvenanceRef],
                reported_source_note: str | None = None,
            ) -> str:
                node_id = f"node:ev:{d_id}:{suffix}"
                prov_list = list(provenance) or [_doc_provenance(doc)]
                evidence_nodes.append(
                    EvidenceNode(
                        node_id=node_id,
                        kind=kind,
                        evidence_origin=evidence_origin,
                        is_independent_primary_evidence=is_independent_primary_evidence,
                        reported_source_note=reported_source_note,
                        document_id=d_id,
                        transaction_id=txn_id,
                        label=label,
                        epistemic_status=epistemic_status,
                        attributes=attributes,
                        provenance=prov_list,
                    )
                )
                add_confirmed_edge(
                    edge_type=ConfirmedEdgeType.DOCUMENT_CONTAINS_EVIDENCE,
                    source_node_id=d_node_id,
                    target_node_id=node_id,
                    rationale=(
                        f"Document {d_id} records {evidence_origin.value} {kind.value} evidence."
                    ),
                    provenance=prov_list,
                )
                return node_id

            # Transaction totals & line items
            if doc.transaction is not None:
                tx = doc.transaction
                tx_origin = (
                    EvidenceOrigin.DIRECT_PRIMARY
                    if is_primary_commercial_doc
                    else EvidenceOrigin.REPORTED_SECONDARY
                )
                tx_independent = is_primary_commercial_doc
                tx_reported_note = (
                    None
                    if tx_independent
                    else (
                        f"Commercial amount reported inside secondary document "
                        f"({doc.document_type.value}); not an independent PO or invoice record."
                    )
                )

                if tx.total_amount is not None or tx.subtotal is not None:
                    total_prov: list[ProvenanceRef] = []
                    if tx.total_amount is not None:
                        total_prov.append(tx.total_amount.provenance)
                    if tx.subtotal is not None:
                        total_prov.append(tx.subtotal.provenance)
                    if tx.currency is not None:
                        total_prov.append(tx.currency.provenance)
                    amount_text = (
                        str(tx.total_amount.value)
                        if tx.total_amount is not None
                        else str(tx.subtotal.value if tx.subtotal is not None else "")
                    )
                    cur_label = (
                        tx.currency.iso_code or tx.currency.raw
                        if tx.currency is not None
                        else "unspecified currency"
                    )
                    add_evidence(
                        suffix="commercial_total",
                        kind=EvidenceNodeKind.COMMERCIAL_TOTAL,
                        evidence_origin=tx_origin,
                        is_independent_primary_evidence=tx_independent,
                        reported_source_note=tx_reported_note,
                        label=f"{doc.document_type.value} stated total {cur_label} {amount_text}",
                        epistemic_status=(
                            "recorded" if tx_independent else "reported_secondary_reference"
                        ),
                        attributes={
                            "subtotal": str(tx.subtotal.value) if tx.subtotal else None,
                            "tax_amount": str(tx.tax_amount.value) if tx.tax_amount else None,
                            "tax_note": tx.tax_note,
                            "total_amount": str(tx.total_amount.value) if tx.total_amount else None,
                            "currency_raw": tx.currency.raw if tx.currency else None,
                            "currency_iso": tx.currency.iso_code if tx.currency else None,
                        },
                        provenance=total_prov,
                    )

                for idx, item in enumerate(tx.line_items):
                    add_evidence(
                        suffix=f"line_item:{idx}",
                        kind=EvidenceNodeKind.LINE_ITEM,
                        evidence_origin=tx_origin,
                        is_independent_primary_evidence=tx_independent,
                        reported_source_note=tx_reported_note,
                        label=item.item_description_canonical or f"Line item {idx + 1}",
                        epistemic_status=(
                            "recorded" if tx_independent else "reported_secondary_reference"
                        ),
                        attributes={
                            "item_description": item.item_description_raw,
                            "quantity": str(item.quantity.value) if item.quantity else None,
                            "unit_raw": item.quantity.unit_raw if item.quantity else None,
                            "unit_canonical": item.quantity.unit_canonical if item.quantity else None,
                            "unit_price": str(item.unit_price.value) if item.unit_price else None,
                            "line_total": str(item.line_total.value) if item.line_total else None,
                            "lot_reference": item.lot_reference_raw,
                        },
                        provenance=[item.provenance],
                    )

            # Delivery evidence: strictly separate DIRECT PRIMARY warehouse/challan records
            # from REPORTED SECONDARY figures restated in correspondence (e.g. buyer email).
            if doc.delivery is not None:
                dlv = doc.delivery
                if is_primary_delivery_doc:
                    if dlv.dispatched_quantity is not None or dlv.dispatch_date is not None:
                        disp_prov: list[ProvenanceRef] = []
                        if dlv.dispatched_quantity is not None:
                            disp_prov.append(dlv.dispatched_quantity.provenance)
                        if dlv.dispatch_date is not None:
                            disp_prov.append(dlv.dispatch_date.provenance)
                        ev_id = add_evidence(
                            suffix="delivery_dispatch",
                            kind=EvidenceNodeKind.DELIVERY_DISPATCH,
                            evidence_origin=EvidenceOrigin.DIRECT_PRIMARY,
                            is_independent_primary_evidence=True,
                            label=(
                                f"Dispatched {_format_decimal(dlv.dispatched_quantity.value)} units"
                                if dlv.dispatched_quantity is not None
                                else "Delivery dispatch record"
                            ),
                            epistemic_status="recorded",
                            attributes={
                                "challan_reference": (
                                    dlv.challan_reference.canonical if dlv.challan_reference else None
                                ),
                                "dispatch_date_raw": (
                                    dlv.dispatch_date.raw if dlv.dispatch_date else None
                                ),
                                "dispatch_date_iso": (
                                    dlv.dispatch_date.iso_date.isoformat()
                                    if dlv.dispatch_date and dlv.dispatch_date.iso_date
                                    else None
                                ),
                                "dispatched_quantity": (
                                    str(dlv.dispatched_quantity.value)
                                    if dlv.dispatched_quantity
                                    else None
                                ),
                            },
                            provenance=disp_prov,
                        )
                        ev_buckets["dispatch"].append(ev_id)

                    if (
                        dlv.physically_received_quantity is not None
                        or dlv.damaged_quantity is not None
                        or dlv.receipt_date is not None
                    ):
                        rec_prov: list[ProvenanceRef] = []
                        if dlv.physically_received_quantity is not None:
                            rec_prov.append(dlv.physically_received_quantity.provenance)
                        if dlv.damaged_quantity is not None:
                            rec_prov.append(dlv.damaged_quantity.provenance)
                        if dlv.receipt_date is not None:
                            rec_prov.append(dlv.receipt_date.provenance)
                        ev_id = add_evidence(
                            suffix="delivery_receipt_count",
                            kind=EvidenceNodeKind.DELIVERY_RECEIPT_COUNT,
                            evidence_origin=EvidenceOrigin.DIRECT_PRIMARY,
                            is_independent_primary_evidence=True,
                            label=(
                                f"Warehouse recorded {_format_decimal(dlv.physically_received_quantity.value)} physically received"
                                if dlv.physically_received_quantity is not None
                                else "Warehouse receipt observation"
                            ),
                            epistemic_status="package_receipt_only"
                            if dlv.acceptance_scope_clause
                            else "recorded",
                            attributes={
                                "receipt_date_raw": (
                                    dlv.receipt_date.raw if dlv.receipt_date else None
                                ),
                                "receipt_date_iso": (
                                    dlv.receipt_date.iso_date.isoformat()
                                    if dlv.receipt_date and dlv.receipt_date.iso_date
                                    else None
                                ),
                                "physically_received_quantity": (
                                    str(dlv.physically_received_quantity.value)
                                    if dlv.physically_received_quantity
                                    else None
                                ),
                                "damaged_quantity": (
                                    str(dlv.damaged_quantity.value)
                                    if dlv.damaged_quantity
                                    else None
                                ),
                                "acceptance_scope_clause": dlv.acceptance_scope_clause,
                                "missing_supporting_documents": list(
                                    dlv.missing_supporting_documents
                                ),
                            },
                            provenance=rec_prov,
                        )
                        ev_buckets["receipt"].append(ev_id)

                    for idx, lot in enumerate(dlv.lots):
                        is_pending = lot.received_quantity is None or (
                            bool(lot.status_note) and "pending" in lot.status_note.lower()
                        )
                        ev_id = add_evidence(
                            suffix=f"delivery_lot:{idx}",
                            kind=EvidenceNodeKind.DELIVERY_LOT,
                            evidence_origin=EvidenceOrigin.DIRECT_PRIMARY,
                            is_independent_primary_evidence=True,
                            label=f"{lot.lot_name_raw or f'Lot {idx + 1}'}: {lot.status_note or 'observed'}",
                            epistemic_status="pending" if is_pending else "recorded",
                            attributes={
                                "lot_name": lot.lot_name_raw,
                                "dispatched_quantity": (
                                    str(lot.dispatched_quantity.value)
                                    if lot.dispatched_quantity
                                    else None
                                ),
                                "received_quantity": (
                                    str(lot.received_quantity.value)
                                    if lot.received_quantity
                                    else None
                                ),
                                "status_note": lot.status_note,
                            },
                            provenance=[lot.provenance],
                        )
                        ev_buckets["lots"].append(ev_id)
                else:
                    # Secondary document (e.g. buyer_email) repeating a warehouse figure:
                    # preserve all extracted fields & provenance without treating as primary receipt.
                    reported_prov: list[ProvenanceRef] = []
                    parts: list[str] = []
                    if dlv.dispatched_quantity is not None:
                        reported_prov.append(dlv.dispatched_quantity.provenance)
                        parts.append(
                            f"{_format_decimal(dlv.dispatched_quantity.value)} dispatched"
                        )
                    if dlv.physically_received_quantity is not None:
                        reported_prov.append(dlv.physically_received_quantity.provenance)
                        parts.append(
                            f"{_format_decimal(dlv.physically_received_quantity.value)} physically received"
                        )
                    if dlv.damaged_quantity is not None:
                        reported_prov.append(dlv.damaged_quantity.provenance)
                        parts.append(
                            f"{_format_decimal(dlv.damaged_quantity.value)} damaged"
                        )
                    if dlv.receipt_date is not None:
                        reported_prov.append(dlv.receipt_date.provenance)
                    if dlv.dispatch_date is not None:
                        reported_prov.append(dlv.dispatch_date.provenance)

                    summary_detail = ", ".join(parts) if parts else "delivery figures"
                    ev_id = add_evidence(
                        suffix="reported_delivery_evidence",
                        kind=EvidenceNodeKind.REPORTED_DELIVERY_EVIDENCE,
                        evidence_origin=EvidenceOrigin.REPORTED_SECONDARY,
                        is_independent_primary_evidence=False,
                        reported_source_note=(
                            f"Delivery quantity reported by {doc.document_type.value} ({d_id}) "
                            "referring to another warehouse record; not independent physical "
                            "warehouse receipt evidence."
                        ),
                        label=(
                            f"Reported by {doc.document_type.value} (secondary reference, not "
                            f"independent receipt): {summary_detail}"
                        ),
                        epistemic_status="reported_secondary_reference",
                        attributes={
                            "source_document_type": doc.document_type.value,
                            "challan_reference": (
                                dlv.challan_reference.canonical if dlv.challan_reference else None
                            ),
                            "dispatched_quantity": (
                                str(dlv.dispatched_quantity.value)
                                if dlv.dispatched_quantity
                                else None
                            ),
                            "physically_received_quantity": (
                                str(dlv.physically_received_quantity.value)
                                if dlv.physically_received_quantity
                                else None
                            ),
                            "damaged_quantity": (
                                str(dlv.damaged_quantity.value) if dlv.damaged_quantity else None
                            ),
                            "acceptance_scope_clause": dlv.acceptance_scope_clause,
                            "missing_supporting_documents": list(dlv.missing_supporting_documents),
                        },
                        provenance=reported_prov,
                    )
                    ev_buckets["reported_delivery"].append(ev_id)

            # Payments (direct primary vs secondary reported; advice strictly distinct from bank settlement)
            for idx, pay in enumerate(doc.payments):
                is_reported_payment = (
                    is_correspondence_doc
                    or pay.evidence_source == PaymentEvidenceSource.EMAIL_REFERENCE
                )
                if is_reported_payment:
                    kind = EvidenceNodeKind.REPORTED_PAYMENT_EVIDENCE
                    origin = EvidenceOrigin.REPORTED_SECONDARY
                    independent = False
                    epistemic = "reported_secondary_reference"
                    reported_note = (
                        f"Payment mentioned in secondary document ({doc.document_type.value}); "
                        "not an independent payment advice or bank confirmation."
                    )
                elif pay.confirmation_class == PaymentConfirmationClass.BANK_CONFIRMED_SETTLEMENT:
                    kind = EvidenceNodeKind.BANK_CONFIRMED_SETTLEMENT
                    origin = EvidenceOrigin.DIRECT_PRIMARY
                    independent = True
                    epistemic = pay.confirmation_class.value
                    reported_note = None
                else:
                    kind = EvidenceNodeKind.UNCONFIRMED_PAYMENT_ADVICE
                    origin = EvidenceOrigin.DIRECT_PRIMARY
                    independent = True
                    epistemic = pay.confirmation_class.value
                    reported_note = None

                ref_display = (
                    pay.payment_reference.canonical if pay.payment_reference else "unreferenced"
                )
                amt_display = str(pay.amount.value) if pay.amount else "unspecified amount"
                cur_display = (
                    pay.currency.iso_code or pay.currency.raw if pay.currency else ""
                )
                ev_id = add_evidence(
                    suffix=f"payment:{idx}",
                    kind=kind,
                    evidence_origin=origin,
                    is_independent_primary_evidence=independent,
                    reported_source_note=reported_note,
                    label=(
                        f"{pay.payment_label or f'Payment {idx + 1}'} ({ref_display}): "
                        f"{cur_display} {amt_display} [{epistemic}]"
                    ).strip(),
                    epistemic_status=epistemic,
                    attributes={
                        "payment_label": pay.payment_label,
                        "payment_reference_raw": (
                            pay.payment_reference.raw if pay.payment_reference else None
                        ),
                        "payment_reference_canonical": (
                            pay.payment_reference.canonical if pay.payment_reference else None
                        ),
                        "payment_date_raw": pay.payment_date.raw if pay.payment_date else None,
                        "payment_date_iso": (
                            pay.payment_date.iso_date.isoformat()
                            if pay.payment_date and pay.payment_date.iso_date
                            else None
                        ),
                        "amount": str(pay.amount.value) if pay.amount else None,
                        "currency_raw": pay.currency.raw if pay.currency else None,
                        "currency_iso": pay.currency.iso_code if pay.currency else None,
                        "stated_status": pay.stated_status,
                        "evidence_source": pay.evidence_source.value,
                        "confirmation_class": pay.confirmation_class.value,
                        "is_bank_confirmed": pay.is_bank_confirmed,
                        "confirmation_note": pay.confirmation_note,
                    },
                    provenance=[pay.provenance],
                )
                ev_buckets["payments"].append(ev_id)

            # Provisional holds vs approved deductions
            for idx, hold in enumerate(doc.holds):
                is_approved = hold.agreement_status == HoldAgreementStatus.APPROVED_DEDUCTION
                kind = (
                    EvidenceNodeKind.APPROVED_DEDUCTION
                    if is_approved
                    else EvidenceNodeKind.PROVISIONAL_HOLD
                )
                amt_display = str(hold.amount.value) if hold.amount else "unspecified amount"
                cur_display = (
                    hold.currency.iso_code or hold.currency.raw if hold.currency else ""
                )
                ev_id = add_evidence(
                    suffix=f"hold:{idx}",
                    kind=kind,
                    evidence_origin=EvidenceOrigin.DIRECT_PRIMARY,
                    is_independent_primary_evidence=True,
                    label=(
                        f"Hold/deduction {cur_display} {amt_display} [{hold.agreement_status.value}]"
                    ).strip(),
                    epistemic_status=hold.agreement_status.value,
                    attributes={
                        "amount": str(hold.amount.value) if hold.amount else None,
                        "currency_raw": hold.currency.raw if hold.currency else None,
                        "currency_iso": hold.currency.iso_code if hold.currency else None,
                        "reason": hold.reason,
                        "agreement_status": hold.agreement_status.value,
                        "is_provisional": hold.is_provisional,
                        "is_agreed_deduction": hold.is_agreed_deduction,
                        "missing_supporting_documents": list(hold.missing_supporting_documents),
                    },
                    provenance=[hold.provenance],
                )
                ev_buckets["holds"].append(ev_id)

            # Correspondence statement
            if doc.communication is not None:
                comm = doc.communication
                comm_prov = [
                    comm.sent_date.provenance
                    if comm.sent_date is not None
                    else _doc_provenance(doc, field_path="communication")
                ]
                add_evidence(
                    suffix="communication",
                    kind=EvidenceNodeKind.CORRESPONDENCE_STATEMENT,
                    evidence_origin=EvidenceOrigin.DIRECT_PRIMARY,
                    is_independent_primary_evidence=True,
                    label=comm.subject or f"Correspondence ({comm.direction.value})",
                    epistemic_status="correspondence",
                    attributes={
                        "direction": comm.direction.value,
                        "sender_email": comm.sender_email_raw,
                        "recipient_email": comm.recipient_email_raw,
                        "sent_date_raw": comm.sent_date.raw if comm.sent_date else None,
                        "sent_date_iso": (
                            comm.sent_date.iso_date.isoformat()
                            if comm.sent_date and comm.sent_date.iso_date
                            else None
                        ),
                        "subject": comm.subject,
                        "stated_facts": list(comm.stated_facts),
                    },
                    provenance=comm_prov,
                )

            # Explicit document disclaimers
            for idx, disclaimer in enumerate(doc.document_disclaimers):
                if disclaimer.strip():
                    add_evidence(
                        suffix=f"disclaimer:{idx}",
                        kind=EvidenceNodeKind.DOCUMENT_DISCLAIMER,
                        evidence_origin=EvidenceOrigin.DIRECT_PRIMARY,
                        is_independent_primary_evidence=True,
                        label=disclaimer.strip(),
                        epistemic_status="disclaimer",
                        attributes={"text": disclaimer},
                        provenance=[
                            _doc_provenance(
                                doc,
                                field_path=f"document_metadata.document_disclaimers[{idx}]",
                                source_text=disclaimer,
                            )
                        ],
                    )

        # ------------------------------------------------------------------
        # 4. Contradiction, Conflict & Uncertainty Nodes (Never Auto-Resolved)
        # ------------------------------------------------------------------
        seen_conflict_ids: set[str] = set()
        for conflict in matching.conflicts:
            if conflict.conflict_id in seen_conflict_ids:
                continue
            seen_conflict_ids.add(conflict.conflict_id)

            shared_txns = {
                doc_to_txn_id[d_id] for d_id in conflict.document_ids if d_id in doc_to_txn_id
            }
            txn_scope = next(iter(shared_txns)) if len(shared_txns) == 1 else None
            add_uncertainty_node(
                node_kind="conflict",
                category=conflict.conflict_type.value,
                description=conflict.description,
                related_document_ids=conflict.document_ids,
                transaction_id=txn_scope,
                provenance=conflict.provenance,
            )

            if (
                conflict.conflict_type
                in (
                    ConflictType.PARTY_MISMATCH_ON_SHARED_REFERENCE,
                    ConflictType.CONFLICTING_CROSS_REFERENCES,
                )
                and len(conflict.document_ids) >= 2
            ):
                anchor_doc = conflict.document_ids[0]
                for other_doc in conflict.document_ids[1:]:
                    if anchor_doc in doc_by_id and other_doc in doc_by_id:
                        add_candidate_edge(
                            edge_type=CandidateEdgeType.CONFLICTING_REFERENCE_LINK,
                            source_node_id=_doc_node_id(anchor_doc),
                            target_node_id=_doc_node_id(other_doc),
                            status="conflicting_unconfirmed",
                            confidence=MatchConfidence.CONFLICTING,
                            reason=conflict.description,
                            supporting_signals=[
                                f"shared_reference_blocked_by_conflict: {conflict.conflict_type.value}"
                            ],
                            provenance=conflict.provenance,
                            undirected=True,
                        )

        # Group-level observations (from matched transaction groups)
        for group in matching.transaction_groups:
            for obs in group.observations:
                kind = (
                    "contradiction"
                    if obs.observation_type in CONTRADICTION_OBSERVATION_TYPES
                    else "uncertainty"
                )
                dedup_single = obs.document_ids[0] if len(obs.document_ids) == 1 else None
                add_uncertainty_node(
                    node_kind=kind,
                    category=obs.observation_type.value,
                    description=obs.description,
                    related_document_ids=obs.document_ids,
                    transaction_id=group.transaction_id,
                    provenance=obs.provenance,
                    dedup_doc_id=dedup_single,
                )

        # Document-level contradictions & uncertainties
        for doc in matching.normalized_documents:
            d_id = doc.document_id
            txn_id = doc_to_txn_id.get(d_id)
            ev_buckets = doc_evidence_index[d_id]

            # Physical dispatched vs physically received discrepancy ONLY on primary delivery documents
            if (
                doc.document_type in PRIMARY_DELIVERY_DOCUMENT_TYPES
                and doc.delivery is not None
                and doc.delivery.dispatched_quantity is not None
                and doc.delivery.physically_received_quantity is not None
                and doc.delivery.dispatched_quantity.value
                != doc.delivery.physically_received_quantity.value
            ):
                disp_val = _format_decimal(doc.delivery.dispatched_quantity.value)
                rec_val = _format_decimal(doc.delivery.physically_received_quantity.value)
                add_uncertainty_node(
                    node_kind="contradiction",
                    category="dispatched_vs_received_discrepancy",
                    description=(
                        f"Document {d_id} records {disp_val} units dispatched versus "
                        f"{rec_val} units physically received by warehouse; discrepancy "
                        "is preserved without automatic resolution."
                    ),
                    related_document_ids=[d_id],
                    related_evidence_node_ids=[*ev_buckets["dispatch"], *ev_buckets["receipt"]],
                    transaction_id=txn_id,
                    stated_value=f"{disp_val} dispatched vs {rec_val} received",
                    provenance=[
                        doc.delivery.dispatched_quantity.provenance,
                        doc.delivery.physically_received_quantity.provenance,
                    ],
                    dedup_doc_id=d_id,
                )

            # Preserved extracted uncertainties
            for note in doc.uncertainties:
                kind = (
                    "contradiction"
                    if note.category == UncertaintyCategory.CONTRADICTORY_FIGURE
                    else "uncertainty"
                )
                linked_ev_ids: list[str] = []
                if note.category == UncertaintyCategory.UNCONFIRMED_PAYMENT:
                    linked_ev_ids = list(ev_buckets["payments"])
                elif note.category == UncertaintyCategory.PROVISIONAL_HOLD:
                    linked_ev_ids = list(ev_buckets["holds"])
                elif note.category in (
                    UncertaintyCategory.HANDWRITTEN_ANNOTATION,
                    UncertaintyCategory.DAMAGED_GOODS,
                    UncertaintyCategory.RECEIPT_SCOPE_DISCLAIMER,
                    UncertaintyCategory.CONTRADICTORY_FIGURE,
                ):
                    linked_ev_ids = list(
                        ev_buckets["receipt"] or ev_buckets["reported_delivery"]
                    )
                elif note.category == UncertaintyCategory.PENDING_COUNT:
                    linked_ev_ids = list(ev_buckets["lots"])

                add_uncertainty_node(
                    node_kind=kind,
                    category=note.category.value,
                    description=note.description,
                    related_document_ids=[d_id],
                    related_evidence_node_ids=linked_ev_ids,
                    transaction_id=txn_id,
                    stated_value=note.stated_value,
                    is_signed=note.is_signed,
                    is_dated=note.is_dated,
                    is_binding=note.is_binding,
                    provenance=[note.provenance],
                    dedup_doc_id=d_id,
                )

            # Ensure unconfirmed payer advice & provisional holds are always flagged
            has_unconfirmed_pay_node = any(
                k[0] == d_id and k[1] == UncertaintyCategory.UNCONFIRMED_PAYMENT.value
                for k in seen_doc_uncertainty_keys
            )
            unconfirmed_pays = [
                p
                for p in doc.payments
                if p.confirmation_class != PaymentConfirmationClass.BANK_CONFIRMED_SETTLEMENT
            ]
            if unconfirmed_pays and not has_unconfirmed_pay_node:
                add_uncertainty_node(
                    node_kind="uncertainty",
                    category=UncertaintyCategory.UNCONFIRMED_PAYMENT.value,
                    description=(
                        f"Document {d_id} contains {len(unconfirmed_pays)} unconfirmed payer-side "
                        "payment advice record(s) without supplier bank settlement confirmation."
                    ),
                    related_document_ids=[d_id],
                    related_evidence_node_ids=ev_buckets["payments"],
                    transaction_id=txn_id,
                    is_binding=False,
                    provenance=[p.provenance for p in unconfirmed_pays],
                    dedup_doc_id=d_id,
                )

            has_provisional_hold_node = any(
                k[0] == d_id and k[1] == UncertaintyCategory.PROVISIONAL_HOLD.value
                for k in seen_doc_uncertainty_keys
            )
            provisional_holds = [
                h
                for h in doc.holds
                if h.agreement_status == HoldAgreementStatus.PROVISIONAL_UNAGREED
            ]
            if provisional_holds and not has_provisional_hold_node:
                for hold in provisional_holds:
                    add_uncertainty_node(
                        node_kind="uncertainty",
                        category=UncertaintyCategory.PROVISIONAL_HOLD.value,
                        description=(
                            f"Document {d_id} reports a provisional hold (not an agreed deduction): "
                            f"{hold.reason or 'unspecified reason'}."
                        ),
                        related_document_ids=[d_id],
                        related_evidence_node_ids=ev_buckets["holds"],
                        transaction_id=txn_id,
                        stated_value=_format_decimal(hold.amount.value) if hold.amount else None,
                        is_binding=False,
                        provenance=[hold.provenance],
                        dedup_doc_id=d_id,
                    )

        # ------------------------------------------------------------------
        # 5. Missing Evidence Requirements (STRICTLY truly not_supplied evidence!)
        # ------------------------------------------------------------------
        for group in matching.transaction_groups:
            t_node_id = _txn_node_id(group.transaction_id)
            fallback_prov = [_doc_provenance(doc_by_id[d_id]) for d_id in group.document_ids]
            for item in group.missing_evidence:
                norm_cat = _normalize_category_key(item.category)
                available_unmatched = [
                    d for d in unmatched_docs if _doc_satisfies_category(d, norm_cat)
                ]
                if available_unmatched:
                    # Evidence IS present in input, just unlinked — DO NOT mark as missing!
                    add_available_unlinked_item(
                        category=norm_cat,
                        transaction_id=group.transaction_id,
                        available_docs=available_unmatched,
                    )
                    continue

                req_description = item.description
                req_prov = item.referenced_by or fallback_prov
                if norm_cat == "valid_tax_invoice":
                    confirmed_invoices = [
                        doc_by_id[d_id]
                        for d_id in group.document_ids
                        if _doc_satisfies_category(doc_by_id[d_id], "invoice")
                    ]
                    if confirmed_invoices:
                        disclaimer_provs = [
                            _doc_provenance(
                                d,
                                field_path=f"document_metadata.document_disclaimers[{idx}]",
                                source_text=disc,
                            )
                            for d in confirmed_invoices
                            for idx, disc in enumerate(d.document_disclaimers)
                            if "not a valid tax invoice" in disc.lower()
                        ]
                        req_description = (
                            f"Invoice document(s) {[d.document_id for d in confirmed_invoices]} "
                            f"are supplied and linked to {group.transaction_id}, but explicitly "
                            "state they are not valid tax invoices; the valid tax invoice "
                            "requirement is not satisfied."
                        )
                        if disclaimer_provs:
                            req_prov = disclaimer_provs

                add_missing_requirement(
                    category=norm_cat,
                    description=req_description,
                    scope="transaction",
                    target_node_id=t_node_id,
                    transaction_id=group.transaction_id,
                    related_document_ids=list(group.document_ids),
                    provenance=req_prov,
                )

        # Document-scoped missing evidence requirements for unmatched documents
        for doc in matching.normalized_documents:
            d_id = doc.document_id
            if d_id in doc_to_txn_id:
                continue
            d_node_id = _doc_node_id(d_id)

            if doc.delivery is not None:
                for missing_label in doc.delivery.missing_supporting_documents:
                    if not missing_label.strip():
                        continue
                    norm_cat = _normalize_category_key(missing_label)
                    if any(
                        other.document_id != d_id and _doc_satisfies_category(other, norm_cat)
                        for other in unmatched_docs
                    ):
                        continue
                    add_missing_requirement(
                        category=norm_cat,
                        description=(
                            f"Document {d_id} explicitly notes missing supporting evidence: "
                            f"{missing_label}."
                        ),
                        scope="document",
                        target_node_id=d_node_id,
                        transaction_id=None,
                        related_document_ids=[d_id],
                        provenance=[
                            _doc_provenance(
                                doc,
                                field_path="delivery.missing_supporting_documents",
                                source_text=missing_label,
                            )
                        ],
                    )

            unconfirmed_pays = [
                p
                for p in doc.payments
                if p.confirmation_class != PaymentConfirmationClass.BANK_CONFIRMED_SETTLEMENT
            ]
            confirmed_pays = [
                p
                for p in doc.payments
                if p.confirmation_class == PaymentConfirmationClass.BANK_CONFIRMED_SETTLEMENT
            ]
            if unconfirmed_pays and not confirmed_pays:
                if not any(
                    other.document_id != d_id
                    and _doc_satisfies_category(other, "supplier_bank_confirmation")
                    for other in unmatched_docs
                ):
                    add_missing_requirement(
                        category="supplier_bank_confirmation",
                        description=(
                            f"Independent supplier bank credit confirmation is absent for payer-side "
                            f"payment advice record(s) in {d_id}."
                        ),
                        scope="document",
                        target_node_id=d_node_id,
                        transaction_id=None,
                        related_document_ids=[d_id],
                        provenance=[p.provenance for p in unconfirmed_pays],
                    )

            for hold in doc.holds:
                for missing_label in hold.missing_supporting_documents:
                    if not missing_label.strip():
                        continue
                    norm_cat = _normalize_category_key(missing_label)
                    if any(
                        other.document_id != d_id and _doc_satisfies_category(other, norm_cat)
                        for other in unmatched_docs
                    ):
                        continue
                    add_missing_requirement(
                        category=norm_cat,
                        description=(
                            f"Document {d_id} explicitly notes missing supporting evidence "
                            f"for provisional hold: {missing_label}."
                        ),
                        scope="document",
                        target_node_id=d_node_id,
                        transaction_id=None,
                        related_document_ids=[d_id],
                        provenance=[hold.provenance],
                    )

            for disclaimer in doc.document_disclaimers:
                if (
                    doc.document_type in (DocumentType.SUPPLIER_INVOICE, DocumentType.TAX_INVOICE)
                    and "not a valid tax invoice" in disclaimer.lower()
                ):
                    if not any(
                        other.document_id != d_id
                        and _doc_satisfies_category(other, "valid_tax_invoice")
                        for other in unmatched_docs
                    ):
                        add_missing_requirement(
                            category="valid_tax_invoice",
                            description=f"Document {d_id} explicitly states it is not a valid tax invoice.",
                            scope="document",
                            target_node_id=d_node_id,
                            transaction_id=None,
                            related_document_ids=[d_id],
                            provenance=[
                                _doc_provenance(
                                    doc,
                                    field_path="document_metadata.document_disclaimers",
                                    source_text=disclaimer,
                                )
                            ],
                        )

        # ------------------------------------------------------------------
        # 6. Candidate Edges (Strictly Separated, Rich Signals, Unconfirmed)
        # ------------------------------------------------------------------
        for amb in matching.ambiguous_matches:
            if amb.document_id not in doc_by_id:
                continue
            src_doc = doc_by_id[amb.document_id]
            src_doc_node = _doc_node_id(amb.document_id)

            for cand_group_id in amb.candidate_group_ids:
                if cand_group_id not in txn_by_id:
                    continue
                target_group = txn_by_id[cand_group_id]
                target_docs = [doc_by_id[d_id] for d_id in target_group.document_ids]
                signals, reason = _build_candidate_signals_and_reason(
                    source_doc=src_doc,
                    target_docs=target_docs,
                    match_rule=amb.match_rule,
                    fallback_reason=amb.reason,
                    target_label=cand_group_id,
                )
                add_candidate_edge(
                    edge_type=CandidateEdgeType.CANDIDATE_TRANSACTION_MEMBERSHIP,
                    source_node_id=src_doc_node,
                    target_node_id=_txn_node_id(cand_group_id),
                    status="candidate_unconfirmed",
                    match_rule=amb.match_rule,
                    confidence=amb.confidence,
                    reason=reason,
                    supporting_signals=signals,
                    provenance=amb.provenance,
                    undirected=False,
                )

            for cand_doc_id in amb.candidate_document_ids:
                if cand_doc_id not in doc_by_id:
                    continue
                target_doc = doc_by_id[cand_doc_id]
                signals, reason = _build_candidate_signals_and_reason(
                    source_doc=src_doc,
                    target_docs=[target_doc],
                    match_rule=amb.match_rule,
                    fallback_reason=amb.reason,
                    target_label=cand_doc_id,
                )
                add_candidate_edge(
                    edge_type=CandidateEdgeType.CANDIDATE_DOCUMENT_LINK,
                    source_node_id=src_doc_node,
                    target_node_id=_doc_node_id(cand_doc_id),
                    status="candidate_unconfirmed",
                    match_rule=amb.match_rule,
                    confidence=amb.confidence,
                    reason=reason,
                    supporting_signals=signals,
                    provenance=amb.provenance,
                    undirected=True,
                )

        direct_count = sum(
            1 for n in evidence_nodes if n.evidence_origin == EvidenceOrigin.DIRECT_PRIMARY
        )
        reported_count = sum(
            1 for n in evidence_nodes if n.evidence_origin == EvidenceOrigin.REPORTED_SECONDARY
        )

        summary = EvidenceGraphSummary(
            transaction_count=len(transaction_nodes),
            document_count=len(document_nodes),
            matched_document_count=len(document_nodes) - len(unmatched_document_node_ids),
            unmatched_document_count=len(unmatched_document_node_ids),
            evidence_node_count=len(evidence_nodes),
            direct_evidence_node_count=direct_count,
            reported_secondary_evidence_node_count=reported_count,
            contradiction_and_uncertainty_count=len(contradiction_and_uncertainty_nodes),
            missing_evidence_requirement_count=len(missing_evidence_requirements),
            available_unlinked_evidence_count=len(available_unlinked_evidence),
            confirmed_edge_count=len(confirmed_edges),
            candidate_edge_count=len(candidate_edges),
        )

        return TransactionEvidenceGraph(
            schema_version="1.0",
            input_bundle_count=matching.input_bundle_count,
            input_document_count=matching.input_document_count,
            summary=summary,
            transaction_nodes=transaction_nodes,
            document_nodes=document_nodes,
            unmatched_document_node_ids=unmatched_document_node_ids,
            evidence_nodes=evidence_nodes,
            contradiction_and_uncertainty_nodes=contradiction_and_uncertainty_nodes,
            missing_evidence_requirements=missing_evidence_requirements,
            available_unlinked_evidence=available_unlinked_evidence,
            confirmed_edges=confirmed_edges,
            candidate_edges=candidate_edges,
            warnings=list(matching.warnings),
        )
