"""Restore of a full backup: the identity decision table, inspect, and the job.

``decide_identity_restore`` is the single source of truth for what a restore
may do with the radio identity (import the backup key, wipe the history
recorded under another key, bind the backup key). Inspect, the synchronous
check before a job starts and the job itself (right before the import) all
call it, so a confirmation asked in the UI always matches what runs.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Literal

from app.auth import audit
from app.models import (
    BackupCounts,
    BackupEnvelope,
    BackupExport,
    BackupExportV2,
    BackupIdentityRelation,
    BackupIdentityRequires,
    BackupInspectResult,
    BackupIntegrationSummary,
    BackupPushSummary,
    BackupRestoreItem,
    BackupRestoreJob,
    BackupRestoreRequest,
    BackupRestoreStep,
    BackupRestoreStepName,
    BackupRestoreSteps,
    BackupRestoreStepStatus,
    BackupRestoreV2Result,
    BackupV1Document,
    RadioTransportSnapshot,
)
from app.radio import RadioOperationBusyError, RadioOperationError
from app.services.backup import (
    BackupError,
    open_backup_document,
    preview_push_owners,
    push_restore_applies,
)

logger = logging.getLogger(__name__)

GATE_MISMATCH = "identity_mismatch"
GATE_UNBOUND_LEGACY = "identity_unbound_legacy"


@dataclass(frozen=True)
class IdentityDecision:
    """What a restore does with the identity (one decision table: every combination is pinned in tests/test_backup_identity_decision.py).

    ``deferred``: the live key is unknown (radio not connected); nothing is
    imported or bound now, the radio steps are skipped.
    """

    relation: BackupIdentityRelation
    import_key: bool = False
    wipe: bool = False
    wipe_optional: bool = False
    bind: bool = False
    deferred: bool = False
    requires_replace_live: bool = False
    requires_wipe: bool = False
    refusal: str | None = None

    @property
    def requires(self) -> BackupIdentityRequires:
        return BackupIdentityRequires(
            replace_live_identity=self.requires_replace_live, wipe_history=self.requires_wipe
        )


def _norm(key: str | None) -> str | None:
    return key.strip().lower() if isinstance(key, str) and key.strip() else None


def decide_identity_restore(
    *,
    gate: str | None,
    bound: str | None,
    live: str | None,
    backup: str | None,
    has_history: bool,
) -> IdentityDecision:
    """Pure. ``backup`` is the backup's public key when it carries a private key."""
    gate = gate if gate in (GATE_MISMATCH, GATE_UNBOUND_LEGACY) else None
    bound, live, backup = _norm(bound), _norm(live), _norm(backup)
    if backup is None:
        return IdentityDecision(relation="no_identity")

    def replace_live(*, wipe: bool, relation: BackupIdentityRelation = "replaces_live"):
        return IdentityDecision(
            relation=relation,
            import_key=True,
            wipe=wipe,
            bind=True,
            requires_replace_live=True,
            requires_wipe=wipe,
        )

    if gate == GATE_MISMATCH:
        if live is None:
            return IdentityDecision(relation="needs_radio", refusal="backup_identity_needs_radio")
        if bound == backup:
            if live == backup:  # nothing to import, just close the gate
                return IdentityDecision(relation="same", bind=True)
            # Row 8: radio L plugged into a Meshloom bound to P; history is P's.
            return replace_live(wipe=False, relation="restores_bound")
        if live == backup:
            # Row 9: the live radio already is P; the history belongs to B.
            return IdentityDecision(
                relation="replaces_history", wipe=True, bind=True, requires_wipe=True
            )
        # Row 10: three different keys.
        return IdentityDecision(relation="conflict", refusal="backup_identity_conflict")

    if gate == GATE_UNBOUND_LEGACY:
        if live is None:
            return IdentityDecision(relation="needs_radio", refusal="backup_identity_needs_radio")
        if live == backup:
            # Row 11: legacy history, the live radio is P: bind, keep it.
            return IdentityDecision(relation="same", bind=True)
        # Row 12: the history has no bound owner; kept and attributed to P
        # unless the user asks for a wipe.
        return replace(replace_live(wipe=False), wipe_optional=True)

    # No gate.
    if live is None:
        if bound == backup:
            return IdentityDecision(relation="same", deferred=True)  # row 2
        if bound is None:
            # Rows 3-4: never bind P before a radio shows it holds P.
            return IdentityDecision(relation="new_database", deferred=True)
        # Row 7: neither the history owner nor the radio can be checked.
        return IdentityDecision(relation="needs_radio", refusal="backup_identity_needs_radio")

    if live == backup:
        if bound in (None, backup):
            return IdentityDecision(relation="same", bind=bound is None)  # row 1
        # The radio already is P but the history belongs to B (gate not open yet).
        return IdentityDecision(
            relation="replaces_history", wipe=True, bind=True, requires_wipe=True
        )
    if bound == live:
        # Rows 5-6: a reflashed radio auto-bound; history (if any) is L's.
        return replace_live(wipe=has_history)
    if bound is None:
        # No bound owner: any history is kept unless the user asks for a wipe.
        return replace(replace_live(wipe=False), wipe_optional=has_history)
    if bound == backup:
        return replace_live(wipe=False, relation="restores_bound")
    return IdentityDecision(relation="conflict", refusal="backup_identity_conflict")


