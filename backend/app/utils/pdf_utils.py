"""In-memory PDF validation, page slicing, and provenance page-remapping utilities."""

from __future__ import annotations

import io
from collections.abc import Sequence

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError, PdfStreamError

PDF_MAGIC_HEADER = b"%PDF-"


class PdfValidationError(ValueError):
    """Raised when uploaded PDF bytes fail signature, structure, or encryption checks."""


class PdfPageLimitError(PdfValidationError):
    """Raised when an uploaded PDF exceeds the configured maximum page count."""


class PdfSliceError(ValueError):
    """Raised when requested page numbers cannot be sliced from a PDF."""


def validate_pdf_bytes(pdf_bytes: bytes, *, max_pages: int | None = None) -> int:
    """Validate PDF signature and structure in memory, returning total page count."""
    if not pdf_bytes:
        raise PdfValidationError("Uploaded PDF file is empty.")

    if not pdf_bytes.startswith(PDF_MAGIC_HEADER):
        raise PdfValidationError(
            "Invalid PDF file signature. Expected a valid PDF document."
        )

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes), strict=False)
        if reader.is_encrypted:
            raise PdfValidationError("Encrypted PDF files are not supported.")

        page_count = len(reader.pages)
        if page_count == 0:
            raise PdfValidationError("Uploaded PDF contains no pages.")

        if max_pages is not None and page_count > max_pages:
            raise PdfPageLimitError(
                f"Uploaded PDF has {page_count} pages, exceeding the maximum allowed limit of {max_pages} pages."
            )

        # Touch the first page object to catch corrupted page trees early.
        _ = reader.pages[0]
    except PdfValidationError:
        raise
    except (PdfReadError, PdfStreamError, ValueError, KeyError, IndexError) as exc:
        raise PdfValidationError("Malformed or unreadable PDF file.") from exc
    except Exception as exc:
        raise PdfValidationError("Unable to parse the uploaded PDF file.") from exc

    return page_count


def slice_pdf_pages(pdf_bytes: bytes, page_numbers: Sequence[int]) -> bytes:
    """Create an in-memory PDF containing only the requested 1-indexed pages.

    No temporary files are written to disk.
    """
    if not page_numbers:
        raise PdfSliceError("At least one 1-indexed page number is required to slice a PDF.")

    if len(set(page_numbers)) != len(page_numbers):
        raise PdfSliceError("Duplicate page numbers are not allowed when slicing a PDF.")

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes), strict=False)
        total_pages = len(reader.pages)
    except Exception as exc:
        raise PdfSliceError("Failed to read PDF for page slicing.") from exc

    for page_num in page_numbers:
        if not isinstance(page_num, int) or page_num < 1 or page_num > total_pages:
            raise PdfSliceError(
                f"Requested page {page_num} is out of range for a {total_pages}-page PDF."
            )

    writer = PdfWriter()
    for page_num in page_numbers:
        writer.add_page(reader.pages[page_num - 1])

    output_buffer = io.BytesIO()
    writer.write(output_buffer)
    return output_buffer.getvalue()


def remap_slice_page(reported_page: int, segment_pages: Sequence[int]) -> int:
    """Remap a 1-indexed slice page number to the original uploaded PDF page number.

    For a slice containing ``segment_pages`` (e.g. ``[3]`` or ``[2, 3]``):
    - ``1 <= reported_page <= len(segment_pages)`` maps to ``segment_pages[reported_page - 1]``.
    - If ``reported_page`` is outside ``1..len(segment_pages)`` but matches an exact
      original page in ``segment_pages`` (e.g. a single-page slice of page 3 where the
      page prints "PAGE 3"), that original page is preserved.
    - Any other value raises ``ValueError``.
    """
    if not segment_pages:
        raise ValueError("segment_pages must not be empty.")

    if 1 <= reported_page <= len(segment_pages):
        return segment_pages[reported_page - 1]

    if reported_page in segment_pages:
        return reported_page

    raise ValueError(
        f"Reported source_page {reported_page} is outside slice bounds (1..{len(segment_pages)}) "
        f"and segment pages {list(segment_pages)}."
    )


__all__ = [
    "PDF_MAGIC_HEADER",
    "PdfPageLimitError",
    "PdfSliceError",
    "PdfValidationError",
    "remap_slice_page",
    "slice_pdf_pages",
    "validate_pdf_bytes",
]
