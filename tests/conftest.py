"""Pytest configuration and shared fixtures."""

import os
import shutil
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

# Isolate the file-backed SQLite DB per xdist worker before app.config/app.database
# import. setdefault is not enough: forked workers inherit the controller env and
# would otherwise share one file while TestClient now always runs lifespan.
_WORKER = os.environ.get("PYTEST_XDIST_WORKER", "main")
_TEST_DB_DIR = Path(tempfile.mkdtemp(prefix=f"meshcore-pytest-{_WORKER}-"))
_TEST_DB_PATH = _TEST_DB_DIR / "meshcore.db"
os.environ["MESHCORE_DATABASE_PATH"] = str(_TEST_DB_PATH)

if sys.platform == "win32":
    # The loop Meshloom is started with on Windows (app/windows_loop.py).
    import asyncio

    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from app.database import Database  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _no_forced_exit_after_a_failed_start():
    """A lifespan failing in-process must not end the test run 15 s later."""
    import app.main

    app.main._arm_failed_start_exit = lambda: None


@pytest.fixture(scope="session", autouse=True)
def cleanup_test_db_dir():
    """Clean up temporary pytest DB directory after the test session."""
    yield
    shutil.rmtree(_TEST_DB_DIR, ignore_errors=True)


# Fully migrated schema, built once per process (so once per xdist worker) by a real
# ``Database(":memory:").connect()`` and then only read: ``bytes`` is immutable and
# ``deserialize`` copies it into each test's own connection. Replaying the 140+
# migrations per test was ~70% of the suite's time. File paths still run the real
# migrations (``tests/test_migrations``, ``tests/test_ip_ban.py``, backup tests).
_TEMPLATE: bytes | None = None


async def _template_snapshot() -> bytes:
    global _TEMPLATE
    if _TEMPLATE is None:
        seed = Database(":memory:")
        await seed.connect()
        try:
            _TEMPLATE = await seed.export_snapshot()
        finally:
            await seed.disconnect()
    return _TEMPLATE


@asynccontextmanager
async def patched_database(path: str = ":memory:"):
    """A connected Database with schema + migrations, wired into every repository."""
    from app.repository import (
        auth,
        channels,
        community_attestations,
        contact_groups,
        contact_telemetry,
        contacts,
        directory,
        email_factor,
        ip_ban,
        messages,
        notification_channels,
        oidc,
        plugins,
        push_subscriptions,
        radio_proxy,
        radio_transport,
        raw_packets,
        remote,
        repeater_pane_cache,
        repeater_telemetry,
        send_keys,
        settings,
        store_repositories,
        telemetry_alert_state,
        user_notification_rules,
        wake_subscriptions,
    )
    from app.repository import fanout as fanout_repo

    notification_channels.invalidate_cache()
    db = Database(path)
    if path == ":memory:":
        await db.connect_from_snapshot(await _template_snapshot())
    else:
        await db.connect()

    submodules = [
        auth,
        contacts,
        channels,
        community_attestations,
        contact_groups,
        directory,
        email_factor,
        ip_ban,
        messages,
        notification_channels,
        oidc,
        plugins,
        radio_proxy,
        radio_transport,
        raw_packets,
        remote,
        settings,
        fanout_repo,
        repeater_telemetry,
        repeater_pane_cache,
        contact_telemetry,
        push_subscriptions,
        telemetry_alert_state,
        user_notification_rules,
        store_repositories,
        send_keys,
        wake_subscriptions,
    ]
    originals = [(mod, mod.db) for mod in submodules]

    for mod in submodules:
        mod.db = db

    # Also patch the db reference used by the packets router for VACUUM
    import app.routers.packets as packets_module

    original_packets_db = packets_module.db
    packets_module.db = db

    try:
        yield db
    finally:
        notification_channels.invalidate_cache()
        for mod, original in originals:
            mod.db = original
        packets_module.db = original_packets_db
        await db.disconnect()


@pytest.fixture
async def test_db():
    """Create an in-memory test database with schema + migrations."""
    async with patched_database() as db:
        yield db


@pytest.fixture
async def community_on(test_db):
    """Community turned on in the database (no join, no connection).

    Meshloom Remote and Links & Files need Community on: tests that
    exercise them with egress allowed use this. It writes the stored opt-in only;
    the Community publisher and Live are not started.
    """
    from app.repository.settings import AppSettingsRepository

    await AppSettingsRepository.update_community(enabled=True)
    return test_db


@pytest.fixture
async def push_owner(test_db):
    """The account row of the default test admin (id 1), which owns push subscriptions.

    A subscription belongs to an account (migration 118) and a push reaches it only while
    that account exists; ``PushSubscriptionRepository.create`` without ``user_id`` gives it
    to the first administrator, this one.
    """
    from app.auth.models import User
    from app.repository.auth import UserRepository

    user = await UserRepository.create("test-admin", "admin")
    assert user.id == 1
    return User(id=1, username="test-admin", role="admin", created_at=0, updated_at=0)