def check_identity_confirmations(
    decision: IdentityDecision,
    *,
    live: str | None,
    replace_live_identity: bool,
    wipe_history: bool,
    expected_live_public_key: str | None,
) -> None:
    """Raise the 409 the POST answers when a confirmation is missing."""
    if decision.refusal is not None:
        raise BackupError(
            decision.refusal,
            status=409,
            message=(
                "Connect the radio, then restore"
                if decision.refusal == "backup_identity_needs_radio"
                else "The bound key, the live key and the backup key all differ"
            ),
        )
    if decision.requires_replace_live and (
        not replace_live_identity or _norm(expected_live_public_key) != _norm(live)
    ):
        raise BackupError(
            "backup_identity_replaces_live",
            status=409,
            message="The restore replaces the identity of the connected radio",
            params={"live_public_key": live},
        )
    if decision.requires_wipe and not wipe_history:
        raise BackupError(
            "backup_identity_wipe_required",
            status=409,
            message="The history recorded under another key must be erased",
        )


# -- Inputs ------------------------------------------------------------------


@dataclass
class IdentityInputs:
    gate: str | None
    bound: str | None
    live: str | None
    live_name: str | None
    has_history: bool
    transport: RadioTransportSnapshot
    setup_complete: bool


async def read_live_identity() -> tuple[str | None, str | None]:
    """(public key, name) of the connected radio once setup completed, else (None, None)."""
    from app.services.radio_identity import read_radio_public_key
    from app.services.radio_runtime import radio_runtime

    manager = radio_runtime.manager
    if not manager.is_connected or not manager.is_setup_complete:
        return None, None
    try:
        async with radio_runtime.radio_operation("backup_identity_read", blocking=False) as mc:
            return await read_radio_public_key(mc)
    except RadioOperationError:
        # Busy (a restore or a send): the cached SELF_INFO of this connection.
        mc = manager.meshcore
        info = getattr(mc, "self_info", None) if mc is not None else None
        if isinstance(info, dict) and isinstance(info.get("public_key"), str):
            name = info.get("name")
            return _norm(info["public_key"]), name if isinstance(name, str) else None
        return None, None


async def gather_identity_inputs() -> IdentityInputs:
    from app.services import radio_transport
    from app.services.radio_runtime import radio_runtime

    snapshot = await radio_transport.get_transport()
    gate = snapshot.identity_state if snapshot.identity_state else None
    if gate in (GATE_MISMATCH, GATE_UNBOUND_LEGACY):
        live, live_name = _norm(snapshot.mismatch_new_public_key), snapshot.mismatch_new_name
    else:
        live, live_name = await read_live_identity()
    return IdentityInputs(
        gate=gate,
        bound=_norm(snapshot.bound_public_key),
        live=live,
        live_name=live_name,
        has_history=await radio_transport.database_has_mesh_history(),
        transport=snapshot,
        setup_complete=radio_runtime.manager.is_setup_complete,
    )


def backup_public_key(doc: BackupV1Document | BackupExportV2) -> str | None:
    """The backup's key when it carries a private key (else it has no identity)."""
    if isinstance(doc, BackupExportV2) and doc.identity and doc.identity.private_key:
        return doc.identity.public_key
    return None


def decide_for(doc: BackupV1Document | BackupExportV2, inputs: IdentityInputs) -> IdentityDecision:
    return decide_identity_restore(
        gate=inputs.gate,
        bound=inputs.bound,
        live=inputs.live,
        backup=backup_public_key(doc),
        has_history=inputs.has_history,
    )


# -- Inspect -----------------------------------------------------------------


def _endpoint_host(endpoint: str) -> str:
    """The host a push endpoint points to (what the user can judge), else the
    start of the string when it is not a URL."""
    from urllib.parse import urlsplit

    try:
        host = urlsplit(endpoint).hostname
    except ValueError:
        host = None
    return host or endpoint[:64]


def _pin_text(pin: int | None) -> str:
    return "" if not pin else f"{pin:06d}"


async def _live_wifi_ssid() -> tuple[bool, str | None]:
    """(read, ssid) from the connected radio; (False, None) when unreadable."""
    from app.services.companion_cli import CliError, companion_cli_session, wifi_ssid

    try:
        async with companion_cli_session("backup_inspect_wifi", blocking=False) as cli:
            capabilities = await cli.capabilities()
            if not capabilities.supported or not capabilities.wifi:
                return False, None
            return True, await wifi_ssid(cli)
    except (CliError, RadioOperationError):
        return False, None


async def _channels_kept_after_restore(opened) -> bool:
    """The keep mode the channels step will run under (it needs the Meshloom step)."""
    from app.repository import AppSettingsRepository

    settings = getattr(opened, "settings", None)
    if settings is not None and "keep_channels_on_radio" in settings.model_fields_set:
        return bool(settings.keep_channels_on_radio)
    return bool((await AppSettingsRepository.get()).keep_channels_on_radio)


