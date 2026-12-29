"""Deterministic Evidence-Based Reconciliation API endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.legacy_mode import allow_stateless_workflow
from app.models.evidence_graph import TransactionEvidenceGraph
from app.models.reconciliation import ReconciliationReport
from app.services.reconciliation_service import (
    EvidenceReconciliationEngine,
    ReconciliationError,
)

router = APIRouter(
    prefix="/documents",
    tags=["Reconciliation"],
    dependencies=[Depends(allow_stateless_workflow)],
)


def get_reconciliation_engine() -> EvidenceReconciliationEngine:
    """Dependency provider for deterministic EvidenceReconciliationEngine."""
    return EvidenceReconciliationEngine()


@router.post(
    "/reconcile",
    response_model=ReconciliationReport,
    summary="Run deterministic evidence-based reconciliation on a TransactionEvidenceGraph",
    description=(
        "Accepts a TransactionEvidenceGraph (schema v1.0) and performs deterministic "
        "commercial, delivery, payment, and hold comparisons with full provenance. "
        "Keeps unmatched documents strictly inside unresolved_evidence, prevents duplicate "
        "UTR double-counting, distinguishes missing from unlinked evidence, and never "
        "calculates a final payable amount or legal/accounting verdict."
    ),
)
def reconcile_evidence_graph(
    payload: TransactionEvidenceGraph,
    engine: EvidenceReconciliationEngine = Depends(get_reconciliation_engine),
) -> ReconciliationReport:
    """Reconcile a TransactionEvidenceGraph and return the structured ReconciliationReport."""
    try:
        return engine.reconcile(payload)
    except ReconciliationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
