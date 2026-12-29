# Device pairing

The contract between a Meshloom instance and a device that enrols itself by
scanning a QR code: a phone app, or any app or script that wants a device token
without anyone typing one. It lives here, not in the Community API contract: that
one covers Meshloom and the hosted services, and this flow stays between an
instance and its devices. Code: `app/auth/pairing.py` (rules in its
header), `app/routers/auth_pairing.py` (routes), `PairingCodeRepository`
(`app/repository/auth.py`), table `pairing_codes` (migration 112,
`docs/dev/database.md`), `app/services/send_once.py` ("Sending once"). Tests:
`tests/test_auth_pairing.py`, which also checks that this page names every route, error code
and limit below, `tests/test_remote_paired_pass.py` (the Remote pass),
`tests/test_paired_device.py` (the identity proof, whose example below it computes, and the
device's own routes), `tests/test_send_once.py`, `tests/test_read_state.py` ("Read state and
radio") and `tests/test_repeater_cli_secrets.py` ("Repeater passwords"). Like every doc
here, the code wins; a change to this contract is a `CONTRACTS:` commit.

## Contract version

**Contract version 1**, payload version `v: 1`. A client pins the
contract version it implements.

- A change a version-1 client keeps working with (a new route, a new optional
  field in an answer, a new error code it can treat as a generic failure, an added
  address in `urls`) keeps the version and is listed below.
- A change that breaks a version-1 client (a field removed or retyped, a new
  required request field, a new payload layout) raises the contract version;
  a new payload layout also raises `v`, and the instance keeps accepting
  version-1 redemptions for at least one minor Meshloom release.

| Version | Change |
|---|---|
| 1 | First version. Pairing codes are created by an `admin`; the LAN address in `urls` is only a private, link-local or ULA address or a local-only name; the redemption delays are per client. |
| 1, added | `POST /api/auth/pair/remote-pass`: a paired device gets its Meshloom Remote pass. Nothing else changes: the pairing answer is the same, and a client that never calls it works as before. |
| 1, added | The `/api/push/wake` routes: a paired phone can ask to be woken while its app is closed. Nothing else changes. |
| 1, added | `instance_id` and `features` in the pairing answer; `POST /api/auth/pair/proof`, `GET` and `DELETE /api/auth/pair/device`; the optional `Idempotency-Key` of the two send routes; 503 `auth_unavailable` where a database failure used to answer 401. A client that knows none of it works as before. |
| 1, added | `up_to` on the two `mark-read` routes, `radio_public_key` in `GET /api/health` and the `health` event, the `conversation_read` event ("Read state and radio"). `Idempotency-Replayed` is no longer sent with the error of a first attempt that freed its key. A client that knows none of it works as before. |
| 1, added | 422 `radio_refused_message` on a direct message: it was certainly not sent ("Sending once"). Any other 422 of the radio keeps its meaning: the message may have left. |
| 1, added | `cli_secret_redaction` and `owner_info_without_password` ("Repeater passwords"). A radio that does not answer a send always gives 422 `radio_no_response_after_send`, where it could give a plain text `detail`. |

### What this instance can do

The API has no version of its own. An instance lists what it does for a paired device in
`features`, a list of strings in the pairing answer and in `GET /api/auth/pair/device`. A client
ignores the names it does not know.

| Feature | Meaning |
|---|---|
| `identity_proof` | `POST /api/auth/pair/proof` ("Checking the instance first") |
| `own_device` | `GET` and `DELETE /api/auth/pair/device` |
| `idempotency_key` | The `Idempotency-Key` header is honoured ("Sending once") |
| `mark_read_up_to` | `up_to` on the two `mark-read` routes is honoured ("Read state and radio") |
| `radio_public_key` | `health` carries `radio_public_key` |
| `conversation_read_event` | The WebSocket sends `conversation_read` |
| `cli_secret_redaction` | The instance keeps the passwords of repeaters and rooms out of its log ("Repeater passwords") |
| `owner_info_without_password` | `guest_password=false` on the owner info route is honoured ("Repeater passwords") |

An older instance gives no `features` when pairing, and answers 404 or 405 without a coded
`detail` to `GET /api/auth/pair/device`. It ignores an `Idempotency-Key`: never repeat a send by
yourself unless `idempotency_key` is listed. A device paired before an update of its instance
learns it from `GET /api/auth/pair/device`.

## Flow

1. An administrator signed in to Meshloom creates a pairing
   code: a label, the scopes the device will get, a lifetime of at most 10
   minutes. The instance answers the code once, with the text of the QR.
2. The device scans the QR, decodes the payload, and posts the code to
   `POST /api/auth/pair` on one of the payload's addresses.
3. The instance spends the code and answers a device token (`mlt_…`) that
   belongs to the account that created the code, with exactly its scopes.
4. The device then sends `Authorization: Bearer mlt_…` on every HTTP request
   and on the WebSocket upgrade (`docs/dev/auth.md`, "API and device tokens").
5. To reach the instance through Meshloom Remote too, the device asks for its
   pass with that token ("Meshloom Remote" below).

The code works once, whatever the outcome of that one attempt.

## QR payload

```
meshloom://pair?d=<base64url of the JSON below, no padding>
```

The JSON is compact (no spaces), UTF-8, keys in this order:

```json
{"v":1,"urls":["https://mesh.example.org","http://192.168.1.10:8000"],"code":"mlp_q3Xb7Kd1Vn0aT9cW2yLh4g"}
```

which gives:

```
meshloom://pair?d=eyJ2IjoxLCJ1cmxzIjpbImh0dHBzOi8vbWVzaC5leGFtcGxlLm9yZyIsImh0dHA6Ly8xOTIuMTY4LjEuMTA6ODAwMCJdLCJjb2RlIjoibWxwX3EzWGI3S2QxVm4wYVQ5Y1cyeUxoNGcifQ
```

| Field | Meaning |
|---|---|
| `v` | Payload version, `1`. A client refuses a version it does not know. |
| `urls` | Base addresses of the instance, best first, at most 8: the declared public addresses (`auth_settings.public_urls`, Settings → Local Configuration, `https` only, possibly with a path prefix), the Meshloom Remote hostname as `https://<host>` when the instance is linked, then the address the creator's browser used when it is a LAN one: a direct request (not Home Assistant ingress or the relay) whose `Host` names this instance and is a private IPv4 address (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), IPv4 link-local (`169.254.0.0/16`), IPv6 ULA (`fc00::/7`) or link-local (`fe80::/10`), or a name ending in `.local`, `.lan` or `.home.arpa`, and not a declared public host or the Remote hostname. Anything else (a public IP, loopback, a public name) is dropped, never offered over plain `http`; a public host is reached only through its `https` entry above. Fixed when the code is created. May be empty (created from `localhost` with no public address): the client then asks the user for the address. |
| `code` | The pairing code: `mlp_` + 128 random bits in base64url (26 characters in all). |

A client tries the addresses in order and posts the code to the first that
answers; `<url>/api/auth/pair` (a path prefix is kept). It should only send the
code over `https`, or over `http` to a private (LAN) address the user is on.
The Remote address (`https://<slug>.meshloom.link`) cannot answer a device that
has no pass yet (401 `relay_pass_required`): the first pairing takes another
address, and a client keeps the Remote one for later. Any address that answers
something other than this contract's answers is skipped the same way.

## Routes

Errors are `{"detail": {"code", "message", "params"?}}`, as everywhere in
`/api/auth` (`docs/dev/auth.md`, "Routes"). The message is English and only a
hint; clients switch on `code`.

### `POST /api/auth/pairings`

Signed-in account (`own_account()`: a session, never a token), role `admin`
only. Body:

| Field | Type | Rule |
|---|---|---|
| `label` | string | 1 to 64 characters, trimmed. Shown in the list of pending codes. |
| `scopes` | list | 1 to 5 of `read`, `read_private`, `send`, `repeater_admin`, `admin`, each granted by the creator's role (an admin's grants all five). |
| `ttl` | integer | Seconds, 30 to 600; default 300. |