async def inspect_backup(
    doc: BackupV1Document | BackupExportV2 | BackupEnvelope, passphrase: str | None
) -> BackupInspectResult:
    """What a restore of this file would do, without writing anything."""
    encrypted = isinstance(doc, BackupEnvelope)
    opened = await open_backup_document(doc, passphrase)
    inputs = await gather_identity_inputs()
    decision = decide_for(opened, inputs)

    result = BackupInspectResult(
        format=opened.format,
        encrypted=encrypted,
        exported_at=opened.exported_at,
        counts=BackupCounts(
            contacts=len(opened.contacts),
            channels=len(opened.channels),
            groups=len(opened.groups),
        ),
        identity_relation=decision.relation,
        identity_requires=decision.requires,
        identity_allows_wipe=decision.wipe_optional,
        identity_refusal=decision.refusal,
        live_radio_public_key=inputs.live,
        live_radio_name=inputs.live_name,
    )
    result.secret_store_unavailable = await secret_store_blocks_restore(opened)
    result.channels_kept_on_radio = await _channels_kept_after_restore(opened)
    if not isinstance(opened, BackupExportV2):
        return result

    extra = opened.meshloom_extra
    result.meshloom_version = opened.meshloom_version
    result.warnings = list(opened.warnings)
    result.public_key = opened.identity.public_key if opened.identity else None
    result.has_private_key = backup_public_key(opened) is not None
    result.private_key_status = opened.identity.private_key_status if opened.identity else None
    result.has_radio_settings = opened.radio is not None
    result.radio_name = opened.radio.name if opened.radio else None
    result.has_wifi = opened.wifi is not None
    result.has_wifi_credentials = opened.wifi is not None and opened.wifi.has_credentials
    result.wifi_open_network = result.has_wifi_credentials and bool(
        opened.wifi and opened.wifi.open_network
    )
    from app.services.backup_sections import summarize_sections

    result.sections = summarize_sections(opened.sections)
    if extra is not None:
        result.counts.fanout_configs = len(extra.fanout_configs)
        result.counts.push_subscriptions = len(extra.push_subscriptions)
        from app.fanout.manager import is_reserved_fanout_id

        result.bot_names = [cfg.name or cfg.id for cfg in extra.fanout_configs if cfg.type == "bot"]
        result.integrations = [
            BackupIntegrationSummary(name=cfg.name or cfg.id, type=cfg.type, enabled=cfg.enabled)
            for cfg in extra.fanout_configs
            if cfg.type != "bot" and not is_reserved_fanout_id(cfg.id)
        ]
        if extra.radio_proxy is not None:
            result.radio_proxy_enabled = extra.radio_proxy.enabled
        if extra.push_subscriptions and await push_restore_applies(extra):
            # The file chooses where message notifications go: show it.
            owners = await preview_push_owners(extra, opened.sections)
            result.push_targets = [
                BackupPushSummary(label=sub.label, host=_endpoint_host(sub.endpoint), owner=owner)
                for sub, owner in zip(extra.push_subscriptions, owners, strict=True)
            ]

    transport = inputs.transport
    if (
        transport.transport == "ble"
        and opened.radio is not None
        and opened.radio.ble_pin is not None
        and _pin_text(opened.radio.ble_pin) != (transport.ble_pin or "")
    ):
        result.ble_pin_differs_on_ble = True
    if transport.transport == "tcp" and opened.wifi is not None:
        # Turning Wi-Fi off, or storing another network, then rebooting would
        # drop Meshloom's own link.
        result.wifi_off_on_tcp = opened.wifi.enabled is False
        if opened.wifi.has_credentials:
            read, live_ssid = await _live_wifi_ssid()
            # Unreadable counts as different.
            result.wifi_ssid_differs_on_tcp = not read or live_ssid != opened.wifi.ssid
    return result


# -- The restore job -------------------------------------------------------------

STEP_ORDER: tuple[BackupRestoreStepName, ...] = (
    "identity",
    "meshloom",
    "radio_settings",
    "channels",
    "contacts",
    "wifi",
)
RADIO_STEPS: tuple[BackupRestoreStepName, ...] = ("radio_settings", "channels", "contacts", "wifi")
MAX_KEPT_JOBS = 5
RERUN_HINT = (
    "Run the restore again once the radio is back: steps already done are not repeated "
    "in a way that changes anything."
)

_jobs: OrderedDict[str, BackupRestoreJob] = OrderedDict()
_running_job_id: str | None = None


def get_restore_job(job_id: str) -> BackupRestoreJob | None:
    return _jobs.get(job_id)


def get_latest_restore_job() -> BackupRestoreJob | None:
    return next(reversed(_jobs.values()), None) if _jobs else None


def restore_job_running() -> bool:
    return _running_job_id is not None


def _set_running(job_id: str | None) -> None:
    """Mark a job as running (or none), and let the Wi-Fi prompt follow: it is
    held while a restore runs and re-evaluated once it ends."""
    global _running_job_id
    _running_job_id = job_id
    try:
        from app.services.radio_wifi import reevaluate_prompt

        reevaluate_prompt()
    except Exception:
        logger.exception("Could not re-evaluate the Wi-Fi prompt")


def _register(job: BackupRestoreJob) -> None:
    _jobs[job.job_id] = job
    while len(_jobs) > MAX_KEPT_JOBS:
        _jobs.popitem(last=False)


