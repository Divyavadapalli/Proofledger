"""Deterministic evidence normalisation service (zero LLM calls, zero DB writes)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from app.models.documents import (
    CommunicationDirection,
    DocumentExtractionResponse,
    DocumentType,
    ExtractedDocument,
    FieldProvenance,
    PaymentEvidenceSource,
    PaymentRecord,
    ProvisionalHold,
)
from app.models.matching import (
    CurrencyParseStatus,
    DateParseStatus,
    HoldAgreementStatus,
    NormalizedCommunication,
    NormalizedCurrency,
    NormalizedDate,
    NormalizedDecimal,
    NormalizedDeliveryEvidence,
    NormalizedDeliveryLot,
    NormalizedDocument,
    NormalizedHoldOrDeduction,
    NormalizedLineItem,
    NormalizedParty,
    NormalizedPaymentEvidence,
    NormalizedReference,
    NormalizedTransactionTotals,
    NormalizedUncertainty,
    PaymentConfirmationClass,
    ProvenanceRef,
    ReferenceType,
)

SUPPORTED_EXTRACTION_SCHEMA_VERSION = "2.0"

ISO_CURRENCY_CODES = {
    "AED",
    "AUD",
    "CAD",
    "CHF",
    "CNY",
    "EUR",
    "GBP",
    "HKD",
    "INR",
    "JPY",
    "MYR",
    "NZD",
    "SGD",
    "USD",
}

UNAMBIGUOUS_CURRENCY_MAP: dict[str, str] = {
    "₹": "INR",
    "indian rupee": "INR",
    "indian rupees": "INR",
    "€": "EUR",
    "euro": "EUR",
    "euros": "EUR",
    "£": "GBP",
    "pound sterling": "GBP",
    "british pound": "GBP",
    "british pounds": "GBP",
    "us$": "USD",
    "usd$": "USD",
    "us dollar": "USD",
    "us dollars": "USD",
}

AMBIGUOUS_CURRENCY_TOKENS = {
    "$",
    "¥",
    "rs",
    "rs.",
    "rupee",
    "rupees",
    "kr",
    "kr.",
    "dollar",
    "dollars",
}

UNIT_CANONICAL_MAP: dict[str, str] = {
    "unit": "unit",
    "units": "unit",
    "pc": "pcs",
    "pcs": "pcs",
    "piece": "pcs",
    "pieces": "pcs",
    "no": "nos",
    "no.": "nos",
    "nos": "nos",
    "nos.": "nos",
    "kg": "kg",
    "kgs": "kg",
    "kilogram": "kg",
    "kilograms": "kg",
    "g": "g",
    "gm": "g",
    "gms": "g",
    "gram": "g",
    "grams": "g",
    "mt": "mt",
    "tonne": "mt",
    "tonnes": "mt",
    "metric ton": "mt",
    "metric tons": "mt",
    "l": "l",
    "ltr": "l",
    "ltrs": "l",
    "liter": "l",
    "liters": "l",
    "litre": "l",
    "litres": "l",
    "box": "box",
    "boxes": "box",
    "set": "set",
    "sets": "set",
    "hr": "hour",
    "hrs": "hour",
    "hour": "hour",
    "hours": "hour",
}

NAMED_MONTH_FORMATS = (
    "%d %B %Y",
    "%d %b %Y",
    "%d %B, %Y",
    "%d %b, %Y",
    "%B %d, %Y",
    "%b %d, %Y",
    "%B %d %Y",
    "%b %d %Y",
    "%d-%B-%Y",
    "%d-%b-%Y",
)

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NUMERIC_SLASH_OR_DASH_DATE_RE = re.compile(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$")


class NormalisationError(ValueError):
    """Raised when an extraction bundle cannot be deterministically normalised."""


def to_safe_decimal(value: Decimal | int | float | str) -> Decimal:
    """Convert numeric values safely to Decimal via string representation (never raw float)."""
    if isinstance(value, Decimal):
        dec = value
    else:
        raw_str = str(value).strip().replace(",", "")
        try:
            dec = Decimal(raw_str)
        except InvalidOperation as exc:
            raise NormalisationError(f"Invalid numeric value for Decimal conversion: {value!r}") from exc

    if not dec.is_finite():
        raise NormalisationError(f"Non-finite numeric value is not supported: {value!r}")
    return dec


def canonicalize_reference_text(raw: str) -> tuple[str, str]:
    """Return (canonical_reference, alphanumeric_key) preserving separator structure in canonical."""
    collapsed = re.sub(r"\s+", " ", raw.strip())
    # Remove spaces immediately adjacent to common reference separators.
    no_sep_spaces = re.sub(r"\s*([/\\-])\s*", r"\1", collapsed)
    canonical = no_sep_spaces.upper()
    alphanumeric_key = re.sub(r"[^A-Z0-9]", "", canonical)
    return canonical, alphanumeric_key


def normalize_unit(unit_raw: str | None) -> str | None:
    """Normalise common unit aliases without conflating distinct physical units."""
    if unit_raw is None:
        return None
    cleaned = re.sub(r"\s+", " ", unit_raw.strip()).lower()
    if not cleaned:
        return None
    return UNIT_CANONICAL_MAP.get(cleaned, cleaned)


def normalize_party_name(raw: str) -> tuple[str, str]:
    """Return (canonical_name, comparison_key) while preserving raw party string."""
    canonical_name = re.sub(r"\s+", " ", raw.strip())
    key = canonical_name.lower()
    key = key.replace("&", " and ")
    key = re.sub(r"[^\w\s]", " ", key)
    key = re.sub(r"\s+", " ", key).strip()

    # Standardize common legal entity suffixes strictly in comparison_key.
    suffix_replacements = (
        (r"\bpvt\s+ltd\b", "private limited"),
        (r"\bpvt\s+limited\b", "private limited"),
        (r"\bprivate\s+ltd\b", "private limited"),
        (r"\bltd\b", "limited"),
        (r"\bco\b", "company"),
    )
    for pattern, replacement in suffix_replacements:
        key = re.sub(pattern, replacement, key)
    key = re.sub(r"\s+", " ", key).strip()
    return canonical_name, key


def normalize_email(raw: str | None) -> tuple[str | None, str | None]:
    """Return (normalized_email, domain) if valid-looking email text is provided."""
    if raw is None:
        return None, None
    cleaned = raw.strip().lower()
    if not cleaned:
        return None, None
    domain = cleaned.split("@", 1)[1] if "@" in cleaned else None
    return cleaned, domain or None


def normalize_date_value(raw: str, provenance: ProvenanceRef) -> NormalizedDate:
    """Parse unambiguous dates into ISO date; mark ambiguous numeric dates without guessing."""
    cleaned = re.sub(r"\s+", " ", raw.strip())

    if ISO_DATE_RE.match(cleaned):
        try:
            return NormalizedDate(
                raw=raw,
                iso_date=date.fromisoformat(cleaned),
                parse_status=DateParseStatus.PARSED_ISO,
                provenance=provenance,
            )
        except ValueError:
            return NormalizedDate(
                raw=raw,
                iso_date=None,
                parse_status=DateParseStatus.UNPARSEABLE,
                provenance=provenance,
            )

    for fmt in NAMED_MONTH_FORMATS:
        try:
            parsed = datetime.strptime(cleaned, fmt).date()
            return NormalizedDate(
                raw=raw,
                iso_date=parsed,
                parse_status=DateParseStatus.PARSED_NAMED_MONTH,
                provenance=provenance,
            )
        except ValueError:
            continue

    match = NUMERIC_SLASH_OR_DASH_DATE_RE.match(cleaned)
    if match:
        first, second, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        # When both numbers are <= 12 and unequal (e.g. 05/06/2026), DD/MM vs MM/DD is ambiguous.
        if 1 <= first <= 12 and 1 <= second <= 12 and first != second:
            return NormalizedDate(
                raw=raw,
                iso_date=None,
                parse_status=DateParseStatus.AMBIGUOUS,
                provenance=provenance,
            )
        if 1 <= first <= 31 and 1 <= second <= 12:
            try:
                return NormalizedDate(
                    raw=raw,
                    iso_date=date(year, second, first),
                    parse_status=DateParseStatus.PARSED_ISO,
                    provenance=provenance,
                )
            except ValueError:
                pass
        elif 1 <= first <= 12 and 13 <= second <= 31:
            try:
                return NormalizedDate(
                    raw=raw,
                    iso_date=date(year, first, second),
                    parse_status=DateParseStatus.PARSED_ISO,
                    provenance=provenance,
                )
            except ValueError:
                pass

    return NormalizedDate(
        raw=raw,
        iso_date=None,
        parse_status=DateParseStatus.UNPARSEABLE,
        provenance=provenance,
    )


def normalize_currency_value(raw: str, provenance: ProvenanceRef) -> NormalizedCurrency:
    """Normalise unambiguous ISO currency codes/symbols; keep ambiguous symbols null."""
    cleaned = re.sub(r"\s+", " ", raw.strip())
    upper = cleaned.upper()
    lower = cleaned.lower()

    if upper in ISO_CURRENCY_CODES:
        return NormalizedCurrency(
            raw=raw,
            iso_code=upper,
            parse_status=CurrencyParseStatus.EXACT_ISO,
            provenance=provenance,
        )

    if lower in UNAMBIGUOUS_CURRENCY_MAP:
        return NormalizedCurrency(
            raw=raw,
            iso_code=UNAMBIGUOUS_CURRENCY_MAP[lower],
            parse_status=CurrencyParseStatus.UNAMBIGUOUS_SYMBOL_OR_NAME,
            provenance=provenance,
        )

    if lower in AMBIGUOUS_CURRENCY_TOKENS:
        return NormalizedCurrency(
            raw=raw,
            iso_code=None,
            parse_status=CurrencyParseStatus.AMBIGUOUS_SYMBOL,
            provenance=provenance,
        )

    return NormalizedCurrency(
        raw=raw,
        iso_code=None,
        parse_status=CurrencyParseStatus.UNKNOWN,
        provenance=provenance,
    )


def classify_payment_confirmation(payment: PaymentRecord) -> PaymentConfirmationClass:
    """Classify payment evidence without ever treating payer-side advice as bank settlement."""
    if payment.evidence_source == PaymentEvidenceSource.PAYER_PAYMENT_ADVICE:
        return PaymentConfirmationClass.PAYER_ADVICE_UNCONFIRMED
    if (
        payment.evidence_source
        in (PaymentEvidenceSource.SUPPLIER_BANK_CONFIRMATION, PaymentEvidenceSource.BANK_STATEMENT)
        and payment.is_bank_confirmed is True
    ):
        return PaymentConfirmationClass.BANK_CONFIRMED_SETTLEMENT
    if payment.evidence_source == PaymentEvidenceSource.EMAIL_REFERENCE:
        return PaymentConfirmationClass.EMAIL_REFERENCE_UNCONFIRMED
    return PaymentConfirmationClass.UNKNOWN_CONFIRMATION


def classify_hold_agreement(hold: ProvisionalHold) -> HoldAgreementStatus:
    """Classify holds without ever treating provisional holds as approved deductions."""
    if hold.is_provisional is True or hold.is_agreed_deduction is False:
        return HoldAgreementStatus.PROVISIONAL_UNAGREED
    if hold.is_provisional is False and hold.is_agreed_deduction is True:
        return HoldAgreementStatus.APPROVED_DEDUCTION
    return HoldAgreementStatus.UNSPECIFIED_OR_DISPUTED


def _primary_reference_type_for_doc_type(doc_type: DocumentType) -> ReferenceType:
    if doc_type == DocumentType.PURCHASE_ORDER:
        return ReferenceType.PURCHASE_ORDER
    if doc_type in (DocumentType.SUPPLIER_INVOICE, DocumentType.TAX_INVOICE):
        return ReferenceType.INVOICE
    if doc_type in (
        DocumentType.DELIVERY_CHALLAN,
        DocumentType.WAREHOUSE_RECEIPT,
        DocumentType.DELIVERY_CHALLAN_AND_WAREHOUSE_RECEIPT,
    ):
        return ReferenceType.CHALLAN
    return ReferenceType.DOCUMENT_PRIMARY


class EvidenceNormaliser:
    """Normalises one or more schema v2.0 DocumentExtractionResponse bundles deterministically."""

    def normalize_bundles(
        self,
        bundles: Sequence[DocumentExtractionResponse],
    ) -> list[NormalizedDocument]:
        """Normalise all documents across extraction bundles with unique cross-bundle IDs."""
        normalized_docs: list[NormalizedDocument] = []

        for bundle_idx, bundle in enumerate(bundles, start=1):
            if bundle.schema_version != SUPPORTED_EXTRACTION_SCHEMA_VERSION:
                raise NormalisationError(
                    f"Unsupported extraction schema_version '{bundle.schema_version}' "
                    f"in bundle {bundle_idx} ('{bundle.filename}'). Expected "
                    f"'{SUPPORTED_EXTRACTION_SCHEMA_VERSION}'."
                )

            bundle_id = f"bundle_{bundle_idx}"
            seen_doc_ids_in_bundle: set[str] = set()

            for doc in bundle.documents:
                if doc.document_id in seen_doc_ids_in_bundle:
                    raise NormalisationError(
                        f"Duplicate document_id '{doc.document_id}' inside {bundle_id} "
                        f"('{bundle.filename}')."
                    )
                seen_doc_ids_in_bundle.add(doc.document_id)

                normalized_docs.append(
                    self._normalize_single_document(
                        doc=doc,
                        bundle_id=bundle_id,
                        source_filename=bundle.filename,
                    )
                )

        return normalized_docs

    def _normalize_single_document(
        self,
        *,
        doc: ExtractedDocument,
        bundle_id: str,
        source_filename: str,
    ) -> NormalizedDocument:
        unique_doc_id = f"{bundle_id}:{doc.document_id}"
        prov_by_path: dict[str, FieldProvenance] = {
            fp.field_path: fp for fp in doc.evidence.field_provenance
        }
        warnings: list[str] = []

        def make_prov(
            field_path: str,
            *,
            explicit_page: int | None = None,
            explicit_text: str | None = None,
        ) -> ProvenanceRef:
            fp = prov_by_path.get(field_path)
            if explicit_page is not None:
                pages = [explicit_page]
            elif fp is not None:
                pages = [fp.source_page]
            else:
                pages = list(doc.page_numbers)

            source_text = explicit_text if explicit_text is not None else (fp.source_text if fp else None)
            return ProvenanceRef(
                bundle_id=bundle_id,
                source_filename=source_filename,
                document_id=unique_doc_id,
                original_document_id=doc.document_id,
                source_pages=pages,
                field_path=field_path,
                source_text=source_text,
            )

        def build_ref(
            raw_ref: str,
            ref_type: ReferenceType,
            field_path: str,
            *,
            explicit_page: int | None = None,
            explicit_text: str | None = None,
        ) -> NormalizedReference | None:
            stripped = raw_ref.strip()
            if not stripped:
                return None
            canonical, alnum = canonicalize_reference_text(stripped)
            if not canonical:
                return None
            return NormalizedReference(
                reference_type=ref_type,
                raw=raw_ref,
                canonical=canonical,
                alphanumeric_key=alnum,
                provenance=make_prov(
                    field_path,
                    explicit_page=explicit_page,
                    explicit_text=explicit_text,
                ),
            )

        def build_date(
            raw_date: str | None,
            field_path: str,
            *,
            explicit_page: int | None = None,
            explicit_text: str | None = None,
        ) -> NormalizedDate | None:
            if raw_date is None or not raw_date.strip():
                return None
            norm_date = normalize_date_value(
                raw_date,
                make_prov(
                    field_path,
                    explicit_page=explicit_page,
                    explicit_text=explicit_text,
                ),
            )
            if norm_date.parse_status == DateParseStatus.AMBIGUOUS:
                warnings.append(
                    f"Ambiguous date '{raw_date}' at {field_path} was left unparsed (iso_date=null)."
                )
            elif norm_date.parse_status == DateParseStatus.UNPARSEABLE:
                warnings.append(
                    f"Unparseable date '{raw_date}' at {field_path} was preserved as raw text only."
                )
            return norm_date

        def build_currency(
            raw_currency: str | None,
            field_path: str,
            *,
            explicit_page: int | None = None,
            explicit_text: str | None = None,
        ) -> NormalizedCurrency | None:
            if raw_currency is None or not raw_currency.strip():
                return None
            norm_cur = normalize_currency_value(
                raw_currency,
                make_prov(
                    field_path,
                    explicit_page=explicit_page,
                    explicit_text=explicit_text,
                ),
            )
            if norm_cur.parse_status == CurrencyParseStatus.AMBIGUOUS_SYMBOL:
                warnings.append(
                    f"Ambiguous currency symbol '{raw_currency}' at {field_path} was not auto-mapped; iso_code left null."
                )
            elif norm_cur.parse_status == CurrencyParseStatus.UNKNOWN:
                warnings.append(
                    f"Unknown currency '{raw_currency}' at {field_path}; iso_code left null."
                )
            return norm_cur

        def build_decimal(
            val: Decimal | int | float | str | None,
            field_path: str,
            *,
            unit_raw: str | None = None,
            explicit_page: int | None = None,
            explicit_text: str | None = None,
        ) -> NormalizedDecimal | None:
            if val is None:
                return None
            dec = to_safe_decimal(val)
            return NormalizedDecimal(
                raw=str(val),
                value=dec,
                unit_raw=unit_raw,
                unit_canonical=normalize_unit(unit_raw),
                provenance=make_prov(
                    field_path,
                    explicit_page=explicit_page,
                    explicit_text=explicit_text,
                ),
            )

        # --- References (deduplicated per (type, canonical) within this document) ---
        references: list[NormalizedReference] = []
        seen_ref_keys: set[tuple[ReferenceType, str]] = set()

        def add_ref(ref: NormalizedReference | None) -> None:
            if ref is None:
                return
            key = (ref.reference_type, ref.canonical)
            if key not in seen_ref_keys:
                seen_ref_keys.add(key)
                references.append(ref)

        meta = doc.document_metadata
        primary_reference: NormalizedReference | None = None
        if meta.document_reference:
            primary_ref_type = _primary_reference_type_for_doc_type(meta.document_type)
            primary_reference = build_ref(
                meta.document_reference,
                primary_ref_type,
                "document_metadata.document_reference",
            )
            add_ref(primary_reference)

        for idx, po_ref in enumerate(meta.purchase_order_references):
            add_ref(
                build_ref(
                    po_ref,
                    ReferenceType.PURCHASE_ORDER,
                    f"document_metadata.purchase_order_references[{idx}]",
                )
            )
        for idx, inv_ref in enumerate(meta.invoice_references):
            add_ref(
                build_ref(
                    inv_ref,
                    ReferenceType.INVOICE,
                    f"document_metadata.invoice_references[{idx}]",
                )
            )
        for idx, ch_ref in enumerate(meta.challan_references):
            add_ref(
                build_ref(
                    ch_ref,
                    ReferenceType.CHALLAN,
                    f"document_metadata.challan_references[{idx}]",
                )
            )

        # --- Parties ---
        buyer_email_raw: str | None = None
        supplier_email_raw: str | None = None
        if doc.communication is not None:
            if doc.communication.direction == CommunicationDirection.BUYER_TO_SUPPLIER:
                buyer_email_raw = doc.communication.sender_email or doc.parties.sender_email
                supplier_email_raw = doc.communication.recipient_email or doc.parties.recipient_email
            elif doc.communication.direction == CommunicationDirection.SUPPLIER_TO_BUYER:
                supplier_email_raw = doc.communication.sender_email or doc.parties.sender_email
                buyer_email_raw = doc.communication.recipient_email or doc.parties.recipient_email

        def build_party(
            role: Literal["buyer", "supplier"],
            name: str | None,
            address: str | None,
            email_raw: str | None,
            field_path: str,
        ) -> NormalizedParty | None:
            if name is None or not name.strip():
                return None
            canonical_name, comp_key = normalize_party_name(name)
            email_norm, email_domain = normalize_email(email_raw)
            return NormalizedParty(
                role=role,
                raw=name,
                canonical_name=canonical_name,
                comparison_key=comp_key,
                address_raw=address,
                email_raw=email_raw,
                email_normalized=email_norm,
                email_domain=email_domain,
                provenance=make_prov(field_path),
            )

        buyer = build_party(
            "buyer",
            doc.parties.buyer_name,
            doc.parties.buyer_address,
            buyer_email_raw,
            "parties.buyer_name",
        )
        supplier = build_party(
            "supplier",
            doc.parties.supplier_name,
            doc.parties.supplier_address,
            supplier_email_raw,
            "parties.supplier_name",
        )

        # --- Transaction Totals & Line Items ---
        norm_transaction: NormalizedTransactionTotals | None = None
        if doc.transaction is not None:
            tx = doc.transaction
            norm_items: list[NormalizedLineItem] = []
            for idx, item in enumerate(tx.line_items):
                desc_canonical = (
                    re.sub(r"\s+", " ", item.item_description.strip())
                    if item.item_description and item.item_description.strip()
                    else None
                )
                norm_items.append(
                    NormalizedLineItem(
                        item_description_raw=item.item_description,
                        item_description_canonical=desc_canonical,
                        quantity=build_decimal(
                            item.quantity,
                            f"transaction.line_items[{idx}].quantity",
                            unit_raw=item.unit,
                            explicit_page=item.source_page,
                            explicit_text=item.source_text,
                        ),
                        unit_price=build_decimal(
                            item.unit_price,
                            f"transaction.line_items[{idx}].unit_price",
                            explicit_page=item.source_page,
                            explicit_text=item.source_text,
                        ),
                        line_total=build_decimal(
                            item.line_total,
                            f"transaction.line_items[{idx}].line_total",
                            explicit_page=item.source_page,
                            explicit_text=item.source_text,
                        ),
                        lot_reference_raw=item.lot_reference,
                        provenance=make_prov(
                            f"transaction.line_items[{idx}]",
                            explicit_page=item.source_page,
                            explicit_text=item.source_text,
                        ),
                    )
                )

            norm_transaction = NormalizedTransactionTotals(
                line_items=norm_items,
                subtotal=build_decimal(tx.subtotal, "transaction.subtotal"),
                tax_amount=build_decimal(tx.tax_amount, "transaction.tax_amount"),
                tax_note=tx.tax_note,
                total_amount=build_decimal(tx.total_amount, "transaction.total_amount"),
                currency=build_currency(tx.currency, "transaction.currency"),
            )

        # --- Delivery Evidence ---
        norm_delivery: NormalizedDeliveryEvidence | None = None
        if doc.delivery is not None:
            dlv = doc.delivery
            dlv_challan = (
                build_ref(
                    dlv.challan_reference,
                    ReferenceType.CHALLAN,
                    "delivery.challan_reference",
                )
                if dlv.challan_reference
                else None
            )
            add_ref(dlv_challan)

            norm_lots = [
                NormalizedDeliveryLot(
                    lot_name_raw=lot.lot_name,
                    lot_name_canonical=(
                        re.sub(r"\s+", " ", lot.lot_name.strip()).upper()
                        if lot.lot_name and lot.lot_name.strip()
                        else None
                    ),
                    dispatched_quantity=build_decimal(
                        lot.dispatched_quantity,
                        f"delivery.lots[{idx}].dispatched_quantity",
                        explicit_page=lot.source_page,
                        explicit_text=lot.source_text,
                    ),
                    received_quantity=build_decimal(
                        lot.received_quantity,
                        f"delivery.lots[{idx}].received_quantity",
                        explicit_page=lot.source_page,
                        explicit_text=lot.source_text,
                    ),
                    status_note=lot.status_note,
                    provenance=make_prov(
                        f"delivery.lots[{idx}]",
                        explicit_page=lot.source_page,
                        explicit_text=lot.source_text,
                    ),
                )
                for idx, lot in enumerate(dlv.lots)
            ]

            norm_delivery = NormalizedDeliveryEvidence(
                challan_reference=dlv_challan,
                dispatch_date=build_date(dlv.dispatch_date, "delivery.dispatch_date"),
                receipt_date=build_date(dlv.receipt_date, "delivery.receipt_date"),
                dispatched_quantity=build_decimal(
                    dlv.dispatched_quantity,
                    "delivery.dispatched_quantity",
                ),
                physically_received_quantity=build_decimal(
                    dlv.physically_received_quantity,
                    "delivery.physically_received_quantity",
                ),
                damaged_quantity=build_decimal(
                    dlv.damaged_quantity,
                    "delivery.damaged_quantity",
                ),
                lots=norm_lots,
                acceptance_scope_clause=dlv.acceptance_scope_clause,
                missing_supporting_documents=list(dlv.missing_supporting_documents),
            )

        # --- Payments (epistemically classified; never treated as bank settlement if advice) ---
        norm_payments: list[NormalizedPaymentEvidence] = []
        for idx, pay in enumerate(doc.payments):
            pay_ref = (
                build_ref(
                    pay.payment_reference,
                    ReferenceType.PAYMENT_UTR,
                    f"payments[{idx}].payment_reference",
                    explicit_page=pay.source_page,
                    explicit_text=pay.source_text,
                )
                if pay.payment_reference
                else None
            )
            add_ref(pay_ref)

            norm_payments.append(
                NormalizedPaymentEvidence(
                    payment_label=pay.payment_label,
                    payment_reference=pay_ref,
                    payment_date=build_date(
                        pay.payment_date,
                        f"payments[{idx}].payment_date",
                        explicit_page=pay.source_page,
                        explicit_text=pay.source_text,
                    ),
                    amount=build_decimal(
                        pay.payment_amount,
                        f"payments[{idx}].payment_amount",
                        explicit_page=pay.source_page,
                        explicit_text=pay.source_text,
                    ),
                    currency=build_currency(
                        pay.currency,
                        f"payments[{idx}].currency",
                        explicit_page=pay.source_page,
                        explicit_text=pay.source_text,
                    ),
                    stated_status=pay.stated_status,
                    evidence_source=pay.evidence_source,
                    confirmation_class=classify_payment_confirmation(pay),
                    is_bank_confirmed=pay.is_bank_confirmed,
                    confirmation_note=pay.confirmation_note,
                    payment_narration=pay.payment_narration,
                    provenance=make_prov(
                        f"payments[{idx}]",
                        explicit_page=pay.source_page,
                        explicit_text=pay.source_text,
                    ),
                )
            )

        # --- Communication & Provisional Holds ---
        norm_comm: NormalizedCommunication | None = None
        norm_holds: list[NormalizedHoldOrDeduction] = []
        if doc.communication is not None:
            comm = doc.communication
            sender_norm, _ = normalize_email(comm.sender_email)
            recipient_norm, _ = normalize_email(comm.recipient_email)

            for idx, hold in enumerate(comm.provisional_holds):
                norm_hold = NormalizedHoldOrDeduction(
                    amount=build_decimal(
                        hold.amount,
                        f"communication.provisional_holds[{idx}].amount",
                        explicit_page=hold.source_page,
                        explicit_text=hold.source_text,
                    ),
                    currency=build_currency(
                        hold.currency,
                        f"communication.provisional_holds[{idx}].currency",
                        explicit_page=hold.source_page,
                        explicit_text=hold.source_text,
                    ),
                    reason=hold.reason,
                    agreement_status=classify_hold_agreement(hold),
                    is_provisional=hold.is_provisional,
                    is_agreed_deduction=hold.is_agreed_deduction,
                    missing_supporting_documents=list(hold.missing_supporting_documents),
                    provenance=make_prov(
                        f"communication.provisional_holds[{idx}]",
                        explicit_page=hold.source_page,
                        explicit_text=hold.source_text,
                    ),
                )
                norm_holds.append(norm_hold)

            norm_comm = NormalizedCommunication(
                direction=comm.direction,
                sender_email_raw=comm.sender_email,
                sender_email_normalized=sender_norm,
                recipient_email_raw=comm.recipient_email,
                recipient_email_normalized=recipient_norm,
                sent_date=build_date(comm.sent_date, "communication.sent_date"),
                subject=comm.subject,
                stated_facts=list(comm.stated_facts),
                holds=list(norm_holds),
            )

        # --- Uncertainties ---
        norm_uncertainties = [
            NormalizedUncertainty(
                category=note.category,
                description=note.description,
                stated_value=note.stated_value,
                is_signed=note.is_signed,
                is_dated=note.is_dated,
                is_binding=note.is_binding,
                provenance=make_prov(
                    f"uncertainties[{idx}]",
                    explicit_page=note.source_page,
                    explicit_text=note.source_text,
                ),
            )
            for idx, note in enumerate(doc.uncertainties)
        ]

        return NormalizedDocument(
            bundle_id=bundle_id,
            source_filename=source_filename,
            document_id=unique_doc_id,
            original_document_id=doc.document_id,
            document_type=meta.document_type,
            document_type_label=meta.document_type_label,
            page_numbers=list(doc.page_numbers),
            shares_page_with_other_documents=doc.shares_page_with_other_documents,
            region_hint=doc.region_hint,
            extraction_warnings=list(doc.extraction_warnings),
            primary_reference=primary_reference,
            references=references,
            document_date=build_date(meta.document_date, "document_metadata.document_date"),
            document_disclaimers=list(meta.document_disclaimers),
            buyer=buyer,
            supplier=supplier,
            delivery_due_date=(
                build_date(
                    doc.commercial_terms.delivery_due_date,
                    "commercial_terms.delivery_due_date",
                )
                if doc.commercial_terms
                else None
            ),
            split_delivery_rule=(
                doc.commercial_terms.split_delivery_rule if doc.commercial_terms else None
            ),
            payment_terms=(
                doc.commercial_terms.payment_terms if doc.commercial_terms else None
            ),
            transaction=norm_transaction,
            delivery=norm_delivery,
            payments=norm_payments,
            communication=norm_comm,
            holds=norm_holds,
            uncertainties=norm_uncertainties,
            field_provenance=list(doc.evidence.field_provenance),
            missing_fields=list(doc.evidence.missing_fields),
            normalisation_warnings=warnings,
        )