201: `{id, label, scopes, urls, created_at, expires_at, created_by, username,
code, qr_payload}` (Unix seconds). `code` and `qr_payload` are only in this
answer. Errors: 401 `auth_required` (not signed in), 400 `auth_token_scope` (`params.scope`, a scope the role does
not grant), 403 `auth_forbidden` (any role but `admin`, or a token), 409
`auth_pairing_limit` (`params.max`: 10 pending codes per account), 422 for a
malformed body.

### `GET /api/auth/pairings`

Same access. Every pending code (not used, revoked or expired), newest first,
whichever admin created it. Same fields as the creation
answer without `code` and `qr_payload`.

### `DELETE /api/auth/pairings/{id}`

Same access. 204: the code stops working at once. 404
`auth_pairing_not_found` for an unknown id or a code that is no longer pending.

### `POST /api/auth/pair`

Public (no account, no cookie). Body:

| Field | Type | Rule |
|---|---|---|
| `code` | string | The `code` of the payload, at most 128 characters. |
| `device_name` | string | 1 to 64 characters, trimmed: the device token's name in the list of tokens and in the audit log. |
| `extensions` | object, optional | Opaque to the instance, at most 4096 bytes as compact JSON. Stored with the pairing (for example linked keys); not returned. |

201:

```json
{
  "token": "mlt_…",
  "token_id": "4f1c…",
  "scopes": ["read", "send"],
  "user": {"id": 2, "username": "nadia", "display_name": "Nadia"},
  "urls": ["https://mesh.example.org", "http://192.168.1.10:8000"],
  "instance_id": "9b2f6c0e5d7a4183a6f1c4e2b8d09375",
  "features": ["identity_proof", "own_device", "idempotency_key", "mark_read_up_to", "radio_public_key", "conversation_read_event", "cli_secret_redaction", "owner_info_without_password"]
}
```