@dataclass
class RestoreOptions:
    steps: BackupRestoreSteps
    replace_live_identity: bool = False
    wipe_history: bool = False
    expected_live_public_key: str | None = None
    # Who asked: the job writes the ``backup.restored`` audit row when it ends.
    actor: audit.AuditActor = audit.SYSTEM_ACTOR


class _Run:
    """One restore run. Holds the decrypted document only in this object,
    which lives as long as the job coroutine; the job model never sees it."""

    def __init__(
        self,
        job: BackupRestoreJob,
        doc: BackupV1Document | BackupExportV2,
        options: RestoreOptions,
    ) -> None:
        self.job = job
        self.doc = doc
        self.options = options
        self.result = BackupRestoreV2Result()
        self.stop = False  # nothing else is safe (identity step failed)
        self.radio_skip_code: str | None = None

    def step(self, name: BackupRestoreStepName) -> BackupRestoreStep:
        return next(step for step in self.job.steps if step.step == name)

    def set(
        self,
        name: BackupRestoreStepName,
        status: BackupRestoreStepStatus,
        code: str | None = None,
        detail: str | None = None,
    ) -> None:
        step = self.step(name)
        step.status = status
        step.code = code
        step.detail = detail

    def skip_radio_steps(self, code: str, detail: str | None = None) -> None:
        for name in RADIO_STEPS:
            if self.step(name).status == "pending":
                self.set(name, "skipped", code, detail)


def _settle_identity(run: _Run, inputs: IdentityInputs) -> IdentityDecision | None:
    """Decide and check; record the outcomes that need no write and return None.

    Returns the decision only when an import, a wipe or a bind is needed.
    """
    options = run.options
    decision = decide_for(run.doc, inputs)
    try:
        check_identity_confirmations(
            decision,
            live=inputs.live,
            replace_live_identity=options.replace_live_identity,
            wipe_history=options.wipe_history,
            expected_live_public_key=options.expected_live_public_key,
        )
    except BackupError as exc:
        run.set("identity", "failed", exc.code, exc.message)
        run.stop = True
        return None
    if decision.deferred:
        run.set(
            "identity",
            "skipped",
            "radio_not_connected",
            "Connect the radio: Meshloom asks what to do with its identity; "
            "choose Restore from a backup.",
        )
        run.radio_skip_code = "radio_not_connected"
        return None
    if not (decision.import_key or decision.wipe or decision.bind):
        run.set("identity", "done", "already_this_identity")
        return None
    return decision


async def _identity_step(run: _Run) -> None:
    from app.services.radio_runtime import radio_runtime

    doc, options = run.doc, run.options
    backup_key = backup_public_key(doc)
    if isinstance(doc, BackupV1Document):
        run.set("identity", "skipped", "v1_backup")
        run.radio_skip_code = "v1_backup"
        return
    if backup_key is None or not options.steps.identity:
        run.set("identity", "skipped", "no_identity" if backup_key is None else "step_off")
        snapshot = await _transport_snapshot()
        if snapshot.identity_state in (GATE_MISMATCH, GATE_UNBOUND_LEGACY):
            run.radio_skip_code = "identity_gate_open"
        return

    manager = radio_runtime.manager
    run.set("identity", "running")
    # Decided first outside the lifecycle transition: entering it closes ingest,
    # and only the post-connect setup opens it again. The common outcomes (same
    # radio, radio not connected, a refusal) must leave the running session alone.
    if _settle_identity(run, await gather_identity_inputs()) is None:
        return

    gate_was_open = False
    try:
        async with manager.lifecycle_transition("backup_identity_restore"):
            setup_ran = False
            try:
                # Re-decided with fresh inputs: adverts may have filled the history
                # (row 5 becoming row 6) since the first decision.
                inputs = await gather_identity_inputs()
                gate_was_open = inputs.gate is not None
                decision = _settle_identity(run, inputs)
                if decision is not None:
                    setup_ran = await _execute_identity(run, decision, backup_key, inputs)
            finally:
                if not setup_ran and not gate_was_open:
                    await _restore_session()
    except RadioOperationBusyError:
        run.set("identity", "failed", "radio_busy")
        run.stop = True
    finally:
        if run.stop and gate_was_open:
            # Never let connect/setup loop against the open gate.
            await manager.pause_connection()


async def _restore_session() -> None:
    """Reopen the ingest the lifecycle transition closed, when nothing ran setup.

    Same session, same identity: ingest opens again for it. Otherwise the
    post-connect setup decides (it opens the identity gate on another key).
    """
    from app.services.radio_ingest_gate import allow_ingest
    from app.services.radio_runtime import radio_runtime

    manager = radio_runtime.manager
    if not manager.connection_desired or not manager.is_connected:
        return  # the connection monitor reconnects and runs setup
    try:
        if manager.is_setup_complete:
            snapshot = await _transport_snapshot()
            live, _name = await read_live_identity()
            bound = _norm(snapshot.bound_public_key)
            if not snapshot.identity_state and bound is not None and live == bound:
                allow_ingest()
                return
        await radio_runtime.prepare_connected(broadcast_on_success=True)
    except Exception:
        logger.exception("Setup after a stopped identity restore failed")


async def _transport_snapshot() -> RadioTransportSnapshot:
    from app.services import radio_transport

    return await radio_transport.get_transport()


