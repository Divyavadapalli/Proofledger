"""Guards for stateless compatibility endpoints."""

from fastapi import Depends, HTTPException, status

from app.config import Settings, get_settings


def allow_stateless_workflow(settings: Settings = Depends(get_settings)) -> None:
    """Keep unauthenticated compatibility routes limited to unconfigured development."""
    if settings.persistence_enabled or settings.environment.lower() == "production":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Use the authenticated organisation-scoped workflow endpoints.",
        )