`instance_id` (32 hex characters) names the instance's database, so a client can tell that a new
pairing is for a Meshloom it already knows. It survives updates and a restored settings backup.
A restored copy of the database takes a new one: its messages went back in time and the ids of
its messages may name others, so a client that sees `instance_id` change under a token that
still works forgets its cursors (`since_id`) and reads the history again. It is no proof of
identity: anyone who saw it can repeat it.

`token` is shown in this answer only; store it in the platform's secure
storage. `urls` are the payload's. The token has no expiry, origin `pairing`,
and the scopes of the code; it belongs to `user`, the code's creator.

Errors, checked in this order:

| Status | Code | When |
|---|---|---|
| 422 | (validation) | Malformed body. The code is not spent. |
| 403 | `auth_pairing_ingress` | The request came through the Home Assistant Supervisor (ingress). The code is not spent: pair on the instance's own address. |
| 429 | `auth_rate_limited` | A login delay runs for this client: its address made too many bad attempts (`params.retry_after`, `Retry-After`). Other clients are not delayed. The code is not spent. |
| 410 | `auth_pairing_expired` | Every other bad code: unknown, malformed, already used, revoked, expired, or its creator can no longer hand it out (disabled, deleted, no longer an `admin`). One answer for all, so it tells nothing about which. |
| 409 | `auth_token_limit` | The creator already holds the maximum of live tokens (`params.max`, 100). The code is spent. |

On 410 the client tells the user to show a new code; it never retries the
same code.

### `POST /api/auth/pair/remote-pass`

`Authorization: Bearer mlt_…`, the device token of a pairing, with the `read`
scope. No body. Called on any address that already works for the device.

201:

```json
{
  "url": "https://k3xwq2m7ta.meshloom.link",
  "client_pass": "eyJhbGciOi…",
  "expires_at": 1830000000,
  "device_id": "Zk3vQ0m1T9yR2xWc7uNbLg"
}
```

`url` is the instance's Remote address now: it replaces any Remote address the
device knew, since it can change (after a restore for example). `client_pass` is shown in
this answer only and is valid 365 days (`expires_at`, Unix seconds); store it
like the token. `device_id` is the device's entry in Settings → Remote access.

Errors:

| Status | Code | When, and what the client does |
|---|---|---|
| 401 | `auth_invalid_credentials` | The token no longer works: pair again. |
| 403 | `auth_forbidden` | No `read` scope (`params.permission` `read`), or not the token of a pairing (a session, a token created by hand). |
| 403 | `remote_device_revoked` | Remote access was revoked for this device, or for every device, or the Remote key was replaced. It never comes back for this token: drop the pass, keep using the other addresses, and pair again for a new one. |
| 409 | `remote_disabled`, `remote_not_registered`, `remote_community_off` | The instance is not linked to Remote for now. Ask again later. |
| 429 | `remote_rate_limited` | More than one request per 30 s for this token (`params.retry_after`, `Retry-After`). |