async def _execute_identity(
    run: _Run, decision: IdentityDecision, backup_key: str, inputs: IdentityInputs
) -> bool:
    """Inside the lifecycle transition: reconnect, check, import, wipe, bind, setup.

    Returns True once the bind ran and the post-connect setup was started.
    """
    from app import keystore
    from app.repository.radio_transport import RadioTransportRepository
    from app.services.backup_radio import import_private_key_raw
    from app.services.radio_identity import (
        clear_ha_after_identity_wipe,
        read_radio_public_key,
        snapshot_ha_retained_topics,
        wipe_mesh_identity_data,
    )
    from app.services.radio_runtime import radio_runtime

    manager = radio_runtime.manager
    doc = run.doc
    assert isinstance(doc, BackupExportV2) and doc.identity and doc.identity.private_key

    def fail(code: str) -> bool:
        run.set("identity", "failed", code)
        run.stop = True
        return False

    # a. Transport only (works while the identity gate is open).
    manager.resume_connection()
    if not await manager.reconnect(broadcast_on_success=False):
        return fail("radio_not_connected")

    # b. Re-read the live key on every path: the decision may rest on a gate
    # snapshot written before this reconnect. Then import first and verify: a
    # refused import must not cost the history.
    key = bytes.fromhex(doc.identity.private_key.get_secret_value())
    try:
        async with radio_runtime.radio_operation("backup_identity_verify") as mc:
            live, _name = await read_radio_public_key(mc)
            if live != backup_key and (not decision.import_key or live != inputs.live):
                return fail("live_identity_changed")
            if decision.import_key and live != backup_key:
                outcome = await import_private_key_raw(mc, key)
                if outcome != "ok":
                    return fail(
                        {
                            "disabled": "private_key_import_disabled",
                            "rejected": "private_key_import_rejected",
                        }.get(outcome, "private_key_import_unverified")
                    )
                live, _name = await read_radio_public_key(mc)
                if live != backup_key:
                    return fail("private_key_import_unverified")
                await keystore.export_and_store_private_key(mc)
    except RadioOperationError:
        return fail("radio_not_connected")
    finally:
        key = b""
    if decision.import_key:
        run.result.identity_restored = True

    # c. Wipe the history recorded under another key, when the table says so.
    if decision.wipe or (decision.wipe_optional and run.options.wipe_history):
        topics = await snapshot_ha_retained_topics()
        await wipe_mesh_identity_data()
        await clear_ha_after_identity_wipe(topics)

    # d. Bind (closes the gate), e. normal setup.
    await RadioTransportRepository.bind_public_key(backup_key)
    run.set("identity", "done", "restored" if decision.import_key else "bound")
    try:
        connected = await radio_runtime.prepare_connected(broadcast_on_success=True)
    except Exception:
        logger.exception("Setup after the identity restore failed")
        connected = False
    if not connected:
        run.radio_skip_code = "radio_not_connected"
    return True


async def _meshloom_step(run: _Run) -> None:
    from app.services.backup import restore_json, restore_meshloom_extra, restore_push_owners
    from app.services.backup_sections import restore_sections

    if not run.options.steps.meshloom:
        run.set("meshloom", "skipped", "step_off")
        return
    run.set("meshloom", "running")
    doc = run.doc
    result = await restore_json(
        BackupRestoreRequest(
            confirm=True,
            contacts=doc.contacts,
            channels=doc.channels,
            settings=doc.settings,  # the instance: keeps model_fields_set
            groups=doc.groups,
            push_defaults=doc.push_defaults,
            push_conversation_overrides=doc.push_conversation_overrides,
            vapid_subject=doc.vapid_subject,
        ),
        run_hooks=False,  # once for the whole job, in _run_restore
    )
    run.result.contacts_upserted = result.contacts_upserted
    run.result.channels_upserted = result.channels_upserted
    run.result.groups_upserted = result.groups_upserted
    run.result.settings_updated = result.settings_updated
    run.result.warnings.extend(result.warnings)
    if isinstance(doc, BackupExportV2) and doc.meshloom_extra is not None:
        has_opt_in = (
            doc.settings is not None
            and "push_allow_private_endpoints" in doc.settings.model_fields_set
        )
        run.result.warnings.extend(
            await restore_meshloom_extra(doc.meshloom_extra, settings_have_push_opt_in=has_opt_in)
        )
    if isinstance(doc, BackupExportV2) and doc.sections:
        run.result.warnings.extend(await restore_sections(doc.sections))
    if isinstance(doc, BackupExportV2) and doc.meshloom_extra is not None:
        # After the accounts section: the owners are matched by username.
        await restore_push_owners(doc.meshloom_extra)
    run.set("meshloom", "done")


