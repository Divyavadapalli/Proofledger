"""Deterministic Human-in-the-Loop Evidence Review Workflow v1.0.

Zero Gemini calls, zero database writes, zero payable/balance calculations,
and zero legal/accounting conclusions.

Architecture highlights:
- Treats caller-supplied ``existing_decisions`` as untrusted input and validates
  every decision step-by-step against the base automatic ``MatchingResponse``.
- Preserves original automatic matching results separately from human-confirmed
  links (``EXPLICIT_REFERENCE_LINK`` vs ``HUMAN_CONFIRMED_LINK``).
- Enforces stale-state protection via deterministic SHA-256 state fingerprints.
- Keeps review decisions immutable; duplicates, reversals, cross-transaction
  re-assignments, and stale states raise ``ReviewConflictError`` (HTTP 409).
- Defines a ``ReviewDecisionRepository`` protocol ready for server-side
  persistence in a later milestone without changing service logic.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Sequence
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Protocol

from app.models.documents import DocumentType
from app.models.evidence_graph import TransactionEvidenceGraph
from app.models.matching import (
    AmbiguousMatch,
    ConflictType,
    DocumentLink,
    LinkStatus,
    MatchConfidence,
    MatchedTransactionGroup,
    MatchingResponse,
    MatchRule,
    NormalizedDocument,
    ProvenanceRef,
    ReferenceType,
    UnmatchedDocument,
)
from app.models.reconciliation import ReconciliationReport
from app.models.review import (
    CandidateLinkItem,
    CandidateSupportingSignal,
    CandidateTargetType,
    ConfirmedLinkSummary,
    RejectedCandidateSummary,
    ReviewAction,
    ReviewDecisionInput,
    ReviewDecisionRecord,
    ReviewDecisionResponse,
    ReviewerContext,
    ReviewQueueResponse,
    ReviewSummary,
    SignalCategory,
    UnmatchedDocumentReviewItem,
)
from app.services.evidence_graph_service import EvidenceGraphBuilder
from app.services.matching_service import CrossDocumentMatcher
from app.services.reconciliation_service import EvidenceReconciliationEngine

SUPPORTED_MATCHING_SCHEMA_VERSION = "1.0"
REVIEW_SCHEMA_VERSION = "1.0"

_DOC_TO_TXN_PREFIX = "cand:doc_to_txn:"
_DOC_TO_DOC_PREFIX = "cand:doc_to_doc:"
_DATE_PROXIMITY_MAX_DAYS = 90


# ---------------------------------------------------------------------------
# Typed Exceptions (Mapped Cleanly to HTTP 404 / 409 / 422)
# ---------------------------------------------------------------------------


class ReviewWorkflowError(ValueError):
    """Base error for human-in-the-loop review workflow failures."""


class InvalidReviewHistoryError(ReviewWorkflowError):
    """Raised when untrusted matching data or existing_decisions fail structural validation (HTTP 422)."""


class ReviewConflictError(ReviewWorkflowError):
    """Raised on duplicate, conflicting, or disallowed review actions (HTTP 409)."""


class StaleReviewStateError(ReviewConflictError):
    """Raised when expected state/matching fingerprints do not match current state (HTTP 409)."""


class CandidateNotFoundError(ReviewWorkflowError):
    """Raised when a decision references a candidate_id that does not exist (HTTP 404)."""


# ---------------------------------------------------------------------------
# Persistence Extension Point (Ready for Server-Side DB Store Later)
# ---------------------------------------------------------------------------


class ReviewDecisionRepository(Protocol):
    """Persistence boundary for immutable review decisions.

    v1.0 uses ``StatelessReplayDecisionStore`` backed by request payloads;
    a future database-backed store can implement this protocol directly.
    """

    def load_decisions(self, matching_state_fingerprint: str) -> list[ReviewDecisionRecord]:
        """Return ordered prior decisions for ``matching_state_fingerprint``."""
        ...

    def append_decision(
        self,
        matching_state_fingerprint: str,
        decision: ReviewDecisionRecord,
    ) -> list[ReviewDecisionRecord]:
        """Append an immutable decision and return the updated ordered history."""
        ...


class StatelessReplayDecisionStore:
    """In-memory request-scoped replay adapter for stateless v1.0 review requests."""

    def __init__(self, initial_decisions: Sequence[ReviewDecisionRecord] = ()) -> None:
        self._decisions: list[ReviewDecisionRecord] = list(initial_decisions)

    def load_decisions(self, matching_state_fingerprint: str) -> list[ReviewDecisionRecord]:
        del matching_state_fingerprint
        return list(self._decisions)

    def append_decision(
        self,
        matching_state_fingerprint: str,
        decision: ReviewDecisionRecord,
    ) -> list[ReviewDecisionRecord]:
        del matching_state_fingerprint
        self._decisions.append(decision)
        return list(self._decisions)


# ---------------------------------------------------------------------------
# Deterministic Candidate IDs & State Fingerprinting
# ---------------------------------------------------------------------------


def make_doc_to_txn_candidate_id(source_document_id: str, target_transaction_id: str) -> str:
    """Return deterministic, unique, stable candidate ID for a document -> transaction link."""
    return f"{_DOC_TO_TXN_PREFIX}{source_document_id}->{target_transaction_id}"


def make_doc_to_doc_candidate_id(doc_a_id: str, doc_b_id: str) -> str:
    """Return deterministic, unique, stable candidate ID for an undirected document pair."""
    left, right = sorted((doc_a_id, doc_b_id))
    return f"{_DOC_TO_DOC_PREFIX}{left}<->{right}"


def parse_candidate_id(candidate_id: str) -> tuple[CandidateTargetType, str, str]:
    """Parse canonical ``candidate_id`` into ``(target_type, source_doc_id, target_id)``."""
    if candidate_id.startswith(_DOC_TO_TXN_PREFIX):
        body = candidate_id[len(_DOC_TO_TXN_PREFIX) :]
        parts = body.split("->")
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise InvalidReviewHistoryError(
                f"Malformed doc-to-transaction candidate_id '{candidate_id}'."
            )
        return CandidateTargetType.TRANSACTION, parts[0], parts[1]

    if candidate_id.startswith(_DOC_TO_DOC_PREFIX):
        body = candidate_id[len(_DOC_TO_DOC_PREFIX) :]
        parts = body.split("<->")
        if len(parts) != 2 or not parts[0] or not parts[1] or parts[0] == parts[1]:
            raise InvalidReviewHistoryError(
                f"Malformed doc-to-document candidate_id '{candidate_id}'."
            )
        if parts[0] > parts[1]:
            raise InvalidReviewHistoryError(
                f"Non-canonical doc-to-document candidate_id '{candidate_id}'; expected sorted IDs."
            )
        return CandidateTargetType.DOCUMENT, parts[0], parts[1]

    raise InvalidReviewHistoryError(
        f"Unrecognized candidate_id format '{candidate_id}'. Expected prefix "
        f"'{_DOC_TO_TXN_PREFIX}' or '{_DOC_TO_DOC_PREFIX}'."
    )


def compute_matching_state_fingerprint(matching: MatchingResponse) -> str:
    """Compute a deterministic SHA-256 fingerprint over the base automatic MatchingResponse."""
    canonical_payload = matching.model_dump(mode="json")
    serialized = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def compute_review_state_fingerprint(
    matching_state_fingerprint: str,
    decisions: Sequence[ReviewDecisionRecord],
) -> str:
    """Compute a deterministic SHA-256 fingerprint over base matching + ordered review decisions."""
    payload = {
        "matching_state_fingerprint": matching_state_fingerprint,
        "decisions": [
            {
                "decision_id": d.decision_id,
                "candidate_id": d.candidate_id,
                "action": d.action.value,
                "source_document_id": d.source_document_id,
                "source_original_document_id": d.source_original_document_id,
                "source_bundle_id": d.source_bundle_id,
                "source_filename": d.source_filename,
                "source_pages": list(d.source_pages),
                "target_type": d.target_type.value,
                "target_id": d.target_id,
                "target_document_ids": list(d.target_document_ids),
                "resulting_transaction_id": d.resulting_transaction_id,
                "rationale": d.rationale,
                "reviewer": d.reviewer.model_dump(mode="json"),
                "decided_at": d.decided_at.astimezone(timezone.utc).isoformat(),
                "matching_state_fingerprint": d.matching_state_fingerprint,
                "prior_review_state_fingerprint": d.prior_review_state_fingerprint,
            }
            for d in decisions
        ],
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


# ---------------------------------------------------------------------------
# Deterministic Helpers & Supporting Signal Extraction
# ---------------------------------------------------------------------------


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


def _format_decimal(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _extract_doc_dates(doc: NormalizedDocument) -> list[tuple[str, date, ProvenanceRef]]:
    """Collect all unambiguously parsed ISO dates from ``doc`` with field labels."""
    found: list[tuple[str, date, ProvenanceRef]] = []
    if doc.document_date and doc.document_date.iso_date is not None:
        found.append(("document_date", doc.document_date.iso_date, doc.document_date.provenance))
    if doc.delivery is not None:
        if doc.delivery.dispatch_date and doc.delivery.dispatch_date.iso_date is not None:
            found.append(
                ("dispatch_date", doc.delivery.dispatch_date.iso_date, doc.delivery.dispatch_date.provenance)
            )
        if doc.delivery.receipt_date and doc.delivery.receipt_date.iso_date is not None:
            found.append(
                ("receipt_date", doc.delivery.receipt_date.iso_date, doc.delivery.receipt_date.provenance)
            )
    for pay in doc.payments:
        if pay.payment_date and pay.payment_date.iso_date is not None:
            label = f"payment_date ({pay.payment_label or 'payment'})"
            found.append((label, pay.payment_date.iso_date, pay.payment_date.provenance))
    if doc.communication and doc.communication.sent_date and doc.communication.sent_date.iso_date is not None:
        found.append(
            ("email_sent_date", doc.communication.sent_date.iso_date, doc.communication.sent_date.provenance)
        )
    return found


def _extract_doc_currencies(doc: NormalizedDocument) -> list[tuple[str, ProvenanceRef]]:
    found: list[tuple[str, ProvenanceRef]] = []
    if doc.transaction and doc.transaction.currency and doc.transaction.currency.iso_code:
        found.append((doc.transaction.currency.iso_code, doc.transaction.currency.provenance))
    for pay in doc.payments:
        if pay.currency and pay.currency.iso_code:
            found.append((pay.currency.iso_code, pay.currency.provenance))
    for hold in doc.holds:
        if hold.currency and hold.currency.iso_code:
            found.append((hold.currency.iso_code, hold.currency.provenance))
    return found


def _extract_doc_amounts(doc: NormalizedDocument) -> list[tuple[str, Decimal, str | None, ProvenanceRef]]:
    """Collect factual monetary amounts without ever computing balances or payables."""
    found: list[tuple[str, Decimal, str | None, ProvenanceRef]] = []
    if doc.transaction and doc.transaction.total_amount is not None:
        cur = doc.transaction.currency.iso_code if doc.transaction.currency else None
        found.append(
            (
                f"{doc.document_type.value}_total",
                doc.transaction.total_amount.value,
                cur,
                doc.transaction.total_amount.provenance,
            )
        )
    for pay in doc.payments:
        if pay.amount is not None:
            cur = pay.currency.iso_code if pay.currency else None
            label = f"payment_advice ({pay.payment_label or 'payment'})"
            found.append((label, pay.amount.value, cur, pay.amount.provenance))
    for hold in doc.holds:
        if hold.amount is not None:
            cur = hold.currency.iso_code if hold.currency else None
            found.append(("provisional_hold", hold.amount.value, cur, hold.amount.provenance))
    return found


def _extract_doc_quantities(doc: NormalizedDocument) -> list[tuple[str, Decimal, ProvenanceRef]]:
    found: list[tuple[str, Decimal, ProvenanceRef]] = []
    if doc.transaction:
        for line in doc.transaction.line_items:
            if line.quantity is not None:
                found.append(
                    (f"{doc.document_type.value}_line_quantity", line.quantity.value, line.quantity.provenance)
                )
    if doc.delivery:
        if doc.delivery.dispatched_quantity is not None:
            found.append(
                (
                    "dispatched_quantity",
                    doc.delivery.dispatched_quantity.value,
                    doc.delivery.dispatched_quantity.provenance,
                )
            )
        if doc.delivery.physically_received_quantity is not None:
            found.append(
                (
                    "physically_received_quantity",
                    doc.delivery.physically_received_quantity.value,
                    doc.delivery.physically_received_quantity.provenance,
                )
            )
    return found


def _email_domain_matches_party(email: str | None, party_key: str) -> bool:
    if not email or "@" not in email or not party_key:
        return False
    domain = email.split("@", 1)[1].lower()
    domain_root = domain.split(".", 1)[0]
    domain_tokens = {t for t in re.split(r"[-_]+", domain_root) if len(t) >= 4}
    party_tokens = {t for t in party_key.split() if len(t) >= 4}
    return bool(domain_tokens & party_tokens)


def _extract_supporting_signals(
    *,
    source_doc: NormalizedDocument,
    target_docs: Sequence[NormalizedDocument],
    match_rule: MatchRule,
) -> list[CandidateSupportingSignal]:
    """Deterministically gather factual reference, party, date, amount, quantity, currency, and other signals."""
    signals: list[CandidateSupportingSignal] = []
    seen_sig_keys: set[tuple[str, str, str | None, str | None]] = set()

    def add_signal(
        *,
        category: SignalCategory,
        signal_code: str,
        description: str,
        source_value: str | None,
        target_value: str | None,
        provenance: Sequence[ProvenanceRef],
    ) -> None:
        key = (category.value, signal_code, source_value, target_value)
        if key in seen_sig_keys:
            return
        seen_sig_keys.add(key)
        signals.append(
            CandidateSupportingSignal(
                category=category,
                signal_code=signal_code,
                description=description,
                source_value=source_value,
                target_value=target_value,
                provenance=list(provenance),
            )
        )

    # 1. Reference signals (separator-normalized drift or explicit absence note)
    found_sep_ref = False
    for ref_a in source_doc.references:
        for t_doc in target_docs:
            for ref_b in t_doc.references:
                if (
                    ref_a.reference_type == ref_b.reference_type
                    and ref_a.alphanumeric_key
                    and ref_a.alphanumeric_key == ref_b.alphanumeric_key
                    and ref_a.canonical != ref_b.canonical
                ):
                    found_sep_ref = True
                    add_signal(
                        category=SignalCategory.REFERENCE,
                        signal_code="separator_normalized_reference_match",
                        description=(
                            f"{ref_a.reference_type.value} references '{ref_a.canonical}' and "
                            f"'{ref_b.canonical}' share alphanumeric key '{ref_a.alphanumeric_key}' "
                            "after stripping separators (candidate only, never auto-merged)."
                        ),
                        source_value=ref_a.canonical,
                        target_value=ref_b.canonical,
                        provenance=[ref_a.provenance, ref_b.provenance],
                    )
    if not found_sep_ref:
        add_signal(
            category=SignalCategory.REFERENCE,
            signal_code="no_explicit_shared_reference",
            description=(
                "No explicit canonical PO, invoice, challan, or payment UTR reference connects "
                f"{source_doc.document_id} to target {[t.document_id for t in target_docs]}."
            ),
            source_value=", ".join(f"{r.reference_type.value}:{r.canonical}" for r in source_doc.references)
            or None,
            target_value=", ".join(
                dict.fromkeys(
                    f"{r.reference_type.value}:{r.canonical}"
                    for t in target_docs
                    for r in t.references
                )
            )
            or None,
            provenance=[_doc_provenance(source_doc), *[_doc_provenance(t) for t in target_docs]],
        )

    # 2. Party signals (buyer, supplier, and correspondence email domain)
    if source_doc.buyer is not None:
        for t_doc in target_docs:
            if t_doc.buyer is not None and t_doc.buyer.comparison_key == source_doc.buyer.comparison_key:
                add_signal(
                    category=SignalCategory.PARTY,
                    signal_code="matching_buyer_name",
                    description=(
                        f"Matching buyer name '{source_doc.buyer.raw}' "
                        f"(key '{source_doc.buyer.comparison_key}')."
                    ),
                    source_value=source_doc.buyer.raw,
                    target_value=t_doc.buyer.raw,
                    provenance=[source_doc.buyer.provenance, t_doc.buyer.provenance],
                )
                break

    if source_doc.supplier is not None:
        for t_doc in target_docs:
            if (
                t_doc.supplier is not None
                and t_doc.supplier.comparison_key == source_doc.supplier.comparison_key
            ):
                add_signal(
                    category=SignalCategory.PARTY,
                    signal_code="matching_supplier_name",
                    description=(
                        f"Matching supplier name '{source_doc.supplier.raw}' "
                        f"(key '{source_doc.supplier.comparison_key}')."
                    ),
                    source_value=source_doc.supplier.raw,
                    target_value=t_doc.supplier.raw,
                    provenance=[source_doc.supplier.provenance, t_doc.supplier.provenance],
                )
                break

    if source_doc.communication is not None:
        sender = source_doc.communication.sender_email_normalized
        recipient = source_doc.communication.recipient_email_normalized
        for t_doc in target_docs:
            if t_doc.buyer and _email_domain_matches_party(sender, t_doc.buyer.comparison_key):
                add_signal(
                    category=SignalCategory.PARTY,
                    signal_code="correspondence_sender_matches_buyer_domain",
                    description=(
                        f"Email sender '{source_doc.communication.sender_email_raw}' domain "
                        f"corresponds to buyer '{t_doc.buyer.raw}'."
                    ),
                    source_value=source_doc.communication.sender_email_raw,
                    target_value=t_doc.buyer.raw,
                    provenance=[
                        _doc_provenance(
                            source_doc,
                            field_path="communication.sender_email",
                            source_text=source_doc.communication.sender_email_raw,
                        ),
                        t_doc.buyer.provenance,
                    ],
                )
                break
        for t_doc in target_docs:
            if t_doc.supplier and _email_domain_matches_party(recipient, t_doc.supplier.comparison_key):
                add_signal(
                    category=SignalCategory.PARTY,
                    signal_code="correspondence_recipient_matches_supplier_domain",
                    description=(
                        f"Email recipient '{source_doc.communication.recipient_email_raw}' domain "
                        f"corresponds to supplier '{t_doc.supplier.raw}'."
                    ),
                    source_value=source_doc.communication.recipient_email_raw,
                    target_value=t_doc.supplier.raw,
                    provenance=[
                        _doc_provenance(
                            source_doc,
                            field_path="communication.recipient_email",
                            source_text=source_doc.communication.recipient_email_raw,
                        ),
                        t_doc.supplier.provenance,
                    ],
                )
                break

    # 3. Date proximity signals (factual chronology only)
    src_dates = _extract_doc_dates(source_doc)
    tgt_dates = [(t_doc, lbl, d, prov) for t_doc in target_docs for lbl, d, prov in _extract_doc_dates(t_doc)]
    if src_dates and tgt_dates:
        best_pair: tuple[int, str, date, ProvenanceRef, NormalizedDocument, str, date, ProvenanceRef] | None = None
        for s_lbl, s_dt, s_prov in src_dates:
            for t_doc, t_lbl, t_dt, t_prov in tgt_dates:
                delta_days = abs((s_dt - t_dt).days)
                if delta_days <= _DATE_PROXIMITY_MAX_DAYS:
                    if best_pair is None or delta_days < best_pair[0]:
                        best_pair = (delta_days, s_lbl, s_dt, s_prov, t_doc, t_lbl, t_dt, t_prov)
        if best_pair is not None:
            delta_days, s_lbl, s_dt, s_prov, t_doc, t_lbl, t_dt, t_prov = best_pair
            rel = (
                "on the same date as"
                if delta_days == 0
                else (
                    f"{delta_days} day(s) after"
                    if s_dt > t_dt
                    else f"{delta_days} day(s) before"
                )
            )
            add_signal(
                category=SignalCategory.DATE,
                signal_code="date_proximity",
                description=(
                    f"{s_lbl} ({s_dt.isoformat()}) on {source_doc.document_id} is {rel} "
                    f"{t_lbl} ({t_dt.isoformat()}) on {t_doc.document_id}."
                ),
                source_value=s_dt.isoformat(),
                target_value=t_dt.isoformat(),
                provenance=[s_prov, t_prov],
            )

    # 4. Currency signals
    src_cur_map = {code: prov for code, prov in _extract_doc_currencies(source_doc)}
    tgt_cur_map = {code: prov for t_doc in target_docs for code, prov in _extract_doc_currencies(t_doc)}
    for shared_cur in sorted(set(src_cur_map) & set(tgt_cur_map)):
        add_signal(
            category=SignalCategory.CURRENCY,
            signal_code="shared_currency_iso",
            description=f"Both sides reference unambiguous ISO currency '{shared_cur}'.",
            source_value=shared_cur,
            target_value=shared_cur,
            provenance=[src_cur_map[shared_cur], tgt_cur_map[shared_cur]],
        )

    # 5. Amount signals (purely factual observation — never payable/balance calculation)
    src_amounts = _extract_doc_amounts(source_doc)
    tgt_amounts = [
        (t_doc, lbl, val, cur, prov)
        for t_doc in target_docs
        for lbl, val, cur, prov in _extract_doc_amounts(t_doc)
    ]
    for s_lbl, s_val, s_cur, s_prov in src_amounts:
        matched_exact = False
        for t_doc, t_lbl, t_val, t_cur, t_prov in tgt_amounts:
            if s_cur and t_cur and s_cur != t_cur:
                continue
            if s_val == t_val:
                matched_exact = True
                cur_prefix = f"{s_cur} " if s_cur else ""
                add_signal(
                    category=SignalCategory.AMOUNT,
                    signal_code="matching_stated_amount",
                    description=(
                        f"{s_lbl} ({cur_prefix}{_format_decimal(s_val)}) matches "
                        f"{t_lbl} ({cur_prefix}{_format_decimal(t_val)}) on {t_doc.document_id}."
                    ),
                    source_value=f"{cur_prefix}{_format_decimal(s_val)}",
                    target_value=f"{cur_prefix}{_format_decimal(t_val)}",
                    provenance=[s_prov, t_prov],
                )
                break
        if not matched_exact:
            for t_doc, t_lbl, t_val, t_cur, t_prov in tgt_amounts:
                if s_cur and t_cur and s_cur == t_cur and t_val > Decimal("0") and s_val < t_val:
                    add_signal(
                        category=SignalCategory.AMOUNT,
                        signal_code="partial_amount_in_shared_currency",
                        description=(
                            f"{s_lbl} ({s_cur} {_format_decimal(s_val)}) is stated in the same "
                            f"currency and below {t_lbl} ({t_cur} {_format_decimal(t_val)}) on "
                            f"{t_doc.document_id} (factual context only; no balance computed)."
                        ),
                        source_value=f"{s_cur} {_format_decimal(s_val)}",
                        target_value=f"{t_cur} {_format_decimal(t_val)}",
                        provenance=[s_prov, t_prov],
                    )
                    break

    # 6. Quantity signals
    src_qtys = _extract_doc_quantities(source_doc)
    tgt_qtys = [
        (t_doc, lbl, val, prov)
        for t_doc in target_docs
        for lbl, val, prov in _extract_doc_quantities(t_doc)
    ]
    for s_lbl, s_val, s_prov in src_qtys:
        for t_doc, t_lbl, t_val, t_prov in tgt_qtys:
            if s_val == t_val:
                add_signal(
                    category=SignalCategory.QUANTITY,
                    signal_code="matching_stated_quantity",
                    description=(
                        f"{s_lbl} ({_format_decimal(s_val)}) matches {t_lbl} "
                        f"({_format_decimal(t_val)}) on {t_doc.document_id}."
                    ),
                    source_value=_format_decimal(s_val),
                    target_value=_format_decimal(t_val),
                    provenance=[s_prov, t_prov],
                )
                break

    # 7. Other evidence signals (e.g., email stated facts referencing warehouse figures)
    if source_doc.communication and source_doc.communication.stated_facts:
        joined_facts = " ".join(source_doc.communication.stated_facts)
        for t_doc in target_docs:
            if t_doc.delivery and t_doc.delivery.physically_received_quantity is not None:
                rec_str = _format_decimal(t_doc.delivery.physically_received_quantity.value)
                rec_comma = f"{int(t_doc.delivery.physically_received_quantity.value):,}"
                if rec_str in joined_facts or rec_comma in joined_facts:
                    add_signal(
                        category=SignalCategory.OTHER,
                        signal_code="correspondence_references_delivery_figure",
                        description=(
                            f"Correspondence on {source_doc.document_id} mentions quantity figure "
                            f"'{rec_comma}' recorded on delivery document {t_doc.document_id}."
                        ),
                        source_value=rec_comma,
                        target_value=rec_str,
                        provenance=[
                            _doc_provenance(
                                source_doc,
                                field_path="communication.stated_facts",
                                source_text=source_doc.communication.stated_facts[0],
                            ),
                            t_doc.delivery.physically_received_quantity.provenance,
                        ],
                    )
                    break

    if not signals:
        add_signal(
            category=SignalCategory.OTHER,
            signal_code="candidate_rule_triggered",
            description=f"Candidate surfaced by matching rule '{match_rule.value}'.",
            source_value=source_doc.document_id,
            target_value=", ".join(t.document_id for t in target_docs),
            provenance=[_doc_provenance(source_doc), *[_doc_provenance(t) for t in target_docs]],
        )

    return signals


def _doc_po_reference_keys(doc: NormalizedDocument) -> tuple[set[str], set[str]]:
    canonicals = {
        ref.canonical
        for ref in doc.references
        if ref.reference_type == ReferenceType.PURCHASE_ORDER
    }
    alnum_keys = {
        ref.alphanumeric_key or ref.canonical
        for ref in doc.references
        if ref.reference_type == ReferenceType.PURCHASE_ORDER
    }
    return canonicals, alnum_keys


def _have_conflicting_explicit_pos(
    docs_a: Sequence[NormalizedDocument],
    docs_b: Sequence[NormalizedDocument],
) -> tuple[bool, set[str], set[str]]:
    pos_a_canon: set[str] = set()
    pos_a_alnum: set[str] = set()
    for d in docs_a:
        c, k = _doc_po_reference_keys(d)
        pos_a_canon.update(c)
        pos_a_alnum.update(k)

    pos_b_canon: set[str] = set()
    pos_b_alnum: set[str] = set()
    for d in docs_b:
        c, k = _doc_po_reference_keys(d)
        pos_b_canon.update(c)
        pos_b_alnum.update(k)

    # Disjoint only when even separator-stripped alphanumeric PO keys share no overlap
    if pos_a_alnum and pos_b_alnum and pos_a_alnum.isdisjoint(pos_b_alnum):
        return True, pos_a_canon, pos_b_canon
    return False, pos_a_canon, pos_b_canon


# ---------------------------------------------------------------------------
# Evidence Review Service
# ---------------------------------------------------------------------------


class EvidenceReviewService:
    """Deterministic Human-in-the-Loop Evidence Review Service v1.0.

    Stateless and persistence-ready: validates untrusted ``existing_decisions``,
    separates automatic links from human-confirmed links, prevents stale/duplicate/
    conflicting decisions, and regenerates the Transaction Evidence Graph and
    Reconciliation Report cleanly after every review action.
    """

    def __init__(
        self,
        *,
        matcher: CrossDocumentMatcher | None = None,
        graph_builder: EvidenceGraphBuilder | None = None,
        reconciliation_engine: EvidenceReconciliationEngine | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._matcher = matcher or CrossDocumentMatcher()
        self._graph_builder = graph_builder or EvidenceGraphBuilder()
        self._reconciliation_engine = reconciliation_engine or EvidenceReconciliationEngine()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def build_review_queue(
        self,
        matching: MatchingResponse,
        existing_decisions: Sequence[ReviewDecisionRecord] = (),
        *,
        decision_store: ReviewDecisionRepository | None = None,
    ) -> ReviewQueueResponse:
        """Validate ``existing_decisions`` against ``matching`` and return the review queue."""
        matching_fp = self._validate_base_matching(matching)
        store = decision_store or StatelessReplayDecisionStore(existing_decisions)
        loaded_decisions = store.load_decisions(matching_fp)

        state = self._replay_decisions(
            base_matching=matching,
            matching_fp=matching_fp,
            decisions=loaded_decisions,
        )
        return self._assemble_queue_response(state)

    def apply_decision(
        self,
        matching: MatchingResponse,
        decision_input: ReviewDecisionInput,
        existing_decisions: Sequence[ReviewDecisionRecord] = (),
        *,
        expected_state_fingerprint: str | None = None,
        expected_matching_fingerprint: str | None = None,
        reviewer_context: ReviewerContext | None = None,
        decision_store: ReviewDecisionRepository | None = None,
    ) -> ReviewDecisionResponse:
        """Apply one immutable confirm/reject action and regenerate graph + reconciliation."""
        matching_fp = self._validate_base_matching(matching)

        if expected_matching_fingerprint is not None and expected_matching_fingerprint != matching_fp:
            raise StaleReviewStateError(
                "Stale matching state: expected_matching_fingerprint "
                f"'{expected_matching_fingerprint}' does not match current matching state "
                f"'{matching_fp}'. Reload the review queue before deciding."
            )

        store = decision_store or StatelessReplayDecisionStore(existing_decisions)
        loaded_decisions = store.load_decisions(matching_fp)

        state = self._replay_decisions(
            base_matching=matching,
            matching_fp=matching_fp,
            decisions=loaded_decisions,
        )

        current_review_fp = compute_review_state_fingerprint(matching_fp, state["applied_decisions"])
        if expected_state_fingerprint is not None and expected_state_fingerprint != current_review_fp:
            raise StaleReviewStateError(
                "Stale review state: expected_state_fingerprint "
                f"'{expected_state_fingerprint}' does not match current review state "
                f"'{current_review_fp}'. Reload the review queue before submitting a decision."
            )

        cand_id = decision_input.candidate_id
        action = decision_input.action

        # 1. Prevent duplicate or conflicting decisions on an already-decided candidate (HTTP 409)
        decided_map: dict[str, ReviewDecisionRecord] = state["decided_by_candidate_id"]
        if cand_id in decided_map:
            prev = decided_map[cand_id]
            if prev.action == action:
                verb = "confirmed" if action == ReviewAction.CONFIRM else "rejected"
                raise ReviewConflictError(
                    f"Duplicate {action.value} action: candidate '{cand_id}' was already {verb} "
                    f"by immutable decision '{prev.decision_id}'."
                )
            raise ReviewConflictError(
                f"Conflicting review decision: candidate '{cand_id}' was previously "
                f"{prev.action.value}ed by immutable decision '{prev.decision_id}' and cannot "
                f"be {action.value}ed."
            )

        # 2. Check if candidate is currently pending
        pending_by_id: dict[str, CandidateLinkItem] = state["pending_by_id"]
        if cand_id not in pending_by_id:
            # Distinguish conflict (doc already assigned to another transaction or conflicting POs)
            # from genuinely unknown candidate IDs (HTTP 404).
            self._raise_non_pending_candidate_error(
                cand_id=cand_id,
                action=action,
                state=state,
            )

        candidate = pending_by_id[cand_id]

        # 3. Validate confirmation safety guards (single-transaction membership & PO consistency)
        if action == ReviewAction.CONFIRM:
            self._assert_confirmation_allowed(candidate=candidate, state=state)

        # 4. Resolve reviewer metadata without inventing identity
        resolved_reviewer = self._resolve_reviewer_context(
            injected=reviewer_context,
            caller_supplied=decision_input.reviewer,
        )
        decided_at = self._clock()
        if decided_at.tzinfo is None or decided_at.utcoffset() is None:
            decided_at = decided_at.replace(tzinfo=timezone.utc)
        else:
            decided_at = decided_at.astimezone(timezone.utc)

        existing_ids = {d.decision_id for d in state["applied_decisions"]}
        next_num = len(state["applied_decisions"]) + 1
        decision_id = f"revdec:{next_num}"
        while decision_id in existing_ids:
            next_num += 1
            decision_id = f"revdec:{next_num}"

        resulting_txn_id: str | None = None
        if action == ReviewAction.CONFIRM:
            resulting_txn_id = self._predict_resulting_transaction_id(
                candidate=candidate,
                state=state,
            )

        record = ReviewDecisionRecord(
            decision_id=decision_id,
            candidate_id=candidate.candidate_id,
            action=action,
            source_document_id=candidate.source_document_id,
            source_original_document_id=candidate.source_original_document_id,
            source_bundle_id=candidate.source_bundle_id,
            source_filename=candidate.source_filename,
            source_pages=list(candidate.source_pages),
            target_type=candidate.target_type,
            target_id=candidate.target_id,
            target_document_ids=list(candidate.target_document_ids),
            resulting_transaction_id=resulting_txn_id,
            rationale=decision_input.rationale.strip() if decision_input.rationale else None,
            reviewer=resolved_reviewer,
            decided_at=decided_at,
            matching_state_fingerprint=matching_fp,
            prior_review_state_fingerprint=current_review_fp,
            supporting_signals_snapshot=list(candidate.supporting_signals),
            provenance=list(candidate.provenance),
        )

        # 5. Append immutably and replay to produce updated matching + queue
        updated_history = store.append_decision(matching_fp, record)
        new_state = self._replay_decisions(
            base_matching=matching,
            matching_fp=matching_fp,
            decisions=updated_history,
        )
        updated_matching = self._materialize_matching_response(new_state)
        updated_queue = self._assemble_queue_response(new_state)

        # 6. Regenerate TransactionEvidenceGraph and ReconciliationReport cleanly
        evidence_graph = self._graph_builder.build(updated_matching)
        reconciliation_report = self._reconciliation_engine.reconcile(evidence_graph)

        affected_txns = [resulting_txn_id] if resulting_txn_id is not None else []
        new_review_fp = compute_review_state_fingerprint(matching_fp, new_state["applied_decisions"])

        return ReviewDecisionResponse(
            schema_version=REVIEW_SCHEMA_VERSION,
            applied_decision=record,
            affected_transaction_ids=affected_txns,
            matching_state_fingerprint=matching_fp,
            review_state_fingerprint=new_review_fp,
            review_queue=updated_queue,
            decision_history=list(new_state["applied_decisions"]),
            updated_matching=updated_matching,
            evidence_graph=evidence_graph,
            reconciliation_report=reconciliation_report,
        )

    # ------------------------------------------------------------------
    # Validation & Untrusted Decision History Replay
    # ------------------------------------------------------------------

    def _validate_base_matching(self, matching: MatchingResponse) -> str:
        if matching.schema_version != SUPPORTED_MATCHING_SCHEMA_VERSION:
            raise InvalidReviewHistoryError(
                f"Unsupported MatchingResponse schema_version '{matching.schema_version}'. "
                f"Expected '{SUPPORTED_MATCHING_SCHEMA_VERSION}'."
            )

        seen_doc_ids: set[str] = set()
        for doc in matching.normalized_documents:
            if doc.document_id in seen_doc_ids:
                raise InvalidReviewHistoryError(
                    f"Duplicate document_id '{doc.document_id}' in MatchingResponse."
                )
            seen_doc_ids.add(doc.document_id)

        seen_txn_ids: set[str] = set()
        assigned_doc_to_txn: dict[str, str] = {}
        for group in matching.transaction_groups:
            if group.transaction_id in seen_txn_ids:
                raise InvalidReviewHistoryError(
                    f"Duplicate transaction_id '{group.transaction_id}' in MatchingResponse."
                )
            seen_txn_ids.add(group.transaction_id)
            for d_id in group.document_ids:
                if d_id not in seen_doc_ids:
                    raise InvalidReviewHistoryError(
                        f"Transaction '{group.transaction_id}' references unknown document '{d_id}'."
                    )
                if d_id in assigned_doc_to_txn:
                    raise InvalidReviewHistoryError(
                        f"Document '{d_id}' appears in multiple transaction groups "
                        f"('{assigned_doc_to_txn[d_id]}' and '{group.transaction_id}')."
                    )
                assigned_doc_to_txn[d_id] = group.transaction_id
            for link in group.links:
                if (
                    link.match_rule == MatchRule.HUMAN_REVIEW_CONFIRMED
                    or link.confidence == MatchConfidence.HUMAN_CONFIRMED
                ):
                    raise InvalidReviewHistoryError(
                        "Base matching_response must contain original automatic matching results "
                        "only; supply prior human confirmations via existing_decisions."
                    )

        for u_doc in matching.unmatched_documents:
            if u_doc.document_id not in seen_doc_ids:
                raise InvalidReviewHistoryError(
                    f"Unmatched document entry '{u_doc.document_id}' is not present in normalized_documents."
                )
            if u_doc.document_id in assigned_doc_to_txn:
                raise InvalidReviewHistoryError(
                    f"Document '{u_doc.document_id}' cannot be both unmatched and assigned to "
                    f"transaction '{assigned_doc_to_txn[u_doc.document_id]}'."
                )

        return compute_matching_state_fingerprint(matching)

    def _replay_decisions(
        self,
        *,
        base_matching: MatchingResponse,
        matching_fp: str,
        decisions: Sequence[ReviewDecisionRecord],
    ) -> dict:
        """Validate untrusted ``decisions`` and replay them chronologically on a clean copy."""
        doc_by_id: dict[str, NormalizedDocument] = {
            doc.document_id: doc for doc in base_matching.normalized_documents
        }
        doc_order: dict[str, int] = {
            doc.document_id: idx for idx, doc in enumerate(base_matching.normalized_documents)
        }

        # Preserve automatic baseline strictly untouched
        auto_groups_by_id: dict[str, MatchedTransactionGroup] = {
            g.transaction_id: g.model_copy(deep=True) for g in base_matching.transaction_groups
        }
        working_groups_by_id: dict[str, MatchedTransactionGroup] = {
            g.transaction_id: g.model_copy(deep=True) for g in base_matching.transaction_groups
        }
        doc_to_txn_id: dict[str, str] = {}
        for g in working_groups_by_id.values():
            for d_id in g.document_ids:
                doc_to_txn_id[d_id] = g.transaction_id

        # Track conflicting pairs from automatic matching (never confirmable)
        conflicting_doc_pairs: set[tuple[str, str]] = set()
        for conflict in base_matching.conflicts:
            if conflict.conflict_type in (
                ConflictType.PARTY_MISMATCH_ON_SHARED_REFERENCE,
                ConflictType.CONFLICTING_CROSS_REFERENCES,
            ):
                ids = conflict.document_ids
                for i in range(len(ids)):
                    for j in range(i + 1, len(ids)):
                        conflicting_doc_pairs.add(tuple(sorted((ids[i], ids[j]))))  # type: ignore[arg-type]
        for g in base_matching.transaction_groups:
            for link in g.links:
                if link.status == LinkStatus.CONFLICTING:
                    conflicting_doc_pairs.add(
                        tuple(sorted((link.source_document_id, link.target_document_id)))  # type: ignore[arg-type]
                    )

        # Base unmatched explanations preserved verbatim
        base_unmatched_reason: dict[str, str] = {
            u.document_id: u.reason for u in base_matching.unmatched_documents
        }

        # Pre-check structural integrity of untrusted decision history
        seen_decision_ids: set[str] = set()
        prev_decided_at: datetime | None = None
        for d in decisions:
            if not d.decision_id.strip():
                raise InvalidReviewHistoryError(
                    "Decision in existing_decisions has a blank decision_id."
                )
            if d.decision_id in seen_decision_ids:
                raise InvalidReviewHistoryError(
                    f"Duplicate decision_id '{d.decision_id}' in existing_decisions."
                )
            seen_decision_ids.add(d.decision_id)

            decided_utc = d.decided_at.astimezone(timezone.utc)
            if prev_decided_at is not None and decided_utc < prev_decided_at:
                raise InvalidReviewHistoryError(
                    f"Non-monotonic decided_at timestamp on decision '{d.decision_id}' "
                    f"({decided_utc.isoformat()} precedes previous {prev_decided_at.isoformat()})."
                )
            prev_decided_at = decided_utc

            if d.matching_state_fingerprint != matching_fp:
                raise StaleReviewStateError(
                    f"Decision '{d.decision_id}' references matching_state_fingerprint "
                    f"'{d.matching_state_fingerprint}', which does not match current "
                    f"matching_state_fingerprint '{matching_fp}'."
                )

            parsed_type, parsed_src, parsed_tgt = parse_candidate_id(d.candidate_id)
            if (
                parsed_type != d.target_type
                or parsed_src != d.source_document_id
                or parsed_tgt != d.target_id
            ):
                raise InvalidReviewHistoryError(
                    f"Decision '{d.decision_id}' fields (source='{d.source_document_id}', "
                    f"target_type='{d.target_type.value}', target_id='{d.target_id}') do not "
                    f"match canonical candidate_id '{d.candidate_id}'."
                )
            if d.source_document_id not in doc_by_id:
                raise InvalidReviewHistoryError(
                    f"Decision '{d.decision_id}' references unknown source document "
                    f"'{d.source_document_id}'."
                )
            src_doc = doc_by_id[d.source_document_id]
            if (
                d.source_original_document_id != src_doc.original_document_id
                or d.source_bundle_id != src_doc.bundle_id
                or d.source_filename != src_doc.source_filename
                or list(d.source_pages) != list(src_doc.page_numbers)
            ):
                raise InvalidReviewHistoryError(
                    f"Decision '{d.decision_id}' source metadata does not match normalized "
                    f"document '{d.source_document_id}'."
                )
            if d.target_type == CandidateTargetType.DOCUMENT and d.target_id not in doc_by_id:
                raise InvalidReviewHistoryError(
                    f"Decision '{d.decision_id}' references unknown target document '{d.target_id}'."
                )
            for prov in d.provenance:
                if prov.document_id not in doc_by_id:
                    raise InvalidReviewHistoryError(
                        f"Decision '{d.decision_id}' provenance references unknown document "
                        f"'{prov.document_id}'."
                    )
                p_doc = doc_by_id[prov.document_id]
                if (
                    prov.bundle_id != p_doc.bundle_id
                    or prov.source_filename != p_doc.source_filename
                    or prov.original_document_id != p_doc.original_document_id
                ):
                    raise InvalidReviewHistoryError(
                        f"Decision '{d.decision_id}' provenance metadata for '{prov.document_id}' "
                        "does not match the normalized document."
                    )

        # Compute base candidate universe (before any human decisions) for conflict diagnostics
        decided_by_candidate_id: dict[str, ReviewDecisionRecord] = {}
        applied_decisions: list[ReviewDecisionRecord] = []
        human_decision_by_link_id: dict[str, ReviewDecisionRecord] = {}

        base_candidates = self._discover_pending_candidates(
            base_matching=base_matching,
            doc_by_id=doc_by_id,
            doc_order=doc_order,
            working_groups_by_id=working_groups_by_id,
            doc_to_txn_id=doc_to_txn_id,
            conflicting_doc_pairs=conflicting_doc_pairs,
            decided_by_candidate_id={},
        )
        known_candidate_ids: set[str] = {c.candidate_id for c in base_candidates}

        next_txn_num = self._next_transaction_number(working_groups_by_id.keys())
        next_link_num = self._next_human_link_number(working_groups_by_id.values())
        next_conflict_num = len(base_matching.conflicts) + 1

        def alloc_conflict_id() -> str:
            nonlocal next_conflict_num
            cid = f"conflict:{next_conflict_num}"
            next_conflict_num += 1
            return cid

        # Replay each prior decision strictly one-by-one against live pending candidates
        for prior in decisions:
            if prior.candidate_id in decided_by_candidate_id:
                prev = decided_by_candidate_id[prior.candidate_id]
                raise ReviewConflictError(
                    f"Conflicting or duplicate entry in existing_decisions: candidate "
                    f"'{prior.candidate_id}' already decided by '{prev.decision_id}' "
                    f"({prev.action.value}) before '{prior.decision_id}' ({prior.action.value})."
                )

            expected_prior_fp = compute_review_state_fingerprint(matching_fp, applied_decisions)
            if prior.prior_review_state_fingerprint is None:
                raise InvalidReviewHistoryError(
                    f"Decision '{prior.decision_id}' is missing required "
                    "prior_review_state_fingerprint for chain validation."
                )
            if prior.prior_review_state_fingerprint != expected_prior_fp:
                raise InvalidReviewHistoryError(
                    f"Decision '{prior.decision_id}' has inconsistent prior_review_state_fingerprint "
                    f"'{prior.prior_review_state_fingerprint}' (expected '{expected_prior_fp}')."
                )

            current_pending = self._discover_pending_candidates(
                base_matching=base_matching,
                doc_by_id=doc_by_id,
                doc_order=doc_order,
                working_groups_by_id=working_groups_by_id,
                doc_to_txn_id=doc_to_txn_id,
                conflicting_doc_pairs=conflicting_doc_pairs,
                decided_by_candidate_id=decided_by_candidate_id,
            )
            for c in current_pending:
                known_candidate_ids.add(c.candidate_id)
            pending_map = {c.candidate_id: c for c in current_pending}

            if prior.candidate_id not in pending_map:
                if prior.source_document_id in doc_to_txn_id:
                    raise ReviewConflictError(
                        f"Conflicting entry in existing_decisions: decision '{prior.decision_id}' "
                        f"attempts to {prior.action.value} '{prior.candidate_id}', but document "
                        f"'{prior.source_document_id}' is already confirmed in transaction "
                        f"'{doc_to_txn_id[prior.source_document_id]}'."
                    )
                if (
                    prior.target_type == CandidateTargetType.DOCUMENT
                    and prior.target_id in doc_to_txn_id
                ):
                    raise ReviewConflictError(
                        f"Conflicting entry in existing_decisions: decision '{prior.decision_id}' "
                        f"attempts to {prior.action.value} '{prior.candidate_id}', but document "
                        f"'{prior.target_id}' is already confirmed in transaction "
                        f"'{doc_to_txn_id[prior.target_id]}'."
                    )
                raise InvalidReviewHistoryError(
                    f"Decision '{prior.decision_id}' targets candidate '{prior.candidate_id}', "
                    "which is not a valid pending candidate at that point in the review history."
                )

            cand = pending_map[prior.candidate_id]
            if list(prior.target_document_ids) != list(cand.target_document_ids):
                raise InvalidReviewHistoryError(
                    f"Decision '{prior.decision_id}' target_document_ids "
                    f"{prior.target_document_ids} do not match candidate target_document_ids "
                    f"{cand.target_document_ids}."
                )

            if prior.action == ReviewAction.CONFIRM:
                # Apply ONLY this single confirmed link (never touch sibling candidates)
                temp_state = {
                    "doc_by_id": doc_by_id,
                    "working_groups_by_id": working_groups_by_id,
                    "doc_to_txn_id": doc_to_txn_id,
                    "conflicting_doc_pairs": conflicting_doc_pairs,
                }
                self._assert_confirmation_allowed(candidate=cand, state=temp_state)

                affected_txn_id, link_id, next_txn_num, next_link_num = self._apply_confirmed_link(
                    candidate=cand,
                    decision=prior,
                    doc_by_id=doc_by_id,
                    doc_order=doc_order,
                    working_groups_by_id=working_groups_by_id,
                    doc_to_txn_id=doc_to_txn_id,
                    base_conflicts=base_matching.conflicts,
                    next_txn_num=next_txn_num,
                    next_link_num=next_link_num,
                    alloc_conflict_id=alloc_conflict_id,
                )
                if prior.resulting_transaction_id != affected_txn_id:
                    raise InvalidReviewHistoryError(
                        f"Decision '{prior.decision_id}' claims resulting_transaction_id "
                        f"'{prior.resulting_transaction_id}', but replay produced '{affected_txn_id}'."
                    )
                human_decision_by_link_id[link_id] = prior
            elif prior.resulting_transaction_id is not None:
                raise InvalidReviewHistoryError(
                    f"Rejected decision '{prior.decision_id}' cannot specify "
                    f"resulting_transaction_id '{prior.resulting_transaction_id}'."
                )

            decided_by_candidate_id[prior.candidate_id] = prior
            applied_decisions.append(prior)

        # Final pending candidates after all validated prior decisions
        final_pending = self._discover_pending_candidates(
            base_matching=base_matching,
            doc_by_id=doc_by_id,
            doc_order=doc_order,
            working_groups_by_id=working_groups_by_id,
            doc_to_txn_id=doc_to_txn_id,
            conflicting_doc_pairs=conflicting_doc_pairs,
            decided_by_candidate_id=decided_by_candidate_id,
        )
        for c in final_pending:
            known_candidate_ids.add(c.candidate_id)

        return {
            "base_matching": base_matching,
            "matching_fp": matching_fp,
            "doc_by_id": doc_by_id,
            "doc_order": doc_order,
            "auto_groups_by_id": auto_groups_by_id,
            "working_groups_by_id": working_groups_by_id,
            "doc_to_txn_id": doc_to_txn_id,
            "conflicting_doc_pairs": conflicting_doc_pairs,
            "base_unmatched_reason": base_unmatched_reason,
            "applied_decisions": applied_decisions,
            "decided_by_candidate_id": decided_by_candidate_id,
            "human_decision_by_link_id": human_decision_by_link_id,
            "pending_candidates": final_pending,
            "pending_by_id": {c.candidate_id: c for c in final_pending},
            "known_candidate_ids": known_candidate_ids,
            "next_txn_num": next_txn_num,
        }

    # ------------------------------------------------------------------
    # Candidate Discovery (Deterministic, Unique, Stable)
    # ------------------------------------------------------------------

    def _discover_pending_candidates(
        self,
        *,
        base_matching: MatchingResponse,
        doc_by_id: dict[str, NormalizedDocument],
        doc_order: dict[str, int],
        working_groups_by_id: dict[str, MatchedTransactionGroup],
        doc_to_txn_id: dict[str, str],
        conflicting_doc_pairs: set[tuple[str, str]],
        decided_by_candidate_id: dict[str, ReviewDecisionRecord],
    ) -> list[CandidateLinkItem]:
        """Compute all open, unconfirmed candidate links in deterministic sorted order."""
        unmatched_ids = sorted(
            (d_id for d_id in doc_by_id if d_id not in doc_to_txn_id),
            key=lambda d_id: doc_order[d_id],
        )
        unmatched_set = set(unmatched_ids)

        # Index separator-normalized & party ambiguities from base_matching
        sep_pairs: dict[tuple[str, str], AmbiguousMatch] = {}
        party_doc_to_txn: dict[tuple[str, str], AmbiguousMatch] = {}
        party_doc_to_doc: dict[tuple[str, str], AmbiguousMatch] = {}

        for amb in base_matching.ambiguous_matches:
            if amb.match_rule == MatchRule.SEPARATOR_NORMALIZED_CANDIDATE:
                for other_id in amb.candidate_document_ids:
                    pair = tuple(sorted((amb.document_id, other_id)))
                    sep_pairs[pair] = amb  # type: ignore[index]
            elif amb.match_rule == MatchRule.PARTY_SIGNAL_ONLY:
                for grp_id in amb.candidate_group_ids:
                    party_doc_to_txn[(amb.document_id, grp_id)] = amb
                for other_id in amb.candidate_document_ids:
                    pair = tuple(sorted((amb.document_id, other_id)))
                    party_doc_to_doc[pair] = amb  # type: ignore[index]

        candidates: list[CandidateLinkItem] = []
        seen_candidate_ids: set[str] = set()

        ordered_txn_ids = sorted(
            working_groups_by_id.keys(),
            key=lambda tid: doc_order[working_groups_by_id[tid].document_ids[0]],
        )

        # A. Unmatched Document -> Existing Transaction Group candidates
        for u_id in unmatched_ids:
            src_doc = doc_by_id[u_id]
            for txn_id in ordered_txn_ids:
                group = working_groups_by_id[txn_id]
                target_docs = [doc_by_id[d_id] for d_id in group.document_ids]

                # Never propose a candidate across conflicting pairs or disjoint explicit POs
                if any(
                    tuple(sorted((u_id, t_doc.document_id))) in conflicting_doc_pairs
                    for t_doc in target_docs
                ):
                    continue
                po_conflict, _, _ = _have_conflicting_explicit_pos([src_doc], target_docs)
                if po_conflict:
                    continue

                cand_id = make_doc_to_txn_candidate_id(u_id, txn_id)
                if cand_id in decided_by_candidate_id or cand_id in seen_candidate_ids:
                    continue

                # Determine whether a separator-drift or party/contextual signal supports this candidate
                matched_sep_amb: AmbiguousMatch | None = None
                for t_doc in target_docs:
                    pair = tuple(sorted((u_id, t_doc.document_id)))
                    if pair in sep_pairs:
                        matched_sep_amb = sep_pairs[pair]  # type: ignore[index]
                        break

                matched_party_amb = party_doc_to_txn.get((u_id, txn_id))
                has_live_party = self._matcher._has_party_signal_match(src_doc, target_docs)

                if matched_sep_amb is not None:
                    rule = MatchRule.SEPARATOR_NORMALIZED_CANDIDATE
                    conf = MatchConfidence.CANDIDATE_SEPARATOR_DRIFT
                    reason = (
                        f"Candidate link from {u_id} to {txn_id} based on separator-normalised "
                        "reference match. Never auto-merged; requires explicit human confirmation."
                    )
                elif matched_party_amb is not None or has_live_party:
                    rule = MatchRule.PARTY_SIGNAL_ONLY
                    conf = MatchConfidence.LOW_PARTY_SIGNAL_ONLY
                    reason = (
                        f"Candidate link from {u_id} to {txn_id} based on matching party and "
                        "contextual evidence without a shared explicit reference. Never auto-merged; "
                        "requires explicit human confirmation."
                    )
                else:
                    continue

                signals = _extract_supporting_signals(
                    source_doc=src_doc,
                    target_docs=target_docs,
                    match_rule=rule,
                )
                prov = self._dedup_provenance(
                    [p for s in signals for p in s.provenance]
                    or [_doc_provenance(src_doc), *[_doc_provenance(t) for t in target_docs]]
                )

                seen_candidate_ids.add(cand_id)
                candidates.append(
                    CandidateLinkItem(
                        candidate_id=cand_id,
                        source_document_id=src_doc.document_id,
                        source_original_document_id=src_doc.original_document_id,
                        source_bundle_id=src_doc.bundle_id,
                        source_filename=src_doc.source_filename,
                        source_document_type=src_doc.document_type,
                        source_pages=list(src_doc.page_numbers),
                        target_type=CandidateTargetType.TRANSACTION,
                        target_id=txn_id,
                        target_document_ids=list(group.document_ids),
                        target_bundle_ids=list(dict.fromkeys(t.bundle_id for t in target_docs)),
                        target_filenames=list(dict.fromkeys(t.source_filename for t in target_docs)),
                        target_pages=sorted({pg for t in target_docs for pg in t.page_numbers}),
                        match_rule=rule,
                        confidence=conf,
                        reason=reason,
                        supporting_signals=signals,
                        signal_categories_present=list(
                            dict.fromkeys(s.category for s in signals)
                        ),
                        provenance=prov,
                    )
                )

        # B. Unmatched Document <-> Unmatched Document candidates
        for idx_a in range(len(unmatched_ids)):
            for idx_b in range(idx_a + 1, len(unmatched_ids)):
                doc_a_id, doc_b_id = sorted((unmatched_ids[idx_a], unmatched_ids[idx_b]))
                pair = (doc_a_id, doc_b_id)
                if pair in conflicting_doc_pairs:
                    continue
                doc_a = doc_by_id[doc_a_id]
                doc_b = doc_by_id[doc_b_id]
                po_conflict, _, _ = _have_conflicting_explicit_pos([doc_a], [doc_b])
                if po_conflict:
                    continue

                cand_id = make_doc_to_doc_candidate_id(doc_a_id, doc_b_id)
                if cand_id in decided_by_candidate_id or cand_id in seen_candidate_ids:
                    continue

                if pair in sep_pairs:
                    rule = MatchRule.SEPARATOR_NORMALIZED_CANDIDATE
                    conf = MatchConfidence.CANDIDATE_SEPARATOR_DRIFT
                    reason = (
                        f"Candidate link between unmatched documents {doc_a_id} and {doc_b_id} "
                        "based on separator-normalised reference match. Never auto-merged; "
                        "requires explicit human confirmation."
                    )
                elif pair in party_doc_to_doc or self._matcher._has_party_signal_match(doc_a, [doc_b]):
                    rule = MatchRule.PARTY_SIGNAL_ONLY
                    conf = MatchConfidence.LOW_PARTY_SIGNAL_ONLY
                    reason = (
                        f"Candidate link between unmatched documents {doc_a_id} and {doc_b_id} "
                        "based on matching party and contextual evidence without an explicit "
                        "shared reference. Never auto-merged; requires explicit human confirmation."
                    )
                else:
                    continue

                # Also skip doc-to-doc if either document is no longer unmatched
                if doc_a_id not in unmatched_set or doc_b_id not in unmatched_set:
                    continue

                signals = _extract_supporting_signals(
                    source_doc=doc_a,
                    target_docs=[doc_b],
                    match_rule=rule,
                )
                prov = self._dedup_provenance(
                    [p for s in signals for p in s.provenance]
                    or [_doc_provenance(doc_a), _doc_provenance(doc_b)]
                )

                seen_candidate_ids.add(cand_id)
                candidates.append(
                    CandidateLinkItem(
                        candidate_id=cand_id,
                        source_document_id=doc_a.document_id,
                        source_original_document_id=doc_a.original_document_id,
                        source_bundle_id=doc_a.bundle_id,
                        source_filename=doc_a.source_filename,
                        source_document_type=doc_a.document_type,
                        source_pages=list(doc_a.page_numbers),
                        target_type=CandidateTargetType.DOCUMENT,
                        target_id=doc_b.document_id,
                        target_document_ids=[doc_b.document_id],
                        target_bundle_ids=[doc_b.bundle_id],
                        target_filenames=[doc_b.source_filename],
                        target_pages=list(doc_b.page_numbers),
                        match_rule=rule,
                        confidence=conf,
                        reason=reason,
                        supporting_signals=signals,
                        signal_categories_present=list(
                            dict.fromkeys(s.category for s in signals)
                        ),
                        provenance=prov,
                    )
                )

        return candidates

    # ------------------------------------------------------------------
    # Confirmation Guards & State Mutation (Isolated to Single Link)
    # ------------------------------------------------------------------

    def _raise_non_pending_candidate_error(
        self,
        *,
        cand_id: str,
        action: ReviewAction,
        state: dict,
    ) -> None:
        """Return HTTP 409 if candidate is blocked by an existing assignment/conflict, else 404."""
        try:
            target_type, src_doc_id, target_id = parse_candidate_id(cand_id)
        except InvalidReviewHistoryError:
            raise CandidateNotFoundError(
                f"Candidate '{cand_id}' was not found in the current review queue."
            )

        doc_to_txn_id: dict[str, str] = state["doc_to_txn_id"]
        doc_by_id: dict[str, NormalizedDocument] = state["doc_by_id"]
        working_groups: dict[str, MatchedTransactionGroup] = state["working_groups_by_id"]
        conflicting_pairs: set[tuple[str, str]] = state["conflicting_doc_pairs"]

        if src_doc_id in doc_to_txn_id:
            assigned_txn = doc_to_txn_id[src_doc_id]
            raise ReviewConflictError(
                f"Cannot {action.value} candidate '{cand_id}': document '{src_doc_id}' is already "
                f"confirmed in transaction '{assigned_txn}'."
            )

        if target_type == CandidateTargetType.DOCUMENT and target_id in doc_to_txn_id:
            assigned_txn = doc_to_txn_id[target_id]
            raise ReviewConflictError(
                f"Cannot {action.value} candidate '{cand_id}': document '{target_id}' is already "
                f"confirmed in transaction '{assigned_txn}'."
            )

        if src_doc_id in doc_by_id:
            src_doc = doc_by_id[src_doc_id]
            if target_type == CandidateTargetType.TRANSACTION and target_id in working_groups:
                target_docs = [doc_by_id[d] for d in working_groups[target_id].document_ids]
                po_conflict, pos_a, pos_b = _have_conflicting_explicit_pos([src_doc], target_docs)
                pair_conflict = any(
                    tuple(sorted((src_doc_id, t.document_id))) in conflicting_pairs
                    for t in target_docs
                )
                if po_conflict or pair_conflict:
                    raise ReviewConflictError(
                        f"Cannot {action.value} candidate '{cand_id}': conflicting explicit "
                        f"references ({sorted(pos_a)} vs {sorted(pos_b)}) or party mismatch."
                    )
            elif target_type == CandidateTargetType.DOCUMENT and target_id in doc_by_id:
                tgt_doc = doc_by_id[target_id]
                po_conflict, pos_a, pos_b = _have_conflicting_explicit_pos([src_doc], [tgt_doc])
                pair_conflict = tuple(sorted((src_doc_id, target_id))) in conflicting_pairs
                if po_conflict or pair_conflict:
                    raise ReviewConflictError(
                        f"Cannot {action.value} candidate '{cand_id}': conflicting explicit "
                        f"references ({sorted(pos_a)} vs {sorted(pos_b)}) or party mismatch."
                    )

        raise CandidateNotFoundError(
            f"Candidate '{cand_id}' does not exist in the current pending review queue."
        )

    def _assert_confirmation_allowed(
        self,
        *,
        candidate: CandidateLinkItem,
        state: dict,
    ) -> None:
        doc_by_id: dict[str, NormalizedDocument] = state["doc_by_id"]
        doc_to_txn_id: dict[str, str] = state["doc_to_txn_id"]
        working_groups: dict[str, MatchedTransactionGroup] = state["working_groups_by_id"]
        conflicting_pairs: set[tuple[str, str]] = state["conflicting_doc_pairs"]

        src_id = candidate.source_document_id
        if src_id in doc_to_txn_id:
            raise ReviewConflictError(
                f"Document '{src_id}' is already confirmed in transaction '{doc_to_txn_id[src_id]}' "
                f"and cannot be confirmed into '{candidate.target_id}'."
            )

        src_doc = doc_by_id[src_id]
        if candidate.target_type == CandidateTargetType.TRANSACTION:
            if candidate.target_id not in working_groups:
                raise CandidateNotFoundError(
                    f"Target transaction '{candidate.target_id}' does not exist."
                )
            group = working_groups[candidate.target_id]
            target_docs = [doc_by_id[d] for d in group.document_ids]
        else:
            tgt_id = candidate.target_id
            if tgt_id in doc_to_txn_id:
                raise ReviewConflictError(
                    f"Document '{tgt_id}' is already confirmed in transaction "
                    f"'{doc_to_txn_id[tgt_id]}'."
                )
            target_docs = [doc_by_id[tgt_id]]

        for t_doc in target_docs:
            if tuple(sorted((src_id, t_doc.document_id))) in conflicting_pairs:
                raise ReviewConflictError(
                    f"Cannot confirm '{candidate.candidate_id}': automatic matching flagged a "
                    f"conflict between '{src_id}' and '{t_doc.document_id}'."
                )

        po_conflict, pos_a, pos_b = _have_conflicting_explicit_pos([src_doc], target_docs)
        if po_conflict:
            raise ReviewConflictError(
                f"Cannot confirm '{candidate.candidate_id}': disjoint explicit purchase order "
                f"references ({sorted(pos_a)} vs {sorted(pos_b)})."
            )

    def _predict_resulting_transaction_id(
        self,
        *,
        candidate: CandidateLinkItem,
        state: dict,
    ) -> str:
        if candidate.target_type == CandidateTargetType.TRANSACTION:
            return candidate.target_id
        return f"txn_{state['next_txn_num']}"

    def _apply_confirmed_link(
        self,
        *,
        candidate: CandidateLinkItem,
        decision: ReviewDecisionRecord,
        doc_by_id: dict[str, NormalizedDocument],
        doc_order: dict[str, int],
        working_groups_by_id: dict[str, MatchedTransactionGroup],
        doc_to_txn_id: dict[str, str],
        base_conflicts,
        next_txn_num: int,
        next_link_num: int,
        alloc_conflict_id,
    ) -> tuple[str, str, int, int]:
        """Apply ONE human-confirmed link without affecting any sibling candidate links."""
        link_id = f"hlink:{next_link_num}"
        next_link_num += 1

        rationale_suffix = f" Reviewer rationale: {decision.rationale}" if decision.rationale else ""

        if candidate.target_type == CandidateTargetType.TRANSACTION:
            txn_id = candidate.target_id
            existing_group = working_groups_by_id[txn_id]
            anchor_doc_id = existing_group.document_ids[0]
            new_doc_ids = sorted(
                [*existing_group.document_ids, candidate.source_document_id],
                key=lambda d_id: doc_order[d_id],
            )
            human_link = DocumentLink(
                link_id=link_id,
                source_document_id=candidate.source_document_id,
                target_document_id=anchor_doc_id,
                match_rule=MatchRule.HUMAN_REVIEW_CONFIRMED,
                matched_reference_type=None,
                matched_value=None,
                status=LinkStatus.LINKED,
                confidence=MatchConfidence.HUMAN_CONFIRMED,
                rule_basis=(
                    f"Explicitly confirmed by human review ({decision.decision_id}) linking "
                    f"{candidate.source_document_id} to {txn_id}.{rationale_suffix}"
                ),
                review_decision_id=decision.decision_id,
                provenance=list(candidate.provenance),
            )
            new_links = [*existing_group.links, human_link]
        else:
            txn_id = f"txn_{next_txn_num}"
            next_txn_num += 1
            new_doc_ids = sorted(
                [candidate.source_document_id, candidate.target_id],
                key=lambda d_id: doc_order[d_id],
            )
            human_link = DocumentLink(
                link_id=link_id,
                source_document_id=candidate.source_document_id,
                target_document_id=candidate.target_id,
                match_rule=MatchRule.HUMAN_REVIEW_CONFIRMED,
                matched_reference_type=None,
                matched_value=None,
                status=LinkStatus.LINKED,
                confidence=MatchConfidence.HUMAN_CONFIRMED,
                rule_basis=(
                    f"Explicitly confirmed by human review ({decision.decision_id}) linking "
                    f"{candidate.source_document_id} and {candidate.target_id} into {txn_id}."
                    f"{rationale_suffix}"
                ),
                review_decision_id=decision.decision_id,
                provenance=list(candidate.provenance),
            )
            new_links = [human_link]

        comp_set = set(new_doc_ids)
        comp_docs = [doc_by_id[d_id] for d_id in new_doc_ids]
        group_conflicts = [
            c for c in base_conflicts if any(d_id in comp_set for d_id in c.document_ids)
        ]

        rebuilt_group, _ = self._matcher._build_transaction_group(
            transaction_id=txn_id,
            docs=comp_docs,
            links=new_links,
            conflicts=group_conflicts,
            next_conflict_id=alloc_conflict_id,
        )
        working_groups_by_id[txn_id] = rebuilt_group
        for d_id in new_doc_ids:
            doc_to_txn_id[d_id] = txn_id

        return txn_id, link_id, next_txn_num, next_link_num

    # ------------------------------------------------------------------
    # Response Materialisation
    # ------------------------------------------------------------------

    def _materialize_matching_response(self, state: dict) -> MatchingResponse:
        """Build a clean MatchingResponse reflecting confirmed human links + remaining pending ambiguities."""
        base: MatchingResponse = state["base_matching"]
        doc_by_id: dict[str, NormalizedDocument] = state["doc_by_id"]
        doc_order: dict[str, int] = state["doc_order"]
        working_groups_by_id: dict[str, MatchedTransactionGroup] = state["working_groups_by_id"]
        doc_to_txn_id: dict[str, str] = state["doc_to_txn_id"]
        pending_candidates: list[CandidateLinkItem] = state["pending_candidates"]
        base_unmatched_reason: dict[str, str] = state["base_unmatched_reason"]

        ordered_groups = [
            working_groups_by_id[tid]
            for tid in sorted(
                working_groups_by_id.keys(),
                key=lambda tid: doc_order[working_groups_by_id[tid].document_ids[0]],
            )
        ]

        # Rebuild unmatched_documents strictly from remaining unmatched docs
        pending_groups_by_doc: dict[str, list[str]] = {}
        for c in pending_candidates:
            if c.target_type == CandidateTargetType.TRANSACTION:
                pending_groups_by_doc.setdefault(c.source_document_id, []).append(c.target_id)

        unmatched_docs: list[UnmatchedDocument] = []
        for d_id in sorted(
            (d for d in doc_by_id if d not in doc_to_txn_id),
            key=lambda d: doc_order[d],
        ):
            doc = doc_by_id[d_id]
            explicit_refs = [
                f"{r.reference_type.value}:{r.canonical}"
                for r in doc.references
                if r.reference_type != ReferenceType.DOCUMENT_PRIMARY
            ]
            unmatched_docs.append(
                UnmatchedDocument(
                    document_id=doc.document_id,
                    bundle_id=doc.bundle_id,
                    source_filename=doc.source_filename,
                    document_type=doc.document_type,
                    page_numbers=list(doc.page_numbers),
                    reason=base_unmatched_reason.get(
                        doc.document_id,
                        "Document remains unmatched without an explicit link or human confirmation.",
                    ),
                    explicit_references_present=explicit_refs,
                    candidate_group_ids=sorted(set(pending_groups_by_doc.get(d_id, []))),
                    provenance=[_doc_provenance(doc)],
                )
            )

        # Rebuild ambiguous_matches strictly from remaining pending candidates (rejected & confirmed excluded!)
        updated_ambiguities: list[AmbiguousMatch] = []
        for idx, cand in enumerate(pending_candidates, start=1):
            updated_ambiguities.append(
                AmbiguousMatch(
                    ambiguity_id=f"amb:rev:{idx}",
                    document_id=cand.source_document_id,
                    candidate_document_ids=(
                        [cand.target_id]
                        if cand.target_type == CandidateTargetType.DOCUMENT
                        else []
                    ),
                    candidate_group_ids=(
                        [cand.target_id]
                        if cand.target_type == CandidateTargetType.TRANSACTION
                        else []
                    ),
                    match_rule=cand.match_rule,
                    confidence=cand.confidence,
                    auto_linked=False,
                    reason=cand.reason,
                    provenance=list(cand.provenance),
                )
            )

        return MatchingResponse(
            schema_version=base.schema_version,
            input_bundle_count=base.input_bundle_count,
            input_document_count=base.input_document_count,
            normalized_documents=list(base.normalized_documents),
            transaction_groups=ordered_groups,
            unmatched_documents=unmatched_docs,
            ambiguous_matches=updated_ambiguities,
            conflicts=list(base.conflicts),
            warnings=list(base.warnings),
        )

    def _assemble_queue_response(self, state: dict) -> ReviewQueueResponse:
        base: MatchingResponse = state["base_matching"]
        matching_fp: str = state["matching_fp"]
        doc_by_id: dict[str, NormalizedDocument] = state["doc_by_id"]
        doc_order: dict[str, int] = state["doc_order"]
        working_groups_by_id: dict[str, MatchedTransactionGroup] = state["working_groups_by_id"]
        doc_to_txn_id: dict[str, str] = state["doc_to_txn_id"]
        applied_decisions: list[ReviewDecisionRecord] = state["applied_decisions"]
        human_decision_by_link_id: dict[str, ReviewDecisionRecord] = state["human_decision_by_link_id"]
        pending_candidates: list[CandidateLinkItem] = state["pending_candidates"]
        base_unmatched_reason: dict[str, str] = state["base_unmatched_reason"]

        automatic_links: list[ConfirmedLinkSummary] = []
        human_links: list[ConfirmedLinkSummary] = []

        ordered_txn_ids = sorted(
            working_groups_by_id.keys(),
            key=lambda tid: doc_order[working_groups_by_id[tid].document_ids[0]],
        )
        for txn_id in ordered_txn_ids:
            group = working_groups_by_id[txn_id]
            for link in group.links:
                if link.status != LinkStatus.LINKED:
                    continue
                src = doc_by_id[link.source_document_id]
                tgt = doc_by_id[link.target_document_id]
                if link.confidence == MatchConfidence.HUMAN_CONFIRMED:
                    dec = human_decision_by_link_id.get(link.link_id)
                    human_links.append(
                        ConfirmedLinkSummary(
                            link_id=link.link_id,
                            link_origin="human_confirmed",
                            transaction_id=txn_id,
                            source_document_id=src.document_id,
                            source_original_document_id=src.original_document_id,
                            source_bundle_id=src.bundle_id,
                            source_filename=src.source_filename,
                            source_pages=list(src.page_numbers),
                            target_document_id=tgt.document_id,
                            target_original_document_id=tgt.original_document_id,
                            target_bundle_id=tgt.bundle_id,
                            target_filename=tgt.source_filename,
                            target_pages=list(tgt.page_numbers),
                            match_rule=link.match_rule,
                            matched_reference_type=link.matched_reference_type,
                            matched_value=link.matched_value,
                            confidence=link.confidence,
                            rationale=link.rule_basis,
                            review_decision_id=link.review_decision_id,
                            decided_at=dec.decided_at if dec else None,
                            reviewer=dec.reviewer if dec else None,
                            provenance=list(link.provenance),
                        )
                    )
                elif link.confidence == MatchConfidence.HIGH_EXPLICIT_REFERENCE:
                    automatic_links.append(
                        ConfirmedLinkSummary(
                            link_id=link.link_id,
                            link_origin="automatic_explicit_reference",
                            transaction_id=txn_id,
                            source_document_id=src.document_id,
                            source_original_document_id=src.original_document_id,
                            source_bundle_id=src.bundle_id,
                            source_filename=src.source_filename,
                            source_pages=list(src.page_numbers),
                            target_document_id=tgt.document_id,
                            target_original_document_id=tgt.original_document_id,
                            target_bundle_id=tgt.bundle_id,
                            target_filename=tgt.source_filename,
                            target_pages=list(tgt.page_numbers),
                            match_rule=link.match_rule,
                            matched_reference_type=link.matched_reference_type,
                            matched_value=link.matched_value,
                            confidence=link.confidence,
                            rationale=link.rule_basis,
                            review_decision_id=None,
                            decided_at=None,
                            reviewer=None,
                            provenance=list(link.provenance),
                        )
                    )

        rejected_candidates: list[RejectedCandidateSummary] = []
        rejected_by_doc: dict[str, list[str]] = {}
        for dec in applied_decisions:
            if dec.action == ReviewAction.REJECT:
                rejected_candidates.append(
                    RejectedCandidateSummary(
                        candidate_id=dec.candidate_id,
                        decision_id=dec.decision_id,
                        source_document_id=dec.source_document_id,
                        source_original_document_id=dec.source_original_document_id,
                        source_bundle_id=dec.source_bundle_id,
                        source_filename=dec.source_filename,
                        source_pages=list(dec.source_pages),
                        target_type=dec.target_type,
                        target_id=dec.target_id,
                        target_document_ids=list(dec.target_document_ids),
                        rationale=dec.rationale,
                        reviewer=dec.reviewer,
                        decided_at=dec.decided_at,
                        supporting_signals_snapshot=list(dec.supporting_signals_snapshot),
                        provenance=list(dec.provenance),
                    )
                )
                rejected_by_doc.setdefault(dec.source_document_id, []).append(dec.candidate_id)
                if dec.target_type == CandidateTargetType.DOCUMENT:
                    rejected_by_doc.setdefault(dec.target_id, []).append(dec.candidate_id)

        pending_by_doc: dict[str, list[str]] = {}
        for cand in pending_candidates:
            pending_by_doc.setdefault(cand.source_document_id, []).append(cand.candidate_id)
            if cand.target_type == CandidateTargetType.DOCUMENT:
                pending_by_doc.setdefault(cand.target_id, []).append(cand.candidate_id)

        unmatched_items: list[UnmatchedDocumentReviewItem] = []
        for d_id in sorted(
            (d for d in doc_by_id if d not in doc_to_txn_id),
            key=lambda d: doc_order[d],
        ):
            doc = doc_by_id[d_id]
            unmatched_items.append(
                UnmatchedDocumentReviewItem(
                    document_id=doc.document_id,
                    original_document_id=doc.original_document_id,
                    bundle_id=doc.bundle_id,
                    source_filename=doc.source_filename,
                    document_type=doc.document_type,
                    document_type_label=doc.document_type_label,
                    page_numbers=list(doc.page_numbers),
                    unmatched_reason=base_unmatched_reason.get(
                        doc.document_id,
                        "Document remains unmatched without an explicit link or human confirmation.",
                    ),
                    explicit_references=[
                        f"{r.reference_type.value}:{r.canonical}" for r in doc.references
                    ],
                    pending_candidate_ids=pending_by_doc.get(d_id, []),
                    rejected_candidate_ids=rejected_by_doc.get(d_id, []),
                    provenance=_doc_provenance(doc),
                    field_provenance=list(doc.field_provenance),
                )
            )

        review_fp = compute_review_state_fingerprint(matching_fp, applied_decisions)
        summary = ReviewSummary(
            unmatched_document_count=len(unmatched_items),
            automatic_confirmed_link_count=len(automatic_links),
            human_confirmed_link_count=len(human_links),
            pending_candidate_count=len(pending_candidates),
            rejected_candidate_count=len(rejected_candidates),
            total_decision_count=len(applied_decisions),
        )

        return ReviewQueueResponse(
            schema_version=REVIEW_SCHEMA_VERSION,
            matching_state_fingerprint=matching_fp,
            review_state_fingerprint=review_fp,
            summary=summary,
            unmatched_documents=unmatched_items,
            automatic_confirmed_links=automatic_links,
            human_confirmed_links=human_links,
            pending_candidates=pending_candidates,
            rejected_candidates=rejected_candidates,
            decision_history=list(applied_decisions),
            warnings=list(base.warnings),
        )

    @staticmethod
    def _resolve_reviewer_context(
        *,
        injected: ReviewerContext | None,
        caller_supplied: ReviewerContext | None,
    ) -> ReviewerContext:
        """Prefer authenticated context when available; never fabricate user identity."""
        if injected is not None and injected.identity_source == "auth_context":
            return injected
        if caller_supplied is not None:
            has_any_identity = any(
                v is not None and str(v).strip() != ""
                for v in (caller_supplied.reviewer_id, caller_supplied.display_name, caller_supplied.role)
            )
            if has_any_identity:
                return ReviewerContext(
                    reviewer_id=caller_supplied.reviewer_id,
                    display_name=caller_supplied.display_name,
                    role=caller_supplied.role,
                    identity_source="caller_supplied",
                )
        if injected is not None:
            return injected
        return ReviewerContext(identity_source="unrecorded")

    @staticmethod
    def _next_transaction_number(existing_txn_ids: Sequence[str] | set[str]) -> int:
        max_num = 0
        for tid in existing_txn_ids:
            if tid.startswith("txn_"):
                suffix = tid[4:]
                if suffix.isdigit():
                    max_num = max(max_num, int(suffix))
        return max_num + 1

    @staticmethod
    def _next_human_link_number(groups: Sequence[MatchedTransactionGroup]) -> int:
        max_num = 0
        for g in groups:
            for link in g.links:
                if link.link_id.startswith("hlink:"):
                    suffix = link.link_id[6:]
                    if suffix.isdigit():
                        max_num = max(max_num, int(suffix))
        return max_num + 1

    @staticmethod
    def _dedup_provenance(provenance: Sequence[ProvenanceRef]) -> list[ProvenanceRef]:
        seen: set[tuple[str, str, tuple[int, ...], str, str | None]] = set()
        result: list[ProvenanceRef] = []
        for p in provenance:
            key = (p.bundle_id, p.document_id, tuple(p.source_pages), p.field_path, p.source_text)
            if key not in seen:
                seen.add(key)
                result.append(p)
        return result


__all__ = [
    "CandidateNotFoundError",
    "EvidenceReviewService",
    "InvalidReviewHistoryError",
    "ReviewConflictError",
    "ReviewDecisionRepository",
    "ReviewWorkflowError",
    "StaleReviewStateError",
    "StatelessReplayDecisionStore",
    "compute_matching_state_fingerprint",
    "compute_review_state_fingerprint",
    "make_doc_to_doc_candidate_id",
    "make_doc_to_txn_candidate_id",
    "parse_candidate_id",
]
