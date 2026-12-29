"""What a paired device asks its Meshloom: a proof of identity before it shows its token, the
current addresses, its own revocation; and a database failure that is not a refusal."""

import base64
import hashlib
import hmac
import re
import secrets
from pathlib import Path

import pytest

from app.auth import pairing, ratelimit
from app.auth.providers import token as token_provider
from app.repository import AppSettingsRepository
from app.repository.auth import (
    ApiTokenRepository,
    AuthAuditRepository,
    AuthSettingsRepository,
    UserRepository,
)
from app.services.backup_sections import prepare_sqlite_snapshot
from tests.auth_helpers import create_user, make_client
from tests.test_auth_pairing import _code, _pair, _pairing
from tests.test_auth_tokens import _upgrade, bearer

pytestmark = [pytest.mark.real_auth, pytest.mark.usefixtures("test_db", "fast_argon2")]

CONTRACT = Path(__file__).resolve().parents[1] / "docs" / "dev" / "device-pairing.md"
LAN = "http://192.168.1.10:8000"


@pytest.fixture(autouse=True)
def _fresh_limits():
    ratelimit.reset_login_limiter()
    yield
    ratelimit.reset_login_limiter()


async def _paired(scopes=("read", "send")) -> dict:
    _, body = await _pairing(list(scopes))
    response = await _pair(body["code"])
    assert response.status_code == 201, response.text
    return response.json()


def _challenge() -> str:
    return secrets.token_urlsafe(32)


async def _prove(token_id: str, challenge: str, client=("192.168.1.50", 41000)):
    async with make_client(client=client) as device:
        return await device.post(
            "/api/auth/pair/proof", json={"token_id": token_id, "challenge": challenge}
        )


def _checks(answer: dict, token: str, token_id: str, challenge: str) -> bool:
    """What a device computes, written from the contract alone."""
    key = hashlib.sha256(token.encode()).digest()
    message = f"meshloom/base-proof/v1\n{token_id}\n{challenge}\n{answer['nonce']}".encode()
    digest = hmac.new(key, message, hashlib.sha256).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return hmac.compare_digest(expected, answer["proof"])


# ---------------------------------------------------------------- identity


async def test_the_instance_proves_itself_to_its_device_only():
    device = await _paired()
    challenge = _challenge()
    response = await _prove(device["token_id"], challenge)
    assert response.status_code == 200, response.text
    answer = response.json()
    assert _checks(answer, device["token"], device["token_id"], challenge)
    assert not _checks(answer, device["token"], device["token_id"], _challenge())
    assert not _checks(answer, token_provider.fresh_token(), device["token_id"], challenge)
    assert device["token"] not in response.text
    # The same question never gets the same answer: a recorded one is worth nothing.
    assert (await _prove(device["token_id"], challenge)).json() != answer


async def test_an_unknown_id_gets_an_answer_of_the_same_form():
    device = await _paired()
    owner = await UserRepository.get(device["user"]["id"])
    by_hand, secret = await token_provider.issue_token(owner, "script", ["read"])
    challenge = _challenge()
    known = await _prove(device["token_id"], challenge)
    for token_id in ("0" * 32, by_hand.id):
        unknown = await _prove(token_id, challenge)
        assert unknown.status_code == known.status_code
        assert [(k, len(v)) for k, v in unknown.json().items()] == [
            (k, len(v)) for k, v in known.json().items()
        ]
        assert not _checks(unknown.json(), secret, token_id, challenge)


async def test_a_revoked_device_still_learns_it_from_its_own_instance():
    device = await _paired()
    await token_provider.revoke_token(device["token_id"])
    challenge = _challenge()
    answer = (await _prove(device["token_id"], challenge)).json()
    assert _checks(answer, device["token"], device["token_id"], challenge)
    async with make_client() as client:
        refused = await client.get("/api/auth/pair/device", headers=bearer(device["token"]))
    assert refused.status_code == 401 and _code(refused) == "auth_invalid_credentials"


@pytest.mark.parametrize(
    "body",
    [
        {"token_id": "0" * 32},
        {"token_id": "0" * 32, "challenge": "short"},
        {"token_id": "0" * 32, "challenge": "A" * 42 + "\n"},
        {"token_id": "mlt_" + "A" * 43, "challenge": "A" * 43},
    ],
)
async def test_a_malformed_question_is_refused(body):
    async with make_client() as client:
        assert (await client.post("/api/auth/pair/proof", json=body)).status_code == 422


async def test_the_budget_is_per_client_and_blind_to_what_exists(monkeypatch):
    monkeypatch.setattr(ratelimit, "PROOF_MAX", 3)
    monkeypatch.setattr(ratelimit, "_detect_install_kind", lambda: "deb")
    ratelimit.reset_login_limiter()
    monkeypatch.setattr(ratelimit.login_limiter, "address_rules_active", lambda: True)
    device = await _paired()
    for token_id, address in ((device["token_id"], "192.168.1.60"), ("0" * 32, "192.168.1.61")):
        answers = [await _prove(token_id, _challenge(), (address, 41000)) for _ in range(4)]
        assert [a.status_code for a in answers] == [200, 200, 200, 429]
        assert _code(answers[-1]) == "auth_rate_limited"
        assert int(answers[-1].headers["retry-after"]) >= 1
    assert (await _prove(device["token_id"], _challenge(), ("192.168.1.62", 1))).status_code == 200


async def test_the_proof_limiter_stays_bounded(monkeypatch):
    monkeypatch.setattr(ratelimit, "MAX_KEYS", 3)
    limiter = ratelimit.ProofLimiter(clock=lambda: 0.0)
    for number in range(10):
        await limiter.spend(f"192.0.2.{number}")
    assert len(limiter._windows) <= 3
    await limiter.spend(None)
    assert None not in limiter._windows