An instance older than this route answers 404 or 405 without a coded `detail`:
treat it as not available.

### `POST /api/auth/pair/proof`

Public. The instance proves to a paired device that it is the one it paired with, before the
device shows its token ("Checking the instance first"). Body:

| Field | Type | Rule |
|---|---|---|
| `token_id` | string | The `token_id` of the pairing answer, 32 hex characters. Never the token. |
| `challenge` | string | 32 random bytes, new for each request, in base64url without padding (43 characters). |

200: `{"nonce": "…", "proof": "…"}`, 43 base64url characters each.

An id this instance does not know also gets a 200, whose proof does not check: the answer never
tells whether a token exists. Errors: 422 (malformed body), 403 `auth_pairing_ingress`, 429
`auth_rate_limited` (more than 60 requests a minute from one client address, whatever the
answers; no limit where clients share one address, as for the pairing).

### `GET /api/auth/pair/device`

`Authorization: Bearer mlt_…`, the device token of a pairing, any scope. 200:

```json
{
  "token_id": "4f1c…",
  "instance_id": "9b2f6c0e5d7a4183a6f1c4e2b8d09375",
  "urls": ["https://mesh.example.org", "http://192.168.1.10:8000"],
  "features": ["identity_proof", "own_device", "idempotency_key", "mark_read_up_to", "radio_public_key", "conversation_read_event", "cli_secret_redaction", "owner_info_without_password"]
}
```

`urls` are the instance's addresses now, by the rule of the QR payload. The public and Remote
ones are complete: forget those that are gone. The LAN one is the address of this very request
when it is a LAN one, so it is missing when the device asks from elsewhere: keep the LAN
addresses already known. 403 `auth_forbidden` for any other credential.

### `DELETE /api/auth/pair/device`

Same access. 204: the calling token is revoked, as from the list of tokens (its sockets close,
its Remote pass and its wake address end). It can revoke nothing else. Asking again answers 401
`auth_invalid_credentials`: it is done. The app drops the token whatever the answer, and tells
the user to revoke the device in Meshloom when it could not reach it.

## Checking the instance first

Over `https` the certificate tells who answers. Over plain `http` on a LAN nothing does: another
machine may hold the address, on this network or on another one with the same numbers. So before
it sends its token to an `http` address, a device asks for a proof:

1. Draw a new `challenge` and post it with the `token_id`.
2. Compute the expected proof and compare it in constant time:

   ```
   proof = base64url(HMAC-SHA256(key, message)), without padding
   key = SHA-256(token), the 32 raw bytes
   message = the UTF-8 text of these four lines joined with "\n", no newline at the end:
     meshloom/base-proof/v1
     <token_id>
     <challenge>
     <nonce>
   ```

3. Send the token only when they are equal. Otherwise try the next address.

The first line is the constant `meshloom/base-proof/v1`. An example to test a client with:

```
token     = mlt_ExampleTokenOnly-0123456789-abcdefghijklmno
token_id  = 4f1c2a9be07d4c5aa1b3c6d8e9f01234
challenge = AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8
nonce     = Hx4dHBsaGRgXFhUUExIREA8ODQwLCgkIBwYFBAMCAQA
proof     = Cxfzw3sW5KQvwWK-CThNLLEf5m4OHHzkAgJoNzt-wDA
```

Do this for each new connection, never follow a redirect, and never reuse a challenge.

**An instance without this route** answers 401 `auth_required` (it refuses any unknown route to
an anonymous caller), 404 or 405. Anyone can answer the same, so this must not become a way
around the proof: once an instance has announced `identity_proof` or proved itself, a device
never again sends its token over `http` without a proof.

**What it proves:** whoever answered knows the token or the SHA-256 the instance stores.
**What it does not protect against:**

- **Someone who relays the exchange live.** An attacker on the path can pass the challenge to the
  real instance, pass the answer back, keep the connection, and then receive the token.
- **Someone who listens.** The connection stays in clear: the token and the messages can be read
  on the way once the proof has checked.
- **Someone who holds a copy of the database or of a backup with its accounts.** The hash is
  enough to compute a proof (not to find the token).

