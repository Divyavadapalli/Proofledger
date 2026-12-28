"""Pydantic schemas and data models for ProofLedger."""

from pydantic import BaseModel


class WelcomeResponse(BaseModel):
    """Response schema for the root welcome endpoint."""

    message: str
    service: str
    version: str


class HealthResponse(BaseModel):
    """Response schema for the health check endpoint."""

    status: str
    service: str
    version: str
    environment: str


__all__ = ["HealthResponse", "WelcomeResponse"]
