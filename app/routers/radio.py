import asyncio
import logging
import random
import re
import time
from contextlib import suppress
from typing import Literal, TypeAlias

from fastapi import APIRouter, Depends, HTTPException
from meshcore import EventType
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.auth import audit
from app.auth.permissions import require
from app.auth.ws_events import WsEvent
from app.models import (
    CONTACT_TYPE_REPEATER,
    AdvertLocationSource,
    Contact,
    ContactUpsert,
    LppSensor,
    RadioBleDeviceInfo,
    RadioBlePairingStatus,
    RadioBleScanResponse,
    RadioConfigUpdate,
    RadioDiscoveryRequest,
    RadioDiscoveryResponse,
    RadioDiscoveryResult,
    RadioIdentityActionResponse,
    RadioIdentityAdoptRequest,
    RadioProxyStatus,
    RadioProxyUpdate,
    RadioRegionDiscoveryRepeater,
    RadioRegionDiscoveryRequest,
    RadioRegionDiscoveryResponse,
    RadioRegionMatch,
    RadioRegionVerifyRequest,
    RadioRegionVerifyResponse,
    RadioSettings,
    RadioTraceHopRequest,
    RadioTraceNode,
    RadioTraceRequest,
    RadioTraceResponse,
    RadioTransportResponse,
    RadioTransportSnapshot,
    RadioTransportUpdate,
)
from app.radio import RadioOperationBusyError
from app.radio_sync import send_advertisement as do_send_advertisement
from app.radio_sync import sync_radio_time
from app.repository import (
    AppSettingsRepository,
    ChannelRepository,
    ContactRepository,
    RawPacketRepository,
)
from app.repository.radio_transport import (
    RadioTransportRepository,
    apply_saved_transport,
    snapshot_restore_dict,
    validate_transport_update,
)
from app.routers.repeaters import request_anon_region_names_detailed
from app.routers.server_control import _monotonic
from app.services import ble_pairing
from app.services.ble_pairing import BlePairingError
from app.services.contact_reconciliation import (
    promote_prefix_contacts_for_contact,
    reconcile_contact_messages,
)
from app.services.observer_position import advert_location_broadcast
from app.services.radio_commands import (
    KeystoreRefreshError,
    PathHashModeUnsupportedError,
    RadioCommandRejectedError,
    apply_radio_config_update,
    device_info_client_repeat,
    import_private_key_and_refresh_keystore,
)
from app.services.radio_lifecycle import expected_reboot_reason
from app.services.radio_runtime import radio_runtime as radio_manager
from app.services.radio_transport import (
    BleScanError,
    build_transport_response,
    get_transport,
    scan_ble_devices,
)
from app.services.region_candidates import (
    build_candidates,
    match_candidates,
    samples_from_packets,
)
from app.websocket import broadcast_event, broadcast_health

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/radio", tags=["radio"])

RadioAdvertMode = Literal["flood", "zero_hop"]
DiscoveryNodeType: TypeAlias = Literal["repeater", "sensor"]
DISCOVERY_WINDOW_SECONDS = 8.0
_DISCOVERY_TARGET_BITS = {
    "repeaters": 1 << 2,
    "sensors": 1 << 4,
    "all": (1 << 2) | (1 << 4),
}
_DISCOVERY_NODE_TYPES: dict[int, DiscoveryNodeType] = {
    2: "repeater",
    4: "sensor",
}
TRACE_WAIT_TIMEOUT_SECONDS = 45.0
TRACE_DEFAULT_TIMEOUT_SECONDS = 15.0
TRACE_TIMEOUT_MIN_SECONDS = 5.0
TRACE_TIMEOUT_MAX_SECONDS = 30.0
TRACE_TIMEOUT_MARGIN = 1.2
TRACE_HASH_FLAGS = {1: 0, 2: 1, 4: 2}


async def _prepare_connected(*, broadcast_on_success: bool) -> bool:
    return await radio_manager.prepare_connected(broadcast_on_success=broadcast_on_success)


async def _reconnect_and_prepare(*, broadcast_on_success: bool) -> bool:
    return await radio_manager.reconnect_and_prepare(
        broadcast_on_success=broadcast_on_success,
    )


class RadioConfigResponse(BaseModel):
    public_key: str = Field(description="Public key (64-char hex)")
    name: str
    lat: float
    lon: float
    tx_power: int = Field(description="Transmit power in dBm")
    max_tx_power: int = Field(description="Maximum transmit power in dBm")
    radio: RadioSettings
    path_hash_mode: int = Field(
        default=0, description="Path hash mode (0=1-byte, 1=2-byte, 2=3-byte)"
    )
    path_hash_mode_supported: bool = Field(
        default=False, description="Whether firmware supports path hash mode setting"
    )
    advert_location_source: AdvertLocationSource = Field(
        default="off",
        description="Whether adverts include the node's current location state",
    )
    multi_acks_enabled: bool = Field(
        default=False,
        description="Whether the radio sends an extra direct ACK transmission",
    )
    telemetry_mode_base: int = Field(
        default=0,
        description="Base telemetry sharing mode (0=deny, 1=per-contact, 2=allow-all)",
    )
    telemetry_mode_loc: int = Field(
        default=0,
        description="Location telemetry sharing mode (0=deny, 1=per-contact, 2=allow-all)",
    )
    telemetry_mode_env: int = Field(
        default=0,
        description="Environment sensor sharing mode (0=deny, 1=per-contact, 2=allow-all)",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description=(
            "PATCH only: what the update applied differently from the request. "
            "client_repeat_not_allowed: the radio refused client repeat on the new "
            "radio parameters, which were applied with repeat off"
        ),
    )


class PrivateKeyUpdate(BaseModel):
    # A secret: SecretStr, and no input echoed in str(ValidationError), which a
    # model built in service code would log as a 500 (app/AGENTS.md).
    model_config = ConfigDict(hide_input_in_errors=True)

    private_key: SecretStr = Field(description="Private key as hex string")


_CUSTOM_VAR_NAME_RE = re.compile(r"^[a-z0-9_]{1,32}$")


class RadioCustomVarsResponse(BaseModel):
    supported: bool = Field(
        description="False when the firmware has no custom-vars command or reports an error"
    )
    vars: dict[str, str] = Field(
        default_factory=dict, description="Firmware custom variables (name to value)"
    )


class RadioCustomVarUpdate(BaseModel):
    value: str = Field(min_length=1, max_length=64, description="New value (printable ASCII)")

    @field_validator("value")
    @classmethod
    def _printable_ascii_without_separators(cls, value: str) -> str:
        # ':' and ',' are the firmware's key/value and pair separators.
        if any(not (0x20 <= ord(ch) <= 0x7E) for ch in value) or ":" in value or "," in value:
            raise ValueError("Value must be printable ASCII without ':' or ','")
        return value


class RadioSelfTelemetryResponse(BaseModel):
    sensors: list[LppSensor] = Field(
        default_factory=list,
        description="Own CayenneLPP readings (battery, MCU temperature, board sensors)",
    )
    battery_mv: int | None = Field(default=None, description="Battery voltage in millivolts")
    storage_used_kb: int | None = Field(default=None, description="Flash storage used (KB)")
    storage_total_kb: int | None = Field(default=None, description="Flash storage total (KB)")


