# Wakes of paired phones

A phone paired with this instance (`docs/dev/device-pairing.md`) can ask to be woken while its
app is closed. The instance sends a signed, **empty** request to the wake relay
(`https://wake.meshloom.link`), the relay wakes the phone through its push service, and the
phone reads its messages from this instance with its own device token. Neither the relay nor the
push service sees a content, a sender or a radio key; the relay sees the IP address of the instance.

The contract is the wake relay part of the Community API contract; its vectors are copied in
`tests/fixtures/wake_relay_vectors.json` (refreshed, never edited). This page covers this side.

| File | Role |
|---|---|
| `app/push/wake.py` | Who is woken and when, the answers, the end of a subscription, the credential |
| `app/push/send.py` | The only two requests: `send_wake`, `delete_wake_address` |
| `app/routers/push_wake.py` | The routes under `/api/push/wake`: four for the phone, `/status` for the administrator |
| `app/repository/wake_subscriptions.py` | The table `wake_subscriptions` (migration 150) |
| `app/services/instance_identity.py` | The wake key (`app_settings.wake_instance_seed`), `mint_wake_jwt()` |
| `app/services/community_attestation.py` | The attestation of that key, audience `wake` |

## Members only

The relay is reserved to Meshloom Community members, without an exemption, a grace period or a
way around it. The relay enforces it: a registration needs a Community attestation of the wake
key. On this side:

- no credential while Community is off, or when Community refuses the attestation;
- no request to the relay while Community is off or waiting for a position, `DELETE` included.
  The subscriptions are kept and used again when Community comes back.

## What may leave

Nothing goes to `wake.meshloom.link` unless a phone registered, Community is active and wakes are
on (`app_settings.wake_enabled`, on by default, admin, **Settings → Notifications → Channels**,
Web Push card). `_attempt` reads all three again just before each request. Both requests take only
an address of the exact form `https://wake.meshloom.link/v1/w/<43 characters>`, then go through the
egress guard with that host as the only one allowed, to the pinned addresses, without a redirect.

- **Wake**: `POST <address>`, no body, `TTL: 0`, a VAPID `Authorization` signed by the Web Push key
  of the instance. Its `sub` is always `https://meshloom.app`: the Remote address and the contact
  of the instance never go to the relay.
- **Forget**: `DELETE <address>`, no body. Best effort: one try, then the relay
  drops the address at its expiry (30 days at most).

## Routes

The phone's four take the device token of a **pairing** only (403 `auth_forbidden` for a session or a
token created by hand), with the scope `read`, and act on that token only. Coded errors have the
usual `detail = {code, message, params}`.

| Route | Answer |
|---|---|
| `POST /credential` | Optional body `{refused_attestation}`. `{relay, credential, attestation}`, `no-store`. 409 `wake_disabled`, `wake_community_off`, `wake_radio_not_heard`, `wake_community_opted_out`, `wake_community_banned`; 429 `rate_limited`; 503 `wake_unavailable` |
| `PUT /subscription` | Body `{endpoint, expires_at}`, any other member ignored. The answer of `GET`. 409 `wake_disabled`, 422 for another address form or a past expiry, 429 `rate_limited` |
| `GET /subscription` | `{enabled, subscription: {endpoint_sha256, expires_at} or null}` |
| `DELETE /subscription` | 204, whether or not there was one |

- The address is a secret (whoever holds it can delete it at the relay): never returned, never
  logged. The phone compares its SHA-256.
- A refusal of Community or of the relay never becomes a 401 or a 403 here: the phone would take
  it for the end of its token.
- Per token and minute: 5 credentials, 10 registrations. Community's own limit (12 attestations
  an hour for the three audiences, 4 each here) also answers `rate_limited`.
- **Refused attestation.** The cached attestation is handed out until 24 h before its end, so a
  phone whose registration the relay refused with `attestation_missing`, `attestation_invalid` or
  `attestation_expired` asks once more with that attestation as `refused_attestation`. When it is
  still the current one, Meshloom asks Community for another (`renew_after_rejection`), at most once
  an hour for the whole instance: the budget is shared by every phone. Otherwise the current one is
  returned.
