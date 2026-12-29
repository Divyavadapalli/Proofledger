"""Deterministic evidence normalisation and cross-document matching API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.models.documents import DocumentExtractionResponse
from app.api.legacy_mode import allow_stateless_workflow
from app.models.matching import MatchingRequest, MatchingResponse
from app.services.matching_service import CrossDocumentMatcher
from app.services.normalisation_service import NormalisationError

router = APIRouter(
    prefix="/documents",
    tags=["Matching"],
    dependencies=[Depends(allow_stateless_workflow)],
)


def get_cross_document_matcher() -> CrossDocumentMatcher:
    """Dependency provider for deterministic CrossDocumentMatcher."""
    return CrossDocumentMatcher()


@router.post(
    "/match",
    response_model=MatchingResponse,
    summary="Normalise and deterministically match extracted v2.0 documents",
    description=(
        "Accepts either a single schema v2.0 DocumentExtractionResponse or a MatchingRequest "
        "containing one or more extraction bundles. Deterministically normalises references, "
        "dates, currencies, Decimal quantities, and parties while preserving original values "
        "and provenance, links documents strictly via exact explicit references, flags "
        "conflicts and ambiguities without forcing merges, and never computes payable amounts "
        "or legal/accounting determinations."
    ),
)
def match_documents(
    payload: DocumentExtractionResponse | MatchingRequest,
    matcher: CrossDocumentMatcher = Depends(get_cross_document_matcher),
) -> MatchingResponse:
    """Normalise v2.0 extraction bundle(s) and perform deterministic cross-document matching."""
    bundles = (
        [payload]
        if isinstance(payload, DocumentExtractionResponse)
        else payload.get_bundles()
    )

    try:
        return matcher.match_bundles(bundles)
    except NormalisationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