class RadioFactoryResetRequest(BaseModel):
    confirm_name: str = Field(description="Must equal the radio's current name exactly")


# The firmware only accepts CMD_FACTORY_RESET (0x33) followed by the ASCII bytes "reset".
# meshcore 2.3.17 confirm_factory_reset() sends 0x33 alone, which the firmware ignores.
_FACTORY_RESET_FRAME = b"\x33reset"


class RadioAdvertiseRequest(BaseModel):
    mode: RadioAdvertMode = Field(
        default="flood",
        description="Advertisement mode: flood through repeaters or zero-hop local only",
    )


def _better_signal(first: float | None, second: float | None) -> float | None:
    if first is None:
        return second
    if second is None:
        return first
    return second if second > first else first


def _coerce_float(value: object) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _coerce_int(value: object) -> int | None:
    if isinstance(value, int):
        return value
    return None


def _merge_discovery_result(
    existing: RadioDiscoveryResult | None, event_payload: dict[str, object]
) -> RadioDiscoveryResult | None:
    public_key = event_payload.get("pubkey")
    node_type_code = event_payload.get("node_type")
    if not isinstance(public_key, str) or not public_key:
        return existing
    if not isinstance(node_type_code, int):
        return existing

    node_type = _DISCOVERY_NODE_TYPES.get(node_type_code)
    if node_type is None:
        return existing

    if existing is None:
        return RadioDiscoveryResult(
            public_key=public_key,
            node_type=node_type,
            heard_count=1,
            local_snr=_coerce_float(event_payload.get("SNR")),
            local_rssi=_coerce_int(event_payload.get("RSSI")),
            remote_snr=_coerce_float(event_payload.get("SNR_in")),
        )

    existing.heard_count += 1
    existing.local_snr = _better_signal(existing.local_snr, _coerce_float(event_payload.get("SNR")))
    current_rssi = _coerce_int(event_payload.get("RSSI"))
    if existing.local_rssi is None or (
        current_rssi is not None and current_rssi > existing.local_rssi
    ):
        existing.local_rssi = current_rssi
    existing.remote_snr = _better_signal(
        existing.remote_snr,
        _coerce_float(event_payload.get("SNR_in")),
    )
    return existing


async def _persist_new_discovery_contacts(results: list[RadioDiscoveryResult]) -> None:
    now = int(time.time())
    for result in results:
        existing = await ContactRepository.get_by_key(result.public_key)
        if existing is not None:
            continue

        contact = ContactUpsert(
            public_key=result.public_key,
            type=2 if result.node_type == "repeater" else 4,
            last_seen=now,
            first_seen=now,
            on_radio=False,
        )
        await ContactRepository.upsert(contact)
        promoted_keys = await promote_prefix_contacts_for_contact(
            public_key=result.public_key,
            log=logger,
        )
        await reconcile_contact_messages(
            public_key=result.public_key,
            contact_name=result.name,
            log=logger,
        )
        created = await ContactRepository.get_by_key(result.public_key)
        if created is not None:
            broadcast_event(WsEvent.CONTACT, created.model_dump())
            for old_key in promoted_keys:
                broadcast_event(
                    WsEvent.CONTACT_RESOLVED,
                    {"previous_public_key": old_key, "contact": created.model_dump()},
                )


async def _attach_known_names(results: list[RadioDiscoveryResult]) -> None:
    """Resolve known contact names for discovery results from the DB."""
    for result in results:
        contact = await ContactRepository.get_by_key(result.public_key)
        if contact is not None and contact.name:
            result.name = contact.name


def _trace_hash_for_key(public_key: str, hop_hash_bytes: int) -> str:
    return public_key[: hop_hash_bytes * 2].lower()


def _trace_timeout_seconds(send_result: object) -> float:
    payload = getattr(send_result, "payload", None) or {}
    suggested_timeout = payload.get("suggested_timeout")
    try:
        if suggested_timeout is None:
            raise TypeError
        timeout_seconds = float(suggested_timeout) / 1000.0 * TRACE_TIMEOUT_MARGIN
    except (TypeError, ValueError):
        timeout_seconds = TRACE_DEFAULT_TIMEOUT_SECONDS
    return max(TRACE_TIMEOUT_MIN_SECONDS, min(TRACE_TIMEOUT_MAX_SECONDS, timeout_seconds))


async def _resolve_trace_hops(
    hops: list[RadioTraceHopRequest], hop_hash_bytes: int
) -> tuple[list[RadioTraceNode], list[str]]:
    trace_nodes: list[RadioTraceNode] = []
    requested_hashes: list[str] = []
    expected_hex_len = hop_hash_bytes * 2

    for hop in hops:
        public_key = hop.public_key.strip().lower() if isinstance(hop.public_key, str) else None
        hop_hex = hop.hop_hex.strip().lower() if isinstance(hop.hop_hex, str) else None
        if bool(public_key) == bool(hop_hex):
            raise HTTPException(
                status_code=400,
                detail="Each trace hop must provide exactly one of public_key or hop_hex",
            )

        if public_key:
            if len(public_key) != 64:
                raise HTTPException(
                    status_code=400,
                    detail="Trace repeater keys must be full 64-character public keys",
                )
            try:
                bytes.fromhex(public_key)
            except ValueError as exc:
                raise HTTPException(
                    status_code=400,
                    detail="Trace repeater keys must be valid hex public keys",
                ) from exc

            contact = await ContactRepository.get_by_key(public_key)
            if contact is None:
                raise HTTPException(
                    status_code=404, detail=f"Trace repeater not found: {public_key}"
                )
            if contact.type != CONTACT_TYPE_REPEATER:
                raise HTTPException(
                    status_code=400,
                    detail=f"Trace node is not a repeater: {public_key[:12]}",
                )
            requested_hashes.append(_trace_hash_for_key(contact.public_key, hop_hash_bytes))
            trace_nodes.append(
                RadioTraceNode(
                    role="repeater",
                    public_key=contact.public_key,
                    name=contact.name,
                    observed_hash=None,
                    snr=None,
                )
            )
            continue

        assert hop_hex is not None
        if len(hop_hex) != expected_hex_len:
            raise HTTPException(
                status_code=400,
                detail=f"Custom trace hops must be exactly {expected_hex_len} hex characters",
            )
        try:
            bytes.fromhex(hop_hex)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Custom trace hops must be valid hex",
            ) from exc
        requested_hashes.append(hop_hex)
        trace_nodes.append(
            RadioTraceNode(
                role="custom",
                public_key=None,
                name=None,
                observed_hash=hop_hex,
                snr=None,
            )
        )

    return trace_nodes, requested_hashes


