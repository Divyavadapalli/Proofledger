"""FastAPI application entry point for ProofLedger."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import api_router
from app.config import Settings, get_settings
from app.models import HealthResponse, WelcomeResponse


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the ProofLedger FastAPI application."""
    app_settings = settings or get_settings()

    application = FastAPI(
        title=app_settings.app_name,
        version=app_settings.app_version,
        debug=app_settings.debug,
        description=(
            "AI-powered financial evidence reconciliation platform "
            "for Indian MSMEs and suppliers."
        ),
    )

    @application.get("/", response_model=WelcomeResponse, tags=["General"])
    def read_root() -> WelcomeResponse:
        """Return a simple API welcome message."""
        return WelcomeResponse(
            message="Welcome to the ProofLedger API.",
            service=app_settings.app_name,
            version=app_settings.app_version,
        )

    @application.get("/health", response_model=HealthResponse, tags=["Health"])
    def health_check() -> HealthResponse:
        """Confirm that the ProofLedger API is running."""
        return HealthResponse(
            status="ok",
            service=app_settings.app_name,
            version=app_settings.app_version,
            environment=app_settings.environment,
        )

    application.include_router(api_router)

    cors_origins = app_settings.get_cors_origins()
    if cors_origins:
        if app_settings.environment.lower() == "production" and "*" in cors_origins:
            raise ValueError(
                "Wildcard CORS origin '*' is not permitted when PROOFLEDGER_ENVIRONMENT=production."
            )
        application.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["Content-Type", "Accept"],
        )

    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: app_settings
    return application


app = create_app()