async def _radio_steps(run: _Run) -> None:
    from app.repository import AppSettingsRepository
    from app.services.backup_radio import (
        push_channels_to_radio,
        push_contacts_to_radio,
        write_radio_node_settings,
    )
    from app.services.companion_cli import (
        CliError,
        companion_cli_session,
        set_wifi_enabled,
        wifi_enabled,
    )
    from app.services.radio_runtime import radio_runtime
    from app.services.radio_wifi import refresh_after_restore, store_restored_credentials

    doc, steps = run.doc, run.options.steps
    if run.radio_skip_code is not None:
        run.skip_radio_steps(
            run.radio_skip_code,
            RERUN_HINT if run.radio_skip_code == "radio_not_connected" else None,
        )
        return
    assert isinstance(doc, BackupExportV2)
    manager = radio_runtime.manager
    if not manager.is_connected or not manager.is_setup_complete:
        run.skip_radio_steps("radio_not_connected", RERUN_HINT)
        return

    try:
        async with companion_cli_session("backup_restore") as cli:
            mc = manager.meshcore
            try:
                capabilities = await cli.capabilities()
            except CliError:
                capabilities = None
            cli_ok = capabilities is not None and capabilities.supported

            # 3. Radio settings, then one clock sync.
            if doc.radio is None:
                run.set("radio_settings", "skipped", "not_in_backup")
            elif not steps.radio_settings:
                run.set("radio_settings", "skipped", "step_off")
            else:
                run.set("radio_settings", "running")
                app_settings = await AppSettingsRepository.get()
                outcome = await write_radio_node_settings(
                    mc,
                    cli if cli_ok else None,
                    doc.radio,
                    write_ble_pin=steps.ble_pin,
                    flood_scope=app_settings.flood_scope,
                )
                run.step("radio_settings").items = outcome.items
                run.result.warnings.extend(outcome.warnings)
                await _maybe_save_ble_pin(outcome, doc)
                failed = any(item.status == "failed" for item in outcome.items)
                run.set("radio_settings", "failed" if failed else "done")
                run.step("radio_settings").items = outcome.items
                from app.radio_sync import sync_radio_time_outcome

                if await sync_radio_time_outcome(mc) == "rebooted":
                    run.skip_radio_steps("radio_rebooting", RERUN_HINT)
                    return

            # 4. Channels (from the DB: needs the meshloom step).
            if not steps.meshloom:
                run.set("channels", "skipped", "meshloom_step_off")
            elif not steps.channels:
                run.set("channels", "skipped", "step_off")
            elif not manager.device_info_loaded:
                run.set("channels", "skipped", "device_info_unknown")
            else:
                run.set("channels", "running")
                written, warnings = await push_channels_to_radio(mc)
                run.result.channels_on_radio = written
                run.result.warnings.extend(warnings)
                run.set("channels", "done")

            # 5. Contacts (favourites first, within the radio's limit).
            if not steps.meshloom:
                run.set("contacts", "skipped", "meshloom_step_off")
            elif not steps.contacts:
                run.set("contacts", "skipped", "step_off")
            else:
                run.set("contacts", "running")
                pushed = await push_contacts_to_radio(mc)
                run.result.contacts_on_radio = pushed.written
                run.result.warnings.extend(pushed.warnings)
                if pushed.unreadable:
                    run.set("contacts", "failed", "radio_contacts_unreadable")
                else:
                    if pushed.table_full:
                        run.step("contacts").items = [
                            BackupRestoreItem(
                                name=f"table_full:{pushed.table_full}",
                                status="failed",
                                code="contacts_table_full",
                            )
                        ]
                    run.set("contacts", "done")

            # 6. Wi-Fi credentials, stored in the radio (never in Meshloom).
            if doc.wifi is None:
                run.set("wifi", "skipped", "not_in_backup")
            elif not steps.wifi:
                run.set("wifi", "skipped", "step_off")
            elif not cli_ok or capabilities is None or not capabilities.wifi:
                run.set("wifi", "unsupported", "wifi_unsupported")
            else:
                run.set("wifi", "running")
                wifi = doc.wifi
                items: list[BackupRestoreItem] = []
                # The raw "password stored" reading for the Wi-Fi panel's state
                # (None: no credentials stored by this step).
                stored_raw: bool | None = None
                wifi_reboot = False
                try:
                    if wifi.ssid is not None and wifi.password is not None:
                        # The Wi-Fi panel's bookkeeping comes along: its "store
                        # in progress" marker around the store, then the
                        # open-network record.
                        wifi_reboot = await store_restored_credentials(
                            cli, wifi.ssid, wifi.password, open_network=wifi.open_network
                        )
                        # An open network reads as "nothing stored"; the record
                        # written by the store makes the panel say "stored".
                        stored_raw = not wifi.open_network
                        # Stored and verified: they apply at the next reboot, even
                        # if the on/off flag below cannot be written. The Wi-Fi
                        # panel's rule decides whether that reboot is needed (not
                        # when nothing changes, nor for the flasher case).
                        run.result.reboot_required = run.result.reboot_required or wifi_reboot
                        items.append(BackupRestoreItem(name="wifi_credentials", status="done"))
                except CliError as exc:
                    run.set("wifi", "failed", exc.code)
                else:
                    if wifi.enabled is not None:
                        try:
                            if await wifi_enabled(cli) != wifi.enabled:
                                await set_wifi_enabled(cli, wifi.enabled)
                                run.result.reboot_required = True
                                wifi_reboot = True
                        except CliError as exc:
                            items.append(
                                BackupRestoreItem(
                                    name="wifi_enabled", status="failed", code=exc.code
                                )
                            )
                        else:
                            items.append(BackupRestoreItem(name="wifi_enabled", status="done"))
                    run.step("wifi").items = items
                    failed = any(item.status == "failed" for item in items)
                    run.set("wifi", "failed" if failed else "done")
                    # Same session: the Wi-Fi panel and its indicator show the
                    # restored values (the prompt stays held until the job ends).
                    await refresh_after_restore(
                        cli, credentials_stored=stored_raw, reboot_pending=wifi_reboot
                    )
    except (CliError, RadioOperationError):
        for name in RADIO_STEPS:
            if run.step(name).status == "running":
                run.set(name, "failed", "radio_not_connected", RERUN_HINT)
        run.skip_radio_steps("radio_not_connected", RERUN_HINT)