- The credential lives 300 s and carries `vk`, the VAPID public key that will sign the wakes.
- One address per token. A new one replaces the old one, which the relay is told to forget. An
  address already held for another token (a phone paired again) moves.

## Who is woken

`WebPushTransport` calls `wake_manager.dispatch` with each delivery of the built-in Web Push
channel, so the administrator's rules, each account's own rules, mutes, pauses, quiet hours and
limits apply as for a browser. Then `wakes()` decides per phone:

- a message wakes it with `read`, a direct message also needs `read_private`;
- a keyword alert wakes administrators' phones only;
- a summary (grouped, quiet hours, digest) wakes it when it counts at least one message its token
  may read. `quiet_hours.build_digest(directs=True)` counts the direct ones for that;
- nothing else does: test notifications, administrator notices, watched nodes.

The scopes are those of the token, narrowed by the owner's current role
(`permissions.token_permissions`); a disabled account is not woken.

**Browsers that fail never stop the phones.** The built-in Web Push channel pauses by itself after
repeated failures of the browsers' push services (`app/notifications/failures.py`). That pause is
about the browsers: while it lasts and a phone may be woken, a message still goes through the rules,
the global pause, quiet hours, digest mode and the limits, then `Dispatcher._deliver` wakes the
phones alone (`_phones_only`; the delivery is journaled `paused`). A summary that is due waits for the browsers and
wakes the phones once (`_wake_for_digest`). A disabled channel wakes nobody.

## When

One pending wake per phone (`PhoneSchedule`, pure and tested without a clock):

- at least 10 s between two wakes; 20 in a row, then one every 3 minutes. Messages that arrive
  meanwhile join the pending wake: none is lost;
- while a WebSocket opened with the token is connected, the wake waits. A frame from the phone
  after the message drops it (the app is there and reading). The close of its last socket sends it
  at once. 60 s after the message it leaves anyway: a suspended phone can leave its socket open.
  `ws_manager.set_token_listeners` carries both signals.

Schedules live in memory. A restart loses the pending wakes; the next message wakes the phone.

## Answers

| Answer | Effect |
|---|---|
| 201 | Done |
| 403 with `code` `wake_key_mismatch`, 410 with `wake_gone` | The subscription is deleted, if it still holds the address that was called |
| Anything else, or no answer | The subscription and the wake are kept. `Retry-After` when given, else 1 minute doubling up to an hour |

The status alone never deletes: a firewall in front of the relay can answer a bare 403 or 410. A
kept answer is not one of the 15 failures that remove a browser. A registration made meanwhile
starts afresh: what the relay said about the old address does not count.

`GET /api/push/wake/status` (admin) gives the last refusal of a phone whose wakes do not go
through now, as a short code; the Web Push card shows it under the switch.

Both requests carry `User-Agent: Meshloom/<version>`.

## End of a subscription

Its expiry, the phone's `DELETE`, the end of its token (revoked, account deleted), wakes turned
off (every phone), or one of the two answers above. The relay is told, except for an answer of its
own or an expiry. The row also goes with its token by `ON DELETE CASCADE`, and an hourly
step (`purge_wake_subscriptions`) removes what expired.

Backups: the seed and the table are excluded, a database copy empties both, `wake_enabled` is
exported and a restore may only turn it off. After a restore the wake key is a new one. When the
backup replaces the device tokens, the subscriptions go with them and the relay is not told: a phone
that still has its token sees it at its next `GET`, deletes its old address at the relay and registers
again. A subscription that the restore kept still works while the VAPID key is the same.

## Tests

`tests/test_wake.py` (routes, rights, answers, revocation, nothing leaves),
`tests/test_wake_schedule.py`, `tests/test_wake_vectors.py` (the contract's vectors and the two
requests), `tests/test_migrations/test_migration_150.py`.
