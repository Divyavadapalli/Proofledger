"""API router registry for ProofLedger endpoints."""

from fastapi import APIRouter

from app.api.documents import router as documents_router
from app.api.evidence_graph import router as evidence_graph_router
from app.api.matching import router as matching_router
from app.api.reconciliation import router as reconciliation_router
from app.api.review import router as review_router
from app.api.workflows import router as workflows_router

api_router = APIRouter()
api_router.include_router(documents_router)
api_router.include_router(matching_router)
api_router.include_router(evidence_graph_router)
api_router.include_router(reconciliation_router)
api_router.include_router(review_router)
api_router.include_router(workflows_router)

__all__ = ["api_router"]