async def _maybe_save_ble_pin(outcome, doc: BackupExportV2) -> None:
    """After a PIN the user chose to restore was accepted on a BLE link, save it
    as the transport PIN so the next BLE connect pairs."""
    from app.repository.radio_transport import RadioTransportRepository

    if doc.radio is None or doc.radio.ble_pin is None:
        return
    if not any(item.name == "ble_pin" and item.status == "done" for item in outcome.items):
        return
    snapshot = await _transport_snapshot()
    if snapshot.transport != "ble":
        return
    snapshot.ble_pin = "" if doc.radio.ble_pin == 0 else f"{doc.radio.ble_pin:06d}"
    await RadioTransportRepository.save(snapshot)


def _restore_wrote(run: _Run) -> bool:
    """The job changed the identity or reached the Meshloom data: the restore
    hooks run (a refused or radio-only job writes nothing they care about)."""
    return run.step("identity").status == "done" or run.step("meshloom").status not in (
        "pending",
        "skipped",
    )


async def _run_restore(run: _Run) -> None:
    # The final state is published last, once the result, the restore hooks and
    # the Wi-Fi prompt are settled: a poller that sees it sees a finished job.
    state: Literal["done", "failed"] = "failed"
    try:
        await _identity_step(run)
        if run.stop:
            for name in STEP_ORDER[1:]:
                if run.step(name).status == "pending":
                    run.set(name, "skipped", "identity_failed")
            return
        await _meshloom_step(run)
        await _radio_steps(run)
        state = "done"
    except Exception:
        logger.exception("Backup restore failed")
        for step in run.job.steps:
            if step.status in ("pending", "running"):
                step.status = "failed"
                step.code = "internal_error"
    finally:
        run.result.steps = [step.model_copy() for step in run.job.steps]
        run.result.warnings = list(dict.fromkeys(run.result.warnings))
        run.job.result = run.result
        if _restore_wrote(run):
            from app.services.backup_sections import run_on_restore_hooks

            await run_on_restore_hooks("json")
        run.job.finished_at = int(time.time())
        doc_format = getattr(run.doc, "format", None)
        run.doc = None  # type: ignore[assignment]  # drop the secrets now
        _set_running(None)
        run.job.state = state
        await audit.record(
            "backup.restored",
            "success" if state == "done" else "failure",
            actor=run.options.actor,
            target=f"restore_job:{run.job.job_id}",
            details={
                "format": doc_format,
                "steps": {step.step: step.status for step in run.job.steps},
            },
        )


def _fanout_needs_key(doc: BackupExportV2) -> bool:
    """A fanout config of the file holds a value at a secret key
    (``secret_fields.FANOUT_SECRET_KEYS``): ``seal_config`` encrypts it."""
    from app.fanout.manager import is_reserved_fanout_id
    from app.secret_fields import secret_keys

    if doc.meshloom_extra is None:
        return False
    for entry in doc.meshloom_extra.fanout_configs:
        if is_reserved_fanout_id(entry.id):
            continue
        for key in secret_keys(entry.type):
            if entry.config.get(key) not in (None, "", {}, []):
                return True
    return False


def _has_secret(secrets: Mapping[str, Any]) -> bool:
    return any(isinstance(v, str) and v for v in secrets.values())


async def _destinations_need_key(doc: BackupExport) -> bool:
    """The file's (or the flat v1 request's) 4.18.x ``notification_destinations``, merged with the current ones the
    way the restore writes them, give a ``legacy:*`` channel a secret: ``sync_destinations``
    encrypts it (and swallows the failure, so the channel would silently go missing)."""
    from app.migrations import _113_notification_channels as import_113
    from app.notifications.legacy_sync import LEGACY_IDS
    from app.repository import AppSettingsRepository
    from app.secret_fields import SecretRequiredError
    from app.services.backup import _restorable_destinations
    from app.telemetry_alerts import merge_notification_destinations

    settings = doc.settings
    if settings is None or "notification_destinations" not in settings.model_fields_set:
        return False
    restored = await _restorable_destinations(settings.notification_destinations, [])
    current = (await AppSettingsRepository.get()).notification_destinations
    try:
        merged = merge_notification_destinations(current, restored)
    except SecretRequiredError:
        merged = restored
    built = import_113.build_channels(merged.model_dump(by_alias=True), int(time.time()))
    return any(c["id"] in LEGACY_IDS and _has_secret(c["secrets"]) for c in built)


