"""Human-in-the-Loop Evidence Review API endpoints.

Provides stateless, deterministic review queue generation and immutable confirm/reject
decision handling with stale-state protection, untrusted history validation, and
automatic Evidence Graph + Reconciliation Report regeneration.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.legacy_mode import allow_stateless_workflow
from app.models.review import (
    ReviewDecisionRequest,
    ReviewDecisionResponse,
    ReviewerContext,
    ReviewQueueRequest,
    ReviewQueueResponse,
)
from app.services.review_service import (
    CandidateNotFoundError,
    EvidenceReviewService,
    InvalidReviewHistoryError,
    ReviewConflictError,
    StaleReviewStateError,
)

router = APIRouter(
    prefix="/documents/review",
    tags=["Human Review"],
    dependencies=[Depends(allow_stateless_workflow)],
)


def get_review_service() -> EvidenceReviewService:
    """Dependency provider for deterministic EvidenceReviewService."""
    return EvidenceReviewService()


def get_reviewer_context() -> ReviewerContext:
    """Clean extension point for future authentication / user identity integration.

    Returns an unrecorded reviewer context with null identity fields rather than
    fabricating a user identity when no authentication subsystem is configured.
    """
    return ReviewerContext(identity_source="unrecorded")


@router.post(
    "/queue",
    response_model=ReviewQueueResponse,
    summary="List unmatched documents, candidate links, confirmed links, and review audit history",
    description=(
        "Validates untrusted existing_decisions against the base automatic MatchingResponse, "
        "returns deterministic stable candidate IDs with rich supporting signals (reference, "
        "party, date, amount, quantity, currency), clearly separates automatic confirmed links "
        "from human-confirmed links and pending candidates, and suppresses previously rejected "
        "candidates from new suggestions while retaining them in the audit trail."
    ),
)
def build_review_queue(
    payload: ReviewQueueRequest,
    service: EvidenceReviewService = Depends(get_review_service),
) -> ReviewQueueResponse:
    """Return the validated human-in-the-loop review queue and state fingerprints."""
    try:
        return service.build_review_queue(
            matching=payload.matching_response,
            existing_decisions=payload.existing_decisions,
        )
    except StaleReviewStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ReviewConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InvalidReviewHistoryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/decide",
    response_model=ReviewDecisionResponse,
    summary="Confirm or reject a candidate link and regenerate graph + reconciliation",
    description=(
        "Applies one immutable confirm or reject decision against a deterministic candidate_id. "
        "Enforces stale-state protection via expected_state_fingerprint, validates untrusted "
        "existing_decisions, returns HTTP 409 on duplicate/conflicting/stale actions, preserves "
        "original automatic matching results separately from human-confirmed links, and "
        "regenerates the TransactionEvidenceGraph and ReconciliationReport."
    ),
)
def submit_review_decision(
    payload: ReviewDecisionRequest,
    service: EvidenceReviewService = Depends(get_review_service),
    reviewer_context: ReviewerContext = Depends(get_reviewer_context),
) -> ReviewDecisionResponse:
    """Record an explicit human review decision and return regenerated downstream artifacts."""
    try:
        return service.apply_decision(
            matching=payload.matching_response,
            decision_input=payload.decision,
            existing_decisions=payload.existing_decisions,
            expected_state_fingerprint=payload.expected_state_fingerprint,
            expected_matching_fingerprint=payload.expected_matching_fingerprint,
            reviewer_context=reviewer_context,
        )
    except CandidateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except StaleReviewStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ReviewConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InvalidReviewHistoryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
