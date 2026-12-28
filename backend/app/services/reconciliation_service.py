"""Deterministic Evidence-Based Reconciliation Engine v1.0 (zero LLM calls, zero DB writes).

Consumes a ``TransactionEvidenceGraph`` and produces traceable commercial, delivery,
payment, and hold comparisons, factual discrepancies, and unresolved questions without
computing a final payable amount, balance due, or legal/accounting verdict.

Strict isolation guarantee:
- Unmatched documents remain inside ``unresolved_evidence`` and are NEVER folded into
  confirmed transaction-level calculations or conclusions.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal

from app.models.documents import DocumentType
from app.models.evidence_graph import (
    AvailableUnlinkedEvidence,
    CandidateEdge,
    CandidateEdgeType,
    ContradictionOrUncertaintyNode,
    DocumentNode,
    EvidenceAvailabilityStatus,
    EvidenceNode,
    EvidenceNodeKind,
    EvidenceOrigin,
    MissingEvidenceRequirement,
    TransactionEvidenceGraph,
    TransactionNode,
)
from app.models.matching import (
    HoldAgreementStatus,
    PaymentConfirmationClass,
    ProvenanceRef,
)
from app.models.reconciliation import (
    CommercialComparison,
    CommercialDocumentTotal,
    CommercialLineItemEvidence,
    DeliveryComparison,
    DeliveryEvidenceRecord,
    DiscrepancyCategory,
    DuplicateUtrOccurrence,
    EvidenceConfidenceLevel,
    GlobalDuplicateUtrFinding,
    HoldOrDeductionItem,
    HoldsAndDeductionsSummary,
    InvoiceEvidenceAssessment,
    InvoiceTaxValidityStatus,
    LineItemComparison,
    LineItemMatchBasis,
    LotEvidenceRecord,
    PaymentEvidenceItem,
    PaymentEvidenceSummary,
    ReconciliationDiscrepancy,
    ReconciliationReport,
    ReconciliationStatus,
    ReconciliationSummary,
    ReportedSecondaryEvidenceItem,
    TransactionReconciliationCase,
    UnmatchedDocumentRelevance,
    UnresolvedEvidenceSection,
    UnresolvedQuestion,
    UnverifiedQuantityEvidence,
)
from app.services.normalisation_service import NormalisationError, to_safe_decimal

SUPPORTED_EVIDENCE_GRAPH_SCHEMA_VERSION = "1.0"

PRIMARY_DELIVERY_TYPES = {
    DocumentType.DELIVERY_CHALLAN,
    DocumentType.WAREHOUSE_RECEIPT,
    DocumentType.DELIVERY_CHALLAN_AND_WAREHOUSE_RECEIPT,
}


class ReconciliationError(ValueError):
    """Raised when a TransactionEvidenceGraph fails structural validation for reconciliation."""


def _parse_optional_decimal(raw_val: object) -> Decimal | None:
    if raw_val is None:
        return None
    if isinstance(raw_val, bool):
        return None
    try:
        return to_safe_decimal(raw_val)  # type: ignore[arg-type]
    except NormalisationError:
        return None


def _format_decimal(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _canonical_description_key(description: str | None) -> str:
    if not description:
        return ""
    return re.sub(r"\s+", " ", description.strip()).lower()


def _sum_compatible_quantities(
    items: Sequence[tuple[Decimal | None, str | None]],
) -> tuple[Decimal | None, str | None]:
    """Sum Decimal quantities ONLY if all items have values and share one compatible unit."""
    if not items:
        return None, None
    total = Decimal("0")
    units_seen: set[str] = set()
    for qty, unit in items:
        if qty is None:
            return None, None
        total += qty
        if unit:
            units_seen.add(unit)
    if len(units_seen) > 1:
        return None, None
    return total, (next(iter(units_seen)) if units_seen else None)


def _str_attr(attrs: dict, key: str) -> str | None:
    val = attrs.get(key)
    return val if isinstance(val, str) else None


def _bool_attr(attrs: dict, key: str) -> bool | None:
    val = attrs.get(key)
    return val if isinstance(val, bool) else None


def _str_list_attr(attrs: dict, key: str) -> list[str]:
    val = attrs.get(key)
    if isinstance(val, list):
        return [str(v) for v in val if isinstance(v, str)]
    return []


class EvidenceReconciliationEngine:
    """Deterministic reconciliation engine operating strictly on TransactionEvidenceGraph."""

    def reconcile(self, graph: TransactionEvidenceGraph) -> ReconciliationReport:
        """Validate ``graph`` and produce a traceable, non-adjudicative ReconciliationReport."""
        if graph.schema_version != SUPPORTED_EVIDENCE_GRAPH_SCHEMA_VERSION:
            raise ReconciliationError(
                f"Unsupported evidence graph schema_version '{graph.schema_version}'. "
                f"Expected '{SUPPORTED_EVIDENCE_GRAPH_SCHEMA_VERSION}'."
            )

        doc_by_id: dict[str, DocumentNode] = {}
        for doc_node in graph.document_nodes:
            if doc_node.document_id in doc_by_id:
                raise ReconciliationError(
                    f"Duplicate document_id '{doc_node.document_id}' in TransactionEvidenceGraph."
                )
            doc_by_id[doc_node.document_id] = doc_node

        for txn_node in graph.transaction_nodes:
            for d_id in txn_node.confirmed_document_ids:
                if d_id not in doc_by_id:
                    raise ReconciliationError(
                        f"Transaction '{txn_node.transaction_id}' references unknown document_id '{d_id}'."
                    )
                if doc_by_id[d_id].match_status != "matched":
                    raise ReconciliationError(
                        f"Unmatched document '{d_id}' cannot be inside confirmed transaction '{txn_node.transaction_id}'."
                    )

        # Index graph collections by document_id / target_node_id
        evidence_by_doc: dict[str, list[EvidenceNode]] = defaultdict(list)
        for ev in graph.evidence_nodes:
            evidence_by_doc[ev.document_id].append(ev)

        uncertainties_by_doc: dict[str, list[ContradictionOrUncertaintyNode]] = defaultdict(list)
        conflicts_all: list[ContradictionOrUncertaintyNode] = []
        for unc in graph.contradiction_and_uncertainty_nodes:
            for d_id in unc.related_document_ids:
                uncertainties_by_doc[d_id].append(unc)
            if unc.node_kind == "conflict":
                conflicts_all.append(unc)

        missing_by_target: dict[str, list[MissingEvidenceRequirement]] = defaultdict(list)
        for req in graph.missing_evidence_requirements:
            missing_by_target[req.target_node_id].append(req)

        unlinked_by_txn: dict[str, list[AvailableUnlinkedEvidence]] = defaultdict(list)
        for item in graph.available_unlinked_evidence:
            unlinked_by_txn[item.transaction_id].append(item)

        cand_txn_edges_by_doc_node: dict[str, list[CandidateEdge]] = defaultdict(list)
        for edge in graph.candidate_edges:
            if edge.edge_type == CandidateEdgeType.CANDIDATE_TRANSACTION_MEMBERSHIP:
                cand_txn_edges_by_doc_node[edge.source_node_id].append(edge)

        discrepancy_counter = 0
        question_counter = 0
        comparison_counter = 0

        def next_discrepancy_id() -> str:
            nonlocal discrepancy_counter
            discrepancy_counter += 1
            return f"disc:{discrepancy_counter}"

        def next_question_id() -> str:
            nonlocal question_counter
            question_counter += 1
            return f"q:{question_counter}"

        def next_comparison_id() -> str:
            nonlocal comparison_counter
            comparison_counter += 1
            return f"linecmp:{comparison_counter}"

        unmatched_doc_nodes = [
            doc for doc in graph.document_nodes if doc.match_status == "unmatched"
        ]
        global_utr_registry: dict[tuple[str, str], list[DuplicateUtrOccurrence]] = defaultdict(list)

        # ------------------------------------------------------------------
        # 1. Reconcile Each Confirmed Transaction Case (Strictly Confirmed Docs)
        # ------------------------------------------------------------------
        transaction_cases: list[TransactionReconciliationCase] = []
        for txn_node in graph.transaction_nodes:
            case = self._reconcile_transaction_case(
                txn_node=txn_node,
                doc_by_id=doc_by_id,
                unmatched_doc_nodes=unmatched_doc_nodes,
                evidence_by_doc=evidence_by_doc,
                uncertainties_by_doc=uncertainties_by_doc,
                missing_reqs=missing_by_target.get(txn_node.node_id, []),
                unlinked_items=unlinked_by_txn.get(txn_node.transaction_id, []),
                conflicts=conflicts_all,
                global_utr_registry=global_utr_registry,
                next_discrepancy_id=next_discrepancy_id,
                next_question_id=next_question_id,
                next_comparison_id=next_comparison_id,
            )
            transaction_cases.append(case)

        # ------------------------------------------------------------------
        # 2. Build Separate Unresolved Evidence Section (Unmatched Docs ONLY)
        # ------------------------------------------------------------------
        unresolved_evidence = self._build_unresolved_evidence_section(
            unmatched_doc_nodes=unmatched_doc_nodes,
            evidence_by_doc=evidence_by_doc,
            uncertainties_by_doc=uncertainties_by_doc,
            missing_by_target=missing_by_target,
            cand_txn_edges_by_doc_node=cand_txn_edges_by_doc_node,
            conflicts=conflicts_all,
            global_utr_registry=global_utr_registry,
            next_discrepancy_id=next_discrepancy_id,
            next_question_id=next_question_id,
        )

        # ------------------------------------------------------------------
        # 3. Build Global Duplicate UTR Findings Across Entire Request
        # ------------------------------------------------------------------
        global_duplicate_utrs: list[GlobalDuplicateUtrFinding] = []
        finding_counter = 0
        for (bucket_name, utr_canonical), occurrences in global_utr_registry.items():
            if len(occurrences) < 2:
                continue
            finding_counter += 1
            primary = occurrences[0]
            duplicates = occurrences[1:]
            doc_ids = {o.document_id for o in occurrences}
            txn_ids = {o.transaction_id for o in occurrences if o.transaction_id is not None}
            bundle_ids = {o.bundle_id for o in occurrences}
            match_states = {o.match_status for o in occurrences}

            spans_docs = len(doc_ids) > 1
            spans_txns = len(txn_ids) > 1
            spans_bundles = len(bundle_ids) > 1
            spans_match_states = len(match_states) > 1

            scope_notes: list[str] = []
            if spans_txns:
                scope_notes.append(f"multiple transactions ({sorted(txn_ids)})")
            if spans_match_states:
                scope_notes.append("both matched and unmatched evidence")
            if spans_bundles:
                scope_notes.append(f"multiple bundles ({sorted(bundle_ids)})")
            if spans_docs:
                scope_notes.append(f"multiple documents ({sorted(doc_ids)})")
            scope_detail = ", ".join(scope_notes) if scope_notes else f"document {primary.document_id}"

            global_duplicate_utrs.append(
                GlobalDuplicateUtrFinding(
                    finding_id=f"dup_utr:{finding_counter}",
                    utr_canonical=utr_canonical,
                    confirmation_bucket=bucket_name,  # type: ignore[arg-type]
                    occurrence_count=len(occurrences),
                    primary_occurrence=primary,
                    duplicate_occurrences=duplicates,
                    spans_multiple_documents=spans_docs,
                    spans_multiple_transactions=spans_txns,
                    spans_multiple_bundles=spans_bundles,
                    spans_matched_and_unmatched=spans_match_states,
                    description=(
                        f"UTR '{utr_canonical}' ({bucket_name}) appears {len(occurrences)} times "
                        f"across {scope_detail}. Retained primary occurrence "
                        f"{primary.evidence_node_id} on {primary.document_id} and suppressed "
                        f"{len(duplicates)} duplicate occurrence(s) to prevent double-counting."
                    ),
                    provenance=[p for o in occurrences for p in o.provenance],
                )
            )

        # ------------------------------------------------------------------
        # 4. Structural Summary Counts (Zero Payable/Balance Math)
        # ------------------------------------------------------------------
        total_txn_discrepancies = sum(len(c.discrepancies) for c in transaction_cases)
        total_questions = sum(len(c.unresolved_questions) for c in transaction_cases) + len(
            unresolved_evidence.unresolved_questions
        )
        total_confirmed_bank = sum(
            len(c.payment_evidence.confirmed_bank_settlements) for c in transaction_cases
        ) + len(unresolved_evidence.payment_evidence.confirmed_bank_settlements)
        total_unconfirmed_advice = sum(
            len(c.payment_evidence.unconfirmed_payment_advices) for c in transaction_cases
        ) + len(unresolved_evidence.payment_evidence.unconfirmed_payment_advices)
        total_duplicate_utrs = sum(
            len(c.payment_evidence.duplicate_utr_entries) for c in transaction_cases
        ) + len(unresolved_evidence.payment_evidence.duplicate_utr_entries)
        total_provisional_holds = sum(
            len(c.holds_and_deductions.provisional_holds) for c in transaction_cases
        ) + len(unresolved_evidence.holds_and_deductions.provisional_holds)
        total_approved_deductions = sum(
            len(c.holds_and_deductions.approved_deductions) for c in transaction_cases
        ) + len(unresolved_evidence.holds_and_deductions.approved_deductions)

        summary = ReconciliationSummary(
            transaction_case_count=len(transaction_cases),
            confirmed_document_count=len(graph.document_nodes) - len(unmatched_doc_nodes),
            unmatched_document_count=len(unmatched_doc_nodes),
            transaction_discrepancy_count=total_txn_discrepancies,
            unresolved_evidence_discrepancy_count=len(unresolved_evidence.discrepancies),
            unresolved_question_count=total_questions,
            missing_evidence_requirement_count=len(graph.missing_evidence_requirements),
            available_unlinked_evidence_count=len(graph.available_unlinked_evidence),
            confirmed_bank_settlement_count=total_confirmed_bank,
            unconfirmed_payment_advice_count=total_unconfirmed_advice,
            duplicate_utr_count=total_duplicate_utrs,
            provisional_hold_count=total_provisional_holds,
            approved_deduction_count=total_approved_deductions,
        )

        return ReconciliationReport(
            schema_version="1.0",
            input_bundle_count=graph.input_bundle_count,
            input_document_count=graph.input_document_count,
            summary=summary,
            transaction_cases=transaction_cases,
            unresolved_evidence=unresolved_evidence,
            global_duplicate_utrs=global_duplicate_utrs,
            all_missing_evidence_requirements=list(graph.missing_evidence_requirements),
            warnings=list(graph.warnings),
        )

    # ------------------------------------------------------------------
    # Transaction Case Builder (Strictly Confirmed Members)
    # ------------------------------------------------------------------

    def _reconcile_transaction_case(
        self,
        *,
        txn_node: TransactionNode,
        doc_by_id: dict[str, DocumentNode],
        unmatched_doc_nodes: list[DocumentNode],
        evidence_by_doc: dict[str, list[EvidenceNode]],
        uncertainties_by_doc: dict[str, list[ContradictionOrUncertaintyNode]],
        missing_reqs: list[MissingEvidenceRequirement],
        unlinked_items: list[AvailableUnlinkedEvidence],
        conflicts: list[ContradictionOrUncertaintyNode],
        global_utr_registry: dict[tuple[str, str], list[DuplicateUtrOccurrence]],
        next_discrepancy_id,
        next_question_id,
        next_comparison_id,
    ) -> TransactionReconciliationCase:
        txn_id = txn_node.transaction_id
        confirmed_docs = [doc_by_id[d_id] for d_id in txn_node.confirmed_document_ids]
        confirmed_set = set(txn_node.confirmed_document_ids)

        case_discrepancies: list[ReconciliationDiscrepancy] = []
        case_questions: list[UnresolvedQuestion] = []

        # A. Commercial Comparison (PO vs Invoice)
        commercial = self._build_commercial_comparison(
            txn_id=txn_id,
            confirmed_docs=confirmed_docs,
            unmatched_doc_nodes=unmatched_doc_nodes,
            evidence_by_doc=evidence_by_doc,
            uncertainties_by_doc=uncertainties_by_doc,
            next_discrepancy_id=next_discrepancy_id,
            next_question_id=next_question_id,
            next_comparison_id=next_comparison_id,
            questions_out=case_questions,
        )
        case_discrepancies.extend(commercial.discrepancies)

        # B. Confirmed Delivery Comparison (ONLY explicitly linked primary delivery docs)
        confirmed_delivery_docs = [
            d for d in confirmed_docs if d.document_type in PRIMARY_DELIVERY_TYPES
        ]
        delivery_records: list[DeliveryEvidenceRecord] = []
        delivery_discrepancies: list[ReconciliationDiscrepancy] = []
        for dlv_doc in confirmed_delivery_docs:
            record, recs_disc, recs_q = self._build_delivery_record(
                doc=dlv_doc,
                evidence_nodes=evidence_by_doc.get(dlv_doc.document_id, []),
                uncertainties=uncertainties_by_doc.get(dlv_doc.document_id, []),
                scope="transaction",
                transaction_id=txn_id,
                next_discrepancy_id=next_discrepancy_id,
                next_question_id=next_question_id,
            )
            delivery_records.append(record)
            delivery_discrepancies.extend(recs_disc)
            case_questions.extend(recs_q)

        disp_total, _ = _sum_compatible_quantities(
            [(r.dispatched_quantity, None) for r in delivery_records if r.dispatched_quantity is not None]
        )
        rec_total, _ = _sum_compatible_quantities(
            [
                (r.physically_received_quantity, None)
                for r in delivery_records
                if r.physically_received_quantity is not None
            ]
        )
        dmg_total, _ = _sum_compatible_quantities(
            [(r.damaged_quantity, None) for r in delivery_records if r.damaged_quantity is not None]
        )

        # Ordered vs confirmed Dispatched / Received comparisons (only when delivery is confirmed linked)
        if commercial.ordered_quantity_total is not None and disp_total is not None:
            if commercial.ordered_quantity_total != disp_total:
                delta = disp_total - commercial.ordered_quantity_total
                disc = ReconciliationDiscrepancy(
                    discrepancy_id=next_discrepancy_id(),
                    category=DiscrepancyCategory.ORDERED_VS_DISPATCHED_MISMATCH,
                    scope="transaction",
                    transaction_id=txn_id,
                    document_ids=[
                        *commercial.purchase_order_document_ids,
                        *[r.document_id for r in delivery_records],
                    ],
                    description=(
                        f"Ordered quantity ({_format_decimal(commercial.ordered_quantity_total)}) "
                        f"differs from confirmed dispatched quantity ({_format_decimal(disp_total)})."
                    ),
                    expected_or_primary_value=_format_decimal(commercial.ordered_quantity_total),
                    observed_or_comparing_value=_format_decimal(disp_total),
                    delta_value=_format_decimal(delta),
                    confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                    epistemic_status="observed_quantity_difference",
                    provenance=[
                        *commercial.provenance,
                        *[p for r in delivery_records for p in r.provenance],
                    ],
                )
                delivery_discrepancies.append(disc)

        if commercial.ordered_quantity_total is not None and rec_total is not None:
            if commercial.ordered_quantity_total != rec_total:
                delta = rec_total - commercial.ordered_quantity_total
                disc = ReconciliationDiscrepancy(
                    discrepancy_id=next_discrepancy_id(),
                    category=DiscrepancyCategory.ORDERED_VS_RECEIVED_MISMATCH,
                    scope="transaction",
                    transaction_id=txn_id,
                    document_ids=[
                        *commercial.purchase_order_document_ids,
                        *[r.document_id for r in delivery_records],
                    ],
                    description=(
                        f"Ordered quantity ({_format_decimal(commercial.ordered_quantity_total)}) "
                        f"differs from confirmed physically recorded received quantity "
                        f"({_format_decimal(rec_total)})."
                    ),
                    expected_or_primary_value=_format_decimal(commercial.ordered_quantity_total),
                    observed_or_comparing_value=_format_decimal(rec_total),
                    delta_value=_format_decimal(delta),
                    confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                    epistemic_status="observed_quantity_difference",
                    provenance=[
                        *commercial.provenance,
                        *[p for r in delivery_records for p in r.provenance],
                    ],
                )
                delivery_discrepancies.append(disc)

        delivery_comparison = DeliveryComparison(
            confirmed_delivery_records=delivery_records,
            dispatched_quantity_total=disp_total,
            physically_received_quantity_total=rec_total,
            damaged_quantity_total=dmg_total,
            quality_acceptance_evidenced=any(
                r.quality_acceptance_status == "evidenced" for r in delivery_records
            ),
            final_quantity_acceptance_evidenced=any(
                r.final_quantity_acceptance_status == "evidenced" for r in delivery_records
            ),
            discrepancies=delivery_discrepancies,
        )
        case_discrepancies.extend(delivery_discrepancies)

        # C. Confirmed Payment Evidence (ONLY explicitly linked payment docs, with global duplicate UTR protection)
        payment_summary, pay_discs, pay_qs = self._build_payment_summary(
            docs=confirmed_docs,
            evidence_by_doc=evidence_by_doc,
            scope="transaction",
            transaction_id=txn_id,
            global_utr_registry=global_utr_registry,
            next_discrepancy_id=next_discrepancy_id,
            next_question_id=next_question_id,
        )
        case_discrepancies.extend(pay_discs)
        case_questions.extend(pay_qs)

        # D. Confirmed Holds & Deductions (ONLY explicitly linked hold docs)
        holds_summary, hold_qs = self._build_holds_summary(
            docs=confirmed_docs,
            evidence_by_doc=evidence_by_doc,
            scope="transaction",
            transaction_id=txn_id,
            next_question_id=next_question_id,
        )
        case_questions.extend(hold_qs)

        # Reported secondary evidence on confirmed docs
        reported_secondary = self._collect_reported_secondary_evidence(
            docs=confirmed_docs,
            evidence_by_doc=evidence_by_doc,
        )

        # Conflicts touching this confirmed transaction
        for conflict in conflicts:
            if any(d_id in confirmed_set for d_id in conflict.related_document_ids):
                case_discrepancies.append(
                    ReconciliationDiscrepancy(
                        discrepancy_id=next_discrepancy_id(),
                        category=DiscrepancyCategory.CONFLICTING_REFERENCE,
                        scope="transaction",
                        transaction_id=txn_id,
                        document_ids=list(conflict.related_document_ids),
                        description=conflict.description,
                        confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                        epistemic_status="conflicting_evidence",
                        provenance=list(conflict.provenance),
                    )
                )

        # E. Unresolved Questions for Available-but-Unlinked & Truly Missing Evidence
        for item in unlinked_items:
            case_questions.append(
                UnresolvedQuestion(
                    question_id=next_question_id(),
                    category=f"link_{item.category}",
                    priority="high",
                    scope="transaction",
                    transaction_id=txn_id,
                    related_document_ids=list(item.available_document_ids),
                    question=(
                        f"Should unmatched {item.category.replace('_', ' ')} document(s) "
                        f"{item.available_document_ids} be explicitly linked to {txn_id}?"
                    ),
                    reason=item.description,
                    required_evidence=[f"explicit_reference_linking_{item.category}"],
                    provenance=list(item.provenance),
                )
            )

        for req in missing_reqs:
            if (
                req.category == "valid_tax_invoice"
                and commercial.invoice_assessment.tax_validity_status
                == InvoiceTaxValidityStatus.SUPPLIED_NOT_TAX_VALID
            ):
                continue  # Already raised with invoice disclaimer context in commercial check
            case_questions.append(
                UnresolvedQuestion(
                    question_id=next_question_id(),
                    category=f"missing_{req.category}",
                    priority="high",
                    scope="transaction",
                    transaction_id=txn_id,
                    related_document_ids=list(req.related_document_ids),
                    question=(
                        f"Can primary '{req.category.replace('_', ' ')}' evidence be supplied for "
                        f"{txn_id}?"
                    ),
                    reason=req.description,
                    required_evidence=[req.category],
                    provenance=list(req.provenance),
                )
            )

        # Determine non-adjudicative reconciliation status
        if case_discrepancies:
            status = ReconciliationStatus.DISCREPANCIES_IDENTIFIED
        elif not txn_node.is_complete_evidence_chain or missing_reqs or unlinked_items:
            status = ReconciliationStatus.INCOMPLETE_EVIDENCE
        elif case_questions:
            status = ReconciliationStatus.UNRESOLVED_QUESTIONS_OPEN
        else:
            status = ReconciliationStatus.EVIDENCE_ALIGNED

        return TransactionReconciliationCase(
            case_id=f"case:{txn_id}",
            transaction_id=txn_id,
            status=status,
            is_complete_evidence_chain=txn_node.is_complete_evidence_chain,
            anchor_references=list(txn_node.anchor_references),
            confirmed_document_ids=list(txn_node.confirmed_document_ids),
            commercial_comparison=commercial,
            delivery_comparison=delivery_comparison,
            payment_evidence=payment_summary,
            holds_and_deductions=holds_summary,
            reported_secondary_evidence=reported_secondary,
            evidence_availability=list(txn_node.evidence_availability),
            available_unlinked_evidence=list(unlinked_items),
            missing_evidence_requirements=list(missing_reqs),
            discrepancies=case_discrepancies,
            unresolved_questions=case_questions,
            provenance=list(txn_node.provenance),
        )

    # ------------------------------------------------------------------
    # A. Commercial Comparison Helper (Exact Canonical Description Matching)
    # ------------------------------------------------------------------

    def _build_commercial_comparison(
        self,
        *,
        txn_id: str,
        confirmed_docs: list[DocumentNode],
        unmatched_doc_nodes: list[DocumentNode],
        evidence_by_doc: dict[str, list[EvidenceNode]],
        uncertainties_by_doc: dict[str, list[ContradictionOrUncertaintyNode]],
        next_discrepancy_id,
        next_question_id,
        next_comparison_id,
        questions_out: list[UnresolvedQuestion],
    ) -> CommercialComparison:
        po_docs = [d for d in confirmed_docs if d.document_type == DocumentType.PURCHASE_ORDER]
        inv_docs = [
            d
            for d in confirmed_docs
            if d.document_type in (DocumentType.SUPPLIER_INVOICE, DocumentType.TAX_INVOICE)
        ]

        po_lines: list[CommercialLineItemEvidence] = []
        inv_lines: list[CommercialLineItemEvidence] = []
        ordered_totals: list[CommercialDocumentTotal] = []
        invoiced_totals: list[CommercialDocumentTotal] = []
        discrepancies: list[ReconciliationDiscrepancy] = []
        all_prov: list[ProvenanceRef] = []

        def collect_commercial_nodes(
            docs: list[DocumentNode],
            lines_out: list[CommercialLineItemEvidence],
            totals_out: list[CommercialDocumentTotal],
        ) -> None:
            for doc in docs:
                nodes = evidence_by_doc.get(doc.document_id, [])
                disclaimers = [
                    _str_attr(n.attributes, "text") or n.label
                    for n in nodes
                    if n.kind == EvidenceNodeKind.DOCUMENT_DISCLAIMER
                ]
                has_non_tax = any("not a valid tax invoice" in d.lower() for d in disclaimers) or any(
                    u.category == "non_tax_document_disclaimer"
                    for u in uncertainties_by_doc.get(doc.document_id, [])
                )

                for ev in nodes:
                    if ev.evidence_origin != EvidenceOrigin.DIRECT_PRIMARY:
                        continue
                    if ev.kind == EvidenceNodeKind.LINE_ITEM:
                        attrs = ev.attributes
                        line = CommercialLineItemEvidence(
                            evidence_node_id=ev.node_id,
                            document_id=doc.document_id,
                            document_type=doc.document_type,
                            item_description=_str_attr(attrs, "item_description"),
                            quantity=_parse_optional_decimal(attrs.get("quantity")),
                            unit_raw=_str_attr(attrs, "unit_raw"),
                            unit_canonical=_str_attr(attrs, "unit_canonical"),
                            unit_price=_parse_optional_decimal(attrs.get("unit_price")),
                            line_total=_parse_optional_decimal(attrs.get("line_total")),
                            lot_reference=_str_attr(attrs, "lot_reference"),
                            confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                            epistemic_status=ev.epistemic_status,
                            provenance=list(ev.provenance),
                        )
                        lines_out.append(line)
                        all_prov.extend(ev.provenance)
                    elif ev.kind == EvidenceNodeKind.COMMERCIAL_TOTAL:
                        attrs = ev.attributes
                        is_valid_tax: bool | None = None
                        if doc.document_type in (
                            DocumentType.SUPPLIER_INVOICE,
                            DocumentType.TAX_INVOICE,
                        ):
                            is_valid_tax = (
                                False
                                if has_non_tax
                                else (True if doc.document_type == DocumentType.TAX_INVOICE else None)
                            )
                        tot = CommercialDocumentTotal(
                            evidence_node_id=ev.node_id,
                            document_id=doc.document_id,
                            document_type=doc.document_type,
                            subtotal=_parse_optional_decimal(attrs.get("subtotal")),
                            tax_amount=_parse_optional_decimal(attrs.get("tax_amount")),
                            tax_note=_str_attr(attrs, "tax_note"),
                            total_amount=_parse_optional_decimal(attrs.get("total_amount")),
                            currency_raw=_str_attr(attrs, "currency_raw"),
                            currency_iso=_str_attr(attrs, "currency_iso"),
                            is_valid_tax_invoice=is_valid_tax,
                            disclaimers=disclaimers,
                            confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                            epistemic_status=ev.epistemic_status,
                            provenance=list(ev.provenance),
                        )
                        totals_out.append(tot)
                        all_prov.extend(ev.provenance)

                if doc.document_type in (
                    DocumentType.SUPPLIER_INVOICE,
                    DocumentType.TAX_INVOICE,
                ) and has_non_tax:
                    disc_prov = [
                        p
                        for n in nodes
                        if n.kind == EvidenceNodeKind.DOCUMENT_DISCLAIMER
                        for p in n.provenance
                    ] or [doc.provenance]
                    discrepancies.append(
                        ReconciliationDiscrepancy(
                            discrepancy_id=next_discrepancy_id(),
                            category=DiscrepancyCategory.NON_TAX_INVOICE_DISCLAIMER,
                            scope="transaction",
                            transaction_id=txn_id,
                            document_ids=[doc.document_id],
                            description=(
                                f"Linked invoice {doc.document_id} explicitly states it is not "
                                "a valid tax invoice (GST excluded)."
                            ),
                            confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                            epistemic_status="non_tax_document_disclaimer",
                            provenance=disc_prov,
                        )
                    )
                    questions_out.append(
                        UnresolvedQuestion(
                            question_id=next_question_id(),
                            category="valid_tax_invoice_required",
                            priority="high",
                            scope="transaction",
                            transaction_id=txn_id,
                            related_document_ids=[doc.document_id],
                            question=(
                                f"Has a valid GST tax invoice been issued to replace or supplement "
                                f"{doc.document_id} in {txn_id}?"
                            ),
                            reason=(
                                f"Invoice {doc.document_id} explicitly states GST is excluded and "
                                "it is not a valid tax invoice."
                            ),
                            required_evidence=["valid_tax_invoice"],
                            provenance=disc_prov,
                        )
                    )

        collect_commercial_nodes(po_docs, po_lines, ordered_totals)
        collect_commercial_nodes(inv_docs, inv_lines, invoiced_totals)

        ordered_qty_total, ordered_qty_unit = _sum_compatible_quantities(
            [(l.quantity, l.unit_canonical) for l in po_lines]
        )
        invoiced_qty_total, invoiced_qty_unit = _sum_compatible_quantities(
            [(l.quantity, l.unit_canonical) for l in inv_lines]
        )

        # Pair PO and Invoice line items strictly via exact canonical description match.
        po_by_desc: dict[str, list[CommercialLineItemEvidence]] = defaultdict(list)
        inv_by_desc: dict[str, list[CommercialLineItemEvidence]] = defaultdict(list)
        for line in po_lines:
            po_by_desc[_canonical_description_key(line.item_description)].append(line)
        for line in inv_lines:
            inv_by_desc[_canonical_description_key(line.item_description)].append(line)

        line_comparisons: list[LineItemComparison] = []
        all_keys = list(dict.fromkeys([*po_by_desc.keys(), *inv_by_desc.keys()]))

        for key in all_keys:
            p_group = po_by_desc.get(key, [])
            i_group = inv_by_desc.get(key, [])

            if key and len(p_group) == 1 and len(i_group) == 1:
                p_line = p_group[0]
                i_line = i_group[0]
                pair_prov = [*p_line.provenance, *i_line.provenance]
                diffs: list[str] = []

                qty_matches = (
                    p_line.quantity == i_line.quantity
                    if p_line.quantity is not None and i_line.quantity is not None
                    else None
                )
                unit_matches = (
                    p_line.unit_canonical == i_line.unit_canonical
                    if p_line.unit_canonical is not None and i_line.unit_canonical is not None
                    else None
                )
                price_matches = (
                    p_line.unit_price == i_line.unit_price
                    if p_line.unit_price is not None and i_line.unit_price is not None
                    else None
                )
                total_matches = (
                    p_line.line_total == i_line.line_total
                    if p_line.line_total is not None and i_line.line_total is not None
                    else None
                )

                if qty_matches is False and p_line.quantity is not None and i_line.quantity is not None:
                    delta = i_line.quantity - p_line.quantity
                    diffs.append(
                        f"Quantity differs: PO {_format_decimal(p_line.quantity)} vs Invoice {_format_decimal(i_line.quantity)}."
                    )
                    discrepancies.append(
                        ReconciliationDiscrepancy(
                            discrepancy_id=next_discrepancy_id(),
                            category=DiscrepancyCategory.QUANTITY_MISMATCH,
                            scope="transaction",
                            transaction_id=txn_id,
                            document_ids=[p_line.document_id, i_line.document_id],
                            description=diffs[-1],
                            expected_or_primary_value=_format_decimal(p_line.quantity),
                            observed_or_comparing_value=_format_decimal(i_line.quantity),
                            delta_value=_format_decimal(delta),
                            confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                            epistemic_status="observed_line_item_difference",
                            provenance=pair_prov,
                        )
                    )

                if unit_matches is False:
                    diffs.append(
                        f"Unit differs: PO '{p_line.unit_raw}' vs Invoice '{i_line.unit_raw}'."
                    )
                    discrepancies.append(
                        ReconciliationDiscrepancy(
                            discrepancy_id=next_discrepancy_id(),
                            category=DiscrepancyCategory.UNIT_MISMATCH,
                            scope="transaction",
                            transaction_id=txn_id,
                            document_ids=[p_line.document_id, i_line.document_id],
                            description=diffs[-1],
                            expected_or_primary_value=p_line.unit_raw,
                            observed_or_comparing_value=i_line.unit_raw,
                            confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                            epistemic_status="observed_line_item_difference",
                            provenance=pair_prov,
                        )
                    )

                if price_matches is False and p_line.unit_price is not None and i_line.unit_price is not None:
                    delta = i_line.unit_price - p_line.unit_price
                    diffs.append(
                        f"Unit price differs: PO {_format_decimal(p_line.unit_price)} vs Invoice {_format_decimal(i_line.unit_price)}."
                    )
                    discrepancies.append(
                        ReconciliationDiscrepancy(
                            discrepancy_id=next_discrepancy_id(),
                            category=DiscrepancyCategory.UNIT_PRICE_MISMATCH,
                            scope="transaction",
                            transaction_id=txn_id,
                            document_ids=[p_line.document_id, i_line.document_id],
                            description=diffs[-1],
                            expected_or_primary_value=_format_decimal(p_line.unit_price),
                            observed_or_comparing_value=_format_decimal(i_line.unit_price),
                            delta_value=_format_decimal(delta),
                            confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                            epistemic_status="observed_line_item_difference",
                            provenance=pair_prov,
                        )
                    )

                if total_matches is False and p_line.line_total is not None and i_line.line_total is not None:
                    delta = i_line.line_total - p_line.line_total
                    diffs.append(
                        f"Line total differs: PO {_format_decimal(p_line.line_total)} vs Invoice {_format_decimal(i_line.line_total)}."
                    )
                    discrepancies.append(
                        ReconciliationDiscrepancy(
                            discrepancy_id=next_discrepancy_id(),
                            category=DiscrepancyCategory.LINE_TOTAL_MISMATCH,
                            scope="transaction",
                            transaction_id=txn_id,
                            document_ids=[p_line.document_id, i_line.document_id],
                            description=diffs[-1],
                            expected_or_primary_value=_format_decimal(p_line.line_total),
                            observed_or_comparing_value=_format_decimal(i_line.line_total),
                            delta_value=_format_decimal(delta),
                            confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                            epistemic_status="observed_line_item_difference",
                            provenance=pair_prov,
                        )
                    )

                line_comparisons.append(
                    LineItemComparison(
                        comparison_id=next_comparison_id(),
                        match_basis=LineItemMatchBasis.EXACT_CANONICAL_DESCRIPTION,
                        po_line=p_line,
                        invoice_line=i_line,
                        description_exact_match=True,
                        quantity_matches=qty_matches,
                        unit_matches=unit_matches,
                        unit_price_matches=price_matches,
                        line_total_matches=total_matches,
                        differences=diffs,
                        provenance=pair_prov,
                    )
                )
            elif p_group and i_group:
                # Duplicate or blank descriptions across multiple lines — never force-pair!
                combined_prov = [p for l in (*p_group, *i_group) for p in l.provenance]
                for p_line in p_group:
                    line_comparisons.append(
                        LineItemComparison(
                            comparison_id=next_comparison_id(),
                            match_basis=LineItemMatchBasis.AMBIGUOUS_DUPLICATE_DESCRIPTION,
                            po_line=p_line,
                            invoice_line=None,
                            description_exact_match=False,
                            differences=[
                                "Multiple PO or invoice line items share this description; not force-paired."
                            ],
                            provenance=list(p_line.provenance),
                        )
                    )
                for i_line in i_group:
                    line_comparisons.append(
                        LineItemComparison(
                            comparison_id=next_comparison_id(),
                            match_basis=LineItemMatchBasis.AMBIGUOUS_DUPLICATE_DESCRIPTION,
                            po_line=None,
                            invoice_line=i_line,
                            description_exact_match=False,
                            differences=[
                                "Multiple PO or invoice line items share this description; not force-paired."
                            ],
                            provenance=list(i_line.provenance),
                        )
                    )
                questions_out.append(
                    UnresolvedQuestion(
                        question_id=next_question_id(),
                        category="ambiguous_line_item_mapping",
                        priority="medium",
                        scope="transaction",
                        transaction_id=txn_id,
                        related_document_ids=sorted({l.document_id for l in (*p_group, *i_group)}),
                        question=(
                            f"How do duplicate or blank line item descriptions map between PO and invoice in {txn_id}?"
                        ),
                        reason="Multiple line items share the same description key without an explicit SKU/line number.",
                        required_evidence=["explicit_line_item_sku_or_mapping"],
                        provenance=combined_prov,
                    )
                )
            else:
                # Unmatched PO lines or Invoice lines (never assume similar descriptions are identical!)
                for p_line in p_group:
                    msg = (
                        f"PO line item '{p_line.item_description}' has no exact description match "
                        "on the linked invoice; similar descriptions are never assumed identical."
                    )
                    line_comparisons.append(
                        LineItemComparison(
                            comparison_id=next_comparison_id(),
                            match_basis=LineItemMatchBasis.UNMATCHED_PO_LINE,
                            po_line=p_line,
                            invoice_line=None,
                            description_exact_match=False,
                            differences=[msg],
                            provenance=list(p_line.provenance),
                        )
                    )
                    if inv_docs:
                        discrepancies.append(
                            ReconciliationDiscrepancy(
                                discrepancy_id=next_discrepancy_id(),
                                category=DiscrepancyCategory.DESCRIPTION_UNMATCHED,
                                scope="transaction",
                                transaction_id=txn_id,
                                document_ids=[p_line.document_id, *[d.document_id for d in inv_docs]],
                                description=msg,
                                expected_or_primary_value=p_line.item_description,
                                observed_or_comparing_value=None,
                                confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                                epistemic_status="unmatched_line_description",
                                provenance=list(p_line.provenance),
                            )
                        )
                for i_line in i_group:
                    msg = (
                        f"Invoice line item '{i_line.item_description}' has no exact description "
                        "match on the linked PO; similar descriptions are never assumed identical."
                    )
                    line_comparisons.append(
                        LineItemComparison(
                            comparison_id=next_comparison_id(),
                            match_basis=LineItemMatchBasis.UNMATCHED_INVOICE_LINE,
                            po_line=None,
                            invoice_line=i_line,
                            description_exact_match=False,
                            differences=[msg],
                            provenance=list(i_line.provenance),
                        )
                    )
                    if po_docs:
                        discrepancies.append(
                            ReconciliationDiscrepancy(
                                discrepancy_id=next_discrepancy_id(),
                                category=DiscrepancyCategory.DESCRIPTION_UNMATCHED,
                                scope="transaction",
                                transaction_id=txn_id,
                                document_ids=[*[d.document_id for d in po_docs], i_line.document_id],
                                description=msg,
                                expected_or_primary_value=None,
                                observed_or_comparing_value=i_line.item_description,
                                confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                                epistemic_status="unmatched_line_description",
                                provenance=list(i_line.provenance),
                            )
                        )

        # Compare PO total vs Invoice total (when 1 PO total and 1 Invoice total exist)
        if len(ordered_totals) == 1 and len(invoiced_totals) == 1:
            ot = ordered_totals[0]
            it = invoiced_totals[0]
            tot_prov = [*ot.provenance, *it.provenance]
            if ot.currency_iso and it.currency_iso and ot.currency_iso != it.currency_iso:
                discrepancies.append(
                    ReconciliationDiscrepancy(
                        discrepancy_id=next_discrepancy_id(),
                        category=DiscrepancyCategory.CURRENCY_MISMATCH,
                        scope="transaction",
                        transaction_id=txn_id,
                        document_ids=[ot.document_id, it.document_id],
                        description=(
                            f"PO currency ({ot.currency_iso}) differs from invoice currency ({it.currency_iso})."
                        ),
                        expected_or_primary_value=ot.currency_iso,
                        observed_or_comparing_value=it.currency_iso,
                        confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                        epistemic_status="observed_currency_difference",
                        provenance=tot_prov,
                    )
                )
            elif (
                ot.total_amount is not None
                and it.total_amount is not None
                and ot.total_amount != it.total_amount
            ):
                delta = it.total_amount - ot.total_amount
                discrepancies.append(
                    ReconciliationDiscrepancy(
                        discrepancy_id=next_discrepancy_id(),
                        category=DiscrepancyCategory.TOTAL_AMOUNT_MISMATCH,
                        scope="transaction",
                        transaction_id=txn_id,
                        document_ids=[ot.document_id, it.document_id],
                        description=(
                            f"PO stated total ({_format_decimal(ot.total_amount)}) differs from "
                            f"invoice stated total ({_format_decimal(it.total_amount)})."
                        ),
                        expected_or_primary_value=_format_decimal(ot.total_amount),
                        observed_or_comparing_value=_format_decimal(it.total_amount),
                        delta_value=_format_decimal(delta),
                        confidence=EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED,
                        epistemic_status="observed_total_difference",
                        provenance=tot_prov,
                    )
                )

        # Explicit Invoice Presence vs. Tax Validity Assessment
        unmatched_invoice_docs = [
            d
            for d in unmatched_doc_nodes
            if d.document_type in (DocumentType.SUPPLIER_INVOICE, DocumentType.TAX_INVOICE)
        ]
        non_tax_disclaimers: list[str] = []
        disclaimer_prov: list[ProvenanceRef] = []
        has_valid_tax_invoice = False
        has_explicit_non_tax = False

        for inv_doc in inv_docs:
            inv_nodes = evidence_by_doc.get(inv_doc.document_id, [])
            doc_non_tax_nodes = [
                n
                for n in inv_nodes
                if n.kind == EvidenceNodeKind.DOCUMENT_DISCLAIMER
                and "not a valid tax invoice" in (_str_attr(n.attributes, "text") or n.label).lower()
            ]
            doc_has_non_tax = bool(doc_non_tax_nodes) or any(
                u.category == "non_tax_document_disclaimer"
                for u in uncertainties_by_doc.get(inv_doc.document_id, [])
            )
            if doc_has_non_tax:
                has_explicit_non_tax = True
                for dn in doc_non_tax_nodes:
                    txt = _str_attr(dn.attributes, "text") or dn.label
                    if txt not in non_tax_disclaimers:
                        non_tax_disclaimers.append(txt)
                    disclaimer_prov.extend(dn.provenance)
                if not doc_non_tax_nodes:
                    for u in uncertainties_by_doc.get(inv_doc.document_id, []):
                        if u.category == "non_tax_document_disclaimer":
                            if u.description not in non_tax_disclaimers:
                                non_tax_disclaimers.append(u.description)
                            disclaimer_prov.extend(u.provenance)
            elif inv_doc.document_type == DocumentType.TAX_INVOICE:
                has_valid_tax_invoice = True

        if inv_docs:
            inv_supplied = True
            inv_avail = EvidenceAvailabilityStatus.CONFIRMED_LINKED
            if has_valid_tax_invoice:
                tax_status = InvoiceTaxValidityStatus.VALID_TAX_INVOICE
                tax_req_satisfied = True
                inv_reason = (
                    f"Valid tax invoice document(s) {[d.document_id for d in inv_docs]} are "
                    f"confirmed linked to {txn_id}."
                )
            elif has_explicit_non_tax:
                tax_status = InvoiceTaxValidityStatus.SUPPLIED_NOT_TAX_VALID
                tax_req_satisfied = False
                inv_reason = (
                    f"Invoice document(s) {[d.document_id for d in inv_docs]} are supplied and "
                    f"confirmed linked to {txn_id}, but explicitly state they are not valid tax "
                    "invoices; the valid tax invoice requirement is not satisfied."
                )
            else:
                tax_status = InvoiceTaxValidityStatus.TAX_VALIDITY_UNCONFIRMED
                tax_req_satisfied = False
                inv_reason = (
                    f"Invoice document(s) {[d.document_id for d in inv_docs]} are supplied and "
                    f"confirmed linked to {txn_id}, but valid tax-invoice status is unconfirmed."
                )
            inv_assessment_prov = [d.provenance for d in inv_docs] + disclaimer_prov
        elif unmatched_invoice_docs:
            inv_supplied = False
            inv_avail = EvidenceAvailabilityStatus.SUPPLIED_BUT_UNLINKED
            tax_status = InvoiceTaxValidityStatus.NO_INVOICE_SUPPLIED
            tax_req_satisfied = False
            inv_reason = (
                f"No invoice is confirmed linked to {txn_id}, though unmatched invoice "
                f"document(s) {[d.document_id for d in unmatched_invoice_docs]} exist in the input."
            )
            inv_assessment_prov = [d.provenance for d in unmatched_invoice_docs]
        else:
            inv_supplied = False
            inv_avail = EvidenceAvailabilityStatus.NOT_SUPPLIED
            tax_status = InvoiceTaxValidityStatus.NO_INVOICE_SUPPLIED
            tax_req_satisfied = False
            inv_reason = f"No invoice document was supplied in the input for {txn_id}."
            inv_assessment_prov = [d.provenance for d in po_docs]

        invoice_assessment = InvoiceEvidenceAssessment(
            invoice_document_supplied=inv_supplied,
            invoice_availability_status=inv_avail,
            confirmed_invoice_document_ids=[d.document_id for d in inv_docs],
            available_unlinked_invoice_document_ids=[d.document_id for d in unmatched_invoice_docs],
            tax_validity_status=tax_status,
            valid_tax_invoice_requirement_satisfied=tax_req_satisfied,
            non_tax_disclaimers=non_tax_disclaimers,
            disclaimer_provenance=disclaimer_prov,
            reason=inv_reason,
            provenance=inv_assessment_prov,
        )

        return CommercialComparison(
            purchase_order_document_ids=[d.document_id for d in po_docs],
            invoice_document_ids=[d.document_id for d in inv_docs],
            invoice_assessment=invoice_assessment,
            ordered_totals=ordered_totals,
            invoiced_totals=invoiced_totals,
            ordered_quantity_total=ordered_qty_total,
            ordered_quantity_unit=ordered_qty_unit,
            invoiced_quantity_total=invoiced_qty_total,
            invoiced_quantity_unit=invoiced_qty_unit,
            line_item_comparisons=line_comparisons,
            discrepancies=discrepancies,
            provenance=all_prov,
        )

    # ------------------------------------------------------------------
    # B. Delivery Evidence Helper (Primary Only; Separate Acceptance States)
    # ------------------------------------------------------------------

    def _build_delivery_record(
        self,
        *,
        doc: DocumentNode,
        evidence_nodes: list[EvidenceNode],
        uncertainties: list[ContradictionOrUncertaintyNode],
        scope: str,
        transaction_id: str | None,
        next_discrepancy_id,
        next_question_id,
    ) -> tuple[
        DeliveryEvidenceRecord,
        list[ReconciliationDiscrepancy],
        list[UnresolvedQuestion],
    ]:
        confidence = (
            EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED
            if doc.match_status == "matched"
            else EvidenceConfidenceLevel.DIRECT_UNLINKED
        )

        challan_ref: str | None = None
        if doc.primary_reference and doc.primary_reference.startswith("challan:"):
            challan_ref = doc.primary_reference.split(":", 1)[1]

        dispatch_qty: Decimal | None = None
        dispatch_date: str | None = None
        received_qty: Decimal | None = None
        receipt_date: str | None = None
        damaged_qty: Decimal | None = None
        acceptance_clause: str | None = None
        missing_docs: list[str] = []
        lots: list[LotEvidenceRecord] = []
        record_prov: list[ProvenanceRef] = [doc.provenance]
        dispatch_prov: list[ProvenanceRef] = []
        receipt_prov: list[ProvenanceRef] = []

        for ev in evidence_nodes:
            if ev.evidence_origin != EvidenceOrigin.DIRECT_PRIMARY:
                continue
            attrs = ev.attributes
            if ev.kind == EvidenceNodeKind.DELIVERY_DISPATCH:
                challan_ref = _str_attr(attrs, "challan_reference") or challan_ref
                dispatch_qty = _parse_optional_decimal(attrs.get("dispatched_quantity"))
                dispatch_date = _str_attr(attrs, "dispatch_date_iso") or _str_attr(
                    attrs, "dispatch_date_raw"
                )
                dispatch_prov.extend(ev.provenance)
                record_prov.extend(ev.provenance)
            elif ev.kind == EvidenceNodeKind.DELIVERY_RECEIPT_COUNT:
                received_qty = _parse_optional_decimal(attrs.get("physically_received_quantity"))
                receipt_date = _str_attr(attrs, "receipt_date_iso") or _str_attr(
                    attrs, "receipt_date_raw"
                )
                damaged_qty = _parse_optional_decimal(attrs.get("damaged_quantity"))
                acceptance_clause = _str_attr(attrs, "acceptance_scope_clause")
                missing_docs = _str_list_attr(attrs, "missing_supporting_documents")
                receipt_prov.extend(ev.provenance)
                record_prov.extend(ev.provenance)
            elif ev.kind == EvidenceNodeKind.DELIVERY_LOT:
                lot_rec = _parse_optional_decimal(attrs.get("received_quantity"))
                note = _str_attr(attrs, "status_note")
                is_pending = lot_rec is None or (bool(note) and "pending" in note.lower())
                lots.append(
                    LotEvidenceRecord(
                        evidence_node_id=ev.node_id,
                        document_id=doc.document_id,
                        lot_name=_str_attr(attrs, "lot_name"),
                        dispatched_quantity=_parse_optional_decimal(attrs.get("dispatched_quantity")),
                        received_quantity=lot_rec,
                        is_count_pending=is_pending,
                        status_note=note,
                        epistemic_status=ev.epistemic_status,
                        provenance=list(ev.provenance),
                    )
                )
                record_prov.extend(ev.provenance)

        # Separate quality acceptance and final quantity acceptance from physical receipt!
        has_scope_disclaimer = bool(acceptance_clause) or any(
            u.category == "receipt_scope_disclaimer" for u in uncertainties
        )
        quality_status = (
            "disclaimed_by_receipt_clause" if has_scope_disclaimer else "not_evidenced"
        )
        final_qty_status = (
            "disclaimed_by_receipt_clause" if has_scope_disclaimer else "not_evidenced"
        )

        # Unverified handwritten / unsigned / undated quantities
        unverified_quantities: list[UnverifiedQuantityEvidence] = []
        for unc in uncertainties:
            if unc.category in ("handwritten_annotation", "unsigned_or_undated") and unc.stated_value:
                unverified_quantities.append(
                    UnverifiedQuantityEvidence(
                        uncertainty_node_id=unc.node_id,
                        document_id=doc.document_id,
                        stated_value=unc.stated_value,
                        numeric_value=_parse_optional_decimal(unc.stated_value),
                        description=unc.description,
                        is_signed=unc.is_signed,
                        is_dated=unc.is_dated,
                        is_binding=unc.is_binding,
                        provenance=list(unc.provenance),
                    )
                )

        discrepancies: list[ReconciliationDiscrepancy] = []
        questions: list[UnresolvedQuestion] = []

        # Dispatch vs Physically Recorded Receipt discrepancy
        if dispatch_qty is not None and received_qty is not None and dispatch_qty != received_qty:
            delta = received_qty - dispatch_qty
            disc_prov = [*dispatch_prov, *receipt_prov] or [doc.provenance]
            discrepancies.append(
                ReconciliationDiscrepancy(
                    discrepancy_id=next_discrepancy_id(),
                    category=DiscrepancyCategory.DISPATCH_VS_RECEIPT_SHORTAGE,
                    scope=scope,  # type: ignore[arg-type]
                    transaction_id=transaction_id,
                    document_ids=[doc.document_id],
                    description=(
                        f"Delivery document {doc.document_id} records {_format_decimal(dispatch_qty)} "
                        f"dispatched versus {_format_decimal(received_qty)} physically received."
                    ),
                    expected_or_primary_value=_format_decimal(dispatch_qty),
                    observed_or_comparing_value=_format_decimal(received_qty),
                    delta_value=_format_decimal(delta),
                    confidence=confidence,
                    epistemic_status="package_receipt_only" if has_scope_disclaimer else "recorded",
                    provenance=disc_prov,
                )
            )
            questions.append(
                UnresolvedQuestion(
                    question_id=next_question_id(),
                    category="resolve_dispatch_vs_receipt_shortage",
                    priority="high",
                    scope=scope,  # type: ignore[arg-type]
                    transaction_id=transaction_id,
                    related_document_ids=[doc.document_id],
                    question=(
                        f"What is the verified final received quantity for {doc.document_id} "
                        f"({_format_decimal(dispatch_qty)} dispatched vs {_format_decimal(received_qty)} recorded received)?"
                    ),
                    reason=(
                        "Physical receipt shows fewer units than dispatched, and receipt signature "
                        "does not establish final quantity acceptance."
                    ),
                    required_evidence=["signed_final_count", "signed_shortage_claim"],
                    provenance=disc_prov,
                )
            )

        # Damaged goods observation
        if damaged_qty is not None and damaged_qty > 0:
            dmg_prov = receipt_prov or [doc.provenance]
            discrepancies.append(
                ReconciliationDiscrepancy(
                    discrepancy_id=next_discrepancy_id(),
                    category=DiscrepancyCategory.DAMAGED_GOODS,
                    scope=scope,  # type: ignore[arg-type]
                    transaction_id=transaction_id,
                    document_ids=[doc.document_id],
                    description=(
                        f"Delivery document {doc.document_id} notes {_format_decimal(damaged_qty)} "
                        "visibly damaged units with no quality report attached."
                    ),
                    observed_or_comparing_value=_format_decimal(damaged_qty),
                    confidence=confidence,
                    epistemic_status="damaged_goods_uninspected",
                    provenance=dmg_prov,
                )
            )
            questions.append(
                UnresolvedQuestion(
                    question_id=next_question_id(),
                    category="quality_report_for_damaged_goods",
                    priority="high",
                    scope=scope,  # type: ignore[arg-type]
                    transaction_id=transaction_id,
                    related_document_ids=[doc.document_id],
                    question=(
                        f"Has a formal quality inspection report been prepared for the "
                        f"{_format_decimal(damaged_qty)} visibly damaged units on {doc.document_id}?"
                    ),
                    reason="Damaged units are noted without a quality report or quality acceptance.",
                    required_evidence=["quality_report"],
                    provenance=dmg_prov,
                )
            )

        # Pending lot counts
        for lot in lots:
            if lot.is_count_pending:
                discrepancies.append(
                    ReconciliationDiscrepancy(
                        discrepancy_id=next_discrepancy_id(),
                        category=DiscrepancyCategory.PENDING_LOT_COUNT,
                        scope=scope,  # type: ignore[arg-type]
                        transaction_id=transaction_id,
                        document_ids=[doc.document_id],
                        description=(
                            f"Lot '{lot.lot_name or 'unknown'}' on {doc.document_id} has a pending "
                            f"count ({lot.status_note or 'received_quantity is null'})."
                        ),
                        expected_or_primary_value=(
                            _format_decimal(lot.dispatched_quantity)
                            if lot.dispatched_quantity is not None
                            else None
                        ),
                        observed_or_comparing_value=None,
                        confidence=confidence,
                        epistemic_status="pending",
                        provenance=list(lot.provenance),
                    )
                )

        # Unsigned / undated handwritten quantity contradictions
        for uq in unverified_quantities:
            if uq.numeric_value is not None and (
                (received_qty is not None and uq.numeric_value != received_qty)
                or (dispatch_qty is not None and uq.numeric_value != dispatch_qty)
            ):
                base_val = received_qty if received_qty is not None else dispatch_qty
                delta = uq.numeric_value - base_val if base_val is not None else None
                discrepancies.append(
                    ReconciliationDiscrepancy(
                        discrepancy_id=next_discrepancy_id(),
                        category=DiscrepancyCategory.UNVERIFIED_HANDWRITTEN_CONTRADICTION,
                        scope=scope,  # type: ignore[arg-type]
                        transaction_id=transaction_id,
                        document_ids=[doc.document_id],
                        description=(
                            f"Unverified handwritten annotation ({uq.stated_value}; "
                            f"signed={uq.is_signed}, dated={uq.is_dated}) on {doc.document_id} "
                            f"conflicts with recorded quantity "
                            f"({_format_decimal(base_val) if base_val is not None else 'unspecified'})."
                        ),
                        expected_or_primary_value=(
                            _format_decimal(base_val) if base_val is not None else None
                        ),
                        observed_or_comparing_value=uq.stated_value,
                        delta_value=_format_decimal(delta) if delta is not None else None,
                        confidence=EvidenceConfidenceLevel.UNVERIFIED_HANDWRITTEN,
                        epistemic_status="unverified_handwritten",
                        provenance=list(uq.provenance),
                    )
                )

        record = DeliveryEvidenceRecord(
            document_id=doc.document_id,
            bundle_id=doc.bundle_id,
            source_filename=doc.source_filename,
            page_numbers=list(doc.page_numbers),
            match_status=doc.match_status,
            challan_reference=challan_ref,
            dispatch_date=dispatch_date,
            receipt_date=receipt_date,
            dispatched_quantity=dispatch_qty,
            physically_received_quantity=received_qty,
            damaged_quantity=damaged_qty,
            quality_acceptance_status=quality_status,  # type: ignore[arg-type]
            final_quantity_acceptance_status=final_qty_status,  # type: ignore[arg-type]
            acceptance_scope_clause=acceptance_clause,
            lots=lots,
            unverified_quantities=unverified_quantities,
            missing_supporting_documents=missing_docs,
            confidence=confidence,
            epistemic_status="package_receipt_only" if has_scope_disclaimer else "recorded",
            provenance=record_prov,
        )
        return record, discrepancies, questions

    # ------------------------------------------------------------------
    # C. Payment Evidence Summary Helper (With Duplicate UTR Protection)
    # ------------------------------------------------------------------

    def _build_payment_summary(
        self,
        *,
        docs: Sequence[DocumentNode],
        evidence_by_doc: dict[str, list[EvidenceNode]],
        scope: str,
        transaction_id: str | None,
        global_utr_registry: dict[tuple[str, str], list[DuplicateUtrOccurrence]],
        next_discrepancy_id,
        next_question_id,
    ) -> tuple[
        PaymentEvidenceSummary,
        list[ReconciliationDiscrepancy],
        list[UnresolvedQuestion],
    ]:
        confirmed_settlements: list[PaymentEvidenceItem] = []
        unconfirmed_advices: list[PaymentEvidenceItem] = []
        duplicate_entries: list[PaymentEvidenceItem] = []
        reported_secondary: list[PaymentEvidenceItem] = []

        distinct_utrs: list[str] = []
        seen_distinct_utrs: set[str] = set()

        discrepancies: list[ReconciliationDiscrepancy] = []
        questions: list[UnresolvedQuestion] = []

        for doc in docs:
            for ev in evidence_by_doc.get(doc.document_id, []):
                if ev.kind not in (
                    EvidenceNodeKind.UNCONFIRMED_PAYMENT_ADVICE,
                    EvidenceNodeKind.BANK_CONFIRMED_SETTLEMENT,
                    EvidenceNodeKind.REPORTED_PAYMENT_EVIDENCE,
                ):
                    continue

                attrs = ev.attributes
                utr_canonical = _str_attr(attrs, "payment_reference_canonical")
                conf_class_raw = _str_attr(attrs, "confirmation_class")
                try:
                    conf_class = (
                        PaymentConfirmationClass(conf_class_raw)
                        if conf_class_raw
                        else PaymentConfirmationClass.UNKNOWN_CONFIRMATION
                    )
                except ValueError:
                    conf_class = PaymentConfirmationClass.UNKNOWN_CONFIRMATION

                if ev.kind == EvidenceNodeKind.REPORTED_PAYMENT_EVIDENCE or (
                    ev.evidence_origin == EvidenceOrigin.REPORTED_SECONDARY
                ):
                    reported_secondary.append(
                        PaymentEvidenceItem(
                            evidence_node_id=ev.node_id,
                            document_id=doc.document_id,
                            match_status=doc.match_status,
                            payment_label=_str_attr(attrs, "payment_label"),
                            payment_reference_raw=_str_attr(attrs, "payment_reference_raw"),
                            payment_reference_canonical=utr_canonical,
                            payment_date=_str_attr(attrs, "payment_date_iso")
                            or _str_attr(attrs, "payment_date_raw"),
                            amount=_parse_optional_decimal(attrs.get("amount")),
                            currency_raw=_str_attr(attrs, "currency_raw"),
                            currency_iso=_str_attr(attrs, "currency_iso"),
                            stated_status=_str_attr(attrs, "stated_status"),
                            evidence_source=_str_attr(attrs, "evidence_source"),
                            confirmation_class=PaymentConfirmationClass.EMAIL_REFERENCE_UNCONFIRMED,
                            is_bank_confirmed=False,
                            confirmation_note=_str_attr(attrs, "confirmation_note"),
                            confidence=EvidenceConfidenceLevel.REPORTED_SECONDARY,
                            epistemic_status="reported_secondary_reference",
                            provenance=list(ev.provenance),
                        )
                    )
                    continue

                is_bank = (
                    ev.kind == EvidenceNodeKind.BANK_CONFIRMED_SETTLEMENT
                    and conf_class == PaymentConfirmationClass.BANK_CONFIRMED_SETTLEMENT
                    and _bool_attr(attrs, "is_bank_confirmed") is True
                )
                bucket_name = "bank_confirmed" if is_bank else "unconfirmed_advice"
                final_conf_class = (
                    PaymentConfirmationClass.BANK_CONFIRMED_SETTLEMENT
                    if is_bank
                    else conf_class
                )

                confidence = (
                    EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED
                    if (is_bank and doc.match_status == "matched")
                    else (
                        EvidenceConfidenceLevel.DIRECT_UNLINKED
                        if is_bank
                        else EvidenceConfidenceLevel.UNCONFIRMED_PAYER_ADVICE
                    )
                )

                amount_dec = _parse_optional_decimal(attrs.get("amount"))
                currency_iso = _str_attr(attrs, "currency_iso")
                payment_label = _str_attr(attrs, "payment_label")

                primary_occ: DuplicateUtrOccurrence | None = None
                if utr_canonical:
                    dedup_key = (bucket_name, utr_canonical)
                    existing_list = global_utr_registry[dedup_key]
                    is_primary_retained = len(existing_list) == 0
                    if not is_primary_retained:
                        primary_occ = existing_list[0]
                    existing_list.append(
                        DuplicateUtrOccurrence(
                            evidence_node_id=ev.node_id,
                            document_id=doc.document_id,
                            bundle_id=doc.bundle_id,
                            source_filename=doc.source_filename,
                            page_numbers=list(doc.page_numbers),
                            match_status=doc.match_status,
                            transaction_id=transaction_id,
                            payment_label=payment_label,
                            amount=amount_dec,
                            currency_iso=currency_iso,
                            confirmation_class=final_conf_class,
                            is_primary_retained=is_primary_retained,
                            provenance=list(ev.provenance),
                        )
                    )
                    if is_primary_retained and utr_canonical not in seen_distinct_utrs:
                        seen_distinct_utrs.add(utr_canonical)
                        distinct_utrs.append(utr_canonical)

                item = PaymentEvidenceItem(
                    evidence_node_id=ev.node_id,
                    document_id=doc.document_id,
                    match_status=doc.match_status,
                    payment_label=payment_label,
                    payment_reference_raw=_str_attr(attrs, "payment_reference_raw"),
                    payment_reference_canonical=utr_canonical,
                    payment_date=_str_attr(attrs, "payment_date_iso")
                    or _str_attr(attrs, "payment_date_raw"),
                    amount=amount_dec,
                    currency_raw=_str_attr(attrs, "currency_raw"),
                    currency_iso=currency_iso,
                    stated_status=_str_attr(attrs, "stated_status"),
                    evidence_source=_str_attr(attrs, "evidence_source"),
                    confirmation_class=final_conf_class,
                    is_bank_confirmed=True if is_bank else False,
                    confirmation_note=_str_attr(attrs, "confirmation_note"),
                    is_duplicate_utr=primary_occ is not None,
                    duplicate_of_evidence_node_id=(
                        primary_occ.evidence_node_id if primary_occ is not None else None
                    ),
                    duplicate_of_document_id=(
                        primary_occ.document_id if primary_occ is not None else None
                    ),
                    duplicate_of_transaction_id=(
                        primary_occ.transaction_id if primary_occ is not None else None
                    ),
                    confidence=confidence,
                    epistemic_status=ev.epistemic_status,
                    provenance=list(ev.provenance),
                )

                if primary_occ is not None:
                    duplicate_entries.append(item)
                    combined_prov = [*primary_occ.provenance, *ev.provenance]
                    related_docs = list(dict.fromkeys([primary_occ.document_id, doc.document_id]))
                    origin_desc = (
                        f"transaction {primary_occ.transaction_id} ({primary_occ.document_id})"
                        if primary_occ.transaction_id
                        else f"unmatched document {primary_occ.document_id}"
                    )
                    discrepancies.append(
                        ReconciliationDiscrepancy(
                            discrepancy_id=next_discrepancy_id(),
                            category=DiscrepancyCategory.DUPLICATE_PAYMENT_UTR,
                            scope=scope,  # type: ignore[arg-type]
                            transaction_id=transaction_id,
                            document_ids=related_docs,
                            description=(
                                f"Duplicate payment UTR '{utr_canonical}' detected on "
                                f"{doc.document_id} (duplicate of {primary_occ.evidence_node_id} "
                                f"in {origin_desc}); excluded from distinct payment counts to "
                                "prevent double-counting."
                            ),
                            expected_or_primary_value=primary_occ.evidence_node_id,
                            observed_or_comparing_value=ev.node_id,
                            confidence=confidence,
                            epistemic_status="duplicate_utr_excluded",
                            provenance=combined_prov,
                        )
                    )
                    questions.append(
                        UnresolvedQuestion(
                            question_id=next_question_id(),
                            category="resolve_duplicate_utr",
                            priority="high",
                            scope=scope,  # type: ignore[arg-type]
                            transaction_id=transaction_id,
                            related_document_ids=related_docs,
                            question=(
                                f"Why does payment UTR '{utr_canonical}' appear in both "
                                f"{origin_desc} and {doc.document_id}, and which record is authoritative?"
                            ),
                            reason=(
                                "The same UTR cannot be counted as multiple independent payment "
                                "records across documents, transactions, or bundles."
                            ),
                            required_evidence=["supplier_bank_confirmation"],
                            provenance=combined_prov,
                        )
                    )
                elif is_bank:
                    confirmed_settlements.append(item)
                else:
                    unconfirmed_advices.append(item)

        if confirmed_settlements:
            bank_status = "confirmed"
        elif unconfirmed_advices:
            bank_status = "unconfirmed_advice_only"
            advice_utrs = [
                p.payment_reference_canonical or p.payment_label or p.evidence_node_id
                for p in unconfirmed_advices
            ]
            questions.append(
                UnresolvedQuestion(
                    question_id=next_question_id(),
                    category="supplier_bank_confirmation_required",
                    priority="high",
                    scope=scope,  # type: ignore[arg-type]
                    transaction_id=transaction_id,
                    related_document_ids=sorted({p.document_id for p in unconfirmed_advices}),
                    question=(
                        f"Has supplier bank credit confirmation been obtained for payer-side "
                        f"payment advice record(s) {advice_utrs}?"
                    ),
                    reason=(
                        "Payer-side payment advice statuses ('Successful'/'Processed') do not "
                        "confirm credit in the supplier's bank account."
                    ),
                    required_evidence=["supplier_bank_confirmation"],
                    provenance=[pr for p in unconfirmed_advices for pr in p.provenance],
                )
            )
        elif duplicate_entries:
            bank_status = "duplicate_only"
        else:
            bank_status = "none_present"

        summary = PaymentEvidenceSummary(
            confirmed_bank_settlements=confirmed_settlements,
            unconfirmed_payment_advices=unconfirmed_advices,
            duplicate_utr_entries=duplicate_entries,
            reported_secondary_payments=reported_secondary,
            distinct_utr_references=distinct_utrs,
            bank_confirmation_status=bank_status,  # type: ignore[arg-type]
        )
        return summary, discrepancies, questions

    # ------------------------------------------------------------------
    # D. Holds & Deductions Helper (Never Subtracted from Invoice)
    # ------------------------------------------------------------------

    def _build_holds_summary(
        self,
        *,
        docs: Sequence[DocumentNode],
        evidence_by_doc: dict[str, list[EvidenceNode]],
        scope: str,
        transaction_id: str | None,
        next_question_id,
    ) -> tuple[HoldsAndDeductionsSummary, list[UnresolvedQuestion]]:
        provisional_holds: list[HoldOrDeductionItem] = []
        approved_deductions: list[HoldOrDeductionItem] = []
        unspecified_holds: list[HoldOrDeductionItem] = []
        questions: list[UnresolvedQuestion] = []

        for doc in docs:
            for ev in evidence_by_doc.get(doc.document_id, []):
                if ev.kind not in (
                    EvidenceNodeKind.PROVISIONAL_HOLD,
                    EvidenceNodeKind.APPROVED_DEDUCTION,
                ):
                    continue
                attrs = ev.attributes
                status_raw = _str_attr(attrs, "agreement_status")
                try:
                    agreement_status = (
                        HoldAgreementStatus(status_raw)
                        if status_raw
                        else HoldAgreementStatus.UNSPECIFIED_OR_DISPUTED
                    )
                except ValueError:
                    agreement_status = HoldAgreementStatus.UNSPECIFIED_OR_DISPUTED

                is_approved = (
                    ev.kind == EvidenceNodeKind.APPROVED_DEDUCTION
                    and agreement_status == HoldAgreementStatus.APPROVED_DEDUCTION
                    and _bool_attr(attrs, "is_agreed_deduction") is True
                    and _bool_attr(attrs, "is_provisional") is False
                )

                confidence = (
                    EvidenceConfidenceLevel.DIRECT_CONFIRMED_LINKED
                    if (is_approved and doc.match_status == "matched")
                    else (
                        EvidenceConfidenceLevel.DIRECT_UNLINKED
                        if is_approved
                        else EvidenceConfidenceLevel.PROVISIONAL_UNAGREED
                    )
                )

                missing_docs = _str_list_attr(attrs, "missing_supporting_documents")
                item = HoldOrDeductionItem(
                    evidence_node_id=ev.node_id,
                    document_id=doc.document_id,
                    match_status=doc.match_status,
                    amount=_parse_optional_decimal(attrs.get("amount")),
                    currency_raw=_str_attr(attrs, "currency_raw"),
                    currency_iso=_str_attr(attrs, "currency_iso"),
                    reason=_str_attr(attrs, "reason"),
                    agreement_status=(
                        HoldAgreementStatus.APPROVED_DEDUCTION
                        if is_approved
                        else agreement_status
                    ),
                    is_provisional=_bool_attr(attrs, "is_provisional"),
                    is_agreed_deduction=_bool_attr(attrs, "is_agreed_deduction"),
                    missing_supporting_documents=missing_docs,
                    confidence=confidence,
                    epistemic_status=ev.epistemic_status,
                    provenance=list(ev.provenance),
                )

                if is_approved:
                    approved_deductions.append(item)
                elif agreement_status == HoldAgreementStatus.PROVISIONAL_UNAGREED:
                    provisional_holds.append(item)
                    amt_text = _format_decimal(item.amount) if item.amount is not None else "unspecified"
                    cur_text = item.currency_iso or item.currency_raw or ""
                    questions.append(
                        UnresolvedQuestion(
                            question_id=next_question_id(),
                            category="provisional_hold_resolution",
                            priority="high",
                            scope=scope,  # type: ignore[arg-type]
                            transaction_id=transaction_id,
                            related_document_ids=[doc.document_id],
                            question=(
                                f"Is the provisional hold of {cur_text} {amt_text} on "
                                f"{doc.document_id} supported by agreed deduction evidence?"
                            ).strip(),
                            reason=(
                                "Source correspondence explicitly states the hold is provisional "
                                "and not an agreed deduction."
                            ),
                            required_evidence=missing_docs or ["debit_note", "approved_deduction_calculation"],
                            provenance=list(ev.provenance),
                        )
                    )
                else:
                    unspecified_holds.append(item)

        summary = HoldsAndDeductionsSummary(
            provisional_holds=provisional_holds,
            approved_deductions=approved_deductions,
            unspecified_or_disputed_holds=unspecified_holds,
        )
        return summary, questions

    # ------------------------------------------------------------------
    # E. Unresolved Evidence Section Builder (Unmatched Docs ONLY)
    # ------------------------------------------------------------------

    def _build_unresolved_evidence_section(
        self,
        *,
        unmatched_doc_nodes: list[DocumentNode],
        evidence_by_doc: dict[str, list[EvidenceNode]],
        uncertainties_by_doc: dict[str, list[ContradictionOrUncertaintyNode]],
        missing_by_target: dict[str, list[MissingEvidenceRequirement]],
        cand_txn_edges_by_doc_node: dict[str, list[CandidateEdge]],
        conflicts: list[ContradictionOrUncertaintyNode],
        global_utr_registry: dict[tuple[str, str], list[DuplicateUtrOccurrence]],
        next_discrepancy_id,
        next_question_id,
    ) -> UnresolvedEvidenceSection:
        unmatched_overviews: list[UnmatchedDocumentRelevance] = []
        delivery_records: list[DeliveryEvidenceRecord] = []
        discrepancies: list[ReconciliationDiscrepancy] = []
        missing_reqs: list[MissingEvidenceRequirement] = []
        questions: list[UnresolvedQuestion] = []

        unmatched_id_set = {d.document_id for d in unmatched_doc_nodes}

        for doc in unmatched_doc_nodes:
            cand_edges = cand_txn_edges_by_doc_node.get(doc.node_id, [])
            cand_txn_ids = sorted(
                {
                    e.target_node_id.removeprefix("node:txn:")
                    for e in cand_edges
                    if e.target_node_id.startswith("node:txn:")
                }
            )
            signals = list(
                dict.fromkeys(sig for e in cand_edges for sig in e.supporting_signals)
            )
            unmatched_overviews.append(
                UnmatchedDocumentRelevance(
                    document_id=doc.document_id,
                    bundle_id=doc.bundle_id,
                    source_filename=doc.source_filename,
                    document_type=doc.document_type,
                    page_numbers=list(doc.page_numbers),
                    unmatched_reason=doc.unmatched_reason,
                    explicit_references=list(doc.explicit_references),
                    candidate_transaction_ids=cand_txn_ids,
                    candidate_supporting_signals=signals,
                    provenance=doc.provenance,
                )
            )

            missing_reqs.extend(missing_by_target.get(doc.node_id, []))

            if doc.document_type in PRIMARY_DELIVERY_TYPES:
                record, dlv_discs, dlv_qs = self._build_delivery_record(
                    doc=doc,
                    evidence_nodes=evidence_by_doc.get(doc.document_id, []),
                    uncertainties=uncertainties_by_doc.get(doc.document_id, []),
                    scope="unresolved_evidence",
                    transaction_id=None,
                    next_discrepancy_id=next_discrepancy_id,
                    next_question_id=next_question_id,
                )
                delivery_records.append(record)
                discrepancies.extend(dlv_discs)
                questions.extend(dlv_qs)

            # Raise linking question for unmatched correspondence if candidate transaction exists
            if (
                doc.document_type in (DocumentType.BUYER_EMAIL, DocumentType.SUPPLIER_EMAIL)
                and cand_txn_ids
            ):
                questions.append(
                    UnresolvedQuestion(
                        question_id=next_question_id(),
                        category="link_unmatched_correspondence",
                        priority="medium",
                        scope="unresolved_evidence",
                        transaction_id=None,
                        related_document_ids=[doc.document_id],
                        question=(
                            f"Does unmatched correspondence {doc.document_id} apply to candidate "
                            f"transaction(s) {cand_txn_ids}?"
                        ),
                        reason=(
                            doc.unmatched_reason
                            or "Correspondence has no explicit transaction reference."
                        ),
                        required_evidence=["explicit_transaction_reference"],
                        provenance=[doc.provenance],
                    )
                )

        payment_summary, pay_discs, pay_qs = self._build_payment_summary(
            docs=unmatched_doc_nodes,
            evidence_by_doc=evidence_by_doc,
            scope="unresolved_evidence",
            transaction_id=None,
            global_utr_registry=global_utr_registry,
            next_discrepancy_id=next_discrepancy_id,
            next_question_id=next_question_id,
        )
        discrepancies.extend(pay_discs)
        questions.extend(pay_qs)

        holds_summary, hold_qs = self._build_holds_summary(
            docs=unmatched_doc_nodes,
            evidence_by_doc=evidence_by_doc,
            scope="unresolved_evidence",
            transaction_id=None,
            next_question_id=next_question_id,
        )
        questions.extend(hold_qs)

        reported_secondary = self._collect_reported_secondary_evidence(
            docs=unmatched_doc_nodes,
            evidence_by_doc=evidence_by_doc,
        )

        # Conflicts involving only unmatched documents
        for conflict in conflicts:
            if conflict.related_document_ids and all(
                d_id in unmatched_id_set for d_id in conflict.related_document_ids
            ):
                discrepancies.append(
                    ReconciliationDiscrepancy(
                        discrepancy_id=next_discrepancy_id(),
                        category=DiscrepancyCategory.CONFLICTING_REFERENCE,
                        scope="unresolved_evidence",
                        transaction_id=None,
                        document_ids=list(conflict.related_document_ids),
                        description=conflict.description,
                        confidence=EvidenceConfidenceLevel.DIRECT_UNLINKED,
                        epistemic_status="conflicting_evidence",
                        provenance=list(conflict.provenance),
                    )
                )

        return UnresolvedEvidenceSection(
            unmatched_documents=unmatched_overviews,
            delivery_records=delivery_records,
            payment_evidence=payment_summary,
            holds_and_deductions=holds_summary,
            reported_secondary_evidence=reported_secondary,
            discrepancies=discrepancies,
            missing_evidence_requirements=missing_reqs,
            unresolved_questions=questions,
        )

    @staticmethod
    def _collect_reported_secondary_evidence(
        *,
        docs: Sequence[DocumentNode],
        evidence_by_doc: dict[str, list[EvidenceNode]],
    ) -> list[ReportedSecondaryEvidenceItem]:
        items: list[ReportedSecondaryEvidenceItem] = []
        for doc in docs:
            for ev in evidence_by_doc.get(doc.document_id, []):
                if ev.evidence_origin == EvidenceOrigin.REPORTED_SECONDARY:
                    items.append(
                        ReportedSecondaryEvidenceItem(
                            evidence_node_id=ev.node_id,
                            document_id=doc.document_id,
                            kind=ev.kind.value,
                            label=ev.label,
                            reported_source_note=ev.reported_source_note,
                            attributes=dict(ev.attributes),
                            provenance=list(ev.provenance),
                        )
                    )
        return items