async def _notification_channels_need_key(doc: BackupExportV2) -> bool:
    """A channel of the ``notifications`` section matches a row whose stored secret the
    restore keeps: ``encode_secrets`` encrypts it again. The file itself never carries a
    channel secret; a kept value the current key cannot open is dropped, not encrypted."""
    from pydantic import ValidationError

    from app.database import db
    from app.repository.notification_channels import decode_secrets
    from app.services.backup_notifications import BackupNotificationsData

    section = (doc.sections or {}).get("notifications")
    if section is None:
        return False
    try:
        data = BackupNotificationsData.model_validate(section.data)
    except ValidationError:
        return False  # the section fails on its own, before any write
    ids = sorted({c.id for c in data.channels if not c.id.startswith(("legacy:", "builtin:"))})
    if not ids:
        return False
    async with db.readonly() as conn:
        async with conn.execute(
            "SELECT id, secrets FROM notification_channels"
            f" WHERE id IN ({', '.join('?' for _ in ids)})",  # noqa: S608
            ids,
        ) as cursor:
            rows = await cursor.fetchall()
    return any(_has_secret(decode_secrets(row["secrets"], row["id"])[0]) for row in rows)


async def restore_needs_secret_store(
    doc: BackupV1Document | BackupExportV2, options: RestoreOptions
) -> bool:
    """The Meshloom step would encrypt a secret (``secret_store.encrypt``):

    - a fanout config of the file with a value at a secret key;
    - 4.18.x notification destinations that give a ``legacy:*`` channel a secret
      (v1 and v2 files);
    - a ``notifications`` section channel that keeps the secret of the matching row.

    Conservative on purpose: a ``True`` that the job would not have needed only refuses
    a restore that can run once ``secrets.key`` is usable."""
    if not options.steps.meshloom:
        return False
    if isinstance(doc, BackupExportV2) and _fanout_needs_key(doc):
        return True
    if await _destinations_need_key(doc):
        return True
    return isinstance(doc, BackupExportV2) and await _notification_channels_need_key(doc)


async def check_secret_store(
    doc: BackupV1Document | BackupExportV2, options: RestoreOptions
) -> None:
    """Refuse the whole restore, before anything is written, when it would have to
    encrypt a secret and ``secrets.key`` cannot be read or created.

    Without this check the fanout or notification channel write would raise
    ``SecretStoreUnavailable`` in the middle of the Meshloom step (or the legacy channel
    mirror would swallow it), after the identity, contacts, channels and settings were
    already applied."""
    from app import secret_store

    if await restore_needs_secret_store(doc, options) and not secret_store.available():
        raise _secret_store_refusal()


def _secret_store_refusal() -> BackupError:
    return BackupError(
        "backup_secret_store_unavailable",
        status=503,
        message=(
            "Nothing was restored: the backup holds integration or notification secrets and the "
            "secrets key file cannot be read or created"
        ),
    )


async def check_v1_secret_store(request: BackupExport) -> None:
    """The same refusal for the flat v1 merge (``POST /backup/restore`` without
    ``backup``), before any write.

    A v1 body can only carry a secret in its 4.18.x ``notification_destinations``
    (SMTP password, webhook HMAC secret, ntfy topic...): the settings write mirrors them
    into the ``legacy:*`` channels, which encrypts them. Without a usable key that mirror
    swallowed the failure, so the channels silently went missing."""
    from app import secret_store

    if await _destinations_need_key(request) and not secret_store.available():
        raise _secret_store_refusal()


async def secret_store_blocks_restore(doc: BackupV1Document | BackupExportV2) -> bool:
    """For the inspection: a restore of this file with the default steps would be refused
    with ``backup_secret_store_unavailable``. Reads only: it uses the
    read-only ``secret_store.probe_available()``, which never creates ``secrets.key``
    nor changes its mode; the restore keeps its own ``available()`` check."""
    from app import secret_store

    options = RestoreOptions(steps=BackupRestoreSteps())
    return await restore_needs_secret_store(doc, options) and not secret_store.probe_available()


async def start_restore_backup_v2(
    doc: BackupV1Document | BackupExportV2, options: RestoreOptions
) -> str:
    """Check what can be checked before writing anything, then start the job.

    Refusals (another restore running, an unusable secrets key when the file
    holds secrets, a missing identity confirmation) are raised here,
    synchronously, before any write.
    """
    from app.background_tasks import spawn

    if _running_job_id is not None:
        raise BackupError(
            "backup_restore_running", status=409, message="A restore is already running"
        )
    job = BackupRestoreJob(
        job_id=uuid.uuid4().hex,
        started_at=int(time.time()),
        steps=[BackupRestoreStep(step=name) for name in STEP_ORDER],
    )
    # Reserved before the first await: a second POST (double click, two tabs)
    # must see it while the identity check below reads the radio.
    _set_running(job.job_id)
    try:
        await check_secret_store(doc, options)
        if options.steps.identity and backup_public_key(doc) is not None:
            inputs = await gather_identity_inputs()
            check_identity_confirmations(
                decide_for(doc, inputs),
                live=inputs.live,
                replace_live_identity=options.replace_live_identity,
                wipe_history=options.wipe_history,
                expected_live_public_key=options.expected_live_public_key,
            )
    except BaseException:
        _set_running(None)
        raise
    _register(job)
    spawn(_run_restore(_Run(job, doc, options)), name=f"backup_restore_{job.job_id[:8]}")
    return job.job_id
