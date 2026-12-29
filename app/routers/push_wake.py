"""``/api/push/wake``: how a paired phone asks to be woken (``docs/dev/wake.md``).

The four routes of the phone declare ``require("read")`` and answer only a device token that came from a
pairing, for itself (403 ``auth_forbidden`` otherwise): the subscription lives and dies with that
token. The phone talks to the relay itself; these routes give it what the relay asks for, then
keep the address it got. Rules, limits and errors: ``app/push/wake.py``.
``GET /status`` is the administrator's: why wakes do not go through.
"""

from __future__ import annotations

import hashlib
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from app.auth.permissions import ACCOUNT_ROLES, forbidden, require
from app.auth.principal import get_principal
from app.push import wake
from app.push.send import WAKE_ENDPOINT_RE
from app.repository.auth import ApiTokenRepository

router = APIRouter(prefix="/push/wake", tags=["push"])


class WakeCredentialResponse(BaseModel):
    relay: str = Field(description="Origin of the wake relay, without a trailing slash")
    credential: str = Field(description="Signed by this Meshloom's wake key, valid 5 minutes")
    attestation: str = Field(description="Community attestation of that key")


class WakeCredentialRequest(BaseModel):
    refused_attestation: str | None = Field(
        default=None,
        max_length=2048,
        description=(
            "The attestation the relay just refused (`attestation_missing`, `attestation_invalid` "
            "or `attestation_expired`), unchanged: asks for a new one"
        ),
    )


class WakeStatusResponse(BaseModel):
    error: str | None = Field(
        description="Why wakes do not go through now (a short code), null when none is refused"
    )


class WakeSubscriptionRequest(BaseModel):
    endpoint: str = Field(
        max_length=128, description="The address the wake relay gave this phone, unchanged"
    )
    expires_at: int = Field(description="The expiry the relay gave with it (Unix seconds)")

    @field_validator("endpoint")
    @classmethod
    def _wake_address(cls, value: str) -> str:
        if not WAKE_ENDPOINT_RE.fullmatch(value):
            raise ValueError("not an address of the wake relay")
        return value

    @field_validator("expires_at")
    @classmethod
    def _not_expired(cls, value: int) -> int:
        if not time.time() < value < 2**53:
            raise ValueError("already expired")
        return value


class WakeSubscriptionItem(BaseModel):
    endpoint_sha256: str = Field(description="Lowercase hex SHA-256 of the whole address")
    expires_at: int


class WakeSubscriptionResponse(BaseModel):
    enabled: bool = Field(description="False while the administrator has wakes off")
    subscription: WakeSubscriptionItem | None = Field(
        description="What this Meshloom holds for the calling phone; the address is never returned"
    )


async def _paired_token(request: Request) -> str:
    """The id of the calling device token; only the token of a pairing passes."""
    principal = get_principal(request)
    if (
        principal is not None
        and principal.credential == "token"
        and principal.token_id is not None
        and principal.role in ACCOUNT_ROLES
    ):
        token = await ApiTokenRepository.get(principal.token_id)
        if token is not None and token.origin == "pairing":
            return token.id
    raise forbidden("account")


async def _view(token_id: str) -> WakeSubscriptionResponse:
    if not await wake.wakes_enabled():
        return WakeSubscriptionResponse(enabled=False, subscription=None)
    found = await wake.subscription_of(token_id)
    return WakeSubscriptionResponse(
        enabled=True,
        subscription=WakeSubscriptionItem(
            endpoint_sha256=hashlib.sha256(found.endpoint.encode("utf-8")).hexdigest(),
            expires_at=found.expires_at,
        )
        if found is not None
        else None,
    )


@router.post(
    "/credential", response_model=WakeCredentialResponse, dependencies=[Depends(require("read"))]
)
async def create_wake_credential(
    request: Request, response: Response, body: WakeCredentialRequest | None = None
) -> WakeCredentialResponse:
    """What the phone sends to the relay to register. 409 ``wake_disabled``,
    ``wake_community_off``, ``wake_radio_not_heard``, ``wake_community_opted_out`` or
    ``wake_community_banned``, 429 ``rate_limited``, 503 ``wake_unavailable``. The body is
    optional."""
    issued = await wake.issue_credential(
        await _paired_token(request), body.refused_attestation if body is not None else None
    )
    response.headers["Cache-Control"] = "no-store"
    return WakeCredentialResponse(
        relay=issued.relay, credential=issued.credential, attestation=issued.attestation
    )


@router.put(
    "/subscription",
    response_model=WakeSubscriptionResponse,
    dependencies=[Depends(require("read"))],
)
async def put_wake_subscription(
    body: WakeSubscriptionRequest, request: Request
) -> WakeSubscriptionResponse:
    """Store the address the relay gave, in place of the one this phone had. 409
    ``wake_disabled``, 429 ``rate_limited``."""
    token_id = await _paired_token(request)
    if not await wake.register(token_id, body.endpoint, body.expires_at):
        # Revoked between the auth gate and the write.
        raise HTTPException(
            status_code=401,
            detail={"code": "auth_invalid_credentials", "message": "Invalid credentials"},
        )
    return await _view(token_id)


@router.get(
    "/subscription",
    response_model=WakeSubscriptionResponse,
    dependencies=[Depends(require("read"))],
)
async def get_wake_subscription(request: Request) -> WakeSubscriptionResponse:
    """Whether wakes are on, and which address this Meshloom holds for the phone."""
    return await _view(await _paired_token(request))


@router.delete("/subscription", status_code=204, dependencies=[Depends(require("read"))])
async def delete_wake_subscription(request: Request) -> None:
    """Stop waking this phone. 204 whether or not there was a subscription."""
    await wake.forget_token(await _paired_token(request))


@router.get("/status", response_model=WakeStatusResponse, dependencies=[Depends(require("admin"))])
async def get_wake_status() -> WakeStatusResponse:
    """For the settings page: whether the relay refuses or misses the wakes of a phone."""
    return WakeStatusResponse(error=wake.wake_manager.error())