def test_the_contract_vector_is_what_the_code_computes():
    text = CONTRACT.read_text(encoding="utf-8")
    fields = dict(re.findall(r"^(token|token_id|challenge|nonce|proof) += (\S+)$", text, re.M))
    assert set(fields) == {"token", "token_id", "challenge", "nonce", "proof"}
    assert _checks(fields, fields["token"], fields["token_id"], fields["challenge"])
    stored = hashlib.sha256(fields["token"].encode()).hexdigest()
    assert (
        pairing.identity_proof(stored, fields["token_id"], fields["challenge"], fields["nonce"])
        == fields["proof"]
    )
    assert f"`{pairing.PROOF_CONTEXT}`" in text
    assert re.search(rf"\b{ratelimit.PROOF_MAX}\b", text)
    for feature in pairing.FEATURES:
        assert f"`{feature}`" in text, feature


# ---------------------------------------------------------------- addresses, identifier


async def test_a_device_reads_the_current_addresses_and_the_identifier():
    device = await _paired()
    assert re.fullmatch(r"[0-9a-f]{32}", device["instance_id"])
    assert device["features"] == list(pairing.FEATURES)
    await AuthSettingsRepository.update(public_urls=["https://new.example.org"])
    async with make_client(base_url=LAN) as client:
        at_home = await client.get("/api/auth/pair/device", headers=bearer(device["token"]))
    async with make_client(base_url="https://new.example.org") as client:
        away = await client.get("/api/auth/pair/device", headers=bearer(device["token"]))
    assert at_home.status_code == 200, at_home.text
    assert at_home.json() == {
        "token_id": device["token_id"],
        "instance_id": device["instance_id"],
        "urls": ["https://new.example.org", LAN],
        "features": device["features"],
    }
    assert away.json()["urls"] == ["https://new.example.org"]


async def test_a_second_pairing_names_the_same_instance_and_a_copy_another(test_db):
    first = await AppSettingsRepository.instance_id()
    assert (await _paired())["instance_id"] == first
    async with test_db.tx() as conn:
        assert "instance_id" in await prepare_sqlite_snapshot(conn, 0)
    assert await AppSettingsRepository.instance_id() not in ("", first)


# ---------------------------------------------------------------- own revocation


async def test_a_device_revokes_itself_and_nothing_else():
    device = await _paired(["send"])  # no scope is needed to leave
    owner = await UserRepository.get(device["user"]["id"])
    other, other_secret = await token_provider.issue_token(
        owner, "other", ["read"], origin="pairing"
    )
    async with make_client() as client:
        headers = bearer(device["token"])
        aimed = await client.delete(f"/api/auth/tokens/{other.id}", headers=headers)
        assert aimed.status_code == 403
        gone = await client.delete("/api/auth/pair/device", headers=headers)
        assert gone.status_code == 204, gone.text
        again = await client.delete("/api/auth/pair/device", headers=headers)
        assert again.status_code == 401 and _code(again) == "auth_invalid_credentials"
        kept = await client.get("/api/auth/pair/device", headers=bearer(other_secret))
        assert kept.status_code == 200
    row = await ApiTokenRepository.get(device["token_id"])
    assert row is not None and row.revoked_at is not None
    (audited,) = [
        r for r in await AuthAuditRepository.list_recent(limit=50) if r.action == "token.revoked"
    ]
    assert audited.target == f"token:{device['token_id']}"
    assert audited.actor_token_id == device["token_id"] and audited.details["by"] == "device"


async def test_only_the_token_of_a_pairing_has_a_device():
    owner = await create_user()
    _, secret = await token_provider.issue_token(owner, "script", ["read"])
    from tests.auth_helpers import login

    async with make_client() as client:
        for method in ("GET", "DELETE"):
            by_token = await client.request(method, "/api/auth/pair/device", headers=bearer(secret))
            assert by_token.status_code == 403 and _code(by_token) == "auth_forbidden"
        await login(client)
        assert (await client.get("/api/auth/pair/device")).status_code == 403
        assert (await client.delete("/api/auth/pair/device")).status_code == 403


async def test_a_device_may_leave_while_its_owner_owes_a_new_password():
    device = await _paired()
    await UserRepository.update(device["user"]["id"], must_change_password=True)
    async with make_client() as client:
        headers = bearer(device["token"])
        assert (await client.get("/api/auth/pair/device", headers=headers)).status_code == 403
        assert (await client.delete("/api/auth/pair/device", headers=headers)).status_code == 204


# ---------------------------------------------------------------- a failing database


async def test_a_database_failure_is_no_refusal_of_the_token(monkeypatch):
    device = await _paired()

    async def broken(*_args):
        raise RuntimeError("database gone")

    with monkeypatch.context() as patched:
        patched.setattr(ApiTokenRepository, "get_by_hash", broken)
        async with make_client() as client:
            headers = {**bearer(device["token"]), "Origin": "https://elsewhere.example"}
            for method, path in (("GET", "/api/contacts"), ("POST", "/api/messages/direct")):
                response = await client.request(method, path, headers=headers)
                assert response.status_code == 503 and _code(response) == "auth_unavailable"
                assert response.headers["retry-after"] == "5"
            assert (await client.get("/api/health", headers=headers)).status_code == 200
        reached, sent = await _upgrade([(b"authorization", f"Bearer {device['token']}".encode())])
        assert reached == [] and sent[-1]["type"] == "websocket.close"
    async with make_client() as client:
        assert (
            await client.get("/api/contacts", headers=bearer(device["token"]))
        ).status_code == 200
