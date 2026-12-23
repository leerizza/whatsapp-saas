"""Application factory. Run with: uvicorn app.main:create_app --factory"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import SecretStr

from app.api.routes import (
    accounts,
    analytics,
    campaigns,
    contacts,
    groups,
    health,
    imports,
    inbox,
    me,
    templates,
    webhooks,
    workspaces,
)
from app.core.config import Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.logging import CorrelationMiddleware, configure_logging
from app.core.security import JwksCache, TokenVerifier
from app.db.session import Database, build_engine
from app.integrations.storage import build_storage
from app.repositories.accounts import SqlAccountUnitOfWork
from app.repositories.analytics import SqlAnalyticsUnitOfWork
from app.repositories.campaigns import SqlCampaignUnitOfWork
from app.repositories.contacts import SqlContactUnitOfWork
from app.repositories.imports import SqlImportUnitOfWork
from app.repositories.inbox import SqlInboxUnitOfWork
from app.repositories.templates import SqlTemplateUnitOfWork
from app.repositories.workspaces import SqlUnitOfWork
from app.services.accounts import AccountService
from app.services.analytics import AnalyticsService
from app.services.campaigns import CampaignService
from app.services.contacts import ContactService
from app.services.imports import ImportService
from app.services.inbox import InboxService
from app.services.templates import TemplateService
from app.services.webhooks import WebhookConfig, WebhookReceiver
from app.services.workspaces import WorkspaceService


def _secret(value: SecretStr | None) -> bytes | None:
    return None if value is None else value.get_secret_value().encode()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging()
    database = Database(build_engine(settings.database_url.get_secret_value()))
    http = httpx.Client(timeout=5, follow_redirects=False)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        http.close()  # noqa: ASYNC212 - shutdown only, nothing else is running
        database.dispose()

    local = settings.app_env == "local"
    app = FastAPI(
        title="WhatsApp Campaign & Automation Platform API",
        lifespan=lifespan,
        docs_url="/docs" if local else None,
        redoc_url=None,
        openapi_url="/openapi.json" if local else None,
    )
    app.state.messaging_mode = settings.messaging_mode
    app.state.ping = database.ping
    app.state.workspaces = WorkspaceService(SqlUnitOfWork(database))
    test_account = (
        (settings.meta_test_waba_id, settings.meta_test_phone_number_id)
        if settings.meta_test_waba_id and settings.meta_test_phone_number_id
        else None
    )
    app.state.accounts = AccountService(
        SqlAccountUnitOfWork(database), settings.messaging_mode, test_account
    )
    app.state.contacts = ContactService(
        SqlContactUnitOfWork(database), _secret(settings.suppression_hash_key)
    )
    app.state.templates = TemplateService(SqlTemplateUnitOfWork(database), settings.messaging_mode)
    app.state.campaigns = CampaignService(SqlCampaignUnitOfWork(database), settings.messaging_mode)
    app.state.analytics = AnalyticsService(SqlAnalyticsUnitOfWork(database))
    app.state.inbox = InboxService(SqlInboxUnitOfWork(database), settings.messaging_mode)
    app.state.imports = ImportService(
        SqlImportUnitOfWork(database), build_storage(settings, http), settings.import_max_bytes
    )
    app.state.webhooks = WebhookReceiver(
        database,
        WebhookConfig(
            mode=settings.messaging_mode,
            app_secret=_secret(settings.meta_app_secret),
            verify_token=_secret(settings.meta_webhook_verify_token),
        ),
    )
    app.state.verifier = TokenVerifier(
        JwksCache(settings.supabase_jwks_url, http),
        issuer=settings.supabase_jwt_issuer,
        audience=settings.supabase_jwt_audience,
    )
    install_error_handlers(app)
    # The last middleware added runs first, so CORS headers are also set on errors.
    app.add_middleware(CorrelationMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Workspace-ID",
            "Idempotency-Key",
            "If-Match",
        ],
        expose_headers=["X-Correlation-ID", "ETag"],
    )
    app.include_router(health.router)
    app.include_router(me.router)
    app.include_router(workspaces.router)
    app.include_router(accounts.router)
    app.include_router(imports.router)
    app.include_router(contacts.router)
    app.include_router(groups.router)
    app.include_router(templates.router)
    app.include_router(campaigns.router)
    app.include_router(campaigns.usage)
    app.include_router(analytics.router)
    app.include_router(inbox.router)
    app.include_router(webhooks.router)
    return app
