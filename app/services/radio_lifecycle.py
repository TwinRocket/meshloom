import asyncio
import logging
from typing import Literal

from app.notifications.radio_watch import radio_watch

logger = logging.getLogger(__name__)

POST_CONNECT_SETUP_TIMEOUT_SECONDS = 300
POST_CONNECT_SETUP_MAX_ATTEMPTS = 2
DEFAULT_PATH_HASH_MODE = 1  # 2-byte hops
# How long a reboot Meshloom sent itself (the clock fix, a Wi-Fi change) counts as expected: reconnect
# failures stay quiet and reconnect requests are told the radio is rebooting. Past this
# bound a radio that never came back surfaces errors again.
EXPECTED_REBOOT_GRACE_SECONDS = 90

PostConnectSetupOutcome = Literal["done", "reconnect"]
# Reboots Meshloom sends and then waits for (see RadioManager.note_expected_reboot):
# "clock_sync", the one-time clock fix; "wifi_config", a reboot that applies Wi-Fi
# settings stored through the companion CLI (POST /api/radio/wifi/reboot and the
# Wi-Fi routes' reboot option); "scheduled", the daily reboot of
# app/services/radio_scheduled_reboot.py.
ExpectedRebootReason = Literal["clock_sync", "wifi_config", "scheduled"]
EXPECTED_REBOOT_REASONS: tuple[ExpectedRebootReason, ...] = (
    "clock_sync",
    "wifi_config",
    "scheduled",
)

# Log and toast wording per reason ("Radio rebooted <...>").
_REBOOT_PURPOSE: dict[str, str] = {
    "clock_sync": "to reset its clock",
    "wifi_config": "to apply its Wi-Fi settings",
    "scheduled": "for its daily schedule",
}


def expected_reboot_reason(radio_manager) -> ExpectedRebootReason | None:
    """The reason of the reboot the radio is expected to come back from, if any."""
    reason = getattr(radio_manager, "expected_reboot", None)
    for known in EXPECTED_REBOOT_REASONS:
        if reason == known:
            return known
    return None


def reboot_purpose(reason: str | None) -> str:
    """``"to reset its clock"``, ``"to apply its Wi-Fi settings"``..., for logs and messages."""
    return _REBOOT_PURPOSE.get(reason or "", "on Meshloom's request")


