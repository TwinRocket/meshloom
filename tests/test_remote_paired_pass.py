"""The Meshloom Remote client pass of a paired device (``POST /api/auth/pair/remote-pass``,
``docs/dev/device-pairing.md``): who gets one, how it renews, and what ends it. The relayed
requests go through the in-process fake relay (``tests/remote_relay_fakes.py``) to the real
app and its auth gate.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import pytest

from app.auth.audit import SYSTEM_ACTOR
from app.repository.auth import (
    ApiTokenRepository,
    AuthAuditRepository,
    PairingCodeRepository,
    UserRepository,
)
from app.repository.remote import RemoteRepository
from app.repository.settings import AppSettingsRepository
from app.services import remote, remote_relay
from app.services.remote_passes import decode_pass
from tests.auth_helpers import create_user, login, make_client
from tests.remote_relay_fakes import HOST, SLUG, FakeRelay
from tests.test_auth_tokens import bearer

pytestmark = [pytest.mark.real_auth, pytest.mark.usefixtures("fast_argon2")]

ROUTE = "/api/auth/pair/remote-pass"
PHONE = ("192.168.1.50", 41000)
VERSION_1_ANSWER = {"token", "token_id", "scopes", "user", "urls"}


async def _link() -> None:
    await RemoteRepository.update_state(
        enabled=True,
        slug=SLUG,
        hostname=HOST,
        relay_url="wss://relay.meshloom.link/v1/connect",
        registered_at=1,
    )
    await remote.load()


@pytest.fixture
async def owner(community_on):
    remote.reset_remote_for_tests()
    await _link()
    yield await create_user("owner")
    remote.reset_remote_for_tests()


async def _create_code(scopes: list[str] | None = None) -> str:
    async with make_client() as admin:
        await login(admin)
        created = await admin.post(
            "/api/auth/pairings", json={"label": "phone", "scopes": scopes or ["read", "send"]}
        )
    assert created.status_code == 201, created.text
    return created.json()["code"]


async def _redeem(code: str):
    async with make_client(client=PHONE) as phone:
        return await phone.post("/api/auth/pair", json={"code": code, "device_name": "Pixel 8"})


async def _pair(scopes: list[str] | None = None) -> dict[str, Any]:
    """A phone paired through the API: the answer of ``POST /api/auth/pair``."""
    paired = await _redeem(await _create_code(scopes))
    assert paired.status_code == 201, paired.text
    return paired.json()


async def _ask(token: str, *, wait: bool = True):
    if wait:  # as if the interval between two requests had passed
        remote._rt.paired_passes.clear()
    async with make_client(client=PHONE) as phone:
        return await phone.post(ROUTE, headers=bearer(token))


async def _cut_off(kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """``Revoke every device`` or ``Replace the key``, the registry out of reach."""
    if kind == "revoke_all":
        await remote.revoke_all_devices(SYSTEM_ACTOR)
        return

    async def offline(*args: Any, **kwargs: Any):
        raise remote.RemoteError("remote_offline")

    monkeypatch.setattr(remote, "_registry", offline)
    monkeypatch.setattr(remote, "_register_locked", offline)
    await remote.rotate(SYSTEM_ACTOR)
    assert await RemoteRepository.list_devices() == []
    await _link()


async def _revoke_token(token_id: str) -> None:
    async with make_client() as admin:
        await login(admin)
        assert (await admin.delete(f"/api/auth/tokens/{token_id}")).status_code == 204


async def _verdict(client_pass: str) -> str:
    return (await remote.verify_device_pass(client_pass, "header"))[0]


async def _audit(action: str):
    return [row for row in await AuthAuditRepository.list_recent(limit=200) if row.action == action]


def _refusal(response) -> tuple[int, str]:
    return response.status_code, response.json()["detail"]["code"]


class TestIssue:
    async def test_a_paired_device_gets_its_own_client_pass(self, owner):
        paired = await _pair()
        response = await _ask(paired["token"])
        assert response.status_code == 201, response.text
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert set(body) == {"url", "client_pass", "expires_at", "device_id"}
        assert body["url"] == f"https://{HOST}"
        claims = decode_pass(body["client_pass"])
        assert claims is not None
        assert (claims["kind"], claims["iss"], claims["sub"], claims["uid"], claims["exp"]) == (
            "client",
            SLUG,
            body["device_id"],
            str(owner.id),
            body["expires_at"],
        )
        assert await _verdict(body["client_pass"]) == "accept"
        [device] = await RemoteRepository.list_devices()
        assert (device.id, device.origin, device.kind, device.label, device.token_id) == (
            body["device_id"],
            "pairing",
            "client",
            "Pixel 8",
            paired["token_id"],
        )

    async def test_pairing_itself_is_unchanged_and_creates_no_remote_device(self, owner):
        paired = await _pair()
        # Fields added since within version 1: an app of before ignores them.
        assert set(paired) == VERSION_1_ANSWER | {"instance_id", "features"}
        assert f"https://{HOST}" in paired["urls"]
        assert await RemoteRepository.list_devices() == []

    async def test_two_phones_have_two_devices(self, owner):
        first, second = await _pair(), await _pair()
        one = (await _ask(first["token"])).json()
        two = (await _ask(second["token"])).json()
        assert one["device_id"] != two["device_id"]
        await _revoke_token(first["token_id"])
        assert await _verdict(one["client_pass"]) == "pass_revoked"
        assert await _verdict(two["client_pass"]) == "accept"

    async def test_neither_the_logs_nor_the_audit_hold_the_pass(self, owner, caplog):
        caplog.set_level(logging.DEBUG)
        paired = await _pair()
        client_pass = (await _ask(paired["token"])).json()["client_pass"]
        [row] = await _audit("remote.device_enrolled")
        assert row.outcome == "success" and row.details["origin"] == "pairing"
        assert (row.actor_user_id, row.actor_token_id) == (owner.id, paired["token_id"])
        signature = client_pass.rsplit(".", 1)[1]
        assert signature not in str(row.model_dump()) and signature not in caplog.text
        assert paired["token"] not in caplog.text


class TestNotLinked:
    @pytest.mark.parametrize(
        ("state", "code"),
        [
            ({"enabled": False}, "remote_disabled"),
            ({"slug": "", "hostname": ""}, "remote_not_registered"),
        ],
    )
    async def test_remote_off_or_unregistered(self, owner, state, code):
        paired = await _pair()
        await RemoteRepository.update_state(**state)
        assert _refusal(await _ask(paired["token"])) == (409, code)
        assert await RemoteRepository.list_devices() == []

    async def test_community_off(self, owner):
        paired = await _pair()
        await AppSettingsRepository.update_community(enabled=False)
        assert _refusal(await _ask(paired["token"])) == (409, "remote_community_off")
        assert await RemoteRepository.list_devices() == []

    async def test_a_phone_paired_before_remote_was_linked(self, owner):
        await RemoteRepository.update_state(enabled=False)
        paired = await _pair()
        await _link()
        assert (await _ask(paired["token"])).status_code == 201


class TestWhoMayAsk:
    async def test_without_the_read_scope(self, owner):
        response = await _ask((await _pair(["send"]))["token"])
        assert _refusal(response) == (403, "auth_forbidden")
        assert response.json()["detail"]["params"] == {"permission": "read"}
        assert await RemoteRepository.list_devices() == []

    async def test_only_the_token_of_a_pairing(self, owner):
        async with make_client() as client:
            assert (await client.post(ROUTE)).status_code == 401
            await login(client)
            assert _refusal(await client.post(ROUTE)) == (403, "auth_forbidden")  # a session
            created = await client.post(
                "/api/auth/tokens", json={"name": "script", "scopes": ["read"]}
            )
        assert _refusal(await _ask(created.json()["token"])) == (403, "auth_forbidden")
        assert await RemoteRepository.list_devices() == []

    async def test_an_owner_demoted_to_kiosk(self, owner):
        paired = await _pair()
        await create_user("second")
        await UserRepository.update(owner.id, role="kiosk")
        assert (await _ask(paired["token"])).status_code in (401, 403)
        assert await RemoteRepository.list_devices() == []


class TestRenewal:
    async def test_asking_again_renews_the_same_device(self, owner):
        paired = await _pair()
        first = (await _ask(paired["token"])).json()
        clock = remote._now() + 86400
        remote._rt.clock = lambda: clock
        second = (await _ask(paired["token"])).json()
        assert second["device_id"] == first["device_id"]
        assert second["expires_at"] > first["expires_at"]
        [device] = await RemoteRepository.list_devices()
        assert device.pass_expires_at == second["expires_at"]
        # The previous pass lives on: a lost answer never locks the phone out.
        assert await _verdict(first["client_pass"]) == "accept"
        await _revoke_token(paired["token_id"])
        for issued in (first, second):
            assert await _verdict(issued["client_pass"]) == "pass_revoked"

    async def test_one_request_per_interval(self, owner):
        paired = await _pair()
        assert (await _ask(paired["token"])).status_code == 201
        response = await _ask(paired["token"], wait=False)
        assert _refusal(response) == (429, "remote_rate_limited")
        assert 1 <= int(response.headers["retry-after"]) <= remote.PAIRED_PASS_INTERVAL_S
        remote._rt.paired_passes[paired["token_id"]] -= 20  # the time left, not the interval
        response = await _ask(paired["token"], wait=False)
        assert 1 <= int(response.headers["retry-after"]) <= remote.PAIRED_PASS_INTERVAL_S - 20

    async def test_concurrent_requests_make_one_device(self, owner):
        paired = await _pair()
        answers = await asyncio.gather(*(_ask(paired["token"], wait=False) for _ in range(4)))
        assert sorted(answer.status_code for answer in answers) == [201, 429, 429, 429]
        assert len(await RemoteRepository.list_devices()) == 1


class TestRevocation:
    async def test_revoking_the_token_revokes_the_pass(self, owner):
        paired = await _pair()
        issued = (await _ask(paired["token"])).json()
        await _revoke_token(paired["token_id"])
        device = await RemoteRepository.get_device(issued["device_id"])
        assert device is not None and device.revoked_at is not None
        assert issued["device_id"] in (await remote.gate_state())["revoked"]
        assert (await _ask(paired["token"])).status_code == 401
        [row] = await _audit("remote.device_revoked")
        assert row.target == f"device:{issued['device_id']}" and row.actor_user_id == owner.id

    async def test_the_pass_dies_with_the_token_on_any_path(self, owner):
        """A token revoked, or an owner disabled, without the Remote device being told."""
        paired = await _pair()
        issued = (await _ask(paired["token"])).json()
        await create_user("second")
        await UserRepository.update(owner.id, disabled=True)
        assert await _verdict(issued["client_pass"]) == "pass_revoked"
        await UserRepository.update(owner.id, disabled=False)
        assert await _verdict(issued["client_pass"]) == "accept"
        await ApiTokenRepository.revoke(paired["token_id"])
        assert await _verdict(issued["client_pass"]) == "pass_revoked"

    async def test_a_token_revoked_while_its_pass_is_signed(self, owner, monkeypatch):
        paired = await _pair()
        sign = remote._sign

        async def revoke_then_sign(*args: Any, **kwargs: Any):
            await ApiTokenRepository.revoke(paired["token_id"])
            return await sign(*args, **kwargs)

        monkeypatch.setattr(remote, "_sign", revoke_then_sign)
        assert _refusal(await _ask(paired["token"])) == (403, "remote_device_revoked")
        assert await RemoteRepository.list_devices() == []

    @pytest.mark.parametrize("every", [False, True])
    async def test_a_revoked_device_cannot_give_itself_access_back(self, owner, every):
        paired = await _pair()
        issued = (await _ask(paired["token"])).json()
        if every:
            await remote.revoke_all_devices(SYSTEM_ACTOR)
        else:
            await remote.revoke_device(issued["device_id"], SYSTEM_ACTOR, owner_id=None)
        assert _refusal(await _ask(paired["token"])) == (403, "remote_device_revoked")
        refused = (await _audit("remote.device_enrolled"))[0]
        assert refused.outcome == "refused"
        assert refused.details["reason"] == "remote_device_revoked"

        # A new Remote key changes nothing for it...
        await RemoteRepository.reset_all(keep_enabled=True)
        await _link()
        assert _refusal(await _ask(paired["token"])) == (403, "remote_device_revoked")
        assert (await remote.gate_state())["revoked"] == []
        # ...and the token still works on the local network; pairing again gives access back.
        async with make_client(client=PHONE) as phone:
            answer = await phone.get("/api/contacts", headers=bearer(paired["token"]))
        assert answer.status_code == 200
        assert (await _ask((await _pair())["token"])).status_code == 201

    @pytest.mark.parametrize("asked", [False, True])
    @pytest.mark.parametrize("cut_off", ["revoke_all", "rotate"])
    async def test_a_cut_off_covers_every_paired_device(self, owner, monkeypatch, cut_off, asked):
        """Revoke-all and a new key, for a phone with a pass and one that never asked."""
        paired = await _pair()
        first = (await _ask(paired["token"])).json() if asked else None
        await _cut_off(cut_off, monkeypatch)
        assert _refusal(await _ask(paired["token"])) == (403, "remote_device_revoked")
        if first is not None:
            assert await _verdict(first["client_pass"]) != "accept"
        assert (await _ask((await _pair())["token"])).status_code == 201  # paired since

    @pytest.mark.parametrize("cut_off", ["revoke_all", "rotate"])
    async def test_a_cut_off_revokes_the_pending_pairing_codes(self, owner, monkeypatch, cut_off):
        """A code shown before the cut-off must not enrol a device after it."""
        code = await _create_code()
        await _cut_off(cut_off, monkeypatch)
        assert await PairingCodeRepository.list_pending() == []
        assert _refusal(await _redeem(code)) == (410, "auth_pairing_expired")
        assert (await _audit("pairing.used"))[0].details["reason"] == "revoked"
        assert await ApiTokenRepository.list_live(owner.id) == []
        assert (await _redeem(await _create_code())).status_code == 201  # created since

    async def test_a_rotation_that_fails_has_already_cut_everyone_off(self, owner, monkeypatch):
        paired, code = await _pair(), await _create_code()
        first = (await _ask(paired["token"])).json()
        old_key = await remote.key_fingerprint()

        async def broken(service: str):
            raise RuntimeError("disk full")

        with monkeypatch.context() as patch:
            patch.setattr(remote, "regenerate", broken)
            with pytest.raises(RuntimeError):
                await _cut_off("rotate", patch)
        assert (await _audit("remote.rotated"))[0].outcome == "failure"
        assert await remote.key_fingerprint() == old_key
        await _link()  # registered again with the old key
        assert _refusal(await _ask(paired["token"])) == (403, "remote_device_revoked")
        assert await _verdict(first["client_pass"]) != "accept"
        assert _refusal(await _redeem(code)) == (410, "auth_pairing_expired")

        await _cut_off("rotate", monkeypatch)  # run again: the key changes this time
        assert await remote.key_fingerprint() != old_key
        assert (await _audit("remote.rotated"))[0].outcome == "success"
        assert _refusal(await _ask(paired["token"])) == (403, "remote_device_revoked")
        assert (await _ask((await _pair())["token"])).status_code == 201

    async def test_revoking_one_device_keeps_the_pending_codes(self, owner):
        issued = (await _ask((await _pair())["token"])).json()
        code = await _create_code()
        await remote.revoke_device(issued["device_id"], SYSTEM_ACTOR, owner_id=None)
        assert (await _redeem(code)).status_code == 201

    async def test_after_a_restore_only_a_revoked_device_is_refused(self, owner):
        """A database copy empties ``remote_devices`` and keeps the tokens."""
        lost, kept = await _pair(), await _pair()
        issued = (await _ask(lost["token"])).json()
        first = (await _ask(kept["token"])).json()
        await remote.revoke_device(issued["device_id"], SYSTEM_ACTOR, owner_id=None)
        await remote._reset_after_restore("sqlite")
        assert await RemoteRepository.list_devices() == []
        await _link()
        assert _refusal(await _ask(lost["token"])) == (403, "remote_device_revoked")
        second = (await _ask(kept["token"])).json()
        assert second["device_id"] != first["device_id"]
        assert await _verdict(first["client_pass"]) == "pass_revoked"

    async def test_revoking_a_token_never_waits_for_the_registry(self, owner):
        paired = await _pair()
        issued = (await _ask(paired["token"])).json()
        async with remote._lock():  # as a registration in progress
            await asyncio.wait_for(_revoke_token(paired["token_id"]), 10)
        assert await _verdict(issued["client_pass"]) == "pass_revoked"
        assert len(await _audit("token.revoked")) == 1

    async def test_a_device_gone_meanwhile_does_not_fail_the_token_revocation(
        self, owner, monkeypatch
    ):
        paired = await _pair()
        issued = (await _ask(paired["token"])).json()
        device = await RemoteRepository.get_device(issued["device_id"])
        await RemoteRepository.delete_device(issued["device_id"])

        async def stale(token_id: str):
            return device

        monkeypatch.setattr(RemoteRepository, "get_token_device", stale)
        await _revoke_token(paired["token_id"])
        assert len(await _audit("token.revoked")) == 1
        assert await _audit("remote.device_revoked") == []

    async def test_past_the_relay_limit_a_new_generation(self, owner, monkeypatch):
        monkeypatch.setattr(remote, "REVOKED_MAX", 0)
        paired = await _pair()
        await _ask(paired["token"])
        gen = (await RemoteRepository.get_state()).gate_gen
        await _revoke_token(paired["token_id"])
        for _ in range(200):
            if (await RemoteRepository.get_state()).gate_gen > gen:
                break
            await asyncio.sleep(0.01)
        assert (await RemoteRepository.get_state()).gate_gen == gen + 1

    async def test_deleting_the_owner(self, owner):
        paired = await _pair()
        issued = (await _ask(paired["token"])).json()
        await create_user("second")
        async with make_client() as admin:
            await login(admin, "second")
            assert (await admin.delete(f"/api/auth/users/{owner.id}")).status_code == 200
        assert await _verdict(issued["client_pass"]) == "pass_revoked"
        assert issued["device_id"] in (await remote.gate_state())["revoked"]


async def test_through_the_relay(owner):
    """The whole path: the pass opens the edge lock, the token signs in, a renewal away
    from home cuts nothing, and revoking the token closes both."""
    from app.main import app

    paired = await _pair()
    issued = (await _ask(paired["token"])).json()
    auth = [["authorization", f"Bearer {paired['token']}"]]
    async with FakeRelay() as fake:
        client = remote_relay.RelayClient()
        client.connect_url = lambda state: fake.url
        await client.start(app)
        try:
            conn = await fake.connection()
            for _ in range(200):
                if remote.relay_connected():
                    break
                await asyncio.sleep(0.01)

            async def get(headers: list[list[str]], client_pass: str | None) -> tuple[int, bytes]:
                status, _, body, _ = await conn.request(
                    "GET", "/api/contacts", headers=headers, pass_token=client_pass
                )
                return status, body

            status, body = await get(auth, None)
            assert status == 401 and b"remote_pass_required" in body  # the token alone
            status, body = await get([], issued["client_pass"])
            assert status == 401 and b"auth_required" in body  # the pass alone
            assert (await get(auth, issued["client_pass"]))[0] == 200

            remote._rt.paired_passes.clear()
            status, _, body, _ = await conn.request(
                "POST", ROUTE, headers=auth, pass_token=issued["client_pass"]
            )
            assert status == 201, body
            renewed = json.loads(body)
            assert renewed["device_id"] == issued["device_id"]
            assert conn.control.empty()  # no gate: the relay cuts no open stream
            assert (await get(auth, renewed["client_pass"]))[0] == 200

            await _revoke_token(paired["token_id"])
            gate = await conn.next_control()
            assert gate["op"] == "gate" and gate["revoked"] == [issued["device_id"]]
            for client_pass in (issued["client_pass"], renewed["client_pass"]):
                assert (await get(auth, client_pass))[0] == 401
        finally:
            await client.stop()
