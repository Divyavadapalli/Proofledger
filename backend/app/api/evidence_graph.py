"""Deterministic Transaction Evidence Graph API endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.legacy_mode import allow_stateless_workflow
from app.models.evidence_graph import TransactionEvidenceGraph
from app.models.matching import MatchingResponse
from app.services.evidence_graph_service import (
    EvidenceGraphBuilder,
    EvidenceGraphError,
)

router = APIRouter(
    prefix="/documents",
    tags=["Evidence Graph"],
    dependencies=[Depends(allow_stateless_workflow)],
)


def get_evidence_graph_builder() -> EvidenceGraphBuilder:
    """Dependency provider for deterministic EvidenceGraphBuilder."""
    return EvidenceGraphBuilder()


@router.post(
    "/evidence-graph",
    response_model=TransactionEvidenceGraph,
    summary="Build a deterministic Transaction Evidence Graph from a MatchingResponse",
    description=(
        "Accepts an existing MatchingResponse and constructs a deterministic Transaction "
        "Evidence Graph containing transaction nodes, matched and unmatched document nodes, "
        "grounded evidence nodes, unresolved contradiction/uncertainty nodes, missing evidence "
        "requirements, confirmed relationship edges, and strictly separated candidate edges. "
        "Performs no LLM calls, no database writes, and no payable or legal determinations."
    ),
)
def build_evidence_graph(
    payload: MatchingResponse,
    builder: EvidenceGraphBuilder = Depends(get_evidence_graph_builder),
) -> TransactionEvidenceGraph:
    """Build and return the Transaction Evidence Graph for a MatchingResponse."""
    try:
        return builder.build(payload)
    except EvidenceGraphError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