@router.get("/config", response_model=RadioConfigResponse, dependencies=[Depends(require("admin"))])
async def get_radio_config() -> RadioConfigResponse:
    """Get the current radio configuration."""
    mc = radio_manager.require_connected()

    info = mc.self_info
    if not info:
        raise HTTPException(status_code=423, detail="Radio info not available")

    # Absent or not an integer means off: never claim the adverts carry a position.
    advert_location_source: AdvertLocationSource = (
        "current" if advert_location_broadcast(info) else "off"
    )

    return RadioConfigResponse(
        public_key=info.get("public_key", ""),
        name=info.get("name", ""),
        lat=info.get("adv_lat", 0.0),
        lon=info.get("adv_lon", 0.0),
        tx_power=info.get("tx_power", 0),
        max_tx_power=info.get("max_tx_power", 0),
        radio=RadioSettings(
            freq=info.get("radio_freq", 0.0),
            bw=info.get("radio_bw", 0.0),
            sf=info.get("radio_sf", 0),
            cr=info.get("radio_cr", 0),
        ),
        path_hash_mode=radio_manager.path_hash_mode,
        path_hash_mode_supported=radio_manager.path_hash_mode_supported,
        advert_location_source=advert_location_source,
        multi_acks_enabled=bool(info.get("multi_acks", 0)),
        telemetry_mode_base=info.get("telemetry_mode_base", 0),
        telemetry_mode_loc=info.get("telemetry_mode_loc", 0),
        telemetry_mode_env=info.get("telemetry_mode_env", 0),
    )


@router.patch(
    "/config", response_model=RadioConfigResponse, dependencies=[Depends(require("admin"))]
)
async def update_radio_config(update: RadioConfigUpdate) -> RadioConfigResponse:
    """Update radio configuration. Only provided fields will be updated."""
    radio_manager.require_connected()

    async with radio_manager.radio_operation("update_radio_config") as mc:
        client_repeat: bool | None = None
        if update.radio is not None:
            # The firmware reads a missing repeat byte as "off": keep the radio's
            # current flag, read fresh (no cached copy exists).
            try:
                client_repeat = device_info_client_repeat(await mc.commands.send_device_query())
            except Exception:
                logger.warning("Could not read the client repeat flag before the radio update")
        try:
            warnings = await apply_radio_config_update(
                mc,
                update,
                path_hash_mode_supported=radio_manager.path_hash_mode_supported,
                set_path_hash_mode=lambda mode: setattr(radio_manager, "path_hash_mode", mode),
                sync_radio_time_fn=sync_radio_time,
                client_repeat=client_repeat,
            )
        except PathHashModeUnsupportedError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RadioCommandRejectedError as exc:
            # A coded rejection reaches the UI as a code it translates.
            detail = {"code": exc.code, "message": str(exc)} if exc.code else str(exc)
            raise HTTPException(status_code=422, detail=detail) from exc

        if update.path_hash_mode is not None:
            await AppSettingsRepository.set_path_hash_one_byte_opt_in(update.path_hash_mode == 0)

    response = await get_radio_config()
    response.warnings = warnings
    return response


async def _read_custom_vars(mc) -> RadioCustomVarsResponse:
    result = await mc.commands.get_custom_vars()
    if result is None or result.type != EventType.CUSTOM_VARS:
        return RadioCustomVarsResponse(supported=False, vars={})
    payload = result.payload if isinstance(result.payload, dict) else {}
    return RadioCustomVarsResponse(
        supported=True, vars={str(k): str(v) for k, v in payload.items()}
    )


@router.get(
    "/custom-vars", response_model=RadioCustomVarsResponse, dependencies=[Depends(require("admin"))]
)
async def get_radio_custom_vars() -> RadioCustomVarsResponse:
    """Read the firmware custom variables (e.g. `gps`)."""
    radio_manager.require_connected()

    async with radio_manager.radio_operation("get_radio_custom_vars") as mc:
        return await _read_custom_vars(mc)


@router.put(
    "/custom-vars/{name}",
    response_model=RadioCustomVarsResponse,
    dependencies=[Depends(require("admin"))],
)
async def set_radio_custom_var(name: str, update: RadioCustomVarUpdate) -> RadioCustomVarsResponse:
    """Set one firmware custom variable, then return the re-read variables."""
    if not _CUSTOM_VAR_NAME_RE.fullmatch(name):
        raise HTTPException(status_code=400, detail="Invalid custom variable name")
    radio_manager.require_connected()

    async with radio_manager.radio_operation("set_radio_custom_var") as mc:
        result = await mc.commands.set_custom_var(name, update.value)
        if result is None or result.type == EventType.ERROR:
            raise HTTPException(status_code=422, detail=f"Radio rejected setting {name}")
        return await _read_custom_vars(mc)


