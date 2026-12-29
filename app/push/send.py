"""Thin wrapper around pywebpush for sending push notifications.

Isolates the pywebpush dependency and runs the synchronous send in the
bounded notification pool (``app/notifications/executor.py``), not the event
loop's default one, so a slow push service never starves other threads.

Every send goes through the egress guard first (``app/net/egress_guard.py``),
then connects only to the addresses it validated: the urllib3 connections
below never resolve the endpoint's host again (no DNS rebinding between the
check and the send). TLS still verifies the certificate against the host name.
The session ignores proxy variables (a proxy would resolve the host itself)
and follows no redirect.

Two kinds of request leave from here: the encrypted Web Push of a browser (``send_push``),
and the wake of a paired phone (``send_wake``, ``delete_wake_address``): no body, one fixed
host, a neutral VAPID ``sub``. Rules of the wakes: ``app/push/wake.py``.
"""

import ipaddress
import json
import logging
import re
import socket
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar, cast

import requests
import urllib3.connection
import urllib3.connectionpool
from pywebpush import WebPushException, webpush
from requests.adapters import HTTPAdapter
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import ConnectTimeout as RequestsConnectTimeout
from urllib3.exceptions import ConnectTimeoutError, NewConnectionError

from app.net.egress_guard import HostAllowlist, ResolvedDestination, validate_destination
from app.notifications.executor import run_blocking
from app.version_info import get_app_build_info

logger = logging.getLogger(__name__)

T = TypeVar("T")

DEFAULT_TIMEOUT = object()
DEFAULT_PUSH_CONNECT_TIMEOUT_SECONDS = 3
IPV4_FALLBACK_CONNECT_TIMEOUT_SECONDS = 10
DEFAULT_PUSH_READ_TIMEOUT_SECONDS = 10

# The push service no longer knows the subscription (RFC 8030, 7.3: 404; the browser push
# services also answer 410): delete it.
SUBSCRIPTION_GONE_STATUSES = frozenset({404, 410})
# The request was refused, not the subscription: bad VAPID credentials (RFC 8292, 2 and 4.2;
# Mozilla answers 401, Apple 403), often a wrong contact address or server clock, or a firewall
# or reverse proxy. It can hit every device at once and end with a setting, so it never deletes
# a subscription.
REQUEST_REFUSED_STATUSES = frozenset({401, 403})

# The wake relay: constants of the contract, never a setting.
WAKE_HOST = "wake.meshloom.link"
WAKE_ORIGIN = f"https://{WAKE_HOST}"
WAKE_ENDPOINT_RE = re.compile(re.escape(f"{WAKE_ORIGIN}/v1/w/") + r"[A-Za-z0-9_-]{43}")
# The same for every instance: neither its Remote address nor its contact goes to the relay.
WAKE_VAPID_SUBJECT = "https://meshloom.app"
# An error body of the relay is a few hundred bytes: anything longer is not one.
_WAKE_ERROR_MAX_BYTES = 4096


def push_error_status(exc: WebPushException) -> int:
    """HTTP status of the push service's answer, 0 without one.

    Compare the response with None: a ``requests.Response`` is falsy for any 4xx or 5xx.
    """
    response = exc.response
    return response.status_code if response is not None else 0


def _create_pinned_connection(
    addresses: Sequence[str],
    port: int,
    timeout: float | None | object = DEFAULT_TIMEOUT,
    source_address: tuple[str, int] | None = None,
    socket_options=None,
) -> socket.socket:
    """Connect to the first reachable address of a fixed list, never resolving."""
    err: OSError | None = None
    for address in addresses:
        ip = ipaddress.ip_address(address)
        family = socket.AF_INET if ip.version == 4 else socket.AF_INET6
        sock = None
        try:
            sock = socket.socket(family, socket.SOCK_STREAM)
            if socket_options:
                for opt in socket_options:
                    sock.setsockopt(*opt)
            if timeout is not DEFAULT_TIMEOUT:
                sock.settimeout(cast(float | None, timeout))
            if source_address:
                sock.bind(source_address)
            sock.connect((address, port))
            return sock
        except OSError as exc:
            err = exc
            if sock is not None:
                sock.close()

    if err is not None:
        raise err
    raise OSError("no validated address to connect to")


