"""Public provider webhook (contract: verify_webhook, receive_webhook). No user session:
the GET handshake checks the verify token, the POST checks the signature on the raw body
before anything is parsed or stored."""

from typing import Annotated

from fastapi import APIRouter, Header, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy.exc import SQLAlchemyError

from app.integrations.whatsapp.webhooks import InvalidPayload
from app.services.webhooks import MAX_BODY_BYTES, WebhookReceiver

router = APIRouter(prefix="/webhooks/whatsapp", tags=["webhooks"])


def _receiver(request: Request) -> WebhookReceiver:
    receiver: WebhookReceiver = request.app.state.webhooks
    return receiver


@router.get("", operation_id="verify_webhook", response_class=PlainTextResponse)
def verify_webhook(
    request: Request,
    hub_mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    hub_verify_token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
    hub_challenge: Annotated[str | None, Query(alias="hub.challenge", max_length=256)] = None,
) -> Response:
    if hub_challenge is None or not _receiver(request).verify(hub_mode, hub_verify_token):
        return Response(status_code=403)
    return PlainTextResponse(hub_challenge)


@router.post("", operation_id="receive_webhook", status_code=200)
async def receive_webhook(
    request: Request,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
) -> Response:
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > MAX_BODY_BYTES):
        return Response(status_code=413)
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            return Response(status_code=413)
    receiver = _receiver(request)
    if not receiver.authenticate(bytes(body), x_hub_signature_256):
        return Response(status_code=401)
    try:
        events = receiver.parse(bytes(body))
    except InvalidPayload:
        return Response(status_code=400)
    try:
        await run_in_threadpool(receiver.store, events)
    except SQLAlchemyError:
        # Nothing was acknowledged, so the provider delivers again.
        return Response(status_code=503)
    return Response(status_code=200)