def _int_or_none(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@router.get(
    "/self-telemetry",
    response_model=RadioSelfTelemetryResponse,
    dependencies=[Depends(require("read"))],
)
async def get_radio_self_telemetry() -> RadioSelfTelemetryResponse:
    """Read the radio's own telemetry (LPP sensors) and battery/storage."""
    radio_manager.require_connected()

    async with radio_manager.radio_operation("get_radio_self_telemetry") as mc:
        telemetry = await mc.commands.get_self_telemetry()
        battery = await mc.commands.get_bat()

    sensors: list[LppSensor] = []
    if telemetry is not None and telemetry.type == EventType.TELEMETRY_RESPONSE:
        payload = telemetry.payload if isinstance(telemetry.payload, dict) else {}
        for entry in payload.get("lpp") or []:
            sensors.append(
                LppSensor(
                    channel=entry.get("channel", 0),
                    type_name=str(entry.get("type", "unknown")),
                    value=entry.get("value", 0),
                )
            )

    battery_mv = storage_used_kb = storage_total_kb = None
    if battery is not None and battery.type == EventType.BATTERY:
        payload = battery.payload if isinstance(battery.payload, dict) else {}
        battery_mv = _int_or_none(payload.get("level"))
        storage_used_kb = _int_or_none(payload.get("used_kb"))
        storage_total_kb = _int_or_none(payload.get("total_kb"))

    return RadioSelfTelemetryResponse(
        sensors=sensors,
        battery_mv=battery_mv,
        storage_used_kb=storage_used_kb,
        storage_total_kb=storage_total_kb,
    )


@router.post("/factory-reset", dependencies=[Depends(require("admin"))])
async def factory_reset_radio(
    request: RadioFactoryResetRequest, actor: audit.RequestActor = audit.SYSTEM_ACTOR
) -> dict:
    """Erase the radio (identity, contacts, channels, settings) after name confirmation."""
    async with audit.audited(actor, "factory_reset") as scope:
        return await _factory_reset_radio(request, scope.details)


async def _factory_reset_radio(request: RadioFactoryResetRequest, details: dict) -> dict:
    mc = radio_manager.require_connected()
    self_info = getattr(mc, "self_info", None)
    name = self_info.get("name") if isinstance(self_info, dict) else None
    if not name or request.confirm_name != name:
        raise HTTPException(status_code=400, detail="Confirmation does not match the radio name")

    public_key = str((self_info or {}).get("public_key") or "")
    details["identity"] = public_key[:12]
    async with radio_manager.radio_operation("factory_reset_radio") as mc:
        logger.warning("Sending factory reset to radio %s", public_key[:12])
        try:
            # The firmware closes its interface before replying: no reply, a timeout
            # or a dropped connection all mean the reset was sent.
            result = await mc.commands.send(
                _FACTORY_RESET_FRAME, [EventType.OK, EventType.ERROR], timeout=5
            )
        except (TimeoutError, ConnectionError, OSError):
            result = None
        if result is not None and result.type == EventType.ERROR:
            raise HTTPException(status_code=422, detail="Radio refused the factory reset")

    return {
        "status": "reset_sent",
        "message": "Factory reset sent. The radio will reboot with a new identity.",
    }


@router.get("/private-key", dependencies=[Depends(require("admin"))])
async def get_private_key() -> dict:
    """Return the in-memory private key (exported from the radio on connect).

    Always readable by whoever reaches this interface (the full backup in
    Settings > Database carries it too); see SECURITY.md "Known limits".
    404 when the radio link did not give it (firmware without key export, a radio proxy).
    """
    from app.keystore import get_private_key as ks_get

    key = ks_get()
    if key is None:
        raise HTTPException(
            status_code=404,
            detail="Private key not available (not exported from radio)",
        )
    return {"private_key": key.hex()}


@router.put("/private-key", dependencies=[Depends(require("admin"))])
async def set_private_key(
    update: PrivateKeyUpdate, actor: audit.RequestActor = audit.SYSTEM_ACTOR
) -> dict:
    """Set the radio's private key. This is write-only."""
    async with audit.audited(actor, "private_key.imported") as scope:
        return await _set_private_key(update, scope.details)


async def _set_private_key(update: PrivateKeyUpdate, details: dict) -> dict:
    radio_manager.require_connected()

    try:
        key_bytes = bytes.fromhex(update.private_key.get_secret_value())
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid hex string for private key") from None

    logger.info("Importing private key")
    from app.decoder import derive_public_key
    from app.keystore import export_and_store_private_key, get_public_key
    from app.repository.radio_transport import RadioTransportRepository, snapshot_restore_dict
    from app.services.radio_ingest_gate import deny_ingest
    from app.services.radio_transport import get_transport

    try:
        derived = derive_public_key(key_bytes).hex().lower()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid private key") from exc
    # The public half only: it names the identity, never the key.
    details["identity"] = derived[:12]

    current_pub = get_public_key()
    current_hex = current_pub.hex().lower() if current_pub else None
    snapshot = await get_transport()
    bound = (snapshot.bound_public_key or current_hex or "").lower()
    if bound and derived != bound:
        deny_ingest()
        await RadioTransportRepository.set_identity_gate(
            state="identity_mismatch",
            previous_public_key=bound or None,
            new_public_key=derived,
            previous_transport=snapshot_restore_dict(snapshot) if snapshot.configured else None,
        )
        raise HTTPException(
            status_code=409,
            detail="Private key changes radio identity; adopt or reject in Settings",
        )

    async with radio_manager.radio_operation("import_private_key") as mc:
        try:
            await import_private_key_and_refresh_keystore(
                mc,
                key_bytes,
                export_and_store_private_key_fn=export_and_store_private_key,
            )
        except (RadioCommandRejectedError, KeystoreRefreshError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {"status": "ok"}


@router.post("/advertise", dependencies=[Depends(require("send"))])
async def send_advertisement(request: RadioAdvertiseRequest | None = None) -> dict:
    """Send an advertisement to announce presence on the mesh.

    Manual advertisement requests always send immediately. Flood adverts update
    the shared flood-advert timing state used by periodic/startup advertising;
    zero-hop adverts currently do not.

    Returns:
        status: "ok" if sent successfully
    """
    radio_manager.require_connected()
    mode: RadioAdvertMode = request.mode if request is not None else "flood"

    logger.info("Sending %s advertisement", mode.replace("_", "-"))
    async with radio_manager.radio_operation("manual_advertisement") as mc:
        success = await do_send_advertisement(mc, force=True, mode=mode)

    if not success:
        raise HTTPException(status_code=422, detail=f"Failed to send {mode} advertisement")

    return {"status": "ok"}


@router.post(
    "/discover", response_model=RadioDiscoveryResponse, dependencies=[Depends(require("send"))]
)
async def discover_mesh(request: RadioDiscoveryRequest) -> RadioDiscoveryResponse:
    """Run a short node-discovery sweep from the local radio."""
    radio_manager.require_connected()

    target_bits = _DISCOVERY_TARGET_BITS[request.target]
    tag = random.randint(1, 0xFFFFFFFF)
    tag_hex = tag.to_bytes(4, "little", signed=False).hex()
    events: asyncio.Queue = asyncio.Queue()

    async with radio_manager.radio_operation(
        "discover_mesh",
        pause_polling=True,
        suspend_auto_fetch=True,
    ) as mc:
        subscription = mc.subscribe(
            EventType.DISCOVER_RESPONSE,
            lambda event: events.put_nowait(event),
            {"tag": tag_hex},
        )
        try:
            send_result = await mc.commands.send_node_discover_req(
                target_bits,
                prefix_only=False,
                tag=tag,
            )
            if send_result is None or send_result.type == EventType.ERROR:
                raise HTTPException(status_code=422, detail="Failed to start mesh discovery")

            deadline = _monotonic() + DISCOVERY_WINDOW_SECONDS
            results_by_key: dict[str, RadioDiscoveryResult] = {}

            while True:
                remaining = deadline - _monotonic()
                if remaining <= 0:
                    break
                try:
                    event = await asyncio.wait_for(events.get(), timeout=remaining)
                except TimeoutError:
                    break

                merged = _merge_discovery_result(
                    results_by_key.get(event.payload.get("pubkey")),
                    event.payload,
                )
                if merged is not None:
                    results_by_key[merged.public_key] = merged
        finally:
            subscription.unsubscribe()

    results = sorted(
        results_by_key.values(),
        key=lambda item: (
            item.node_type,
            -(item.local_snr if item.local_snr is not None else -999.0),
            item.public_key,
        ),
    )
    await _persist_new_discovery_contacts(results)
    await _attach_known_names(results)
    return RadioDiscoveryResponse(
        target=request.target,
        duration_seconds=DISCOVERY_WINDOW_SECONDS,
        results=results,
    )


def _dedupe_region_names(names: list[str]) -> list[str]:
    """Dedupe region names case-insensitively, preserving first-seen order.

    Drops the wildcard ``*`` (means "allows unscoped flood", not a nameable
    region) and blanks so the result is safe to merge into ``known_regions``.
    """
    out: list[str] = []
    seen: set[str] = set()
    for raw in names:
        name = (raw or "").strip()
        if not name or name == "*" or name.lower() in seen:
            continue
        seen.add(name.lower())
        out.append(name)
    return out


async def _resolve_region_discovery_targets(request: RadioRegionDiscoveryRequest) -> list[Contact]:
    """Resolve the repeater contacts to sweep for regions.

    Explicit ``public_keys`` win (filtered to known repeaters); otherwise fall
    back to the most recently seen repeater contacts. Capped at
    ``max_repeaters`` either way.
    """
    if request.public_keys:
        targets: list[Contact] = []
        seen: set[str] = set()
        for raw in request.public_keys:
            key = (raw or "").strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            contact = await ContactRepository.get_by_key(key)
            if contact is None or contact.type != CONTACT_TYPE_REPEATER:
                continue
            targets.append(contact)
            if len(targets) >= request.max_repeaters:
                break
        return targets
    return await ContactRepository.get_repeaters_by_recent(limit=request.max_repeaters)


@router.post(
    "/regions/verify",
    response_model=RadioRegionVerifyResponse,
    dependencies=[Depends(require("admin"))],
)
async def verify_regions(request: RadioRegionVerifyRequest) -> RadioRegionVerifyResponse:
    """Check candidate region names against packets already stored.

    Deliberately does not require the radio. Discovery has to reach a repeater and
    wait for it; this reads what has already been heard, so it answers while the
    radio is disconnected, paused, or simply out of range of everything.

    When no names are given the server proposes some, from the scopes it is
    already configured with and the names of the repeaters it has heard. It cannot
    invent a name nobody has mentioned: the code on a packet is a MAC over the
    payload, so names can be confirmed but never read off the air.
    """
    settings = await AppSettingsRepository.get()

    channel_scopes = [
        channel.flood_scope_override
        for channel in await ChannelRepository.get_all()
        if channel.flood_scope_override
    ]
    repeater_names = [
        contact.name
        for contact in await ContactRepository.get_repeaters_by_recent(limit=40)
        if contact.name
    ]
    candidates = build_candidates(
        known_regions=settings.known_regions,
        flood_scope=settings.flood_scope,
        channel_scopes=channel_scopes,
        repeater_names=repeater_names,
        extra=request.names or [],
    )
    if request.names:
        # What the operator typed is the question; nothing else is added to it.
        candidates = [name for name in candidates if name in set(request.names)]

    since = int(time.time()) - request.hours * 3600
    packets = await RawPacketRepository.recent_data(limit=request.max_packets, since=since)
    samples = samples_from_packets(packets)

    return RadioRegionVerifyResponse(
        window_hours=request.hours,
        packets_read=len(packets),
        regional_packets=len(samples),
        proposed=not request.names,
        matches=[
            RadioRegionMatch(name=name, packets=count)
            for name, count in match_candidates(candidates, samples)
        ],
    )


@router.post(
    "/discover-regions",
    response_model=RadioRegionDiscoveryResponse,
    dependencies=[Depends(require("admin"))],
)
async def discover_regions(
    request: RadioRegionDiscoveryRequest,
) -> RadioRegionDiscoveryResponse:
    """Sweep nearby repeaters for their flood-allowed region names.

    Sends the guest-accessible anon regions request to each target repeater and
    aggregates the flood-allowed names into a deduplicated union that the
    operator can merge into ``known_regions``. The request is direct-routed, so
    only repeaters in range answer; unreachable ones are reported as
    ``answered=false``. This is the radio-wide companion to the per-repeater
    admin regions pane (issue #309).
    """
    radio_manager.require_connected()

    targets = await _resolve_region_discovery_targets(request)
    if not targets:
        return RadioRegionDiscoveryResponse(
            repeaters_queried=0, repeaters_answered=0, regions=[], results=[]
        )

    results: list[RadioRegionDiscoveryRepeater] = []
    # One radio_operation for the whole sweep: keeps polling paused once and
    # runs the per-repeater anon requests serially behind the single radio lock.
    async with radio_manager.radio_operation(
        "discover_regions", pause_polling=True, suspend_auto_fetch=True
    ) as mc:
        for contact in targets:
            result = await request_anon_region_names_detailed(mc, contact)
            results.append(
                RadioRegionDiscoveryRepeater(
                    public_key=contact.public_key,
                    name=contact.name,
                    answered=result.outcome == "answered",
                    outcome=result.outcome,
                    detail=result.detail,
                    attempts=result.attempts,
                    regions=_dedupe_region_names(result.names or []),
                )
            )

    union = _dedupe_region_names([name for result in results for name in result.regions])
    return RadioRegionDiscoveryResponse(
        repeaters_queried=len(targets),
        repeaters_answered=sum(1 for result in results if result.answered),
        regions=union,
        results=results,
    )


@router.post("/trace", response_model=RadioTraceResponse, dependencies=[Depends(require("send"))])
async def trace_path(request: RadioTraceRequest) -> RadioTraceResponse:
    """Send a multi-hop trace loop through known repeaters and back to the local radio."""
    radio_manager.require_connected()
    trace_nodes, requested_hashes = await _resolve_trace_hops(request.hops, request.hop_hash_bytes)

    tag = random.randint(1, 0xFFFFFFFF)
    trace_flags = TRACE_HASH_FLAGS[request.hop_hash_bytes]

    async with radio_manager.radio_operation("radio_trace", pause_polling=True) as mc:
        local_public_key = str((mc.self_info or {}).get("public_key") or "").lower()
        if len(local_public_key) != 64:
            raise HTTPException(status_code=423, detail="Local radio public key is unavailable")
        local_name = (mc.self_info or {}).get("name")

        response_task = asyncio.create_task(
            mc.wait_for_event(
                EventType.TRACE_DATA,
                attribute_filters={"tag": tag},
                timeout=TRACE_WAIT_TIMEOUT_SECONDS,
            )
        )
        try:
            send_result = await mc.commands.send_trace(
                path=",".join(requested_hashes),
                tag=tag,
                flags=trace_flags,
            )
            if send_result is None or send_result.type == EventType.ERROR:
                raise HTTPException(status_code=422, detail="Failed to send trace")

            timeout_seconds = _trace_timeout_seconds(send_result)
            try:
                event = await asyncio.wait_for(response_task, timeout=timeout_seconds)
            except TimeoutError as exc:
                raise HTTPException(status_code=422, detail="No trace response heard") from exc
        finally:
            if not response_task.done():
                response_task.cancel()
            with suppress(asyncio.CancelledError):
                await response_task

    if event is None:
        raise HTTPException(status_code=422, detail="No trace response heard")

    payload = event.payload if isinstance(event.payload, dict) else {}
    path_len = payload.get("path_len")
    if not isinstance(path_len, int):
        raise HTTPException(status_code=422, detail="Trace response was malformed")

    raw_path = payload.get("path")
    path_nodes = raw_path if isinstance(raw_path, list) else []
    final_local_node = (
        path_nodes[-1]
        if path_nodes
        and isinstance(path_nodes[-1], dict)
        and not isinstance(path_nodes[-1].get("hash"), str)
        else None
    )
    hashed_nodes = path_nodes[:-1] if final_local_node is not None else path_nodes

    if len(hashed_nodes) < len(trace_nodes):
        raise HTTPException(status_code=422, detail="Trace response was incomplete")

    nodes: list[RadioTraceNode] = []
    for index, trace_node in enumerate(trace_nodes):
        observed = hashed_nodes[index] if index < len(hashed_nodes) else {}
        observed_hash = observed.get("hash") if isinstance(observed, dict) else None
        observed_snr = observed.get("snr") if isinstance(observed, dict) else None
        nodes.append(
            RadioTraceNode(
                role=trace_node.role,
                public_key=trace_node.public_key,
                name=trace_node.name,
                observed_hash=(
                    observed_hash if isinstance(observed_hash, str) else trace_node.observed_hash
                ),
                snr=float(observed_snr) if isinstance(observed_snr, (int, float)) else None,
            )
        )

    terminal_snr_value = final_local_node.get("snr") if isinstance(final_local_node, dict) else None
    nodes.append(
        RadioTraceNode(
            role="local",
            public_key=local_public_key,
            name=local_name if isinstance(local_name, str) and local_name else None,
            observed_hash=None,
            snr=float(terminal_snr_value) if isinstance(terminal_snr_value, (int, float)) else None,
        )
    )

    return RadioTraceResponse(
        path_len=path_len,
        timeout_seconds=timeout_seconds,
        nodes=nodes,
    )


async def _require_transport_ready() -> None:
    snapshot = await get_transport()
    if not snapshot.configured:
        raise HTTPException(status_code=409, detail="Radio transport is not configured")
    if snapshot.identity_state:
        raise HTTPException(
            status_code=409,
            detail="Radio identity gate is open; adopt or reject before reconnecting",
        )


RADIO_REBOOTING_MESSAGE = (
    "The radio is rebooting to reset its clock; Meshloom reconnects automatically."
)
RADIO_REBOOTING_MESSAGES: dict[str, str] = {
    "clock_sync": RADIO_REBOOTING_MESSAGE,
    "wifi_config": (
        "The radio is rebooting to apply its Wi-Fi settings; Meshloom reconnects automatically."
    ),
    "scheduled": (
        "The radio is rebooting for its daily schedule; Meshloom reconnects automatically."
    ),
}


def _rebooting_response() -> dict | None:
    """Answer for a reconnect request while the radio is in an expected reboot.

    The connection monitor brings the radio back on its own: a reconnect request
    then is neither a failure nor a reason to race the monitor for the transport.
    A 200 ``pending`` body; ``params.reason`` says why the radio reboots.
    """
    reason = expected_reboot_reason(radio_manager)
    if reason is None:
        return None
    return {
        "status": "pending",
        "code": "radio_rebooting",
        "message": RADIO_REBOOTING_MESSAGES.get(reason, RADIO_REBOOTING_MESSAGE),
        "params": {"reason": reason},
        "connected": False,
    }


async def _attempt_reconnect() -> dict:
    """Shared reconnection logic for reboot and reconnect endpoints."""
    await _require_transport_ready()
    radio_manager.resume_connection()

    if rebooting := _rebooting_response():
        return rebooting

    if radio_manager.is_reconnecting:
        return {
            "status": "pending",
            "message": "Reconnection already in progress",
            "connected": False,
        }

    try:
        success = await _reconnect_and_prepare(broadcast_on_success=True)
    except Exception as e:
        logger.exception("Post-connect setup failed after reconnect")
        raise HTTPException(
            status_code=423,
            detail=f"Radio connected but setup failed: {e}",
        ) from e

    if not success:
        # Setup itself may have rebooted the radio to reset its clock.
        if rebooting := _rebooting_response():
            return rebooting
        raise HTTPException(
            status_code=423, detail="Failed to reconnect. Check radio connection and power."
        )

    return {"status": "ok", "message": "Reconnected successfully", "connected": True}


@router.get(
    "/transport", response_model=RadioTransportResponse, dependencies=[Depends(require("admin"))]
)
async def get_radio_transport() -> RadioTransportResponse:
    return await build_transport_response()


def _transport_fields_equal(left, right) -> bool:
    return (
        left.transport == right.transport
        and left.serial_port == right.serial_port
        and left.serial_baudrate == right.serial_baudrate
        and left.tcp_host == right.tcp_host
        and left.tcp_port == right.tcp_port
        and left.ble_address == right.ble_address
        and left.ble_pin == right.ble_pin
    )


@router.put(
    "/transport", response_model=RadioTransportResponse, dependencies=[Depends(require("admin"))]
)
async def put_radio_transport(update: RadioTransportUpdate) -> RadioTransportResponse:
    current = await get_transport()
    try:
        validate_transport_update(
            update.transport,
            serial_port=update.serial_port,
            tcp_host=update.tcp_host,
            ble_address=update.ble_address,
            ble_pin=update.ble_pin if update.ble_pin is not None else current.ble_pin,
        )
        next_snapshot = apply_saved_transport(
            current,
            transport=update.transport,
            serial_port=update.serial_port,
            serial_baudrate=update.serial_baudrate,
            tcp_host=update.tcp_host,
            tcp_port=update.tcp_port,
            ble_address=update.ble_address,
            ble_pin=update.ble_pin,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if next_snapshot.transport == "tcp":
        from app.radio_proxy.manager import radio_proxy_manager

        if radio_proxy_manager.would_loop_transport(next_snapshot.tcp_host, next_snapshot.tcp_port):
            raise HTTPException(
                status_code=409,
                detail="TCP radio target points at this Meshloom radio proxy",
            )
    if not current.identity_state and _transport_fields_equal(current, next_snapshot):
        return await build_transport_response()
    try:
        async with radio_manager.lifecycle_transition("put_transport"):
            if current.identity_state:
                await RadioTransportRepository.clear_identity_gate()
                current = await get_transport()
                next_snapshot = apply_saved_transport(
                    current,
                    transport=update.transport,
                    serial_port=update.serial_port,
                    serial_baudrate=update.serial_baudrate,
                    tcp_host=update.tcp_host,
                    tcp_port=update.tcp_port,
                    ble_address=update.ble_address,
                    ble_pin=update.ble_pin,
                )
            if current.configured:
                next_snapshot.previous_transport = snapshot_restore_dict(current)
            await radio_manager.disconnect()
            await RadioTransportRepository.save(next_snapshot)
            radio_manager.resume_connection()
            try:
                await _reconnect_and_prepare(broadcast_on_success=True)
            except Exception:
                logger.exception("Reconnect after transport update failed")
    except RadioOperationBusyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return await build_transport_response()


def _snapshot_from_previous(
    snapshot: RadioTransportSnapshot, previous: object
) -> RadioTransportSnapshot | None:
    """The transport saved in ``previous_transport`` (BLE PIN included) applied
    over ``snapshot``, with no identity gate and no previous transport; None when
    ``previous`` is not a usable snapshot. Shared by the identity reject and the
    transport revert."""
    if not isinstance(previous, dict) or previous.get("transport") not in ("serial", "tcp", "ble"):
        return None
    restored = snapshot.model_copy(deep=True)
    restored.transport = previous.get("transport")  # type: ignore[assignment]
    restored.serial_port = str(previous.get("serial_port") or "")
    baud_raw = previous.get("serial_baudrate")
    restored.serial_baudrate = int(baud_raw) if isinstance(baud_raw, int) else 115200
    restored.tcp_host = str(previous.get("tcp_host") or "")
    port_raw = previous.get("tcp_port")
    restored.tcp_port = int(port_raw) if isinstance(port_raw, int) else 5000
    restored.ble_address = str(previous.get("ble_address") or "")
    restored.ble_pin = str(previous.get("ble_pin") or "")
    restored.identity_state = None
    restored.previous_transport = None
    return restored


@router.post(
    "/transport/revert",
    response_model=RadioTransportResponse,
    dependencies=[Depends(require("admin"))],
)
async def revert_radio_transport() -> RadioTransportResponse:
    """Go back to the transport saved before the last change, on the server.

    Used by the "Go back" offer after switching to TCP: the browser never holds
    the BLE PIN (``RadioTransportResponse`` never returns it), so a client-side
    PUT would save an empty one. The transport this replaces becomes the new
    ``previous_transport``.
    """
    current = await get_transport()
    if current.identity_state:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "radio_identity_gate_open",
                "message": "Radio identity gate is open; adopt or reject first",
            },
        )
    restored = _snapshot_from_previous(current, current.previous_transport)
    if restored is None:
        raise HTTPException(
            status_code=409,
            detail={"code": "no_previous_transport", "message": "No previous transport to restore"},
        )
    if restored.transport == "tcp":
        from app.radio_proxy.manager import radio_proxy_manager

        if radio_proxy_manager.would_loop_transport(restored.tcp_host, restored.tcp_port):
            raise HTTPException(
                status_code=409,
                detail="TCP radio target points at this Meshloom radio proxy",
            )
    try:
        async with radio_manager.lifecycle_transition("revert_transport"):
            current = await get_transport()
            if current.identity_state:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "radio_identity_gate_open",
                        "message": "Radio identity gate is open; adopt or reject first",
                    },
                )
            restored = _snapshot_from_previous(current, current.previous_transport)
            if restored is None:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "no_previous_transport",
                        "message": "No previous transport to restore",
                    },
                )
            restored.previous_transport = (
                snapshot_restore_dict(current) if current.configured else None
            )
            await radio_manager.disconnect()
            await RadioTransportRepository.save(restored)
            radio_manager.resume_connection()
            try:
                await _reconnect_and_prepare(broadcast_on_success=True)
            except Exception:
                logger.exception("Reconnect after transport revert failed")
    except RadioOperationBusyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return await build_transport_response()