def _pinned_new_conn(conn: Any) -> socket.socket:
    try:
        return _create_pinned_connection(
            conn.pinned_addresses,
            conn.port,
            conn.timeout,
            source_address=conn.source_address,
            socket_options=conn.socket_options,
        )
    except TimeoutError as exc:
        raise ConnectTimeoutError(
            conn,
            f"Connection to {conn.host} timed out. (connect timeout={conn.timeout})",
        ) from exc
    except OSError as exc:
        raise NewConnectionError(conn, f"Failed to establish a new connection: {exc}") from exc


class PinnedHTTPConnection(urllib3.connection.HTTPConnection):
    """urllib3 HTTP connection to validated addresses only."""

    pinned_addresses: tuple[str, ...] = ()

    def _new_conn(self) -> socket.socket:
        return _pinned_new_conn(self)


class PinnedHTTPSConnection(urllib3.connection.HTTPSConnection):
    """urllib3 HTTPS connection to validated addresses only (SNI and cert: the host name)."""

    pinned_addresses: tuple[str, ...] = ()

    def _new_conn(self) -> socket.socket:
        return _pinned_new_conn(self)


class PinnedHTTPAdapter(HTTPAdapter):
    """requests adapter whose connections reach only ``addresses``."""

    def __init__(self, addresses: Sequence[str]) -> None:
        pinned = {"pinned_addresses": tuple(addresses)}
        http_conn = type("PinnedHTTPConnection", (PinnedHTTPConnection,), pinned)
        https_conn = type("PinnedHTTPSConnection", (PinnedHTTPSConnection,), pinned)
        self._pool_classes = {
            "http": type(
                "PinnedHTTPConnectionPool",
                (urllib3.connectionpool.HTTPConnectionPool,),
                {"ConnectionCls": http_conn},
            ),
            "https": type(
                "PinnedHTTPSConnectionPool",
                (urllib3.connectionpool.HTTPSConnectionPool,),
                {"ConnectionCls": https_conn},
            ),
        }
        self.pinned_addresses = tuple(addresses)
        super().__init__()

    def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):
        super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)
        self.poolmanager.pool_classes_by_scheme = {
            **self.poolmanager.pool_classes_by_scheme,
            **self._pool_classes,
        }


def _build_pinned_session(addresses: Sequence[str]) -> requests.Session:
    session = requests.Session()
    session.trust_env = False
    session.max_redirects = 0
    adapter = PinnedHTTPAdapter(addresses)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def _send_push_with_session(
    *,
    subscription_info: dict,
    payload: str,
    vapid_private_key: str,
    vapid_claims: dict,
    session: requests.Session,
    connect_timeout_seconds: int,
) -> int:
    response = webpush(
        subscription_info=subscription_info,
        data=payload,
        vapid_private_key=vapid_private_key,
        # pywebpush mutates this dict (adds aud/exp); copy so retries stay clean.
        vapid_claims=dict(vapid_claims),
        content_encoding="aes128gcm",
        timeout=cast(Any, (connect_timeout_seconds, DEFAULT_PUSH_READ_TIMEOUT_SECONDS)),
        requests_session=session,
    )
    return response.status_code  # type: ignore[union-attr]


def _with_ipv4_fallback(dest: ResolvedDestination, send: Callable[[requests.Session, int], T]) -> T:
    """Run ``send(session, connect timeout)`` on every validated address, then again on the
    IPv4 ones after a connect failure."""
    addresses = [str(ip) for ip in dest.ips]
    session = _build_pinned_session(addresses)
    try:
        return send(session, DEFAULT_PUSH_CONNECT_TIMEOUT_SECONDS)
    except (RequestsConnectTimeout, RequestsConnectionError) as exc:
        ipv4 = [a for a in addresses if ipaddress.ip_address(a).version == 4]
        if not ipv4:
            raise
        logger.info(
            "Push delivery retrying via IPv4 after initial network failure: %s",
            type(exc).__name__,
        )
    finally:
        session.close()

    session = _build_pinned_session(ipv4)
    try:
        return send(session, IPV4_FALLBACK_CONNECT_TIMEOUT_SECONDS)
    finally:
        session.close()


