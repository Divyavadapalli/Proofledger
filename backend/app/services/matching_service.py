"""Deterministic cross-document evidence matching service (zero LLM calls, zero DB writes).

Design guarantees:
- Links documents ONLY via exact canonical explicit references (PO, Invoice, Challan, UTR).
- Never auto-merges documents based on party names, dates, amounts, or descriptions alone.
- Never silently merges separator-normalised candidate reference matches.
- Preserves incomplete transaction groups and explains every unmatched document.
- Never calculates payable amounts, balances, or legal/accounting determinations.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from app.models.documents import (
    DocumentExtractionResponse,
    DocumentType,
    UncertaintyCategory,
)
from app.models.matching import (
    AmbiguousMatch,
    ConflictType,
    CurrencyParseStatus,
    DateParseStatus,
    DocumentLink,
    EvidenceObservation,
    HoldAgreementStatus,
    LinkStatus,
    MatchConfidence,
    MatchConflict,
    MatchedTransactionGroup,
    MatchingResponse,
    MatchRule,
    MissingEvidenceItem,
    NormalizedDocument,
    NormalizedReference,
    ObservationType,
    PaymentConfirmationClass,
    ProvenanceRef,
    ReferenceType,
    UnmatchedDocument,
)
from app.services.normalisation_service import EvidenceNormaliser

LINKABLE_REFERENCE_TYPES: dict[ReferenceType, MatchRule] = {
    ReferenceType.PURCHASE_ORDER: MatchRule.EXACT_PO_REFERENCE,
    ReferenceType.INVOICE: MatchRule.EXACT_INVOICE_REFERENCE,
    ReferenceType.CHALLAN: MatchRule.EXACT_CHALLAN_REFERENCE,
    ReferenceType.PAYMENT_UTR: MatchRule.EXACT_PAYMENT_UTR_REFERENCE,
}

PRIMARY_DOC_TYPE_GROUPS: dict[DocumentType, str] = {
    DocumentType.PURCHASE_ORDER: "purchase_order",
    DocumentType.SUPPLIER_INVOICE: "invoice",
    DocumentType.TAX_INVOICE: "invoice",
    DocumentType.DELIVERY_CHALLAN: "delivery_receipt",
    DocumentType.WAREHOUSE_RECEIPT: "delivery_receipt",
    DocumentType.DELIVERY_CHALLAN_AND_WAREHOUSE_RECEIPT: "delivery_receipt",
}


class CrossDocumentMatcher:
    """Deterministically normalises and matches v2.0 extraction bundles into evidence groups."""

    def __init__(self, normaliser: EvidenceNormaliser | None = None) -> None:
        self._normaliser = normaliser or EvidenceNormaliser()

    def match_bundles(
        self,
        bundles: Sequence[DocumentExtractionResponse],
    ) -> MatchingResponse:
        """Normalise and match documents across one or more v2.0 extraction bundles."""
        normalized_docs = self._normaliser.normalize_bundles(bundles)
        return self.match_normalized_documents(
            normalized_docs,
            input_bundle_count=len(bundles),
        )

    def match_normalized_documents(
        self,
        documents: Sequence[NormalizedDocument],
        *,
        input_bundle_count: int = 1,
    ) -> MatchingResponse:
        """Evaluate explicit links, detect conflicts/ambiguities, and build evidence groups."""
        docs = list(documents)
        doc_by_id = {doc.document_id: doc for doc in docs}
        doc_order = {doc.document_id: idx for idx, doc in enumerate(docs)}

        all_links: list[DocumentLink] = []
        all_conflicts: list[MatchConflict] = []
        all_ambiguities: list[AmbiguousMatch] = []
        pipeline_warnings: list[str] = []

        link_counter = 0
        conflict_counter = 0
        ambiguity_counter = 0

        def next_link_id() -> str:
            nonlocal link_counter
            link_counter += 1
            return f"link_{link_counter}"

        def next_conflict_id() -> str:
            nonlocal conflict_counter
            conflict_counter += 1
            return f"conflict_{conflict_counter}"

        def next_ambiguity_id() -> str:
            nonlocal ambiguity_counter
            ambiguity_counter += 1
            return f"amb_{ambiguity_counter}"

        # Collect document-level normalisation and extraction warnings into pipeline warnings.
        for doc in docs:
            for w in doc.extraction_warnings:
                pipeline_warnings.append(f"[{doc.document_id}] {w}")
            for w in doc.normalisation_warnings:
                pipeline_warnings.append(f"[{doc.document_id}] {w}")

        # Index linkable references per document.
        linkable_refs_by_doc: dict[str, list[NormalizedReference]] = {
            doc.document_id: [
                ref for ref in doc.references if ref.reference_type in LINKABLE_REFERENCE_TYPES
            ]
            for doc in docs
        }
        po_refs_by_doc: dict[str, set[str]] = {
            doc.document_id: {
                ref.canonical
                for ref in doc.references
                if ref.reference_type == ReferenceType.PURCHASE_ORDER
            }
            for doc in docs
        }

        # ------------------------------------------------------------------
        # Step 1: Pairwise explicit-reference evaluation & separator-drift candidates
        # ------------------------------------------------------------------
        pair_separator_candidates: dict[str, list[tuple[str, NormalizedReference, NormalizedReference]]] = defaultdict(list)

        for i in range(len(docs)):
            for j in range(i + 1, len(docs)):
                doc_a = docs[i]
                doc_b = docs[j]
                refs_a = linkable_refs_by_doc[doc_a.document_id]
                refs_b = linkable_refs_by_doc[doc_b.document_id]

                matched_ref_types_for_pair: set[tuple[ReferenceType, str]] = set()
                has_exact_match_on_type: set[ReferenceType] = set()

                # Exact canonical reference matches
                for ref_a in refs_a:
                    for ref_b in refs_b:
                        if ref_a.reference_type != ref_b.reference_type:
                            continue
                        if ref_a.canonical != ref_b.canonical:
                            continue

                        dedup_key = (ref_a.reference_type, ref_a.canonical)
                        if dedup_key in matched_ref_types_for_pair:
                            continue
                        matched_ref_types_for_pair.add(dedup_key)
                        has_exact_match_on_type.add(ref_a.reference_type)

                        match_rule = LINKABLE_REFERENCE_TYPES[ref_a.reference_type]
                        pair_prov = [ref_a.provenance, ref_b.provenance]
                        link_warnings = self._shared_page_warnings(doc_a, doc_b)

                        # Guard A: Party mismatch on shared reference
                        party_mismatch = self._detect_party_mismatch(doc_a, doc_b)
                        if party_mismatch is not None:
                            all_conflicts.append(
                                MatchConflict(
                                    conflict_id=next_conflict_id(),
                                    conflict_type=ConflictType.PARTY_MISMATCH_ON_SHARED_REFERENCE,
                                    document_ids=[doc_a.document_id, doc_b.document_id],
                                    description=(
                                        f"Documents {doc_a.document_id} and {doc_b.document_id} share "
                                        f"{ref_a.reference_type.value} '{ref_a.canonical}' but have "
                                        f"conflicting party details ({party_mismatch}); link blocked."
                                    ),
                                    provenance=pair_prov,
                                )
                            )
                            all_links.append(
                                DocumentLink(
                                    link_id=next_link_id(),
                                    source_document_id=doc_a.document_id,
                                    target_document_id=doc_b.document_id,
                                    match_rule=match_rule,
                                    matched_reference_type=ref_a.reference_type,
                                    matched_value=ref_a.canonical,
                                    status=LinkStatus.CONFLICTING,
                                    confidence=MatchConfidence.CONFLICTING,
                                    rule_basis=(
                                        f"Blocked {match_rule.value} on '{ref_a.canonical}' due to "
                                        f"party mismatch ({party_mismatch})."
                                    ),
                                    provenance=pair_prov,
                                    warnings=link_warnings,
                                )
                            )
                            continue

                        # Guard B: Conflicting PO references across two documents linked by another ref
                        po_a = po_refs_by_doc[doc_a.document_id]
                        po_b = po_refs_by_doc[doc_b.document_id]
                        if po_a and po_b and po_a.isdisjoint(po_b):
                            all_conflicts.append(
                                MatchConflict(
                                    conflict_id=next_conflict_id(),
                                    conflict_type=ConflictType.CONFLICTING_CROSS_REFERENCES,
                                    document_ids=[doc_a.document_id, doc_b.document_id],
                                    description=(
                                        f"Documents {doc_a.document_id} (PO {sorted(po_a)}) and "
                                        f"{doc_b.document_id} (PO {sorted(po_b)}) share "
                                        f"{ref_a.reference_type.value} '{ref_a.canonical}' but cite "
                                        "conflicting purchase order references; link blocked."
                                    ),
                                    provenance=pair_prov,
                                )
                            )
                            all_links.append(
                                DocumentLink(
                                    link_id=next_link_id(),
                                    source_document_id=doc_a.document_id,
                                    target_document_id=doc_b.document_id,
                                    match_rule=match_rule,
                                    matched_reference_type=ref_a.reference_type,
                                    matched_value=ref_a.canonical,
                                    status=LinkStatus.CONFLICTING,
                                    confidence=MatchConfidence.CONFLICTING,
                                    rule_basis=(
                                        f"Blocked {match_rule.value} on '{ref_a.canonical}' due to "
                                        "disjoint purchase order references."
                                    ),
                                    provenance=pair_prov,
                                    warnings=link_warnings,
                                )
                            )
                            continue

                        # Guard C: Duplicate primary document reference (e.g. two invoices with same invoice no)
                        if self._is_duplicate_primary_reference(doc_a, doc_b, ref_a.reference_type, ref_a.canonical):
                            all_conflicts.append(
                                MatchConflict(
                                    conflict_id=next_conflict_id(),
                                    conflict_type=ConflictType.DUPLICATE_DOCUMENT_REFERENCE,
                                    document_ids=[doc_a.document_id, doc_b.document_id],
                                    description=(
                                        f"Documents {doc_a.document_id} ({doc_a.document_type.value}) and "
                                        f"{doc_b.document_id} ({doc_b.document_type.value}) both declare "
                                        f"the same primary {ref_a.reference_type.value} reference "
                                        f"'{ref_a.canonical}'."
                                    ),
                                    provenance=pair_prov,
                                )
                            )

                        all_links.append(
                            DocumentLink(
                                link_id=next_link_id(),
                                source_document_id=doc_a.document_id,
                                target_document_id=doc_b.document_id,
                                match_rule=match_rule,
                                matched_reference_type=ref_a.reference_type,
                                matched_value=ref_a.canonical,
                                status=LinkStatus.LINKED,
                                confidence=MatchConfidence.HIGH_EXPLICIT_REFERENCE,
                                rule_basis=(
                                    f"Exact canonical match via {match_rule.value} on "
                                    f"'{ref_a.canonical}' with no party or PO conflict."
                                ),
                                provenance=pair_prov,
                                warnings=link_warnings,
                            )
                        )

                # Separator-normalised candidate matches (NEVER silently merged)
                seen_sep_keys: set[tuple[ReferenceType, str]] = set()
                for ref_a in refs_a:
                    if ref_a.reference_type in has_exact_match_on_type:
                        continue
                    for ref_b in refs_b:
                        if ref_a.reference_type != ref_b.reference_type:
                            continue
                        if not ref_a.alphanumeric_key or ref_a.alphanumeric_key != ref_b.alphanumeric_key:
                            continue
                        if ref_a.canonical == ref_b.canonical:
                            continue

                        sep_key = (ref_a.reference_type, ref_a.alphanumeric_key)
                        if sep_key in seen_sep_keys:
                            continue
                        seen_sep_keys.add(sep_key)

                        pair_prov = [ref_a.provenance, ref_b.provenance]
                        all_links.append(
                            DocumentLink(
                                link_id=next_link_id(),
                                source_document_id=doc_a.document_id,
                                target_document_id=doc_b.document_id,
                                match_rule=MatchRule.SEPARATOR_NORMALIZED_CANDIDATE,
                                matched_reference_type=ref_a.reference_type,
                                matched_value=ref_a.alphanumeric_key,
                                status=LinkStatus.CANDIDATE_AMBIGUOUS,
                                confidence=MatchConfidence.CANDIDATE_SEPARATOR_DRIFT,
                                rule_basis=(
                                    f"Candidate only: {ref_a.reference_type.value} references "
                                    f"'{ref_a.canonical}' and '{ref_b.canonical}' match only after "
                                    "stripping separators; not auto-merged."
                                ),
                                provenance=pair_prov,
                                warnings=self._shared_page_warnings(doc_a, doc_b),
                            )
                        )
                        pair_separator_candidates[doc_a.document_id].append((doc_b.document_id, ref_a, ref_b))
                        pair_separator_candidates[doc_b.document_id].append((doc_a.document_id, ref_b, ref_a))

        # ------------------------------------------------------------------
        # Step 2: Quarantine bridge documents that would merge disjoint PO clusters
        # ------------------------------------------------------------------
        self._quarantine_conflicting_bridges(
            docs=docs,
            po_refs_by_doc=po_refs_by_doc,
            all_links=all_links,
            all_conflicts=all_conflicts,
            next_conflict_id=next_conflict_id,
        )

        # ------------------------------------------------------------------
        # Step 3: Build connected components from validated LINKED edges ONLY
        # ------------------------------------------------------------------
        adjacency: dict[str, set[str]] = defaultdict(set)
        linked_edges = [link for link in all_links if link.status == LinkStatus.LINKED]
        for link in linked_edges:
            adjacency[link.source_document_id].add(link.target_document_id)
            adjacency[link.target_document_id].add(link.source_document_id)

        visited: set[str] = set()
        components: list[list[str]] = []
        for doc in docs:
            doc_id = doc.document_id
            if doc_id in visited:
                continue
            stack = [doc_id]
            comp: list[str] = []
            while stack:
                curr = stack.pop()
                if curr in visited:
                    continue
                visited.add(curr)
                comp.append(curr)
                for nxt in adjacency[curr]:
                    if nxt not in visited:
                        stack.append(nxt)
            comp.sort(key=lambda d_id: doc_order[d_id])
            components.append(comp)

        grouped_components = [comp for comp in components if len(comp) >= 2]
        grouped_components.sort(key=lambda comp: doc_order[comp[0]])

        doc_to_group_id: dict[str, str] = {}
        transaction_groups: list[MatchedTransactionGroup] = []

        for group_idx, comp_doc_ids in enumerate(grouped_components, start=1):
            txn_id = f"txn_{group_idx}"
            for d_id in comp_doc_ids:
                doc_to_group_id[d_id] = txn_id

            comp_docs = [doc_by_id[d_id] for d_id in comp_doc_ids]
            comp_set = set(comp_doc_ids)
            group_links = [
                link
                for link in all_links
                if link.source_document_id in comp_set and link.target_document_id in comp_set
            ]
            group_conflicts = [
                c for c in all_conflicts if any(d_id in comp_set for d_id in c.document_ids)
            ]

            group, currency_conflicts = self._build_transaction_group(
                transaction_id=txn_id,
                docs=comp_docs,
                links=group_links,
                conflicts=group_conflicts,
                next_conflict_id=next_conflict_id,
            )
            all_conflicts.extend(currency_conflicts)
            transaction_groups.append(group)

        # ------------------------------------------------------------------
        # Step 4: Preserve unmatched documents & non-auto-linked candidates
        # ------------------------------------------------------------------
        unmatched_documents: list[UnmatchedDocument] = []
        unmatched_ids = [
            comp[0] for comp in components if len(comp) == 1
        ]
        unmatched_ids.sort(key=lambda d_id: doc_order[d_id])

        # Record separator-drift ambiguities (never auto-merged)
        recorded_sep_pairs: set[tuple[str, str, str]] = set()
        for link in all_links:
            if link.status != LinkStatus.CANDIDATE_AMBIGUOUS:
                continue
            pair_sig = (
                min(link.source_document_id, link.target_document_id),
                max(link.source_document_id, link.target_document_id),
                link.matched_value or "",
            )
            if pair_sig in recorded_sep_pairs:
                continue
            recorded_sep_pairs.add(pair_sig)

            target_group_ids = sorted(
                {
                    doc_to_group_id[d_id]
                    for d_id in (link.source_document_id, link.target_document_id)
                    if d_id in doc_to_group_id
                }
            )
            all_ambiguities.append(
                AmbiguousMatch(
                    ambiguity_id=next_ambiguity_id(),
                    document_id=link.source_document_id,
                    candidate_document_ids=[link.target_document_id],
                    candidate_group_ids=target_group_ids,
                    match_rule=MatchRule.SEPARATOR_NORMALIZED_CANDIDATE,
                    confidence=MatchConfidence.CANDIDATE_SEPARATOR_DRIFT,
                    auto_linked=False,
                    reason=link.rule_basis,
                    provenance=link.provenance,
                )
            )

        for u_id in unmatched_ids:
            u_doc = doc_by_id[u_id]
            u_refs = linkable_refs_by_doc[u_id]
            u_explicit_ref_labels = [
                f"{r.reference_type.value}:{r.canonical}" for r in u_refs
            ]

            has_conflicting_link = any(
                link.status == LinkStatus.CONFLICTING
                and u_id in (link.source_document_id, link.target_document_id)
                for link in all_links
            )
            sep_neighbors = pair_separator_candidates.get(u_id, [])
            candidate_groups_set: set[str] = set()
            for neighbor_id, _, _ in sep_neighbors:
                if neighbor_id in doc_to_group_id:
                    candidate_groups_set.add(doc_to_group_id[neighbor_id])

            # Party-signal-only candidate detection (NEVER auto-linked!)
            party_candidate_groups: list[str] = []
            party_candidate_docs: list[str] = []
            for group in transaction_groups:
                group_docs = [doc_by_id[d_id] for d_id in group.document_ids]
                if self._has_party_signal_match(u_doc, group_docs):
                    party_candidate_groups.append(group.transaction_id)
                    candidate_groups_set.add(group.transaction_id)

            for other_id in unmatched_ids:
                if other_id == u_id:
                    continue
                if self._has_party_signal_match(u_doc, [doc_by_id[other_id]]):
                    party_candidate_docs.append(other_id)

            if party_candidate_groups or party_candidate_docs:
                prov = self._party_provenance(u_doc)
                all_ambiguities.append(
                    AmbiguousMatch(
                        ambiguity_id=next_ambiguity_id(),
                        document_id=u_id,
                        candidate_document_ids=party_candidate_docs,
                        candidate_group_ids=party_candidate_groups,
                        match_rule=MatchRule.PARTY_SIGNAL_ONLY,
                        confidence=MatchConfidence.LOW_PARTY_SIGNAL_ONLY,
                        auto_linked=False,
                        reason=(
                            "No explicit shared reference connects this document; buyer/supplier "
                            "name similarity alone is never auto-linked."
                        ),
                        provenance=prov,
                    )
                )

            if has_conflicting_link:
                reason = (
                    "Could not be linked because shared reference(s) conflicted with party "
                    "details or cross-document purchase order references."
                )
            elif sep_neighbors:
                reason = (
                    "Could not be linked because only separator-normalised candidate reference "
                    "matches were found; separator-drifted references are never silently merged."
                )
            elif u_explicit_ref_labels:
                reason = (
                    "Explicit reference(s) present on this document did not match any other "
                    "document; buyer/supplier names, amounts, dates, or descriptions are never "
                    "auto-linked."
                )
            else:
                reason = (
                    "Document contains no explicit purchase_order, invoice, challan, or "
                    "payment_utr reference connecting it to another document; buyer/supplier "
                    "names, amounts, dates, or descriptions are never auto-linked."
                )

            unmatched_documents.append(
                UnmatchedDocument(
                    document_id=u_doc.document_id,
                    bundle_id=u_doc.bundle_id,
                    source_filename=u_doc.source_filename,
                    document_type=u_doc.document_type,
                    page_numbers=list(u_doc.page_numbers),
                    reason=reason,
                    explicit_references_present=u_explicit_ref_labels,
                    candidate_group_ids=sorted(candidate_groups_set),
                    provenance=[
                        ProvenanceRef(
                            bundle_id=u_doc.bundle_id,
                            source_filename=u_doc.source_filename,
                            document_id=u_doc.document_id,
                            original_document_id=u_doc.original_document_id,
                            source_pages=list(u_doc.page_numbers),
                            field_path="document",
                            source_text=u_doc.document_type_label,
                        )
                    ],
                )
            )

        return MatchingResponse(
            schema_version="1.0",
            input_bundle_count=input_bundle_count,
            input_document_count=len(docs),
            normalized_documents=docs,
            transaction_groups=transaction_groups,
            unmatched_documents=unmatched_documents,
            ambiguous_matches=all_ambiguities,
            conflicts=all_conflicts,
            warnings=pipeline_warnings,
        )

    def _quarantine_conflicting_bridges(
        self,
        *,
        docs: Sequence[NormalizedDocument],
        po_refs_by_doc: dict[str, set[str]],
        all_links: list[DocumentLink],
        all_conflicts: list[MatchConflict],
        next_conflict_id,
    ) -> None:
        """Prevent a single multi-reference document from force-merging disjoint PO clusters."""
        # A document citing 2+ distinct POs that each link to separate single-PO documents
        # would transitively merge distinct transactions; quarantine those links as conflicting.
        doc_ids_by_single_po: dict[str, set[str]] = defaultdict(set)
        for doc in docs:
            po_set = po_refs_by_doc[doc.document_id]
            if len(po_set) == 1:
                only_po = next(iter(po_set))
                doc_ids_by_single_po[only_po].add(doc.document_id)

        for doc in docs:
            d_id = doc.document_id
            incident_linked = [
                link
                for link in all_links
                if link.status == LinkStatus.LINKED
                and d_id in (link.source_document_id, link.target_document_id)
            ]
            if len(incident_linked) < 2:
                continue

            neighbor_single_pos: set[str] = set()
            neighbor_ids: list[str] = []
            for link in incident_linked:
                other = (
                    link.target_document_id
                    if link.source_document_id == d_id
                    else link.source_document_id
                )
                other_pos = po_refs_by_doc[other]
                if len(other_pos) == 1:
                    neighbor_single_pos.add(next(iter(other_pos)))
                    neighbor_ids.append(other)

            if len(neighbor_single_pos) >= 2:
                prov: list[ProvenanceRef] = []
                for link in incident_linked:
                    link.status = LinkStatus.CONFLICTING
                    link.confidence = MatchConfidence.CONFLICTING
                    link.rule_basis = (
                        f"Quarantined bridge link on {d_id}: connecting documents from "
                        f"distinct purchase orders {sorted(neighbor_single_pos)} is blocked."
                    )
                    prov.extend(link.provenance)

                all_conflicts.append(
                    MatchConflict(
                        conflict_id=next_conflict_id(),
                        conflict_type=ConflictType.CONFLICTING_CROSS_REFERENCES,
                        document_ids=[d_id, *sorted(set(neighbor_ids))],
                        description=(
                            f"Document {d_id} references conflicting purchase orders "
                            f"{sorted(neighbor_single_pos)} across separate documents; "
                            "links were quarantined instead of force-merging transactions."
                        ),
                        provenance=prov,
                    )
                )

    def _build_transaction_group(
        self,
        *,
        transaction_id: str,
        docs: list[NormalizedDocument],
        links: list[DocumentLink],
        conflicts: list[MatchConflict],
        next_conflict_id,
    ) -> tuple[MatchedTransactionGroup, list[MatchConflict]]:
        purchase_orders: list[str] = []
        invoices: list[str] = []
        delivery_receipts: list[str] = []
        payment_advices: list[str] = []
        bank_confirmations: list[str] = []
        correspondence: list[str] = []
        other_documents: list[str] = []

        unconfirmed_payment_advices = []
        confirmed_bank_settlements = []
        provisional_holds = []
        approved_deductions = []

        observations: list[EvidenceObservation] = []
        missing_evidence: list[MissingEvidenceItem] = []
        new_conflicts: list[MatchConflict] = []

        # Collect anchor references from LINKED edges.
        anchor_refs: list[NormalizedReference] = []
        seen_anchors: set[tuple[ReferenceType, str]] = set()
        linked_pairs = {
            (link.matched_reference_type, link.matched_value)
            for link in links
            if link.status == LinkStatus.LINKED
            and link.matched_reference_type is not None
            and link.matched_value is not None
        }
        for doc in docs:
            for ref in doc.references:
                key = (ref.reference_type, ref.canonical)
                if key in linked_pairs and key not in seen_anchors:
                    seen_anchors.add(key)
                    anchor_refs.append(ref)

        # Categorize documents and gather epistemically separated evidence.
        currencies_seen: dict[str, list[ProvenanceRef]] = defaultdict(list)
        quantity_records: list[tuple[str, str, ProvenanceRef]] = []
        explicitly_cited_missing: dict[str, list[ProvenanceRef]] = defaultdict(list)
        has_non_tax_invoice_disclaimer = False
        has_valid_tax_invoice = False

        for doc in docs:
            d_id = doc.document_id
            dt = doc.document_type

            if dt == DocumentType.PURCHASE_ORDER:
                purchase_orders.append(d_id)
            elif dt in (DocumentType.SUPPLIER_INVOICE, DocumentType.TAX_INVOICE):
                invoices.append(d_id)
                if dt == DocumentType.TAX_INVOICE:
                    has_valid_tax_invoice = True
            elif dt in (
                DocumentType.DELIVERY_CHALLAN,
                DocumentType.WAREHOUSE_RECEIPT,
                DocumentType.DELIVERY_CHALLAN_AND_WAREHOUSE_RECEIPT,
            ):
                delivery_receipts.append(d_id)
            elif dt == DocumentType.PAYMENT_ADVICE:
                payment_advices.append(d_id)
            elif dt == DocumentType.BANK_CONFIRMATION:
                bank_confirmations.append(d_id)
            elif dt in (DocumentType.BUYER_EMAIL, DocumentType.SUPPLIER_EMAIL):
                correspondence.append(d_id)
            else:
                other_documents.append(d_id)

            # Shared-page contamination risk propagation
            if doc.shares_page_with_other_documents:
                observations.append(
                    EvidenceObservation(
                        observation_type=ObservationType.SHARED_PAGE_CONTAMINATION_RISK,
                        description=(
                            f"Document {d_id} shares PDF page(s) {doc.page_numbers} with another "
                            "document; extracted references and fields are not strictly page-isolated."
                        ),
                        document_ids=[d_id],
                        provenance=[
                            ProvenanceRef(
                                bundle_id=doc.bundle_id,
                                source_filename=doc.source_filename,
                                document_id=d_id,
                                original_document_id=doc.original_document_id,
                                source_pages=list(doc.page_numbers),
                                field_path="shares_page_with_other_documents",
                                source_text=doc.region_hint,
                            )
                        ],
                    )
                )

            # Check dates for ambiguity
            for dt_obj in [
                doc.document_date,
                doc.delivery_due_date,
                doc.delivery.dispatch_date if doc.delivery else None,
                doc.delivery.receipt_date if doc.delivery else None,
                doc.communication.sent_date if doc.communication else None,
                *[p.payment_date for p in doc.payments],
            ]:
                if dt_obj is not None and dt_obj.parse_status == DateParseStatus.AMBIGUOUS:
                    observations.append(
                        EvidenceObservation(
                            observation_type=ObservationType.AMBIGUOUS_DATE,
                            description=(
                                f"Ambiguous numeric date '{dt_obj.raw}' on {d_id} was kept unparsed."
                            ),
                            document_ids=[d_id],
                            provenance=[dt_obj.provenance],
                        )
                    )

            # Check transaction quantities & currencies
            if doc.transaction is not None:
                if doc.transaction.currency is not None:
                    cur = doc.transaction.currency
                    if cur.iso_code:
                        currencies_seen[cur.iso_code].append(cur.provenance)
                    elif cur.parse_status == CurrencyParseStatus.AMBIGUOUS_SYMBOL:
                        observations.append(
                            EvidenceObservation(
                                observation_type=ObservationType.AMBIGUOUS_CURRENCY,
                                description=(
                                    f"Ambiguous currency symbol '{cur.raw}' on {d_id} was not auto-mapped."
                                ),
                                document_ids=[d_id],
                                provenance=[cur.provenance],
                            )
                        )
                for item in doc.transaction.line_items:
                    if item.quantity is not None:
                        quantity_records.append(
                            (
                                f"{dt.value} line item",
                                str(item.quantity.value.normalize()),
                                item.quantity.provenance,
                            )
                        )

            # Check non-tax invoice disclaimers
            for disclaimer in doc.document_disclaimers:
                if "not a valid tax invoice" in disclaimer.lower():
                    has_non_tax_invoice_disclaimer = True
                    has_valid_tax_invoice = False
                    observations.append(
                        EvidenceObservation(
                            observation_type=ObservationType.NON_TAX_DOCUMENT_DISCLAIMER,
                            description=f"Document {d_id} states: {disclaimer}",
                            document_ids=[d_id],
                            provenance=[
                                ProvenanceRef(
                                    bundle_id=doc.bundle_id,
                                    source_filename=doc.source_filename,
                                    document_id=d_id,
                                    original_document_id=doc.original_document_id,
                                    source_pages=list(doc.page_numbers),
                                    field_path="document_metadata.document_disclaimers",
                                    source_text=disclaimer,
                                )
                            ],
                        )
                    )

            # Check delivery observations
            if doc.delivery is not None:
                dlv = doc.delivery
                if dlv.dispatched_quantity is not None:
                    quantity_records.append(
                        (
                            "dispatched",
                            str(dlv.dispatched_quantity.value.normalize()),
                            dlv.dispatched_quantity.provenance,
                        )
                    )
                if dlv.physically_received_quantity is not None:
                    quantity_records.append(
                        (
                            "warehouse physically received",
                            str(dlv.physically_received_quantity.value.normalize()),
                            dlv.physically_received_quantity.provenance,
                        )
                    )
                if dlv.damaged_quantity is not None and dlv.damaged_quantity.value > 0:
                    observations.append(
                        EvidenceObservation(
                            observation_type=ObservationType.DAMAGED_GOODS_NOTED,
                            description=(
                                f"Document {d_id} notes {dlv.damaged_quantity.value.normalize()} "
                                "visibly damaged units."
                            ),
                            document_ids=[d_id],
                            provenance=[dlv.damaged_quantity.provenance],
                        )
                    )
                for lot in dlv.lots:
                    if lot.received_quantity is None or (
                        lot.status_note and "pending" in lot.status_note.lower()
                    ):
                        observations.append(
                            EvidenceObservation(
                                observation_type=ObservationType.PENDING_LOT_COUNT,
                                description=(
                                    f"Document {d_id} lot '{lot.lot_name_raw or 'unknown'}' "
                                    f"has pending/incomplete count ({lot.status_note or 'received_quantity is null'})."
                                ),
                                document_ids=[d_id],
                                provenance=[lot.provenance],
                            )
                        )
                if dlv.acceptance_scope_clause:
                    observations.append(
                        EvidenceObservation(
                            observation_type=ObservationType.RECEIPT_SCOPE_LIMITATION,
                            description=f"Document {d_id} receipt clause: {dlv.acceptance_scope_clause}",
                            document_ids=[d_id],
                            provenance=[
                                ProvenanceRef(
                                    bundle_id=doc.bundle_id,
                                    source_filename=doc.source_filename,
                                    document_id=d_id,
                                    original_document_id=doc.original_document_id,
                                    source_pages=list(doc.page_numbers),
                                    field_path="delivery.acceptance_scope_clause",
                                    source_text=dlv.acceptance_scope_clause,
                                )
                            ],
                        )
                    )
                for missing_doc in dlv.missing_supporting_documents:
                    key = missing_doc.strip().lower()
                    if key:
                        explicitly_cited_missing[key].append(
                            ProvenanceRef(
                                bundle_id=doc.bundle_id,
                                source_filename=doc.source_filename,
                                document_id=d_id,
                                original_document_id=doc.original_document_id,
                                source_pages=list(doc.page_numbers),
                                field_path="delivery.missing_supporting_documents",
                                source_text=missing_doc,
                            )
                        )

            # Epistemic payment separation (NO summing into paid totals!)
            for pay in doc.payments:
                if pay.currency is not None:
                    if pay.currency.iso_code:
                        currencies_seen[pay.currency.iso_code].append(pay.currency.provenance)
                    elif pay.currency.parse_status == CurrencyParseStatus.AMBIGUOUS_SYMBOL:
                        observations.append(
                            EvidenceObservation(
                                observation_type=ObservationType.AMBIGUOUS_CURRENCY,
                                description=(
                                    f"Ambiguous currency symbol '{pay.currency.raw}' on payment "
                                    f"record in {d_id} was not auto-mapped."
                                ),
                                document_ids=[d_id],
                                provenance=[pay.currency.provenance],
                            )
                        )
                if pay.confirmation_class == PaymentConfirmationClass.BANK_CONFIRMED_SETTLEMENT:
                    confirmed_bank_settlements.append(pay)
                else:
                    unconfirmed_payment_advices.append(pay)

            # Epistemic hold / deduction separation
            for hold in doc.holds:
                if hold.currency is not None and hold.currency.iso_code:
                    currencies_seen[hold.currency.iso_code].append(hold.currency.provenance)
                if hold.agreement_status == HoldAgreementStatus.APPROVED_DEDUCTION:
                    approved_deductions.append(hold)
                else:
                    provisional_holds.append(hold)
                    if hold.agreement_status == HoldAgreementStatus.PROVISIONAL_UNAGREED:
                        observations.append(
                            EvidenceObservation(
                                observation_type=ObservationType.PROVISIONAL_HOLD_NOT_AGREED,
                                description=(
                                    f"Document {d_id} states a provisional hold (not an agreed "
                                    f"deduction): {hold.reason or 'unspecified reason'}."
                                ),
                                document_ids=[d_id],
                                provenance=[hold.provenance],
                            )
                        )
                for missing_doc in hold.missing_supporting_documents:
                    key = missing_doc.strip().lower()
                    if key:
                        explicitly_cited_missing[key].append(hold.provenance)

            # Unverified handwritten / unsigned annotations
            for note in doc.uncertainties:
                if note.category in (
                    UncertaintyCategory.HANDWRITTEN_ANNOTATION,
                    UncertaintyCategory.UNSIGNED_OR_UNDATED,
                ):
                    observations.append(
                        EvidenceObservation(
                            observation_type=ObservationType.UNVERIFIED_HANDWRITTEN_ANNOTATION,
                            description=f"Document {d_id}: {note.description}",
                            document_ids=[d_id],
                            provenance=[note.provenance],
                        )
                    )
                    if note.stated_value:
                        clean_val = note.stated_value.replace(",", "").strip()
                        if clean_val.replace(".", "", 1).isdigit():
                            quantity_records.append(
                                ("unverified handwritten annotation", clean_val, note.provenance)
                            )

        # Cross-document neutral quantity contradiction observation
        distinct_quantities = {val for _, val, _ in quantity_records}
        if len(distinct_quantities) > 1:
            summary_parts = [f"{label}={val}" for label, val, _ in quantity_records]
            observations.append(
                EvidenceObservation(
                    observation_type=ObservationType.CONTRADICTORY_QUANTITY_EVIDENCE,
                    description=(
                        "Multiple distinct quantity figures appear across linked evidence "
                        f"({', '.join(summary_parts)}); no accepted quantity is determined."
                    ),
                    document_ids=sorted({p.document_id for _, _, p in quantity_records}),
                    provenance=[p for _, _, p in quantity_records],
                )
            )

        # Cross-document currency discrepancy check
        if len(currencies_seen) > 1:
            all_cur_prov = [p for plist in currencies_seen.values() for p in plist]
            conflict = MatchConflict(
                conflict_id=next_conflict_id(),
                conflict_type=ConflictType.CONFLICTING_CURRENCY,
                document_ids=sorted({p.document_id for p in all_cur_prov}),
                description=(
                    f"Linked documents in {transaction_id} cite conflicting ISO currencies: "
                    f"{sorted(currencies_seen.keys())}."
                ),
                provenance=all_cur_prov,
            )
            new_conflicts.append(conflict)
            conflicts = [*conflicts, conflict]
            observations.append(
                EvidenceObservation(
                    observation_type=ObservationType.CURRENCY_DISCREPANCY,
                    description=conflict.description,
                    document_ids=conflict.document_ids,
                    provenance=all_cur_prov,
                )
            )

        # Unconfirmed payer advice observation
        if unconfirmed_payment_advices and not confirmed_bank_settlements:
            observations.append(
                EvidenceObservation(
                    observation_type=ObservationType.UNCONFIRMED_PAYER_ADVICE_ONLY,
                    description=(
                        f"{len(unconfirmed_payment_advices)} payment record(s) are unconfirmed "
                        "payer-side advice only; no independent supplier bank settlement "
                        "confirmation is present."
                    ),
                    document_ids=sorted({p.provenance.document_id for p in unconfirmed_payment_advices}),
                    provenance=[p.provenance for p in unconfirmed_payment_advices],
                )
            )

        # Missing evidence gaps (framed neutrally)
        if not purchase_orders:
            missing_evidence.append(
                MissingEvidenceItem(
                    category="purchase_order",
                    description="No purchase order document is linked in this transaction group.",
                )
            )
        if not invoices:
            missing_evidence.append(
                MissingEvidenceItem(
                    category="invoice",
                    description="No supplier or tax invoice document is linked in this transaction group.",
                )
            )
        elif has_non_tax_invoice_disclaimer and not has_valid_tax_invoice:
            missing_evidence.append(
                MissingEvidenceItem(
                    category="valid_tax_invoice",
                    description="Linked invoice explicitly states it is not a valid tax invoice.",
                )
            )
        if not delivery_receipts:
            missing_evidence.append(
                MissingEvidenceItem(
                    category="delivery_receipt",
                    description="No delivery challan or warehouse receipt is linked in this transaction group.",
                )
            )
        if unconfirmed_payment_advices and not confirmed_bank_settlements:
            missing_evidence.append(
                MissingEvidenceItem(
                    category="supplier_bank_confirmation",
                    description=(
                        "Independent supplier bank credit confirmation is absent for payer-side "
                        "payment advice records."
                    ),
                    referenced_by=[p.provenance for p in unconfirmed_payment_advices],
                )
            )
        elif not unconfirmed_payment_advices and not confirmed_bank_settlements:
            missing_evidence.append(
                MissingEvidenceItem(
                    category="payment_evidence",
                    description="No payment advice or bank settlement confirmation is linked in this transaction group.",
                )
            )

        for missing_label, prov_list in sorted(explicitly_cited_missing.items()):
            missing_evidence.append(
                MissingEvidenceItem(
                    category=missing_label.replace(" ", "_"),
                    description=f"Explicitly noted as missing in source evidence: {missing_label}.",
                    referenced_by=prov_list,
                )
            )

        is_complete = (
            bool(purchase_orders)
            and bool(invoices)
            and not has_non_tax_invoice_disclaimer
            and bool(delivery_receipts)
            and bool(confirmed_bank_settlements)
            and not explicitly_cited_missing
        )

        group = MatchedTransactionGroup(
            transaction_id=transaction_id,
            is_complete_evidence_chain=is_complete,
            anchor_references=anchor_refs,
            document_ids=[d.document_id for d in docs],
            purchase_orders=purchase_orders,
            invoices=invoices,
            delivery_receipts=delivery_receipts,
            payment_advices=payment_advices,
            bank_confirmations=bank_confirmations,
            correspondence=correspondence,
            other_documents=other_documents,
            unconfirmed_payment_advices=unconfirmed_payment_advices,
            confirmed_bank_settlements=confirmed_bank_settlements,
            provisional_holds=provisional_holds,
            approved_deductions=approved_deductions,
            links=links,
            conflicts=conflicts,
            observations=observations,
            missing_evidence=missing_evidence,
            source_pages_by_document={d.document_id: list(d.page_numbers) for d in docs},
        )
        return group, new_conflicts

    @staticmethod
    def _detect_party_mismatch(doc_a: NormalizedDocument, doc_b: NormalizedDocument) -> str | None:
        mismatches: list[str] = []
        if (
            doc_a.buyer is not None
            and doc_b.buyer is not None
            and doc_a.buyer.comparison_key != doc_b.buyer.comparison_key
        ):
            mismatches.append(f"buyer '{doc_a.buyer.raw}' vs '{doc_b.buyer.raw}'")
        if (
            doc_a.supplier is not None
            and doc_b.supplier is not None
            and doc_a.supplier.comparison_key != doc_b.supplier.comparison_key
        ):
            mismatches.append(f"supplier '{doc_a.supplier.raw}' vs '{doc_b.supplier.raw}'")
        return "; ".join(mismatches) if mismatches else None

    @staticmethod
    def _is_duplicate_primary_reference(
        doc_a: NormalizedDocument,
        doc_b: NormalizedDocument,
        ref_type: ReferenceType,
        canonical: str,
    ) -> bool:
        group_a = PRIMARY_DOC_TYPE_GROUPS.get(doc_a.document_type)
        group_b = PRIMARY_DOC_TYPE_GROUPS.get(doc_b.document_type)
        if not group_a or group_a != group_b:
            return False
        if doc_a.primary_reference is None or doc_b.primary_reference is None:
            return False
        return (
            doc_a.primary_reference.reference_type == ref_type
            and doc_b.primary_reference.reference_type == ref_type
            and doc_a.primary_reference.canonical == canonical
            and doc_b.primary_reference.canonical == canonical
        )

    @staticmethod
    def _shared_page_warnings(doc_a: NormalizedDocument, doc_b: NormalizedDocument) -> list[str]:
        warnings: list[str] = []
        for doc in (doc_a, doc_b):
            if doc.shares_page_with_other_documents:
                warnings.append(
                    f"Document {doc.document_id} shares page(s) {doc.page_numbers} with another "
                    "document; reference provenance is not guaranteed free of cross-document contamination."
                )
        return warnings

    @staticmethod
    def _has_party_signal_match(
        unmatched_doc: NormalizedDocument,
        target_docs: Sequence[NormalizedDocument],
    ) -> bool:
        u_buyer = unmatched_doc.buyer.comparison_key if unmatched_doc.buyer else None
        u_supplier = unmatched_doc.supplier.comparison_key if unmatched_doc.supplier else None
        if not u_buyer and not u_supplier:
            return False

        for target in target_docs:
            t_buyer = target.buyer.comparison_key if target.buyer else None
            t_supplier = target.supplier.comparison_key if target.supplier else None
            buyer_matches = bool(u_buyer and t_buyer and u_buyer == t_buyer)
            supplier_matches = bool(u_supplier and t_supplier and u_supplier == t_supplier)
            if u_buyer and u_supplier:
                if buyer_matches and supplier_matches:
                    return True
            elif buyer_matches or supplier_matches:
                return True
        return False

    @staticmethod
    def _party_provenance(doc: NormalizedDocument) -> list[ProvenanceRef]:
        prov: list[ProvenanceRef] = []
        if doc.buyer is not None:
            prov.append(doc.buyer.provenance)
        if doc.supplier is not None:
            prov.append(doc.supplier.provenance)
        if not prov:
            prov.append(
                ProvenanceRef(
                    bundle_id=doc.bundle_id,
                    source_filename=doc.source_filename,
                    document_id=doc.document_id,
                    original_document_id=doc.original_document_id,
                    source_pages=list(doc.page_numbers),
                    field_path="parties",
                    source_text=None,
                )
            )
        return prov