@router.get("/proxy", response_model=RadioProxyStatus, dependencies=[Depends(require("admin"))])
async def get_radio_proxy() -> RadioProxyStatus:
    from app.radio_proxy.manager import radio_proxy_manager

    return RadioProxyStatus(**radio_proxy_manager.status_dict())


@router.patch("/proxy", response_model=RadioProxyStatus, dependencies=[Depends(require("admin"))])
async def patch_radio_proxy(update: RadioProxyUpdate) -> RadioProxyStatus:
    # The host decides the port when it maps one itself: accepting a different value
    # would leave the proxy listening where nothing is forwarded, which looks like a
    # working proxy nobody can reach. Refused here and not only in the form, since
    # the form is not the only caller (services/radio_proxy_settings.py).
    from app.services.radio_proxy_settings import (
        ProxySettingsConflict,
        update_radio_proxy_settings,
    )

    try:
        status, _warnings = await update_radio_proxy_settings(
            enabled=update.enabled,
            bind=update.bind,
            port=update.port,
            max_clients=update.max_clients,
        )
    except ProxySettingsConflict as exc:
        raise HTTPException(status_code=409, detail=exc.message) from exc
    return RadioProxyStatus(**status)


@router.post(
    "/transport/ble-scan",
    response_model=RadioBleScanResponse,
    dependencies=[Depends(require("admin"))],
)
async def post_radio_ble_scan() -> RadioBleScanResponse:
    if ble_pairing.in_progress():
        raise _ble_pairing_http_error(BlePairingError("ble_pair_in_progress"))
    try:
        devices = await scan_ble_devices()
    except BleScanError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": str(exc), "params": {"error": str(exc)}},
        ) from exc
    return RadioBleScanResponse(
        devices=[RadioBleDeviceInfo(address=address, name=name) for address, name in devices]
    )