async def send_push(
    subscription_info: dict,
    payload: str,
    vapid_private_key: str,
    vapid_claims: dict,
    *,
    allow_private_network: bool = False,
) -> int:
    """Send an encrypted push notification.

    Args:
        subscription_info: {"endpoint": ..., "keys": {"p256dh": ..., "auth": ...}}
        payload: JSON string to encrypt and send
        vapid_private_key: base64url-encoded raw EC private key scalar
        vapid_claims: {"sub": "mailto:..."} or {"sub": "https://..."}
        allow_private_network: the ``push_allow_private_endpoints`` setting

    Returns:
        HTTP status code from the push service.

    Raises:
        EgressBlocked: the guard refused the endpoint; nothing was sent.
        WebPushException: on push service error (the caller deletes the
            subscription on ``SUBSCRIPTION_GONE_STATUSES``).
    """
    dest = await validate_destination(
        str(subscription_info.get("endpoint") or ""),
        allow_private_network=allow_private_network,
    )
    # The notification pool, not the loop's default one: a slow notification
    # service must never starve the radio or the database backups.
    return await run_blocking(
        _with_ipv4_fallback,
        dest,
        lambda session, connect_timeout: _send_push_with_session(
            subscription_info=subscription_info,
            payload=payload,
            vapid_private_key=vapid_private_key,
            vapid_claims=vapid_claims,
            session=session,
            connect_timeout_seconds=connect_timeout,
        ),
    )


@dataclass(frozen=True)
class WakeAnswer:
    """What the wake relay answered. ``code`` is the ``code`` member of a JSON object body,
    None for anything else; ``retry_after`` is a ``Retry-After`` in whole seconds."""

    status: int
    code: str | None = None
    retry_after: int | None = None

    @property
    def accepted(self) -> bool:
        return self.status == 201

    @property
    def gone(self) -> bool:
        """The only two answers that delete a subscription. Never the status alone: a
        firewall in front of the relay answers a bare 403 to everyone."""
        return (self.status, self.code) in {(403, "wake_key_mismatch"), (410, "wake_gone")}


def wake_answer(response: requests.Response) -> WakeAnswer:
    content = response.content or b""
    code: str | None = None
    if len(content) <= _WAKE_ERROR_MAX_BYTES:
        try:
            body = json.loads(content)
        except (ValueError, RecursionError):
            body = None
        value = body.get("code") if isinstance(body, dict) else None
        code = value if isinstance(value, str) else None
    retry = response.headers.get("Retry-After", "")
    whole = retry.isascii() and retry.isdigit() and len(retry) <= 9
    return WakeAnswer(response.status_code, code, int(retry) if whole else None)


async def _wake_destination(endpoint: str) -> ResolvedDestination:
    if not WAKE_ENDPOINT_RE.fullmatch(endpoint):
        raise ValueError("not a wake address")
    return await validate_destination(
        endpoint, schemes=frozenset({"https"}), allowed_hosts=HostAllowlist.of(WAKE_HOST)
    )


def _name_ourselves(session: requests.Session) -> None:
    """``Meshloom/<version>``, as for Remote and Links: a firewall may refuse script clients."""
    session.headers["User-Agent"] = f"Meshloom/{get_app_build_info().version}"


async def send_wake(endpoint: str, vapid_private_key: str) -> WakeAnswer:
    """Wake the phone behind ``endpoint``: a signed ``POST`` without a body.

    Raises ``EgressBlocked`` when the guard refused (nothing was sent) and a ``requests``
    exception without an answer. Called by ``app/push/wake.py`` only, which checks first that
    anything may leave.
    """
    dest = await _wake_destination(endpoint)

    def send(session: requests.Session, connect_timeout: int) -> WakeAnswer:
        _name_ourselves(session)
        try:
            response = webpush(
                subscription_info={"endpoint": endpoint},
                data=None,
                vapid_private_key=vapid_private_key,
                vapid_claims={"sub": WAKE_VAPID_SUBJECT},
                timeout=cast(Any, (connect_timeout, DEFAULT_PUSH_READ_TIMEOUT_SECONDS)),
                requests_session=session,
            )
        except WebPushException as exc:
            if exc.response is None:
                raise
            response = exc.response
        return wake_answer(cast(requests.Response, response))

    return await run_blocking(_with_ipv4_fallback, dest, send)


async def delete_wake_address(endpoint: str) -> WakeAnswer:
    """Tell the relay to forget ``endpoint`` (same rules and exceptions as ``send_wake``)."""
    dest = await _wake_destination(endpoint)

    def send(session: requests.Session, connect_timeout: int) -> WakeAnswer:
        _name_ourselves(session)
        return wake_answer(
            session.delete(
                endpoint,
                timeout=(connect_timeout, DEFAULT_PUSH_READ_TIMEOUT_SECONDS),
                allow_redirects=False,
            )
        )

    return await run_blocking(_with_ipv4_fallback, dest, send)
