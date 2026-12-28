"""Offline unit tests for deterministic evidence normalisation (zero Gemini calls)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.models.documents import (
    DocumentEvidence,
    DocumentExtractionResponse,
    DocumentMetadata,
    DocumentType,
    ExtractedDocument,
    PartyDetails,
    PaymentEvidenceSource,
    PaymentRecord,
    ProvisionalHold,
)
from app.models.matching import (
    CurrencyParseStatus,
    DateParseStatus,
    HoldAgreementStatus,
    PaymentConfirmationClass,
    ProvenanceRef,
)
from app.services.normalisation_service import (
    EvidenceNormaliser,
    NormalisationError,
    canonicalize_reference_text,
    classify_hold_agreement,
    classify_payment_confirmation,
    normalize_currency_value,
    normalize_date_value,
    normalize_party_name,
    normalize_unit,
    to_safe_decimal,
)


def _dummy_prov(field_path: str = "test.field") -> ProvenanceRef:
    return ProvenanceRef(
        bundle_id="bundle_1",
        source_filename="test.pdf",
        document_id="bundle_1:doc_1",
        original_document_id="doc_1",
        source_pages=[1],
        field_path=field_path,
        source_text=None,
    )


def test_reference_canonicalization_preserves_separators_and_builds_alnum_key() -> None:
    """Reference normalisation should strip separator spaces without erasing separators."""
    canonical, alnum = canonicalize_reference_text("  mas / po / 26-1187  ")
    assert canonical == "MAS/PO/26-1187"
    assert alnum == "MASPO261187"

    c2, a2 = canonicalize_reference_text("MAS-PO-261187")
    assert c2 == "MAS-PO-261187"
    assert a2 == "MASPO261187"
    assert canonical != c2  # Distinct canonicals; separator drift detected explicitly.


def test_date_normalisation_parses_unambiguous_and_rejects_ambiguous_guessing() -> None:
    """Unambiguous ISO and named-month dates parse; ambiguous DD/MM vs MM/DD stays null."""
    iso = normalize_date_value("2026-12-02", _dummy_prov())
    assert iso.iso_date == date(2026, 12, 2)
    assert iso.parse_status == DateParseStatus.PARSED_ISO
    assert iso.raw == "2026-12-02"

    named = normalize_date_value("2 December 2026", _dummy_prov())
    assert named.iso_date == date(2026, 12, 2)
    assert named.parse_status == DateParseStatus.PARSED_NAMED_MONTH
    assert named.raw == "2 December 2026"

    unambiguous_slash = normalize_date_value("16/12/2026", _dummy_prov())
    assert unambiguous_slash.iso_date == date(2026, 12, 16)
    assert unambiguous_slash.parse_status == DateParseStatus.PARSED_ISO

    ambiguous = normalize_date_value("05/06/2026", _dummy_prov())
    assert ambiguous.iso_date is None
    assert ambiguous.parse_status == DateParseStatus.AMBIGUOUS
    assert ambiguous.raw == "05/06/2026"


def test_currency_normalisation_never_guesses_ambiguous_symbols() -> None:
    """Ambiguous symbols like '$' and 'Rs.' must leave iso_code as null."""
    inr = normalize_currency_value("INR", _dummy_prov())
    assert inr.iso_code == "INR"
    assert inr.parse_status == CurrencyParseStatus.EXACT_ISO

    rupee_symbol = normalize_currency_value("₹", _dummy_prov())
    assert rupee_symbol.iso_code == "INR"
    assert rupee_symbol.parse_status == CurrencyParseStatus.UNAMBIGUOUS_SYMBOL_OR_NAME

    dollar_symbol = normalize_currency_value("$", _dummy_prov())
    assert dollar_symbol.raw == "$"
    assert dollar_symbol.iso_code is None
    assert dollar_symbol.parse_status == CurrencyParseStatus.AMBIGUOUS_SYMBOL

    rs_symbol = normalize_currency_value("Rs.", _dummy_prov())
    assert rs_symbol.raw == "Rs."
    assert rs_symbol.iso_code is None
    assert rs_symbol.parse_status == CurrencyParseStatus.AMBIGUOUS_SYMBOL


def test_safe_decimal_converts_via_string_representation() -> None:
    """Float inputs must convert cleanly via str(), avoiding binary float artifacts."""
    dec_point_one = to_safe_decimal(0.1)
    assert dec_point_one == Decimal("0.1")
    assert str(dec_point_one) == "0.1"

    assert to_safe_decimal("150,000.00") == Decimal("150000.00")
    assert to_safe_decimal(2000.0) == Decimal("2000.0")

    with pytest.raises(NormalisationError):
        to_safe_decimal(float("nan"))


def test_unit_and_party_normalisation_preserve_raw_and_normalize_keys() -> None:
    """Units normalize aliases cleanly; Indian corporate suffixes normalize only in comparison_key."""
    assert normalize_unit("units") == "unit"
    assert normalize_unit("PCS") == "pcs"
    assert normalize_unit("kgs") == "kg"
    assert normalize_unit("pcs") != normalize_unit("kg")

    raw_a, key_a = normalize_party_name("Meridian Auto Systems Private Limited")
    raw_b, key_b = normalize_party_name("Meridian Auto Systems Pvt. Ltd.")
    assert raw_a == "Meridian Auto Systems Private Limited"
    assert raw_b == "Meridian Auto Systems Pvt. Ltd."
    assert key_a == key_b == "meridian auto systems private limited"

    _, key_c = normalize_party_name("Deccan Fasteners & Components")
    _, key_d = normalize_party_name("Deccan Fasteners and Components")
    assert key_c == key_d == "deccan fasteners and components"


def test_epistemic_classification_of_payments_and_holds() -> None:
    """Payer advice is never bank settlement; provisional hold is never approved deduction."""
    advice = PaymentRecord(
        payment_reference="MAS-UTR-261210-441",
        payment_amount=60000.0,
        stated_status="Successful",
        evidence_source=PaymentEvidenceSource.PAYER_PAYMENT_ADVICE,
        is_bank_confirmed=False,
        source_page=4,
    )
    assert classify_payment_confirmation(advice) == PaymentConfirmationClass.PAYER_ADVICE_UNCONFIRMED

    bank_confirm = PaymentRecord(
        payment_reference="MAS-UTR-261210-441",
        payment_amount=60000.0,
        stated_status="Credited",
        evidence_source=PaymentEvidenceSource.SUPPLIER_BANK_CONFIRMATION,
        is_bank_confirmed=True,
        source_page=1,
    )
    assert classify_payment_confirmation(bank_confirm) == PaymentConfirmationClass.BANK_CONFIRMED_SETTLEMENT

    provisional = ProvisionalHold(
        amount=12000.0,
        currency="INR",
        is_provisional=True,
        is_agreed_deduction=False,
        source_page=5,
    )
    assert classify_hold_agreement(provisional) == HoldAgreementStatus.PROVISIONAL_UNAGREED

    approved = ProvisionalHold(
        amount=5000.0,
        currency="INR",
        is_provisional=False,
        is_agreed_deduction=True,
        source_page=1,
    )
    assert classify_hold_agreement(approved) == HoldAgreementStatus.APPROVED_DEDUCTION


def test_multi_bundle_normalisation_generates_unique_document_ids_and_provenance() -> None:
    """Documents from multiple PDFs with identical doc_1 IDs must get unique cross-bundle IDs."""
    bundle_1 = DocumentExtractionResponse(
        schema_version="2.0",
        filename="po_file.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=1,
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
            )
        ],
    )
    bundle_2 = DocumentExtractionResponse(
        schema_version="2.0",
        filename="invoice_file.pdf",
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
                parties=PartyDetails(buyer_name="Meridian Auto Systems Private Limited"),
                evidence=DocumentEvidence(source_pages=[1]),
            )
        ],
    )

    normaliser = EvidenceNormaliser()
    normalized = normaliser.normalize_bundles([bundle_1, bundle_2])

    assert [d.document_id for d in normalized] == ["bundle_1:doc_1", "bundle_2:doc_1"]
    assert normalized[0].source_filename == "po_file.pdf"
    assert normalized[1].source_filename == "invoice_file.pdf"
    assert normalized[0].primary_reference is not None
    assert normalized[0].primary_reference.provenance.bundle_id == "bundle_1"
    assert normalized[0].primary_reference.provenance.source_filename == "po_file.pdf"
    assert normalized[1].primary_reference is not None
    assert normalized[1].primary_reference.provenance.bundle_id == "bundle_2"
    assert normalized[1].primary_reference.provenance.source_filename == "invoice_file.pdf"


def test_normaliser_rejects_unsupported_schema_version() -> None:
    """Extraction bundles not using schema_version '2.0' must raise NormalisationError."""
    bad_bundle = DocumentExtractionResponse(
        schema_version="1.0",
        filename="old.pdf",
        page_count=1,
        model="gemini-3.5-flash",
        document_count=0,
        documents=[],
    )
    with pytest.raises(NormalisationError, match="Unsupported extraction schema_version"):
        EvidenceNormaliser().normalize_bundles([bad_bundle])