def _ble_pairing_http_error(exc: BlePairingError) -> HTTPException:
    return HTTPException(
        status_code=exc.http_status,
        detail={"code": exc.code, "message": exc.message, "params": exc.params},
    )


def _radio_busy_http_error(exc: RadioOperationBusyError) -> HTTPException:
    code = getattr(exc, "code", "radio_busy")
    return HTTPException(
        status_code=409 if code == "ble_pair_in_progress" else 503,
        detail={"code": code, "message": str(exc), "params": {}},
    )


async def _saved_ble_transport() -> tuple[str, str]:
    """Saved BLE address and PIN, or a coded 409 / unsupported error."""
    snapshot = await get_transport()
    if snapshot.transport != "ble" or not snapshot.ble_address or not snapshot.ble_pin:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "ble_pair_not_configured",
                "message": "Save a Bluetooth address and PIN first",
                "params": {},
            },
        )
    if not ble_pairing.should_prepair(snapshot.ble_address):
        raise _ble_pairing_http_error(BlePairingError("ble_pair_unsupported"))
    return snapshot.ble_address, snapshot.ble_pin


async def _ble_pairing_status() -> RadioBlePairingStatus:
    snapshot = await get_transport()
    return await ble_pairing.pairing_status(
        snapshot.ble_address, snapshot.ble_pin, snapshot.transport == "ble"
    )


