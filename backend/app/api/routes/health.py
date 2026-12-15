from fastapi import APIRouter, Request
from sqlalchemy.exc import SQLAlchemyError

from app.core.errors import ApiError
from app.schemas.workspaces import Health

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live", operation_id="health_live")
def live() -> Health:
    return Health(status="ok")


@router.get("/ready", operation_id="health_ready")
def ready(request: Request) -> Health:
    try:
        request.app.state.ping()
    except SQLAlchemyError as exc:
        raise ApiError(503, "NOT_READY", "The service is not ready.") from exc
    return Health(status="ok")
