"""The base side of the wake relay against the contract's vectors
(``tests/fixtures/wake_relay_vectors.json``, a copy that is refreshed, never edited), and
the two requests that reach the relay."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import socket
import time
from pathlib import Path
from typing import Any

import pytest
import requests

from app.net.egress_guard import EgressBlocked
from app.push import send, wake
from app.services import instance_identity

VECTORS_PATH = Path(__file__).parent / "fixtures" / "wake_relay_vectors.json"
VECTORS_SHA256 = "22963f99c9975c93ba80f72c090b0979703a2f11e6862626584db57a11a323a2"
VECTORS = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))

ENDPOINT = VECTORS["address"]["make"]["endpoint"]
VAPID = VECTORS["vapid"]
VAPID_PRIVATE = (
    base64.urlsafe_b64encode(bytes.fromhex(VAPID["key"]["scalar_hex"])).rstrip(b"=").decode()
)


def _claims(token: str) -> dict[str, Any]:
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def _response(status: int, body: str = "", headers: dict[str, str] | None = None):
    response = requests.Response()
    response.status_code = status
    response._content = body.encode()
    response.headers.update(headers or {})
    return response


def test_copy_is_the_contract_file():
    assert hashlib.sha256(VECTORS_PATH.read_bytes()).hexdigest() == VECTORS_SHA256


def test_constants_follow_the_contract():
    credential = VECTORS["credential"]
    assert (VECTORS["host"], VECTORS["origin"]) == (send.WAKE_HOST, send.WAKE_ORIGIN)
    assert credential["audience"] == instance_identity.WAKE_AUDIENCE
    assert credential["max_lifetime_s"] >= instance_identity.WAKE_TOKEN_LIFETIME
    assert VAPID["audience"] == send.WAKE_ORIGIN
    assert VAPID["subject"] == send.WAKE_VAPID_SUBJECT
    assert {code: status for code, (status, _) in wake.WAKE_ERRORS.items()} == VECTORS["base_codes"]


@pytest.mark.parametrize("case", VECTORS["base_errors"], ids=lambda case: case["id"])
def test_the_form_of_an_error(case):
    detail = case["body"]["detail"]
    error = wake.WakeError(detail["code"], retry_after=detail["params"].get("retry_after"))
    assert error.status_code == case["status"]
    assert error.detail == detail | {"message": wake.WAKE_ERRORS[detail["code"]][1]}
    assert (error.headers or {}).get("Retry-After") == case["retry_after"]


def test_the_address_form():
    assert send.WAKE_ENDPOINT_RE.fullmatch(ENDPOINT)
    prefix = VECTORS["address"]["endpoint_prefix"]
    for case in VECTORS["address"]["cases"]:
        # The base checks the form only: whether the relay made the address is its business.
        accepted = send.WAKE_ENDPOINT_RE.fullmatch(prefix + case["address"]) is not None
        assert accepted == (case["expect"] != "wake_request_invalid"), case["id"]
    for other in ("http" + ENDPOINT[5:], ENDPOINT + "\n", ENDPOINT + "?a=1", ENDPOINT + "/confirm"):
        assert not send.WAKE_ENDPOINT_RE.fullmatch(other)


@pytest.mark.parametrize("case", VECTORS["wake_answers"], ids=lambda case: case["id"])
def test_what_the_base_does_with_an_answer(case):
    headers = {"Content-Type": case["content_type"]} if case["content_type"] else {}
    answer = send.wake_answer(_response(case["status"], case["body"], headers))
    verdict = "done" if answer.accepted else "delete" if answer.gone else "keep"
    assert verdict == case["base"]


@pytest.mark.parametrize(
    ("header", "seconds"),
    [
        ("120", 120),
        ("", None),
        ("-5", None),
        ("1.5", None),
        ("Wed, 21 Oct 2026 07:28:00 GMT", None),
    ],
)
def test_retry_after_is_read_as_whole_seconds(header, seconds):
    assert send.wake_answer(_response(429, "{}", {"Retry-After": header})).retry_after == seconds


@pytest.mark.parametrize("body", ["[]", "null", '"wake_gone"', '{"code": 1}', "[" * 4000, "\xff"])
def test_an_odd_body_never_deletes(body):
    assert not send.wake_answer(_response(410, body)).gone


@pytest.mark.asyncio
async def test_the_credential_the_base_mints(test_db):
    vk = VAPID["key"]["public_key"]
    token = await instance_identity.mint_wake_jwt(vk)
    claims = _claims(token)
    expected = json.loads(VECTORS["credential"]["cases"][0]["payload_json"])
    assert set(claims) == set(expected)  # no other claim: no slug, no account, no radio key
    assert claims["aud"] == VECTORS["credential"]["audience"]
    assert claims["exp"] - claims["iat"] == 300
    assert claims["vk"] == vk
    assert re.fullmatch(VECTORS["credential"]["vk_pattern"], claims["vk"])
    assert re.fullmatch(VECTORS["credential"]["jti_pattern"], claims["jti"])
    assert re.fullmatch(r"[0-9A-F]{64}", claims["publicKey"])
    again = _claims(await instance_identity.mint_wake_jwt(vk))
    assert again["publicKey"] == claims["publicKey"] and again["jti"] != claims["jti"]


class Relay:
    """What leaves for the relay, at the level of ``requests``."""

    def __init__(self, answer: requests.Response) -> None:
        self.answer = answer
        self.requests: list[tuple[str, str, dict[str, Any]]] = []

    def request(self, session, method, url, **kwargs):
        assert session.headers["User-Agent"].startswith("Meshloom/")
        self.requests.append((method.upper(), url, kwargs))
        return self.answer


@pytest.fixture
def relay(monkeypatch):
    fake = Relay(_response(201))
    monkeypatch.setattr(
        requests.Session,
        "request",
        lambda self, method, url, **kw: fake.request(self, method, url, **kw),
    )
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *a, **k: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", port))
        ],
    )
    return fake


@pytest.mark.asyncio
async def test_a_wake_is_a_signed_post_without_a_body(relay):
    answer = await send.send_wake(ENDPOINT, VAPID_PRIVATE)
    assert answer.accepted
    ((method, url, kwargs),) = relay.requests
    assert (method, url) == ("POST", ENDPOINT)
    assert not kwargs.get("data") and not kwargs.get("json")
    headers = {name.lower(): value for name, value in kwargs["headers"].items()}
    assert headers["ttl"] == "0"
    assert not {"content-encoding", "crypto-key", "encryption", "topic"} & set(headers)
    match = re.fullmatch(r"vapid t=([^,]+), ?k=(\S+)", headers["authorization"])
    assert match is not None
    assert match[2] == VAPID["key"]["public_key"]
    claims = _claims(match[1])
    assert set(claims) == {"aud", "exp", "sub"}
    assert (claims["aud"], claims["sub"]) == (VAPID["audience"], VAPID["subject"])
    assert 0 < claims["exp"] - time.time() <= VAPID["max_ahead_s"]


@pytest.mark.asyncio
async def test_a_refusal_is_an_answer_not_an_exception(relay):
    relay.answer = _response(410, '{"detail": "x", "code": "wake_gone", "server_time": 1}')
    assert (await send.send_wake(ENDPOINT, VAPID_PRIVATE)).gone


@pytest.mark.asyncio
async def test_forgetting_an_address(relay):
    relay.answer = _response(204)
    assert (await send.delete_wake_address(ENDPOINT)).status == 204
    ((method, url, kwargs),) = relay.requests
    assert (method, url) == ("DELETE", ENDPOINT)
    assert kwargs["allow_redirects"] is False
    assert not kwargs.get("data") and not kwargs.get("json") and not kwargs.get("headers")


@pytest.mark.asyncio
async def test_no_request_leaves_for_another_address(relay):
    for call in (lambda url: send.send_wake(url, VAPID_PRIVATE), send.delete_wake_address):
        with pytest.raises(ValueError):
            await call("https://push.example.test/v1/w/" + "A" * 43)
    assert relay.requests == []


@pytest.mark.asyncio
async def test_a_relay_name_that_points_to_the_lan_is_refused(relay, monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *a, **k: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port))
        ],
    )
    with pytest.raises(EgressBlocked):
        await send.send_wake(ENDPOINT, VAPID_PRIVATE)
    assert relay.requests == []
