"""Offline unit tests for in-memory PDF validation, slicing, and page remapping."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.utils.pdf_utils import (
    PdfPageLimitError,
    PdfSliceError,
    PdfValidationError,
    remap_slice_page,
    slice_pdf_pages,
    validate_pdf_bytes,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC_CASE_2_PDF = REPO_ROOT / "tests" / "fixtures" / "synthetic_transaction_case_2.pdf"


def test_synthetic_fixture_exists_and_validates_as_five_pages() -> None:
    """Fixture PDF should exist and validate as a 5-page PDF."""
    assert SYNTHETIC_CASE_2_PDF.is_file(), f"Missing fixture at {SYNTHETIC_CASE_2_PDF}"
    pdf_bytes = SYNTHETIC_CASE_2_PDF.read_bytes()

    assert validate_pdf_bytes(pdf_bytes, max_pages=30) == 5


def test_validate_pdf_enforces_max_pages_limit() -> None:
    """PDFs exceeding max_pages should raise PdfPageLimitError."""
    pdf_bytes = SYNTHETIC_CASE_2_PDF.read_bytes()

    with pytest.raises(PdfPageLimitError, match="exceeding the maximum allowed limit of 3 pages"):
        validate_pdf_bytes(pdf_bytes, max_pages=3)


def test_validate_pdf_rejects_empty_and_invalid_bytes() -> None:
    """Empty or non-PDF bytes should raise PdfValidationError."""
    with pytest.raises(PdfValidationError, match="empty"):
        validate_pdf_bytes(b"")

    with pytest.raises(PdfValidationError, match="signature"):
        validate_pdf_bytes(b"plain text")


def test_slice_single_pages_from_synthetic_fixture_are_isolated() -> None:
    """Each sliced page should contain only that document's text and no other page's facts."""
    pdf_bytes = SYNTHETIC_CASE_2_PDF.read_bytes()

    page_2_slice = slice_pdf_pages(pdf_bytes, [2])
    page_2_reader = PdfReader(io.BytesIO(page_2_slice))
    assert len(page_2_reader.pages) == 1
    page_2_text = page_2_reader.pages[0].extract_text()
    assert "DFC/INV/26-204" in page_2_text
    assert "MAS-UTR-261210-441" not in page_2_text
    assert "DFC/DC/26-091" not in page_2_text

    page_4_slice = slice_pdf_pages(pdf_bytes, [4])
    page_4_reader = PdfReader(io.BytesIO(page_4_slice))
    assert len(page_4_reader.pages) == 1
    page_4_text = page_4_reader.pages[0].extract_text()
    assert "MAS-UTR-261210-441" in page_4_text
    assert "MAS-UTR-261215-908" in page_4_text
    assert "DFC/DC/26-091" not in page_4_text


def test_slice_multi_page_range_preserves_order() -> None:
    """Multi-page slicing should preserve the requested page sequence."""
    pdf_bytes = SYNTHETIC_CASE_2_PDF.read_bytes()

    sliced = slice_pdf_pages(pdf_bytes, [1, 3])
    reader = PdfReader(io.BytesIO(sliced))
    assert len(reader.pages) == 2
    assert "MAS/PO/26-1187" in reader.pages[0].extract_text()
    assert "DFC/DC/26-091" in reader.pages[1].extract_text()


def test_slice_rejects_empty_duplicate_or_out_of_range_pages() -> None:
    """Slicer should reject invalid page index lists."""
    pdf_bytes = SYNTHETIC_CASE_2_PDF.read_bytes()

    with pytest.raises(PdfSliceError, match="At least one"):
        slice_pdf_pages(pdf_bytes, [])

    with pytest.raises(PdfSliceError, match="Duplicate"):
        slice_pdf_pages(pdf_bytes, [2, 2])

    with pytest.raises(PdfSliceError, match="out of range"):
        slice_pdf_pages(pdf_bytes, [0])

    with pytest.raises(PdfSliceError, match="out of range"):
        slice_pdf_pages(pdf_bytes, [6])


def test_remap_slice_page_maps_local_and_printed_pages_safely() -> None:
    """Slice page remapping should map local slice indices to original PDF pages."""
    # Single-page slice of original page 4: local page 1 -> 4; exact original 4 -> 4.
    assert remap_slice_page(1, [4]) == 4
    assert remap_slice_page(4, [4]) == 4

    # Multi-page slice of original pages [2, 3]: local 1 -> 2, local 2 -> 3.
    assert remap_slice_page(1, [2, 3]) == 2
    assert remap_slice_page(2, [2, 3]) == 3

    # Out-of-bounds page raises ValueError.
    with pytest.raises(ValueError, match="outside slice bounds"):
        remap_slice_page(5, [2, 3])
