"""Authentication and organisation-scoped request dependencies."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from uuid import UUID

import firebase_admin
from fastapi import Depends, Header, HTTPException, status
from firebase_admin import auth as firebase_auth
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import Organisation, OrganisationMembership, User
from app.db.session import get_db_session

_FIREBASE_APP_NAME = "proofledger-api"
_FIREBASE_LOCK = threading.Lock()


@dataclass(frozen=True)
class OrganisationContext:
    """Verified user, active organisation, and membership role."""

    user: User
    organisation: Organisation
    role: str
    db: Session


def _firebase_app(project_id: str) -> firebase_admin.App:
    try:
        return firebase_admin.get_app(_FIREBASE_APP_NAME)
    except ValueError:
        with _FIREBASE_LOCK:
            try:
                return firebase_admin.get_app(_FIREBASE_APP_NAME)
            except ValueError:
                return firebase_admin.initialize_app(
                    options={"projectId": project_id},
                    name=_FIREBASE_APP_NAME,
                )


def get_authenticated_user(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db_session),
) -> User:
    """Verify a Firebase ID token and upsert its user record."""
    if not settings.firebase_project_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Firebase authentication is not configured.",
        )
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A Firebase bearer token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = firebase_auth.verify_id_token(
            authorization.removeprefix("Bearer ").strip(),
            app=_firebase_app(settings.firebase_project_id),
            check_revoked=True,
        )
    except (firebase_admin.exceptions.FirebaseError, ValueError) as exc:
        # Firebase SDK exposes several token error types; do not leak verification details.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The Firebase bearer token is invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    firebase_uid = str(claims.get("uid", "")).strip()
    if not firebase_uid:
        raise HTTPException(status_code=401, detail="Firebase token has no user identity.")

    user = db.scalar(select(User).where(User.firebase_uid == firebase_uid))
    if user is None:
        user = User(
            firebase_uid=firebase_uid,
            email=str(claims.get("email") or ""),
            display_name=claims.get("name"),
        )
        db.add(user)
        db.flush()
    else:
        user.email = str(claims.get("email") or user.email)
        user.display_name = claims.get("name") or user.display_name

    db.commit()
    return user


def require_organisation_context(
    organisation_id: str | None = Header(default=None, alias="X-Organisation-Id"),
    user: User = Depends(get_authenticated_user),
    db: Session = Depends(get_db_session),
) -> OrganisationContext:
    """Enforce membership in the selected organisation."""
    if not organisation_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Organisation-Id is required.",
        )
    try:
        requested_org_id = UUID(organisation_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid organisation identifier.") from exc

    organisation = db.get(Organisation, requested_org_id)
    membership = db.scalar(
        select(OrganisationMembership).where(
            OrganisationMembership.organisation_id == requested_org_id,
            OrganisationMembership.user_id == user.id,
        )
    )
    if organisation is None or membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a member of this organisation.",
        )

    return OrganisationContext(
        user=user,
        organisation=organisation,
        role=membership.role,
        db=db,
    )


def require_role(context: OrganisationContext, *roles: str) -> None:
    """Reject actions that are not permitted to the current membership role."""
    if context.role not in roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your organisation role does not permit this action.",
        )