@router.get(
    "/transport/ble-pairing",
    response_model=RadioBlePairingStatus,
    dependencies=[Depends(require("admin"))],
)
async def get_radio_ble_pairing() -> RadioBlePairingStatus:
    """BlueZ pairing state of the saved BLE radio. Problems are in the state, not HTTP errors."""
    return await _ble_pairing_status()


@router.post(
    "/transport/ble-pairing",
    response_model=RadioBlePairingStatus,
    dependencies=[Depends(require("admin"))],
)
async def post_radio_ble_pairing() -> RadioBlePairingStatus:
    """Pair the saved BLE radio now with the saved PIN (lifts a paused automatic pairing).

    Answers once paired, within ``ble_pairing.REQUEST_BUDGET``; the connection
    monitor reconnects the radio afterwards.
    """
    deadline = ble_pairing.request_deadline()
    address, pin = await _saved_ble_transport()
    if ble_pairing.in_progress():
        # The connection monitor is pairing: entering the lifecycle transition
        # would cancel it, and the Pair() sent right after could still get
        # InProgress while bluetoothd drops the abandoned bonding.
        raise _ble_pairing_http_error(BlePairingError("ble_pair_in_progress"))
    try:
        async with radio_manager.lifecycle_transition(
            "ble_pair", timeout=ble_pairing.LIFECYCLE_WAIT
        ):
            async with radio_manager.ble_maintenance("ble_pair"):
                status = await ble_pairing.pairing_status(address, pin, True)
                if radio_manager.is_connected and status.state == "unavailable":
                    # The bond cannot be checked (status read timed out, D-Bus
                    # gone, link opened without our pre-pairing): keep the working
                    # link rather than drop it for a pairing that may not run.
                    raise BlePairingError(status.error_code or "ble_pair_bluez_unavailable")
                if not (radio_manager.is_connected and status.state == "paired"):
                    # Release the link first: BlueZ cannot pair a device meshcore
                    # holds, and its auto-reconnect would race us.
                    # disconnect() waits for the radio operation in flight.
                    await radio_manager.disconnect()
                    if ble_pairing.time_left(deadline) < ble_pairing.MIN_PAIR_BUDGET:
                        # The waits ate the budget: a pairing squeezed into what is
                        # left would likely time out and start a backoff.
                        raise RadioOperationBusyError("Radio stayed busy too long (ble_pair)")
                    await ble_pairing.ensure_paired(address, pin, explicit=True, deadline=deadline)
        # No inline reconnect: connect plus setup could push the request past a
        # 60 s proxy timeout after a long pairing. The connection monitor,
        # restarted on leaving the transition, reconnects on its next pass.
    except RadioOperationBusyError as exc:
        raise _radio_busy_http_error(exc) from exc
    except BlePairingError as exc:
        raise _ble_pairing_http_error(exc) from exc
    return await _ble_pairing_status()


