"""Routes of the LoomGuard block of the repeater dashboard.

LoomGuard is a MeshCore repeater firmware (its version contains ``-lg.``). The
dashboard shows the block only for such a version; these routes do not check it,
since the version is only known once owner info or radio settings were read, and
an official repeater just stays silent.

Work and rules: ``app/services/loomguard.py``; decoder:
``app/services/lg_stats.py``; settings catalogue:
``app/services/loomguard_settings.py``; developer note: ``docs/dev/loomguard.md``.
"""

from fastapi import APIRouter, Depends, HTTPException

from app.auth.permissions import require
from app.models import (
    CONTACT_TYPE_REPEATER,
    Contact,
    LoomGuardSettingsResponse,
    LoomGuardSettingUpdate,
    LoomGuardSettingUpdateResponse,
    LoomGuardStatsRequest,
    LoomGuardStatsResponse,
)
from app.services import loomguard
from app.services.contact_access import resolve_contact_or_404
from app.services.radio_runtime import radio_runtime as radio_manager

router = APIRouter(prefix="/contacts", tags=["repeaters"])


def _require_repeater(contact: Contact) -> None:
    if contact.type != CONTACT_TYPE_REPEATER:
        raise HTTPException(
            status_code=400,
            detail=f"Contact is not a repeater (type={contact.type}, expected {CONTACT_TYPE_REPEATER})",
        )


@router.post(
    "/{public_key}/repeater/loomguard-stats",
    response_model=LoomGuardStatsResponse,
    dependencies=[Depends(require("repeater_admin"))],
)
async def repeater_loomguard_stats(
    public_key: str, request: LoomGuardStatsRequest | None = None
) -> LoomGuardStatsResponse:
    """Read hourly statistics pages (``LG_STATS``) of one slot.

    Always 200: ``outcome`` says whether the repeater answered (``no_reply``),
    whether its guest limit holds refreshes (``rate_limited``, with
    ``rate_limited_until``) and each page's status. A refresh while the hold runs
    returns the cached pages without touching the radio.
    """
    body = request or LoomGuardStatsRequest()
    contact = await resolve_contact_or_404(public_key)
    _require_repeater(contact)
    if loomguard.rate_limited_until(contact.public_key) is None:
        radio_manager.require_connected()
    return await loomguard.fetch_stats(contact, body.slot_offset, body.pages)


@router.post(
    "/{public_key}/repeater/loomguard-settings",
    response_model=LoomGuardSettingsResponse,
    dependencies=[Depends(require("repeater_admin"))],
)
async def repeater_loomguard_settings(public_key: str) -> LoomGuardSettingsResponse:
    """Read the LoomGuard settings this firmware knows (administrator login only)."""
    radio_manager.require_connected()
    contact = await resolve_contact_or_404(public_key)
    _require_repeater(contact)
    return await loomguard.read_settings(contact)


@router.post(
    "/{public_key}/repeater/loomguard-settings/set",
    response_model=LoomGuardSettingUpdateResponse,
    dependencies=[Depends(require("repeater_admin"))],
)
async def repeater_loomguard_setting_set(
    public_key: str, request: LoomGuardSettingUpdate
) -> LoomGuardSettingUpdateResponse:
    """Change one LoomGuard setting, then read it back (administrator login only).

    The value is checked against the settings contract first (400 with a
    ``loomguard_setting_*`` code); nothing reaches the radio otherwise.
    """
    radio_manager.require_connected()
    contact = await resolve_contact_or_404(public_key)
    _require_repeater(contact)
    return await loomguard.write_setting(contact, request.key, request.value)
