"""Release check (Community) plus Meshloom-only apply."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Literal, TypedDict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.auth import audit
from app.auth.permissions import require
from app.background_tasks import spawn
from app.repository import AppSettingsRepository
from app.services import update_channel as channels
from app.services.install_kind import detect_install_kind, package_channel
from app.services.oss_updates import (
    follow_channel_change,
    get_update_status,
    recheck_auto_apply,
    refresh_oss_update_cache,
)
from app.services.update_apply import (
    UpdateApplyBusy,
    UpdateErrorCode,
    expire_stale_applying_job,
    public_job_for_client,
    secure_compose_helper,
    start_apply,
)
from app.services.update_window import (
    format_hhmm,
    host_tz_name,
    in_window,
    next_window_start,
    normalize_weekdays,
    parse_hhmm,
)

router = APIRouter(tags=["updates"])


class UpdateJobResponse(BaseModel):
    state: Literal["idle", "applying", "succeeded", "failed"] = "idle"
    phase: Literal["preparing", "downloading", "installing", "restarting", "done"] | None = None
    percent: int | None = None
    error: str | None = Field(default=None, description="Why it failed, in English")
    code: UpdateErrorCode | None = Field(
        default=None, description="Why it failed, for the interface to translate; null if unknown"
    )
    started_at: int | None = None


class UpdateChannelChange(BaseModel):
    state: Literal["idle", "pending", "failed"] = "idle"
    channel: channels.UpdateChannel | None = Field(
        default=None, description="The channel asked for, while pending or failed"
    )
    failure: channels.ChannelFailure | None = Field(
        default=None,
        description=(
            "`start_failed`: the helper could not be started; `refused`: it answered no; "
            "`timeout`: no answer"
        ),
    )
    message: str | None = Field(default=None, description="Why it failed, in English")
    code: UpdateErrorCode | None = Field(
        default=None, description="With `start_failed` on Windows: what stopped it"
    )


class AutoUpdateHoldReason(BaseModel):
    fr: str
    en: str


class UpdateStatusResponse(BaseModel):
    current: str = Field(description="Local Meshloom SemVer from get_app_build_info()")
    latest: str | None = Field(description="Latest published SemVer, or null if unknown")
    update_available: bool
    html_url: str | None = Field(description="GitHub release page of `latest`, or null")
    latest_source: Literal["community", "env"] | None = Field(
        default=None,
        description="Where `latest` came from: Community, or the MESHLOOM_UPDATE_LATEST pin",
    )
    install_kind: Literal["package", "compose", "addon", "container", "source", "windows"]
    apply_supported: bool
    auto_update: bool
    auto_update_window_start: str
    auto_update_window_end: str
    auto_update_weekdays: list[int]
    auto_update_held: bool = Field(
        default=False,
        description="Community asks not to auto-apply this update; a manual apply stays allowed",
    )
    auto_update_hold_reason: AutoUpdateHoldReason | None = Field(
        default=None, description="Why, shown as plain text; null when absent or malformed"
    )
    checked_at: int | None = Field(description="Unix time of the last successful catalogue fetch")
    check_stale: bool = Field(
        default=False,
        description="The last check got no usable answer: the status is the last known one",
    )
    tz_name: str
    next_auto_apply_at: int | None = Field(
        description=(
            "Unix time when the next auto-apply window opens, or now if already open; "
            "null when nothing will auto-apply (off, held, beta not confirmed, or the last "
            "check got no answer)"
        )
    )
    legacy_update_helper: bool = Field(
        default=False,
        description=(
            "Compose install still runs the pre-4.18 host update helper; "
            "re-running the installer replaces it with the signed helper"
        ),
    )
    package_channel: Literal["stable", "testing"] | None = Field(
        default=None,
        description=(
            "Package installs only: the suite of the signed repository this host follows "
            "(`testing` after the pre-release installer); null when unknown or not a package"
        ),
    )
    stable_reaches_current: bool = Field(
        default=False,
        description=(
            "Community's latest final release is this version or newer, so the stable "
            "installer would not go back to an older version; false when unknown"
        ),
    )
    update_channel: channels.UpdateChannel | None = Field(
        default=None,
        description=(
            "The releases this machine follows, read from the machine: final ones, or release "
            "candidates too; null when unknown or when the install has no channel"
        ),
    )
    channel_choice_supported: bool = False
    channel_unavailable_reason: channels.ChannelUnavailableReason | None = Field(
        default=None, description="Why no choice is offered; null when there is one"
    )
    channel_change: UpdateChannelChange = Field(default_factory=UpdateChannelChange)
    beta_confirmed: bool = Field(
        default=False,
        description=(
            "An administrator chose the beta in the app. On the beta without it, nothing "
            "installs on its own"
        ),
    )
    job: UpdateJobResponse


class UpdateChannelRequest(BaseModel):
    channel: channels.UpdateChannel


class _UpdateSettingsFields(TypedDict, total=False):
    auto_update: bool
    auto_update_window_start: str
    auto_update_window_end: str
    auto_update_weekdays: list[int]


class UpdateSettingsPatch(BaseModel):
    auto_update: bool | None = None
    auto_update_window_start: str | None = None
    auto_update_window_end: str | None = None
    auto_update_weekdays: list[int] | None = None

    @field_validator("auto_update_window_start", "auto_update_window_end")
    @classmethod
    def _normalize_hhmm(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return format_hhmm(*parse_hhmm(value))

    @field_validator("auto_update_weekdays")
    @classmethod
    def _normalize_weekdays(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return None
        return normalize_weekdays(value)


def _next_auto_apply_at(
    *,
    start: str,
    end: str,
    weekdays: list[int],
    now: datetime,
) -> int | None:
    if in_window(now, start, end, weekdays):
        return int(now.timestamp())
    nxt = next_window_start(now, start, end, weekdays)
    if nxt is None:
        return None
    return int(nxt.timestamp())


async def build_update_status() -> UpdateStatusResponse:
    expire_stale_applying_job()
    catalogue = get_update_status()
    kind, supported = detect_install_kind()
    settings = await AppSettingsRepository.get()
    now = datetime.now().astimezone()
    held = bool(catalogue.get("auto_update_held"))
    channel = channels.channel_view()
    change, beta_confirmed = channels.settle()
    pending_auto = bool(
        catalogue["update_available"]
        and settings.auto_update
        and supported
        and not held
        and not catalogue.get("check_stale")
        and (channel.channel != "beta" or beta_confirmed)
    )
    return UpdateStatusResponse(
        current=catalogue["current"],
        latest=catalogue["latest"],
        update_available=catalogue["update_available"],
        html_url=catalogue["html_url"],
        latest_source=catalogue.get("source"),
        install_kind=kind,
        apply_supported=supported,
        auto_update=settings.auto_update,
        auto_update_window_start=settings.auto_update_window_start,
        auto_update_window_end=settings.auto_update_window_end,
        auto_update_weekdays=settings.auto_update_weekdays,
        auto_update_held=held,
        auto_update_hold_reason=catalogue.get("auto_update_hold_reason"),
        checked_at=catalogue.get("checked_at"),
        check_stale=bool(catalogue.get("check_stale")),
        tz_name=host_tz_name(),
        next_auto_apply_at=(
            _next_auto_apply_at(
                start=settings.auto_update_window_start,
                end=settings.auto_update_window_end,
                weekdays=settings.auto_update_weekdays,
                now=now,
            )
            if pending_auto
            else None
        ),
        legacy_update_helper=bool(kind == "compose" and supported and not secure_compose_helper()),
        package_channel=package_channel() if kind == "package" else None,
        stable_reaches_current=bool(catalogue.get("stable_reaches_current")),
        update_channel=channel.channel,
        channel_choice_supported=channel.choice_supported,
        channel_unavailable_reason=channel.unavailable_reason,
        channel_change=UpdateChannelChange.model_validate(asdict(change)),
        beta_confirmed=beta_confirmed,
        job=UpdateJobResponse.model_validate(
            public_job_for_client(
                current=catalogue["current"],
                latest=catalogue["latest"] if isinstance(catalogue.get("latest"), str) else None,
            )
        ),
    )


@router.get(
    "/updates", response_model=UpdateStatusResponse, dependencies=[Depends(require("admin"))]
)
async def get_updates() -> UpdateStatusResponse:
    return await build_update_status()


@router.post(
    "/updates/refresh",
    response_model=UpdateStatusResponse,
    dependencies=[Depends(require("admin"))],
)
async def refresh_updates() -> UpdateStatusResponse:
    await refresh_oss_update_cache()
    return await build_update_status()


@router.post(
    "/updates/apply",
    response_model=UpdateStatusResponse,
    status_code=202,
    dependencies=[Depends(require("admin"))],
)
async def apply_updates(actor: audit.RequestActor = audit.SYSTEM_ACTOR) -> UpdateStatusResponse:
    async with audit.audited(actor, "update.triggered", details={"trigger": "manual"}) as scope:
        return await _apply_updates(scope.details)


async def _apply_updates(details: dict) -> UpdateStatusResponse:
    status = await build_update_status()
    details["target"] = status.latest
    if not status.apply_supported:
        raise HTTPException(status_code=409, detail="apply_not_supported")
    if not status.update_available:
        raise HTTPException(status_code=409, detail="update_not_available")
    if status.job.state == "applying":
        raise HTTPException(status_code=409, detail="apply_in_progress")
    if status.channel_change.state == "pending":
        raise HTTPException(status_code=409, detail="channel_change_in_progress")
    try:
        await start_apply(status.install_kind, target=status.latest)
    except UpdateApplyBusy as exc:
        raise HTTPException(status_code=409, detail="apply_in_progress") from exc
    return await build_update_status()


@router.post(
    "/updates/channel",
    response_model=UpdateStatusResponse,
    status_code=202,
    dependencies=[Depends(require("admin"))],
)
async def change_update_channel(
    body: UpdateChannelRequest, actor: audit.RequestActor = audit.SYSTEM_ACTOR
) -> UpdateStatusResponse:
    """Ask the machine to follow another channel. Installs nothing.

    Asking for the beta on a machine already there only records the choice, which is
    what automatic updates wait for. With them on and their window open, the update then
    starts at once, as after a settings change.
    """
    details = {"channel": body.channel, "previous": channels.effective_channel()}
    async with audit.audited(actor, "update.channel_changed", details=details):
        try:
            requested = await channels.request_channel(body.channel)
        except channels.ChannelNotSupported as exc:
            raise HTTPException(status_code=409, detail="channel_not_supported") from exc
        except channels.ChannelChangeBusy as exc:
            raise HTTPException(status_code=409, detail="channel_change_in_progress") from exc
        except UpdateApplyBusy as exc:
            raise HTTPException(status_code=409, detail="apply_in_progress") from exc
    # In the background: next_auto_apply_at can say "now" from here on.
    if requested:
        spawn(follow_channel_change(), name="update-channel-change")
    else:
        spawn(recheck_auto_apply(), name="update-channel-recheck")
    return await build_update_status()


@router.patch(
    "/updates/settings",
    response_model=UpdateStatusResponse,
    dependencies=[Depends(require("admin"))],
)
async def patch_update_settings(body: UpdateSettingsPatch) -> UpdateStatusResponse:
    kwargs: _UpdateSettingsFields = {}
    if body.auto_update is not None:
        kwargs["auto_update"] = body.auto_update
    if body.auto_update_window_start is not None:
        kwargs["auto_update_window_start"] = body.auto_update_window_start
    if body.auto_update_window_end is not None:
        kwargs["auto_update_window_end"] = body.auto_update_window_end
    if body.auto_update_weekdays is not None:
        kwargs["auto_update_weekdays"] = body.auto_update_weekdays
    if kwargs:
        await AppSettingsRepository.update(**kwargs)
        # In the background: next_auto_apply_at can say "now", and this must not fail the PATCH.
        spawn(recheck_auto_apply(), name="oss-update-settings-recheck")
    return await build_update_status()