Only `https` (a public address or Meshloom Remote) protects against the first two. A device
should prefer it, and let the user refuse `http`.

A revoked token still gets a valid proof while the instance keeps its row: the device then sends
the token, which is worth nothing any more, and learns the revocation from the 401. A 401 from an
`http` address that gave no proof says nothing.

## Sending once

`POST /api/messages/direct` and `POST /api/messages/channel` take an optional `Idempotency-Key`
header, so that a lost answer never puts a message on air twice.

- **The key:** 16 to 64 characters of `A-Z a-z 0-9 _ -`, random, one per message the user writes
  (a UUID). Keep it with the message and send it again with each attempt. 422 when malformed.
- **The same key with the same request** gets the first result, with the header
  `Idempotency-Replayed: true`, and nothing is transmitted. While the first attempt still runs, a
  repeat waits for it. The message comes as it is now: its acknowledgements may have grown.
- **For 24 hours** by the instance's clock, restarts included. Later the same request sends
  again: after 24 hours, ask the user instead. A machine without a battery-backed clock may start
  with a wrong time: when its clock then jumps by more than 24 hours, the keys are forgotten early.
- **An error before the radio was asked** (radio not connected, unknown contact, text too long)
  frees the key: a repeat really sends. A repeat that was waiting for that attempt gets the same
  error, without `Idempotency-Replayed`. **An error after it** (the 422 below) is the result and is
  given again. To send anyway, the user decides and the app takes a new key.
- **The 422 of the radio**, with or without a key:
  - `radio_refused_message`, on `POST /api/messages/direct` only: nothing was transmitted. The app
    can say "not sent". Meshloom gives this code only when the radio's answers prove it, and an
    older instance never does.
  - `radio_no_response_after_send`: the radio did not answer. The message may have left.
  - A plain text `detail`: any other error of the radio. The message may have left. An older
    instance also answers this when the radio is silent.
- The key belongs to the account, for both routes: it still works after the same account pairs the
  device again. A restored database or backup of the accounts forgets the keys.

| Status | Code | When |
|---|---|---|
| 409 | `idempotency_key_reused` | The key was used for another request. Nothing was sent. |
| 409 | `send_outcome_unknown` | The first attempt was cut short (Meshloom stopped during it): the message may or may not have left. It is never sent again under this key. |
| 410 | `idempotency_message_deleted` | The message was sent, then deleted from Meshloom. |
| 429 | `idempotency_limit` | The account used 2000 keys in 24 hours (`params.max`, `params.retry_after`, `Retry-After`). Nothing was sent. |

"Sent once" is one send command to the radio. What Meshloom does by itself for one message (the
retries of a direct message without acknowledgement, the automatic resend on a channel without
echo) is part of that one send.

## Read state and radio

**Reading up to a message.** `POST /api/contacts/{public_key}/mark-read` and
`POST /api/channels/{key}/mark-read` (`read_private`) mark a conversation read up to now. With the
optional query parameter `up_to`, they mark it read up to that time only, so a message the device
has not fetched yet stays unread for everyone:

- `up_to` is the `received_at` of the last message shown, as this instance gave it (Unix seconds),
  never the device's own clock. 422 when it is not an integer of at least 0.
- The read mark never goes back: a value older than the mark changes nothing and is still a 200.
  A value ahead of the instance's clock counts as now.
- The answer gives the mark after the call in `last_read_at`.
- The mark is a whole second: another message received in the same second counts as read too.

An instance that does not list `mark_read_up_to` ignores the parameter and marks up to now.

**Which radio the instance uses.** `radio_public_key` in `GET /api/health` and in the `health`
event (`read`): the public key (64 lowercase hex characters) of the radio the instance's contacts
and messages belong to, also while the radio is away; `null` before the first connection, and
while a history kept from an older version, not tied to a radio yet, waits for an administrator to
say whose it is (`radio_state` `identity_unbound_legacy`). It changes when an administrator accepts
another radio (which normally erases the contacts and messages of the old one) or restores the
backup of another radio. While another radio waits for that decision (`radio_state`
`identity_mismatch`), it is still the old one.
An anonymous caller never gets it.

**Learning that a conversation was read.** The `conversation_read` event of `/api/ws`:

```json
{"type": "conversation_read", "data": {"conversation_type": "CHAN", "conversation_key": "8B3387E9C5CDEA6AC9E5EDBAA115CD72", "last_read_at": 1830000000}}
```

Incoming messages of that conversation with a `received_at` up to `last_read_at` are read.
`conversation_type` is `PRIV` (needs `read_private`) or `CHAN`. A `null` `conversation_key` means
every contact, or every channel of the instance except the pending ones ("mark all as read" sends
one event for each type). The device that marked the conversation gets the event too. Events are
missed while the socket is closed: read `GET /api/read-state/unreads` after each connection.

## Repeater passwords

A device with the `repeater_admin` scope logs in to repeaters and sends them commands through the
instance, passwords included.

- **`cli_secret_redaction`:** at every log level, the instance keeps out of its log (and of
  `GET /api/debug`) the password of `POST /api/contacts/{public_key}/repeater/login` and
  `/room/login`, the value set by a secret command of `POST /api/contacts/{public_key}/command`
  (`password`, `set guest.password`, `set bridge.secret`...) and the answer to any command. An
  instance that does not list it writes the commands and their answers in clear: do not send it a
  command that sets or reads a password.
- **`owner_info_without_password`:** `POST /api/contacts/{public_key}/repeater/owner-info` also
  reads the guest password, with one more command on air. With the query parameter
  `guest_password=false`, that command is not sent and `guest_password` is `null` in the answer. An
  instance that does not list it ignores the parameter and returns the password.

## Security rules

- **Single use, in one transaction.** The redemption spends the code and
  inserts the token in one database transaction: two concurrent attempts with
  one code give one token. A code found pending is spent whatever follows.
- **Hashed at rest.** Only the SHA-256 of the code is stored; the lookup goes
  by that hash and compares with `hmac.compare_digest`. Neither the code nor
  the token appears in a log or an audit row.
- **Expiry and revocation are immediate**: the expiry is compared at the
  redemption, a revocation is one `UPDATE`.
- **Never more than the creator.** The creator must be an `admin` at creation
  and still be one at the redemption, and at each use the token never exceeds
  its owner's current role (`permissions_of()`).
- **Rate limited** by the login delays (`app/auth/ratelimit.py`,
  `docs/dev/auth.md`, "Login delays"): each bad code counts as a failed login
  for the key `\x00pairing` (no username can be it), per client only: the
  progressive delay per address and the per-address budget shared with
  `POST /api/auth/login` apply, the per-username slow-down does not, so one
  client cannot delay every device. Where clients share one address (Docker
  without a trusted proxy) no delay applies: a 128-bit code cannot be guessed.
- **Never through ingress.** The Supervisor serves one shared origin and signs
  its users in itself; a device token is refused there anyway.
- **A Remote pass belongs to one device token.** Only the token of a pairing
  gets one, for itself, and one token never holds two Remote devices. The pass
  opens the relay's edge lock and nothing else: every request still needs the
  token, with its scopes. Asking again signs a fresh pass for the same device
  and leaves the previous one valid until its expiry. Both die at once with the
  token (revoked, its owner disabled or deleted): the instance checks the token
  for every relayed request, and tells the relay on a revocation.
- **A Remote revocation is final for the token.** Revoking the device in
  Settings → Remote access, revoking every device or replacing the Remote key
  leaves the token working on the other addresses, but it cannot get a pass
  again. The last two cover every device paired by then, even one that never
  asked for a pass. Otherwise a stolen phone could undo it. They also
  revoke, in the same transaction, every pairing code still waiting: redeeming one
  answers 410 `auth_pairing_expired`, and the administrator shows a new code.
- **The pass is a secret like the token.** It is in one answer, never in a log,
  an audit row or a URL. Someone who steals a token on a plain `http` network
  can also ask for its pass: prefer `https`, and revoke the token of a lost
  device.