def _clean_device_string(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def _decode_fixed_string(raw: bytes, start: int, length: int) -> str | None:
    if len(raw) < start:
        return None
    return _clean_device_string(
        raw[start : start + length].decode("utf-8", "ignore").replace("\0", "")
    )


async def apply_default_path_hash_mode(mc, radio_manager) -> None:
    """Write 2-byte path hashing unless the operator opted back into 1-byte."""
    if not radio_manager.path_hash_mode_supported:
        return
    if radio_manager.path_hash_mode != 0:
        return

    from app.repository import AppSettingsRepository

    if await AppSettingsRepository.get_path_hash_one_byte_opt_in():
        logger.info("Keeping 1-byte path hash mode (operator opt-in)")
        return

    from meshcore import EventType

    result = await mc.commands.set_path_hash_mode(DEFAULT_PATH_HASH_MODE)
    if result is not None and getattr(result, "type", None) == EventType.ERROR:
        logger.warning(
            "Failed to apply default 2-byte path hash mode: %s",
            getattr(result, "payload", None),
        )
        return
    radio_manager.path_hash_mode = DEFAULT_PATH_HASH_MODE
    logger.info("Applied default path hash mode: %d (2-byte)", DEFAULT_PATH_HASH_MODE)


async def run_post_connect_setup(radio_manager) -> PostConnectSetupOutcome:
    """Run shared radio initialization after a transport connection succeeds.

    Returns ``"reconnect"`` when setup stopped because the radio was rebooted
    (its transport is about to drop), ``"done"`` otherwise.
    """
    from app.event_handlers import register_event_handlers
    from app.keystore import export_and_store_private_key
    from app.radio_sync import (
        drain_pending_messages,
        log_radio_clock,
        send_advertisement,
        start_message_polling,
        start_periodic_advert,
        start_periodic_sync,
        start_telemetry_collect,
        sync_and_offload_all,
        sync_radio_time_outcome,
    )

    if not radio_manager.meshcore:
        return "done"

    if radio_manager._setup_lock is None:
        radio_manager._setup_lock = asyncio.Lock()

    async def _setup_body() -> PostConnectSetupOutcome | None:
        if not radio_manager.meshcore:
            return
        radio_manager._setup_in_progress = True
        radio_manager._setup_complete = False
        try:
            # Hold the operation lock for all radio I/O during setup.
            # This prevents user-initiated operations (send message, etc.)
            # from interleaving commands on the serial link.
            await radio_manager._acquire_operation_lock("post_connect_setup", blocking=True)
            try:
                mc = radio_manager.meshcore
                if not mc:
                    return

                from app.services.radio_identity import evaluate_connected_identity
                from app.websocket import broadcast_health

                identity_decision = await evaluate_connected_identity(mc)
                if identity_decision != "continue":
                    logger.warning("Radio identity gate blocked post-connect setup")
                    # Do not call pause_connection() here: it disconnects under
                    # the same non-reentrant operation lock and deadlocks.
                    # prepare_connected_radio() tears the transport down after
                    # this setup body releases the lock.
                    radio_manager.connection_desired = False
                    radio_manager._last_connected = False
                    broadcast_health(False, radio_manager.connection_info)
                    return

                # Register event handlers only after the identity is accepted.
                register_event_handlers(mc)

                # The appstart SELF_INFO went to the identity gate, not to the
                # handlers: decide now whether Community waits for a position,
                # before the radio key makes any Community call possible.
                from app.services.meshloom_community import note_radio_position

                note_radio_position(getattr(mc, "self_info", None))

                await export_and_store_private_key(mc)

                # Sync radio clock with system time. A corrective reboot drops
                # the transport: stop here instead of querying a radio that is
                # restarting, and let prepare_connected_radio() reconnect. Only
                # this call may apply the clock wraparound (once per connection,
                # after a reboot that did not fix the clock).
                await log_radio_clock(mc, "Radio clock at connect")
                if await sync_radio_time_outcome(mc, allow_wraparound=True) == "rebooted":
                    logger.warning("Radio rebooted to reset its clock; reconnecting before setup")
                    return "reconnect"

                # Query path hash mode support (best-effort; older firmware won't report it).
                # If the library's parsed payload is missing path_hash_mode (e.g. stale
                # .pyc on WSL2 Windows mounts), fall back to raw-frame extraction.
                reader = mc._reader
                _original_handle_rx = reader.handle_rx
                _captured_frame: list[bytes] = []

                async def _capture_handle_rx(data: bytearray) -> None:
                    from meshcore.packets import PacketType

                    if len(data) > 0 and data[0] == PacketType.DEVICE_INFO.value:
                        _captured_frame.append(bytes(data))
                    return await _original_handle_rx(data)

                reader.handle_rx = _capture_handle_rx
                radio_manager.device_info_loaded = False
                radio_manager.max_contacts = None
                radio_manager.device_model = None
                radio_manager.firmware_build = None
                radio_manager.firmware_version = None
                radio_manager.firmware_ver_code = None
                # The companion CLI probe cache follows firmware_ver_code; the
                # tag quarantine stays (same connection, late replies possible).
                radio_manager.reset_cli_probe()
                radio_manager.max_channels = 40
                radio_manager.path_hash_mode = 0
                radio_manager.path_hash_mode_supported = False
                try:
                    device_query = await mc.commands.send_device_query()
                    payload = (
                        device_query.payload
                        if device_query is not None and isinstance(device_query.payload, dict)
                        else {}
                    )

                    payload_max_contacts = payload.get("max_contacts")
                    if isinstance(payload_max_contacts, int):
                        radio_manager.max_contacts = max(1, payload_max_contacts)

                    payload_max_channels = payload.get("max_channels")
                    if isinstance(payload_max_channels, int):
                        radio_manager.max_channels = max(1, payload_max_channels)

                    radio_manager.device_model = _clean_device_string(payload.get("model"))
                    radio_manager.firmware_build = _clean_device_string(payload.get("fw_build"))
                    radio_manager.firmware_version = _clean_device_string(payload.get("ver"))

                    fw_ver = payload.get("fw ver")
                    payload_reports_device_info = isinstance(fw_ver, int) and fw_ver >= 3
                    if payload_reports_device_info:
                        radio_manager.device_info_loaded = True
                        radio_manager.firmware_ver_code = fw_ver

                    if "path_hash_mode" in payload and isinstance(payload["path_hash_mode"], int):
                        radio_manager.path_hash_mode = payload["path_hash_mode"]
                        radio_manager.path_hash_mode_supported = True

                    if _captured_frame:
                        # Raw-frame fallback / completion:
                        # byte 1 = fw_ver, byte 2 = max_contacts/2, byte 3 = max_channels,
                        # bytes 8:20 = fw_build, 20:60 = model, 60:80 = ver, byte 81 = path_hash_mode
                        raw = _captured_frame[-1]
                        fw_ver = raw[1] if len(raw) > 1 else 0
                        if fw_ver >= 3:
                            radio_manager.device_info_loaded = True
                            radio_manager.firmware_ver_code = fw_ver
                            if radio_manager.max_contacts is None and len(raw) >= 3:
                                radio_manager.max_contacts = max(1, raw[2] * 2)
                            if len(raw) >= 4 and not isinstance(payload_max_channels, int):
                                radio_manager.max_channels = max(1, raw[3])
                            if radio_manager.firmware_build is None:
                                radio_manager.firmware_build = _decode_fixed_string(raw, 8, 12)
                            if radio_manager.device_model is None:
                                radio_manager.device_model = _decode_fixed_string(raw, 20, 40)
                            if radio_manager.firmware_version is None:
                                radio_manager.firmware_version = _decode_fixed_string(raw, 60, 20)
                        if (
                            not radio_manager.path_hash_mode_supported
                            and fw_ver >= 10
                            and len(raw) >= 82
                        ):
                            radio_manager.path_hash_mode = raw[81]
                            radio_manager.path_hash_mode_supported = True
                            logger.warning(
                                "path_hash_mode=%d extracted from raw frame "
                                "(stale .pyc? try: rm %s)",
                                radio_manager.path_hash_mode,
                                getattr(
                                    __import__("meshcore.reader", fromlist=["reader"]),
                                    "__cached__",
                                    "meshcore __pycache__/reader.*.pyc",
                                ),
                            )
                    if radio_manager.path_hash_mode_supported:
                        logger.info("Path hash mode: %d (supported)", radio_manager.path_hash_mode)
                    else:
                        logger.debug("Firmware does not report path_hash_mode")
                    if radio_manager.device_info_loaded:
                        logger.info(
                            "Radio device info: model=%s build=%s version=%s max_contacts=%s max_channels=%d",
                            radio_manager.device_model or "unknown",
                            radio_manager.firmware_build or "unknown",
                            radio_manager.firmware_version or "unknown",
                            radio_manager.max_contacts
                            if radio_manager.max_contacts is not None
                            else "unknown",
                            radio_manager.max_channels,
                        )
                        await log_radio_clock(mc, "Radio clock after sync")
                    logger.info("Max channel slots: %d", radio_manager.max_channels)
                except Exception as exc:
                    logger.debug("Failed to query device info capabilities: %s", exc)
                finally:
                    reader.handle_rx = _original_handle_rx

                try:
                    await apply_default_path_hash_mode(mc, radio_manager)
                except Exception as exc:
                    logger.warning("Failed to apply default path hash mode: %s", exc)

                from app.radio_proxy.manager import radio_proxy_manager
                from app.radio_proxy.protocol import parse_proxy_instance_id

                remote_proxy_id = parse_proxy_instance_id(radio_manager.device_model)
                if remote_proxy_id and remote_proxy_id == radio_proxy_manager.instance_id:
                    raise RuntimeError(
                        "Refusing to use this process's own radio proxy as the radio transport"
                    )

                # Apply flood scope from settings (best-effort; older firmware may
                # not support the mode-1 unscoped command). Done after the device
                # query so radio_manager.firmware_ver_code is known and the unscoped
                # path can pick the correct firmware command.
                from app.region_scope import normalize_region_scope
                from app.repository import AppSettingsRepository
                from app.services.flood_scope import set_radio_flood_scope

                app_settings = await AppSettingsRepository.get()
                scope = normalize_region_scope(app_settings.flood_scope)
                try:
                    await set_radio_flood_scope(mc, scope, fw_ver=radio_manager.firmware_ver_code)
                    logger.info("Applied flood_scope=%r", scope or "(disabled)")
                except Exception as exc:
                    logger.warning("Failed to apply configured flood scope to radio: %s", exc)

                from app.config import settings as app_settings_config

                # DEV-ONLY debug switch (MESHCORE_SKIP_POST_CONNECT_SYNC); not a user setting.
                if app_settings_config.skip_post_connect_sync:
                    logger.info(
                        "Skipping sync/offload/advert/drain (MESHCORE_SKIP_POST_CONNECT_SYNC)"
                    )
                else:
                    # Sync contacts/channels from radio to DB and clear radio
                    logger.info("Syncing and offloading radio data...")
                    result = await sync_and_offload_all(mc)
                    c = result.get("contacts", {})
                    ch = result.get("channels", {})
                    logger.info(
                        "Sync complete: %d contacts synced, %d channels synced, %d channels cleared",
                        c.get("synced", 0),
                        ch.get("synced", 0),
                        ch.get("cleared", 0),
                    )

                    # Send advertisement to announce our presence (if enabled and not throttled)
                    if await send_advertisement(mc):
                        logger.info("Advertisement sent")
                    else:
                        logger.debug("Advertisement skipped (disabled or throttled)")

                    # Drain any messages that were queued before we connected.
                    # This must happen BEFORE starting auto-fetch, otherwise both
                    # compete on get_msg() with interleaved radio I/O.
                    drained = await drain_pending_messages(mc)
                    if drained > 0:
                        logger.info("Drained %d pending message(s)", drained)
                    radio_manager.clear_pending_message_channel_slots()

                await mc.start_auto_message_fetching()
                logger.info("Auto message fetching started")
            finally:
                radio_manager._release_operation_lock("post_connect_setup")

            if not app_settings_config.skip_post_connect_sync:
                # Start background tasks AFTER releasing the operation lock.
                # These tasks acquire their own locks when they need radio access.
                start_periodic_sync()
                start_periodic_advert()
                start_message_polling()
                start_telemetry_collect()

            radio_manager._setup_complete = True
            # Wi-Fi state and stored credentials (companion CLI), in the background.
            from app.services.radio_wifi import start_post_connect_check

            start_post_connect_check()
            # The appstart of the identity check ran before the SELF_INFO
            # subscription: compare the position Community has now. A radio back
            # after a lost connection registers again even if nothing changed.
            from app.services.observer_position import note_radio_connected

            note_radio_connected(getattr(radio_manager.meshcore, "self_info", None))
        finally:
            radio_manager._setup_in_progress = False

    async with radio_manager._setup_lock:
        outcome = await asyncio.wait_for(_setup_body(), timeout=POST_CONNECT_SETUP_TIMEOUT_SECONDS)

    if outcome == "reconnect":
        return "reconnect"
    logger.info("Post-connect setup complete")
    return "done"


async def prepare_connected_radio(radio_manager, *, broadcast_on_success: bool = True) -> bool:
    """Finish setup for an already-connected radio and optionally broadcast health."""
    from app.websocket import broadcast_error, broadcast_health

    if not radio_manager.connection_desired:
        if radio_manager.is_connected:
            await radio_manager.disconnect()
        return False

    setup_outcome: PostConnectSetupOutcome = "done"
    for attempt in range(1, POST_CONNECT_SETUP_MAX_ATTEMPTS + 1):
        try:
            setup_outcome = await radio_manager.post_connect_setup()
            break
        except TimeoutError as exc:
            if attempt < POST_CONNECT_SETUP_MAX_ATTEMPTS:
                logger.warning(
                    "Post-connect setup timed out after %ds on attempt %d/%d; retrying once",
                    POST_CONNECT_SETUP_TIMEOUT_SECONDS,
                    attempt,
                    POST_CONNECT_SETUP_MAX_ATTEMPTS,
                )
                continue

            logger.error(
                "Post-connect setup timed out after %ds on %d attempts. Initial radio offload "
                "took too long; something is probably wrong.",
                POST_CONNECT_SETUP_TIMEOUT_SECONDS,
                POST_CONNECT_SETUP_MAX_ATTEMPTS,
            )
            broadcast_error(
                "Radio startup appears stuck",
                "Initial radio offload took too long. Reboot the radio and restart the server.",
                code="radio_startup_stuck",
            )
            raise RuntimeError("Post-connect setup timed out") from exc

    if setup_outcome == "reconnect":
        # Setup stopped after a clock reboot: drop the dead transport (even if
        # meshcore already noticed, so its own auto-reconnect stops) and let
        # the connection monitor reconnect once the radio is back.
        logger.info("Radio is rebooting to reset its clock; the monitor will reconnect")
        await radio_manager.disconnect()
        radio_manager._last_connected = False
        # Every tab learns the radio is rebooting (health radio_state "rebooting").
        broadcast_health(False, radio_manager.connection_info)
        return False

    if not radio_manager.connection_desired:
        if radio_manager.is_connected:
            await radio_manager.disconnect()
        return False

    if not (radio_manager.is_connected and radio_manager.is_setup_complete):
        # Setup returned without running: the transport went away while it waited
        # for the setup lock (e.g. a concurrent setup rebooted the radio for its
        # clock and disconnected). Never report that as healthy, and keep the
        # expected reboot so its grace period still applies.
        logger.info("Radio not connected after setup; the monitor will reconnect")
        return False

    radio_manager._last_connected = True
    radio_manager.clear_expected_reboot()
    if broadcast_on_success:
        broadcast_health(True, radio_manager.connection_info)
    return True


async def reconnect_and_prepare_radio(
    radio_manager,
    *,
    broadcast_on_success: bool = True,
) -> bool:
    """Reconnect the transport, then run post-connect setup before reporting healthy."""
    connected = await radio_manager.reconnect(broadcast_on_success=False)
    if not connected:
        return False

    return await prepare_connected_radio(radio_manager, broadcast_on_success=broadcast_on_success)


async def connection_monitor_loop(radio_manager) -> None:
    """Monitor radio health and keep transport/setup state converged."""
    from app.websocket import broadcast_error, broadcast_health

    check_interval_seconds = 5
    unresponsive_threshold = 3
    consecutive_setup_failures = 0

    while True:
        try:
            await asyncio.sleep(check_interval_seconds)

            # Radio offline / online notifications (never raises).
            await radio_watch.observe(radio_manager)

            # A radio that reconnected and is still in setup (a long offload) is
            # back: only a radio still unreachable past the bound is reported.
            expired_reason = radio_manager.expire_expected_reboot()
            if expired_reason is not None and not radio_manager.is_connected:
                purpose = reboot_purpose(expired_reason)
                logger.warning(
                    "Radio has not come back %ds after rebooting %s; "
                    "reconnect failures are reported again",
                    EXPECTED_REBOOT_GRACE_SECONDS,
                    purpose,
                )
                broadcast_error(
                    f"Radio did not come back after rebooting {purpose}",
                    "Check the radio's power and connection.",
                    code="radio_reboot_timeout",
                    params={"reason": expired_reason},
                )
                # One message for this pass: the next pass retries and reports a
                # reconnect failure the usual way.
                continue

            if radio_manager.take_expected_reboot_teardown() and radio_manager.is_connected:
                # Meshloom rebooted the radio outside setup (the clock fix from a
                # periodic sync or a config update, a Wi-Fi change) and the
                # transport survived it, as a serial bridge does. Drop it now and
                # reconnect on the next pass, once the radio has had time to boot,
                # so setup (and the Wi-Fi check) runs again on the new session.
                logger.info(
                    "Radio rebooted %s; reconnecting to run setup again",
                    reboot_purpose(expected_reboot_reason(radio_manager)),
                )
                await radio_manager.disconnect()
                radio_manager._last_connected = False
                broadcast_health(False, radio_manager.connection_info)
                consecutive_setup_failures = 0
                continue

            current_connected = radio_manager.is_connected
            connection_desired = radio_manager.connection_desired

            if radio_manager._last_connected and not current_connected:
                if expected_reboot_reason(radio_manager) is not None:
                    logger.info("Radio transport dropped for its expected reboot")
                else:
                    logger.warning("Radio connection lost, broadcasting status change")
                broadcast_health(False, radio_manager.connection_info)
                radio_manager._last_connected = False
                consecutive_setup_failures = 0

            if not connection_desired:
                if current_connected:
                    logger.info("Radio connection paused by operator; disconnecting transport")
                    await radio_manager.disconnect()
                consecutive_setup_failures = 0
                continue

            if not current_connected:
                if not radio_manager.is_reconnecting and await reconnect_and_prepare_radio(
                    radio_manager,
                    broadcast_on_success=True,
                ):
                    consecutive_setup_failures = 0

            elif not radio_manager._last_connected and current_connected:
                logger.info("Radio connection restored")
                await prepare_connected_radio(radio_manager, broadcast_on_success=True)
                consecutive_setup_failures = 0

            elif (
                current_connected
                and not radio_manager.is_setup_complete
                and not radio_manager.is_setup_in_progress
            ):
                logger.info("Retrying post-connect setup...")
                await prepare_connected_radio(radio_manager, broadcast_on_success=True)
                consecutive_setup_failures = 0

        except asyncio.CancelledError:
            break
        except Exception as e:
            consecutive_setup_failures += 1
            if consecutive_setup_failures == unresponsive_threshold:
                logger.error(
                    "Post-connect setup has failed %d times in a row. "
                    "The radio port appears open but the radio is not "
                    "responding to commands. Common causes: another "
                    "process has the serial port open (check for other "
                    "Meshloom instances, serial monitors, etc.), the "
                    "firmware is in repeater mode (not client), or the "
                    "radio needs a power cycle. Will keep retrying.",
                    consecutive_setup_failures,
                )
            elif consecutive_setup_failures < unresponsive_threshold:
                logger.exception("Error in connection monitor, continuing: %s", e)