@router.delete(
    "/transport/ble-pairing",
    response_model=RadioBlePairingStatus,
    dependencies=[Depends(require("admin"))],
)
async def delete_radio_ble_pairing() -> RadioBlePairingStatus:
    """Forget the saved BLE radio's pairing on every adapter of this machine.

    The connection monitor pairs again with the saved PIN afterwards.
    """
    address, _pin = await _saved_ble_transport()
    try:
        async with radio_manager.lifecycle_transition(
            "ble_forget", timeout=ble_pairing.LIFECYCLE_WAIT
        ):
            async with radio_manager.ble_maintenance("ble_forget"):
                # Before RemoveDevice: the live link would drop under meshcore and
                # its auto-reconnect would race us.
                await radio_manager.disconnect()
                await ble_pairing.forget(address)
    except RadioOperationBusyError as exc:
        raise _radio_busy_http_error(exc) from exc
    except BlePairingError as exc:
        raise _ble_pairing_http_error(exc) from exc
    return await _ble_pairing_status()


@router.post(
    "/identity/adopt",
    response_model=RadioIdentityActionResponse,
    dependencies=[Depends(require("admin"))],
)
async def adopt_radio_identity(
    request: RadioIdentityAdoptRequest | None = None,
) -> RadioIdentityActionResponse:
    snapshot = await get_transport()
    if snapshot.identity_state not in ("identity_mismatch", "identity_unbound_legacy"):
        raise HTTPException(status_code=409, detail="No radio identity gate is open")
    confirm_wipe = True if request is None else request.confirm_wipe
    if snapshot.identity_state == "identity_mismatch" and not confirm_wipe:
        raise HTTPException(
            status_code=409,
            detail="Adopting a different radio identity requires wiping mesh history",
        )
    new_key = snapshot.mismatch_new_public_key or snapshot.bound_public_key
    from app.services.radio_identity import (
        clear_ha_after_identity_wipe,
        snapshot_ha_retained_topics,
        wipe_mesh_identity_data,
    )

    try:
        async with radio_manager.lifecycle_transition("identity_adopt"):
            ha_topics = await snapshot_ha_retained_topics() if confirm_wipe else []
            if confirm_wipe:
                await wipe_mesh_identity_data()
                await clear_ha_after_identity_wipe(ha_topics)
            if new_key:
                snapshot = await RadioTransportRepository.bind_public_key(new_key)
            else:
                snapshot = await RadioTransportRepository.clear_identity_gate()
            radio_manager.resume_connection()
            connected = False
            try:
                connected = await _reconnect_and_prepare(broadcast_on_success=True)
            except Exception:
                logger.exception("Reconnect after identity adopt failed")
    except RadioOperationBusyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return RadioIdentityActionResponse(
        status="ok",
        radio_state="connected"
        if connected
        else "rebooting"
        if expected_reboot_reason(radio_manager) is not None
        else "paused",
        bound_public_key=snapshot.bound_public_key,
        connected=bool(connected),
    )


@router.post(
    "/identity/reject",
    response_model=RadioIdentityActionResponse,
    dependencies=[Depends(require("admin"))],
)
async def reject_radio_identity() -> RadioIdentityActionResponse:
    snapshot = await get_transport()
    if snapshot.identity_state not in ("identity_mismatch", "identity_unbound_legacy"):
        raise HTTPException(status_code=409, detail="No radio identity gate is open")
    previous = snapshot.previous_transport
    try:
        async with radio_manager.lifecycle_transition("identity_reject"):
            await RadioTransportRepository.clear_identity_gate()
            restored = _snapshot_from_previous(snapshot, previous)
            if restored is not None:
                await RadioTransportRepository.save(restored)
            else:
                cleared = snapshot.model_copy(deep=True)
                cleared.transport = None
                cleared.identity_state = None
                cleared.previous_transport = None
                await RadioTransportRepository.save(cleared)
            await radio_manager.pause_connection()
            broadcast_health(False, radio_manager.connection_info)
    except RadioOperationBusyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return RadioIdentityActionResponse(
        status="ok",
        radio_state="paused",
        bound_public_key=snapshot.bound_public_key,
        connected=False,
    )


@router.post("/disconnect", dependencies=[Depends(require("admin"))])
async def disconnect_radio() -> dict:
    """Disconnect from the radio and pause automatic reconnect attempts."""
    logger.info("Manual radio disconnect requested")
    await radio_manager.pause_connection()
    broadcast_health(False, radio_manager.connection_info)
    return {
        "status": "ok",
        "message": "Disconnected. Automatic reconnect is paused.",
        "connected": False,
        "paused": True,
    }


@router.post("/reboot", dependencies=[Depends(require("admin"))])
async def reboot_radio() -> dict:
    """Reboot the radio, or reconnect if not currently connected.

    If connected: sends reboot command, connection will temporarily drop and auto-reconnect.
    If not connected: attempts to reconnect (same as /reconnect endpoint).
    """
    if radio_manager.is_connected:
        logger.info("Rebooting radio")
        async with radio_manager.radio_operation("reboot_radio") as mc:
            await mc.commands.reboot()
        return {
            "status": "ok",
            "message": "Reboot command sent. Radio will reconnect automatically.",
        }

    logger.info("Radio not connected, attempting reconnect")
    return await _attempt_reconnect()


@router.post("/reconnect", dependencies=[Depends(require("admin"))])
async def reconnect_radio() -> dict:
    """Attempt to reconnect to the radio.

    This will try to re-establish connection to the radio, with auto-detection
    if no specific port is configured. Useful when the radio has been disconnected
    or power-cycled.
    """
    if rebooting := _rebooting_response():
        return rebooting

    if radio_manager.is_connected:
        if radio_manager.is_setup_complete:
            return {"status": "ok", "message": "Already connected", "connected": True}

        logger.info("Radio connected but setup incomplete, retrying setup")
        try:
            if not await _prepare_connected(broadcast_on_success=True):
                if rebooting := _rebooting_response():
                    return rebooting
                raise HTTPException(status_code=423, detail="Radio connection is paused")
            return {"status": "ok", "message": "Setup completed", "connected": True}
        except HTTPException:
            raise
        except Exception as e:
            logger.exception("Post-connect setup failed")
            raise HTTPException(
                status_code=423,
                detail=f"Radio connected but setup failed: {e}",
            ) from e

    logger.info("Manual reconnect requested")
    return await _attempt_reconnect()