- **Audit.** `pairing.created`, `pairing.revoked`, `pairing.used` rows
  (`success`, `failure` with `details.reason` `unknown`, `malformed`, `used`,
  `revoked`, `expired`, `owner_unavailable`, `owner_role`, `scope`,
  `token_limit`; `refused` under ingress; one `delayed`/`refused` row per
  login delay). A successful `pairing.used` row is written as the new token
  (`actor_token_id`) and names the device (`details.device`). Each Remote pass
  is a `remote.device_enrolled` row (`details.origin` `pairing`; `refused` with
  `details.reason` for a revoked device), its end a `remote.device_revoked` row. The
  codes revoked with every Remote device or by a new Remote key have no `pairing.revoked`
  row of their own: the `remote.devices_revoked` or `remote.rotated` row stands for them.
  The new generation the instance starts by itself past 1024 revoked devices refuses
  every paired device and revokes the waiting codes too, but writes no audit row, only
  a log line.
- **Backups.** Pairing codes are never in the JSON backup and are emptied in
  the database download; the device tokens travel in the `api_tokens` section.
  Remote passes never do: a restore gives the instance a new Remote key and turns
  Remote off, so the device asks for a new pass once it is on again. A Remote
  revocation travels with the token: it holds after the restore, unless the
  backup is older than it (a revoked token comes back the same way).
  The hourly housekeeping deletes the codes that hold no token and can no
  longer give one.

## Using the token

- **HTTP:** `Authorization: Bearer mlt_…` on every request. Never in a query
  string or a cookie (ignored). Bearer requests are exempt from the CSRF
  origin rule.
- **WebSocket:** the same header on the `/api/ws` upgrade. The socket gets the
  events its scopes allow (a `read` token gets no direct message), and closes
  with 1008 when the token is revoked.
- **Revocation:** the owner (or an admin) revokes the device in the "API and
  device tokens" list of the settings, or with `DELETE /api/auth/tokens/{id}`; the device
  revokes itself with `DELETE /api/auth/pair/device`. The device then gets
  401 `auth_invalid_credentials`; it should drop the token and offer to pair
  again.
- **503 `auth_unavailable`** (`Retry-After`): the instance could not look the token up (its
  database failed). The token is not refused: keep it and try again. A refused WebSocket upgrade
  (HTTP 403) does not say why: ask over HTTP before dropping a token. An older instance answers
  401 in that case.

## Meshloom Remote

The relay in front of `https://<slug>.meshloom.link` lets no request through
without a device pass, whatever its `Authorization` header. A paired device gets
its own with `POST /api/auth/pair/remote-pass`, then sends both on every request
to the Remote address, WebSocket upgrade included:

```
X-Meshloom-Pass: <client_pass>
Authorization: Bearer mlt_…
```

- Send the pass only to the `url` it came with, never to the other addresses.
- **When to ask.** After pairing, when the instance offers a Remote address or the
  user turns remote access on in the app; again when `expires_at` is less than
  30 days away (the current pass still works, so this can go through Remote); and
  from another address after a 401 below.
- **401 `relay_pass_required`** (from the relay) or **401 `remote_pass_required`**
  (from the instance): the pass no longer works (expired, revoked, a new Remote
  key, a restore). Ask for a new one on a public or LAN address; `remote_device_revoked`
  there means pairing again. Another 401 is about the token, as above.
- Other `relay_*` errors are the relay's: the instance is offline, paused or over
  a limit. The device keeps its pass and tries again later.

The pass itself, the edge lock and its checks: `docs/dev/remote.md`, "Device
passes".

## Wakes

A paired phone can ask to be woken, without any content, while its app is closed. It needs
the `read` scope, Meshloom Community on the instance, and wakes turned on there (the default).

1. `GET /api/push/wake/subscription` tells whether wakes are on (`enabled`) and which address the
   instance holds, as a SHA-256.
2. `POST /api/push/wake/credential` gives what the wake relay asks for. The phone registers at the
   relay itself. When the relay refuses the attestation (`attestation_missing`,
   `attestation_invalid`, `attestation_expired`), ask again, once, with the JSON body
   `{"refused_attestation": "<that attestation>"}`: the instance then gets a new one if it can.
   The body is optional, and an instance that does not know it ignores it.
3. `PUT /api/push/wake/subscription` gives the instance the address the relay answered.
4. `DELETE /api/push/wake/subscription` stops it.

Routes, codes and limits: `docs/dev/wake.md`. The relay side is the wake relay part of the Community
API contract. An instance older than these routes answers 404 or 405 without a coded `detail`: treat
wakes as not available.