@pytest.fixture(autouse=True)
def _keep_the_plugin_pause_state(monkeypatch):
    """A test running the app's lifespan loads the pause: without a database it fails
    closed, and that must not stay on this worker for the next test."""
    from app.plugins import host
    from app.plugins import pause as pause_module

    monkeypatch.setattr(pause_module, "_state", pause_module.PauseState())
    monkeypatch.setattr(host.plugin_manager, "paused", False)


@pytest.fixture(autouse=True)
async def _reset_hashtag_catalogue():
    """Cancel ingest-triggered catalogue work so tasks do not leak between tests."""
    from app.services.hashtag_catalogue import reset_for_tests

    yield
    await reset_for_tests()


@pytest.fixture(autouse=True)
def _settle_notifications(request, monkeypatch):
    """Each emit waits until the dispatcher's queues are empty, so a test can assert
    on a send right after the producer returns, as before the dispatcher (the jobs
    still go through the real queues and workers). Tests of the dispatcher itself
    opt out with ``@pytest.mark.async_notifications``."""
    if request.node.get_closest_marker("async_notifications"):
        yield
        return
    from app.notifications.dispatcher import Dispatcher

    emit = Dispatcher.emit

    async def emit_and_settle(self, *args, **kwargs):
        queued = await emit(self, *args, **kwargs)
        await self.wait_idle()
        return queued

    monkeypatch.setattr(Dispatcher, "emit", emit_and_settle)
    yield


@pytest.fixture(autouse=True)
def _reset_notification_test_limiters():
    """The notification test routes allow one test per channel every few seconds."""
    from app.notifications.api_support import reset_test_limiters

    reset_test_limiters()
    yield


@pytest.fixture(autouse=True)
def _reset_server_session_roles():
    """The role of the last repeater/room login is process memory: start each test empty."""
    from app.routers.server_control import reset_server_session_roles_for_tests

    reset_server_session_roles_for_tests()
    yield
    reset_server_session_roles_for_tests()


@pytest.fixture(autouse=True)
def _reset_remote_domain_test_limiter():
    """The Remote custom domain test allows one test every few seconds, instance-wide."""
    from app.services.remote import reset_domain_test_limiter

    reset_domain_test_limiter()
    yield


@pytest.fixture(autouse=True)
def _fake_community_attestation(monkeypatch):
    """Links creations and Remote registrations carry a Community attestation.
    Tests never ask Community for one: ``attestation_for`` and
    ``renew_after_rejection`` answer ``FAKE_ATTESTATION`` here
    (``tests/attestation_fakes.py``). The tests of the attestation client put the real
    functions back (``tests/test_community_attestation.py``)."""
    from app.services import community_attestation
    from tests.attestation_fakes import fake_attestation_for, fake_renew_after_rejection

    community_attestation.reset_attestations_for_tests()
    monkeypatch.setattr(community_attestation, "attestation_for", fake_attestation_for)
    monkeypatch.setattr(community_attestation, "renew_after_rejection", fake_renew_after_rejection)
    yield
    community_attestation.reset_attestations_for_tests()


@pytest.fixture(autouse=True)
def _reset_host_guard():
    """The Host guard keeps its mode and the names it observed in memory."""
    from app.middleware import host_guard

    host_guard.reset()
    yield
    host_guard.reset()


@pytest.fixture(autouse=True)
def _quiet_oss_update_fetch(monkeypatch):
    """Lifespan starts the release poll; never hit Community from tests."""
    from app.services.oss_updates import reset_oss_update_cache

    async def _no_network():
        return None

    monkeypatch.setattr("app.services.oss_updates.fetch_meshloom_latest", _no_network)
    reset_oss_update_cache()
    yield
    reset_oss_update_cache()


@pytest.fixture(autouse=True)
def _reset_community_breaker():
    """Every test starts with a closed Community circuit breaker."""
    from app.services.meshloom_community import reset_stats_client_for_tests

    reset_stats_client_for_tests()
    yield
    reset_stats_client_for_tests()


@pytest.fixture(autouse=True)
def _reset_instance_identity_locks():
    """A contended asyncio.Lock binds to its event loop, and each test has its own."""
    from app.services import instance_identity

    instance_identity._locks.clear()
    yield
    instance_identity._locks.clear()


@pytest.fixture(autouse=True)
def _reset_share_client():
    """Every test starts with a closed share breaker, full read buckets, no ban."""
    from app.services.share import reset_share_client_for_tests

    reset_share_client_for_tests()
    yield
    reset_share_client_for_tests()


@pytest.fixture(autouse=True)
async def _stop_community_status_clear():
    """The retained-status clear worker must not outlive the test that started it."""
    from app.services.community_status_clear import stop_status_clear_worker

    yield
    await stop_status_clear_worker()


@pytest.fixture(autouse=True)
def _reset_radio_workarounds():
    """A workaround switched on by one test must not leak into the next one."""
    from app import radio_workarounds
    from app.services.message_filters import invalidate_block_lists

    radio_workarounds.reset()
    invalidate_block_lists()
    yield
    radio_workarounds.reset()
    invalidate_block_lists()


@pytest.fixture(autouse=True)
def _reset_cors_allowed_origins():
    """An origin allowed by one test must not leak into the next one."""
    from app import origin_policy

    origin_policy.reset()
    yield
    origin_policy.reset()


@pytest.fixture(autouse=True)
def _reset_trusted_proxies():
    """A trusted proxy saved by one test must not leak into the next one."""
    from app.middleware import proxy_headers

    proxy_headers.reset()
    yield
    proxy_headers.reset()


@pytest.fixture(autouse=True)
def _reset_ip_bans(monkeypatch):
    """Failures counted and bans known by one test must not leak into the next one.
    The host's own IPv6 prefixes are not read: a test that wants them sets
    ``IF_INET6_PATH`` (and ``IPV6_ROUTE_PATH``) to a file of its own."""
    from app.auth import ip_ban

    monkeypatch.setattr(ip_ban, "IF_INET6_PATH", "/nonexistent/if_inet6")
    monkeypatch.setattr(ip_ban, "IPV6_ROUTE_PATH", "/nonexistent/ipv6_route")
    ip_ban.reset()
    yield
    ip_ban.reset()


@pytest.fixture(autouse=True)
def _reset_trusted_networks():
    """Trusted network rules (and their audit memory) must not leak between tests."""
    from app.auth.providers import trusted_network

    trusted_network.reset()
    yield
    trusted_network.reset()


@pytest.fixture(autouse=True)
def _reset_position_rebind():
    """A SELF_INFO seen by one test must not re-bind in the next one."""
    from app.services.observer_position import reset_position_rebind_for_tests

    reset_position_rebind_for_tests()
    yield
    reset_position_rebind_for_tests()


@pytest.fixture(autouse=True)
def _reset_radio_ingest_gate():
    """Keep the process-wide ingest gate open between tests."""
    from app.radio import radio_manager
    from app.services.radio_ingest_gate import allow_ingest

    allow_ingest()
    radio_manager.connection_desired = True
    yield
    allow_ingest()
    radio_manager.connection_desired = True


@pytest.fixture(autouse=True)
def _reset_expected_reboot():
    """Forget an expected radio reboot (clock fix) recorded by a previous test.

    It lives on the process-wide manager: left set, it turns every later health
    payload into "rebooting" and silences reconnect errors in the same worker.
    """
    from app.radio import radio_manager

    radio_manager.clear_expected_reboot()
    yield
    radio_manager.clear_expected_reboot()


@pytest.fixture(autouse=True)
def _reset_radio_channel_slots():
    """Hand every test an empty channel slot cache.

    The radio holds a handful of channel slots and the manager remembers which
    key sits in which, process-wide. A test that fills slot 0 leaves the next one
    starting at 1, and a test asserting it wrote to slot 0 fails on a number it
    never chose. Which tests share a worker decides whether that happens.
    """
    from app.radio import radio_manager

    def clear() -> None:
        radio_manager._channel_slot_by_key.clear()
        radio_manager._channel_key_by_slot.clear()
        radio_manager._pending_message_channel_key_by_slot.clear()

    clear()
    yield
    clear()


@pytest.fixture(autouse=True)
def _reset_radio_operation_lock():
    """Hand every test an unheld radio lock.

    The lock lives on a process-wide manager and the non-blocking path reads
    `.locked()` before it tries to acquire, so a test that leaves it held makes
    the radio look busy to every test after it in the same xdist worker. What
    that looks like is a watchdog that quietly declines to send and an assertion
    failing somewhere unrelated, on some runs and not others.

    Cleared rather than replaced: the manager builds one on demand, bound to the
    loop that is actually running.
    """
    from app.radio import radio_manager

    radio_manager._operation_lock = None
    yield
    radio_manager._operation_lock = None


@pytest.fixture(autouse=True)
def _no_system_dbus(monkeypatch):
    """No test touches the host's system D-Bus or BlueZ.

    BLE pre-pairing then behaves as on a host without the D-Bus socket
    (environmental fallback). Tests that exercise pairing replace `_open_bus`
    with a fake or a private dbus-daemon.
    """
    from app.services import ble_pairing

    async def _unavailable():
        raise ble_pairing.BlePairingError("ble_pair_dbus_unavailable")

    monkeypatch.setattr(ble_pairing, "_open_bus", _unavailable)
    ble_pairing.reset_for_tests()
    yield
    ble_pairing.reset_for_tests()


@pytest.fixture(autouse=True)
async def _reset_radio_proxy_runtime():
    """Stop the process-wide proxy so TCP sessions and locks do not leak."""
    from app.radio_proxy.manager import radio_proxy_manager

    yield
    try:
        await radio_proxy_manager.stop()
    except Exception:
        pass
    radio_proxy_manager._sessions.clear()
    radio_proxy_manager._pending_acks.clear()
    radio_proxy_manager._last_error = None


@pytest.fixture(autouse=True)
def _reset_auth_state():
    """No first-run preparation and no login delays at the start of each test."""
    from app.auth import first_run, webauthn
    from app.auth.ratelimit import reset_login_limiter
    from app.auth.totp import reset_pending_logins

    first_run.reset_first_run_state()
    reset_login_limiter()
    reset_pending_logins()
    webauthn.reset_state()
    yield
    first_run.reset_first_run_state()
    reset_login_limiter()
    reset_pending_logins()
    webauthn.reset_state()


@pytest.fixture(autouse=True)
def _reset_remote_state():
    """No relay link, access request, listener, CONTROL budget or Remote VAPID subject
    left over."""
    from app.push.vapid import set_cached_remote_vapid_subject
    from app.services.remote import reset_remote_for_tests
    from app.services.remote_relay import reset_control_budget_for_tests

    reset_remote_for_tests()
    reset_control_budget_for_tests()
    set_cached_remote_vapid_subject("")
    yield
    reset_remote_for_tests()
    reset_control_budget_for_tests()
    set_cached_remote_vapid_subject("")


@pytest.fixture(autouse=True)
def _auth_as_admin(request, monkeypatch):
    """Sign every app request in as an admin, so route tests need no login.

    The auth gate itself is tested with ``@pytest.mark.real_auth``
    (``tests/test_auth_*.py``), which keeps the real resolution.
    """
    if request.node.get_closest_marker("real_auth"):
        yield
        return
    from app.auth import middleware
    from app.auth.models import User
    from app.auth.principal import Principal

    user = User(id=1, username="test-admin", role="admin", created_at=0, updated_at=0)

    async def _resolve(scope, headers, via, secure):
        result = middleware._Resolution()
        result.principal = Principal(user=user, via=via, credential="session")
        return result

    monkeypatch.setattr(middleware, "resolve", _resolve)
    yield


@pytest.fixture
def sign_in_as(monkeypatch):
    """Sign app requests in with another role than the default admin.

    ``sign_in_as("kiosk")``; ``scopes`` narrows the role like a token scope.
    """
    from app.auth import middleware
    from app.auth.models import User
    from app.auth.principal import Principal

    def _sign_in(role: str, *, scopes: frozenset[str] = frozenset(), credential="session"):
        user = User(id=2, username=f"test-{role}", role=role, created_at=0, updated_at=0)  # type: ignore[arg-type]

        async def _resolve(scope, headers, via, secure):
            result = middleware._Resolution()
            result.principal = Principal(user=user, via=via, credential=credential, scopes=scopes)
            return result

        monkeypatch.setattr(middleware, "resolve", _resolve)

    return _sign_in


@pytest.fixture
def fast_argon2(monkeypatch):
    """argon2id at libsodium's minimum cost: same code paths, milliseconds per hash."""
    import nacl.pwhash.argon2id as argon2id

    real_str = argon2id.str

    def fast_str(password, opslimit=None, memlimit=None):
        return real_str(password, opslimit=argon2id.OPSLIMIT_MIN, memlimit=argon2id.MEMLIMIT_MIN)

    monkeypatch.setattr(argon2id, "str", fast_str)


@pytest.fixture
def client():
    """Create an httpx AsyncClient for testing the app."""
    from app.main import app

    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


@pytest.fixture
def captured_broadcasts():
    """Capture WebSocket broadcasts for verification."""
    broadcasts = []

    def mock_broadcast(event_type: str, data: dict, **kwargs):
        broadcasts.append({"type": event_type, "data": data})

    return broadcasts, mock_broadcast


@pytest.fixture
def secret_debug_logs(caplog):
    """DEBUG everywhere with the redaction and the ring buffer attached; use
    ``tests.fixtures.log_capture.assert_no_secret_logged`` to check."""
    from tests.fixtures.log_capture import debug_capture

    with debug_capture(caplog):
        yield caplog


@pytest.fixture
async def backup_db(test_db, monkeypatch):
    """``test_db`` also seen by code that reads ``app.database.db`` directly
    (mesh history check, identity wipe), as the backup restore does."""
    import app.database as database_module
    import app.services.radio_identity as radio_identity

    monkeypatch.setattr(database_module, "db", test_db)
    monkeypatch.setattr(radio_identity, "db", test_db)
    yield test_db
