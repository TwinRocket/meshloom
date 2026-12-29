# Database (SQLite)

One SQLite file (`MESHCORE_DATABASE_PATH`, default `data/meshcore.db`) opened by
`app/database.py` (`Database`, module singleton `db`). Like every doc here this is
a hypothesis: the code wins. The table and index lists below are checked against a
freshly migrated database by `tests/test_database_doc.py`; column details are not.

## Connection and pragmas

Set on every connect (`Database._connect_unlocked`): `journal_mode = WAL`,
`synchronous = NORMAL`, `busy_timeout = 5000`, `cache_size = -64000`,
`temp_store = MEMORY`, `auto_vacuum = INCREMENTAL`. `foreign_keys` is OFF while the
schema is created and migrations run (historical table rebuilds), then switched ON
for all application queries. All access goes through one connection and one lock:
`db.tx()` for writes (commit on clean exit, rollback on error) and
`db.readonly()` for reads (no commit). Consume or close cursors before leaving
either block.

Startup order: `SCHEMA_TABLES` (`CREATE TABLE IF NOT EXISTS`), then
`run_migrations`, then `SCHEMA_INDEXES`. A fresh database therefore gets `SCHEMA_TABLES`
(which already includes many columns that migrations added later, for example
`messages.sender_key`, `channels.membership`, `contacts.favorite`) and then every
migration runs on top of it. The final shape is "base schema + all migrations", so
a migration must tolerate columns that `SCHEMA_TABLES` already created. Never read
`SCHEMA_TABLES` alone as the current schema: it is not complete.

## File modes

SQLite creates the database with the process umask and gives `-wal` and `-shm` the
database's mode. On a package install, `meshloom.service` sets `StateDirectoryMode=0750`
and `UMask=0027`; `pkg/nfpm/postinstall.sh` closes the directory of an existing install (root
does not walk it: the `meshloom` user could plant links there), and
`app/services/data_permissions.py` removes the other-account bits from the database, its
companions and `<db>.*` copies at startup, as `meshloom`, before the first connection.
At the plugin `setuid` level the model is `app/plugins/isolation/permissions.py`. Docker and
source installs keep the umask they run with: `data/` belongs to whoever runs them.

## Migrations

- Before opening the database, `Database.connect` calls `app/database_copy.py`: a schema
  above the highest migration stops the start (`SchemaTooNewError`), and pending
  migrations on a populated database make a copy first, or stop the start when it fails
  (`CopyFailedError`). Name, retention, marker file and reasons: the header of that
  module. A failed start is logged by `_lifespan_logging_startup_failure` in
  `app/main.py` (a `StartupRefused` as one line, without a traceback), which closes the
  connection: the aiosqlite worker is not a daemon thread and would hold the process
  alive after uvicorn gave up, so `Restart=` would never fire. A timer ends the process
  with code 3 after 15 s if something else still holds it (a blocked `to_thread`, a
  connection busy on a query). A migration that always fails restarts every 8 s under the
  packaged unit (systemd 257) until `StartLimitBurst=20` in an hour stops it, and Docker
  backs off up to 1 min, without end. Only the first try copies the database. Each try
  then costs about 2.5 s of CPU and what the migrations write before failing: 300 kB for
  a light failure on a 900 MB database, up to what the whole migration set adds (81 MB
  on a 600 MB one).
- One file per version: `app/migrations/_NNN_description.py`, exposing
  `async def migrate(conn)`. The runner (`app/migrations/__init__.py`) discovers
  them by numeric prefix and runs those above `PRAGMA user_version`, in order.
- Numbering is contiguous from 001. The current head is 149 (the value of
  `LATEST_SCHEMA_VERSION` in `tests/test_migrations/conftest.py`).
- Each migration runs in one transaction together with the `user_version` bump; a
  failure rolls both back. `await conn.commit()` inside a migration is a no-op
  (deferred to the runner). A migration that cannot run in a transaction (`VACUUM`,
  `journal_mode`) sets `TRANSACTIONAL = False` and must be idempotent.
- Never rename or delete a migration file. Two files with one number make the
  runner refuse to start (`_refuse_duplicate_numbers`): deployments that keep
  deleted files would otherwise run both.
- A published migration is frozen: hosts ran it, so an edit would leave two databases with
  one schema number. `tests/fixtures/published_migrations.json` lists the sha256 (line
  endings normalised) of every migration shipped by a release or a release candidate, and
  `tests/test_published_migrations.py` fails when one is edited, removed or renumbered, or
  when a new file takes a number already passed. Files it does not list are free to change.
  Fix a published migration with a new one. `publish.sh` adds the new files to the list in
  the release commit, for an rc as for a final (`docs/dev/releasing.md`): never edit it by hand.
- Migrations must tolerate a database where the target table does not exist yet
  (check `sqlite_master`) and a column that is already there (check
  `PRAGMA table_info`), as migration 093 does.

### Adding a migration

1. Create `app/migrations/_104_what_it_does.py` (next number, no gap) with
   `async def migrate(conn)`. Make it idempotent as above.
2. New table or column: the migration creates it for existing databases. Recent
   practice (082-084) also adds it to `SCHEMA_TABLES` in `app/database.py` so fresh
   databases get it directly; either way the migration must check
   `PRAGMA table_info` / `sqlite_master` first, because on a fresh database
   `SCHEMA_TABLES` may already have created it (otherwise: `duplicate column name`
   and the app refuses to start).
3. New index: add it to `SCHEMA_INDEXES` in `database.py` (fresh databases) **and**
   create it in the migration (existing databases).
4. Bump `LATEST_SCHEMA_VERSION` in `tests/test_migrations/conftest.py` and add
   `tests/test_migrations/test_migration_NNN.py` (see the existing ones for the
   build-an-old-schema-then-migrate pattern).
5. Update this file: new table or index entry, columns, writers. The drift test
   fails until the table and index lists match.

## Tables

Timestamps are Unix seconds (INTEGER). Public keys are lowercase hex (migration
014). JSON columns are TEXT. "Written by" names the repository module in
`app/repository/`; the services and routers that call it are the real writers.

### `app_settings`

Single row (`id = 1`, `CHECK (id = 1)`). Holds every user setting, the radio
transport and bound identity, Community state, push/VAPID keys, notification
destinations, telemetry alert rules, auto-update window and the one-shot
"imported legacy env" flags. Many columns hold JSON (blocked lists, push
defaults and overrides, `ui_preferences`, `notification_destinations`,
`telemetry_alert_rules`, tracked telemetry repeaters/contacts, `known_regions`,
`auth_allowed_origins`: the cross-origin sites CORS lets in, kept in memory by
`app/origin_policy.py`; `wifi_prompt_state`: the Wi-Fi prompt state per radio public key, never a
password, outside `AppSettings`; `radio_outage_started_at`: Unix time of the radio outage
that was notified, NULL when none, written by `notifications/radio_watch.py`, outside
`AppSettings`; `radio_offline_grace_s`: the delay before `radio_offline`;
`radio_scheduled_reboot_enabled` / `radio_scheduled_reboot_time`: the optional daily radio
reboot, host local `HH:MM` (migration 147);
`wake_instance_seed` and `wake_enabled` (migration 150): the wake identity seed, same rules as the two above, and the administrator's switch for the wakes of paired phones (on by default, in `AppSettings`, exported; a restore applies only an off; `docs/dev/wake.md`);
`community_region_automatic`: 1 when Community derives `community_iata` from the position, 0
(every existing row) when the user chose it (migration 148, outside `AppSettings`, excluded from backups);
`notification_language`: `auto`, `fr` or `en`, the language of e-mail and Apprise
notifications (migration 111, `app/notifications/AGENTS.md`);
`notification_rules`: the JSON rules of the notification channels (migration 113, written by
the import and by the rules API; outside `AppSettings` for now;
shape in `app/notifications/AGENTS.md`);
`share_enabled`, `share_shorten_mode`, `share_preview_policy`: link and file sharing
(migration 102; migration 144 moves the previews to the default `always` where sharing is off and the terms were never accepted; `GET /api/settings` also returns the computed `share_effective`, true only while
`share_enabled` and the accepted terms are current, never stored); `share_terms_version`, `share_terms_accepted_at` (migration 116): the version of the share
terms accepted in the consent dialog (0 = never; the current one is `SHARE_TERMS_VERSION` in
`services/share.py`) and the Unix time of the acceptance, written by the server only, `excluded`
from backups and reset to 0 in a database copy; `instance_id` (migration 151): the identifier paired devices see (`docs/dev/device-pairing.md`), 32 hex characters created on first use, outside `AppSettings`, excluded from backups and cleared in a database copy; `share_instance_seed`: the sharing identity seed (`services/instance_identity.py`), outside `AppSettings`,
never exported by a backup; `remote_instance_seed` (migration 138): the Meshloom Remote identity
seed, same rules (the rest of the Remote state is in `remote_state`); `store_online`: the Store egress switch, migration 103, on by default since migration 143
(every existing row set to 1), in `AppSettings` (`app/plugins/store_egress.py`), exported, kept in a database copy, and a restore applies only an off; `plugins_paused`, `plugins_paused_at`, `plugins_paused_by`: the global plugin
pause, its Unix time and the user name of who set it (migration 120, `app/plugins/pause.py`,
written only by `PUT /api/plugins/pause`, outside `AppSettings`, excluded from backups).
Most columns were added by migrations (`ALTER TABLE ... ADD COLUMN`). Read and
written through `AppSettingsRepository` (`settings.py`), plus
`RadioTransportRepository` (`radio_transport.py`) and `RadioProxyRepository`
(`radio_proxy.py`) for the radio columns. `StatisticsRepository` (`settings.py`)
only reads, across most tables (messages, raw_packets, contacts, ...). The full column list is
`PRAGMA table_info(app_settings)`; the typed view is `AppSettings` in
`app/models.py`. Settings belong here and in the UI, never in new env vars.

### `contacts`

PK `public_key`. Name, node `type`, `flags`, advertised position (`lat`, `lon`),
`last_advert`, `last_seen`, `last_contacted`, `first_seen`, `on_radio`,
`last_read_at`, `favorite`, `pinned`. Routing: `direct_path*` (learned) and
`route_override_*` (user forced). Written by `ContactRepository` (`contacts.py`)
from advert handling, `radio_sync.py`, the contacts router and backup restore.
Deleted by the user, by the stale-contact purge, and wiped on identity change.
Parent of most child tables below.

### `contact_advert_paths`

Paths over which a contact's adverts were heard: `(public_key, path_hex, path_len)`
unique, `first_seen`, `last_seen`, `heard_count`. FK to `contacts` (cascade).
Written by `ContactAdvertPathRepository.record_observation` (`contacts.py`) from
`packet_processor.py`,
which keeps only the 10 most recent paths per contact.

### `contact_name_history`

Names a contact has used: `(public_key, name)` unique, `first_seen`, `last_seen`.
FK to `contacts` (cascade). Written by `ContactNameHistoryRepository`
(`contacts.py`).

### `contact_groups` and `contact_group_members`

User-defined contact groups (`id`, `name`, `sort_order`, `created_at`) and their
membership (composite PK `(group_id, public_key)`; FKs to `contact_groups` and
`contacts`, both cascade). `ContactGroupRepository` (`contact_groups.py`), used by
the contact-groups router and backup restore.

### `channels`

PK `key`. `name`, `is_hashtag`, `on_radio`, overrides (`flood_scope_override`,
`path_hash_mode_override`), `last_read_at`, `favorite`, `pinned`, `muted`,
`muted_until`, and `membership` (`adopted` or `pending`, see
`services/channel_membership.py`). `ChannelRepository` (`channels.py`). The
radio slot cache is memory-only; `on_radio` is its persisted hint. A mute holds while
`muted = 1 AND (muted_until IS NULL OR muted_until > now)`: `effective_channel_muted`
in Python, `effective_mute_sql` for the Feed filter and the unread counts.

### `messages`

One row per stored message. `type` is `PRIV` (direct message, `conversation_key`
= the contact's public key) or `CHAN` (channel message, `conversation_key` = the
channel key). `text`, `sender_timestamp`, `received_at`, `paths` (JSON),
`txt_type`, `signature`, `outgoing`, `acked`, `sender_name`, `sender_key`,
`packet_hash`, `observer_reach_eligible`, `transport_code`, `region`.
Deduplication is by unique partial indexes, not table constraints
(`idx_messages_dedup_null_safe` for channels, `idx_messages_incoming_priv_dedup`
for incoming DMs). Written by `MessageRepository` (`messages.py`) through
`services/messages.py` and `services/dm_ingest.py`, fed by `packet_processor.py`
and the send routes. No automatic retention. Deleted one message at a time by
the user, and wiped on identity change.

### `raw_packets`

Every received packet, kept so it can be decrypted later: `timestamp`, `data`
(BLOB), `payload_hash` (BLOB, unique), `payload_type` (INTEGER: the header's payload type, `-1`
when the header does not parse, NULL while not classified; migration 133), `message_id`
(FK to `messages`, `ON DELETE SET NULL`). Written by `RawPacketRepository` (`raw_packets.py`) in
`packet_processor.py`. Retention: opt-in `raw_packet_retention_days` prunes
undecrypted rows (`message_id IS NULL`) older than that in batches; decrypted
rows are never pruned by it. The packets maintenance route can also prune undecrypted rows on request and
purge rows linked to messages. Wiped on identity change.

`payload_type` serves `GET /api/packets/history` with a `payload_type` filter (the Feed's control
history, `#raw`): migration 133 adds the column and the index `(payload_type, timestamp)` but
backfills nothing (one transaction over a large table is not safe on a Raspberry Pi). The lifespan
starts `backfill_payload_types` (`repository/raw_packets.py`) in the background: it reads the first
byte of the next 2 000 unclassified rows by `id`, writes them in its own short transaction, and
yields the connection; a restart resumes on the rows still NULL (one index seek when none is left), and `create()` classifies new rows
on insert. While any row is NULL, `list_history` keeps the old path (parse each header, scan capped
by `max_scan`, `truncated`); once none is left it runs one bounded query per requested type on the
index and merges them newest first (`scanned` = rows returned, `truncated` always false).

### `repeater_telemetry_history` and `contact_telemetry_history`

Time series of telemetry snapshots: `public_key`, `timestamp`, `data` (JSON).
FK to `contacts` (cascade). Written by `RepeaterTelemetryRepository` and
`ContactTelemetryRepository` (`repeater_telemetry.py`, `contact_telemetry.py`).
Each insert prunes that key's rows older than 30 days and keeps at most 1000
rows per key. Wiped on identity change.

### `repeater_pane_cache`

Last answer of each repeater admin pane (`status`, `neighbors`, `acl`, ...):
PK `(public_key, pane)`, `data` (JSON), `fetched_at`. FK to `contacts`
(cascade). `RepeaterPaneCacheRepository`, written by the repeaters router. Reads
ignore entries older than 7 days; rows are replaced, and deleted per contact.

### `telemetry_alert_state`

Per-contact, per-rule alert bookkeeping: PK `(public_key, rule_id)`,
`consecutive_misses`, `last_fired_at`, `last_value`. FK to `contacts` (cascade).
`TelemetryAlertStateRepository`, used by `app/telemetry_alerts.py`.

### `directory_hop_cache`

Cache of resolved path-hop prefixes (Community directory and others): PK
`(prefix, hash_width)`, `name`, `source`, `expires_at`, `public_key`, `lat`,
`lon`. `DirectoryHopCacheRepository` (`directory.py`), filled by `services/directory.py`.
Rows are ignored once `expires_at` has passed; the whole table is wiped on
demand and on identity change.

### `fanout_configs`

One row per fanout integration (MQTT, webhooks, Apprise, SQS, map upload; no `bot` row since migration 122):
PK `id` (text), `type`, `name`, `enabled`, `config` (JSON), `scope` (JSON),
`sort_order`, `created_at`. The secret keys of `config` are sealed `v1:` tokens since
migration 129. `FanoutConfigRepository` (`fanout.py`), used by the fanout
manager and its router. See `app/fanout/AGENTS.md`.

### `notification_channels`

One row per notification channel (migration 113): PK `id` (`builtin:push`,
`legacy:email|webhook|apprise` from the import, else `<type>-<8 hex>`; an id is never
reused), `type` (immutable: `web_push`, `email`, `webhook`, `apprise`), `preset`, `name`,
`enabled`, `language` (`auto`, `fr`, `en`), `config` (JSON, public fields), `secrets`
(JSON, each value a `v1:` AES-256-GCM token since migration 129, see `app/AGENTS.md`, "Secrets at rest"; never returned by any read path),
`allow_private_network`, `include_message_text`, `verify_tls`, `quiet_hours_exempt`,
`rate_per_min`, `rate_per_hour`, `rate_per_day` (NULL: the type's default), `sort_order`,
`created_at`, `last_ok_at`, `last_error`, `failure_count`, `paused_until`,
`template_dm`, `template_channel` (migration 130), `heartbeat_interval_s` (0 = off, else 300..86400)
and `heartbeat_method` (`GET`/`POST`) (migration 131; the optional ping URL is the `heartbeat_url`
key of `secrets`, not a column) and `digest_interval_s` (0 = off, else 300..86400; migration 132).
`NotificationChannelRepository` (`notification_channels.py`).

### `notification_deliveries`

The delivery journal: `id`, `channel_id`, `event`, `dedup_key` (hashed), `status`, `error`,
`attempts`, `created_at`. Never the text. At most 200 rows per channel (trimmed at each
insert, and by the daily `prune_deliveries()`, which also drops a deleted channel's rows).
Index `idx_notification_deliveries_channel`. `NotificationJournalRepository`.

### `notification_counters`

Successful sends per channel and hour: PK `(channel_id, hour)`, `sent`. Written in batches.

### `notification_state`

Small state with an expiry: PK `key`, `value`, `expires_at`. Keys: `dedup:<channel>:<dedup_key>`
and `dedup:urgent:<channel>:<dedup_key>` (the dispatcher's persisted dedup, 24 h, written in
batches), the pending secrets of a restored channel, and the quiet-hours counters
`quiet:<channel>[@<account>]:<event>:<conversation>` and, for what the global pause held,
`pause:...` of the same shape, `digest:<channel>[@<account>]:<event>:<conversation>` for a channel in digest mode and its `digest_due:<channel>` row (epoch of the next summary) (no expiry: the digest takes and deletes them; `builtin:push@<user id>` or `@d` count per wanted account). Expired rows are
pruned hourly by the dispatcher.

The delivery cards' exact 24 h figures are keys `stat:<status>:<epoch hour>:<channel>`
for `suppressed_quiet` and `aggregated`, incremented in the transaction that inserts the journal
rows and expiring 25 h after their hour (`NotificationJournalRepository.window_totals`).

### `push_subscriptions`

Web Push subscriptions: PK `id`, `endpoint` (unique), `p256dh`, `auth`, `label`,
`language`, `created_at`, `last_success_at`, `failure_count`, `user_id` (migration 118,
FK `users(id)` `ON DELETE CASCADE`: the owning account; deleting it deletes its devices,
while an accounts restore unowns them first and then gives each back to the account of
the same username, `restore_users`; the full backup carries the owner's username).
Migration 118 gave the existing rows to the first administrator
(lowest id, an enabled one first); a row left unowned (no account yet, or after an accounts
restore) counts as that administrator's when read (`_OWNER_SQL`, no write);
`UserRepository.delete` deletes the account's rows explicitly too.
`PushSubscriptionRepository` (`push_subscriptions.py`), used by `app/push/`.
A subscription is deleted once `failure_count` reaches 15 consecutive failures,
or at once when its push service answers 404 or 410. A 401 or 403 is not counted.

### `user_notification_rules`

One account's notification choices for its own Web Push devices (migration 123):
PK `user_id` (FK `users(id)` `ON DELETE CASCADE`), `rules` (JSON, `{"version": 1, "events":
{id: bool}, "contact_types": {kind: bool}, "conversations": {state_key: bool}, "pause":
{"until": int | null}}`, `app/notifications/user_rules.py`; the last two keys,
need no migration), `updated_at`.
An account with no row follows `app_settings.notification_rules`, which are the admin defaults;
migration 123 writes no row, so an upgrade changes nothing. `UserNotificationRulesRepository`
(`user_notification_rules.py`) keeps the non-empty rows in memory (dropped by every write and
by `notification_channels.invalidate_cache()`). The full backup carries them in the
`notification_user_rules` section (`restore_with="users"`, keyed by account id like
`api_tokens`); the SQLite snapshot keeps the table.

### `users`

Local accounts (migration 101; model and rules in `docs/dev/auth.md`): PK `id`
(`AUTOINCREMENT`, never reused, so audit rows never point at a later account),
`username` (display form), `username_key` (unique: NFKC + case folding, so two
names that differ only by case clash), `display_name`, `password_hash` (argon2id
encoded string, NULL for ingress and kiosk identities), `role`
(`admin`/`member`/`viewer`/`kiosk`, CHECK), `provider` (`local`/`ingress`/`system`,
CHECK), `external_id` (unique per provider), `disabled`, `must_change_password`,
`totp_secret` (base32, set at enrolment, kept pending until the first code),
`totp_enabled_at` (NULL: no second factor), `totp_last_counter` (last accepted
30 s step: a code for it or an earlier one is refused), `created_at`,
`updated_at`. `UserRepository`, `TotpRepository` (`auth.py`); TOTP rules in
`app/auth/totp.py`.

### `sessions`

Login sessions: PK `id` (random, not a secret), `user_id` (FK `users(id)`,
cascade), `token_hash` (unique, SHA-256 hex of the cookie secret; the secret is
never stored), `created_at`, `last_seen_at` (written at most once a minute),
`expires_at`, `ip`, `user_agent`, `via`, `revoked_at`, `remember` (migration 117: 1 for a long
session, 0 for a browser-session login with a short sliding expiry; default 1). At most 50 active per user
(creating one more revokes the oldest). `AuthSessionRepository` (`auth.py`).

### `api_tokens`

API and device tokens (migration 108, `app/auth/providers/token.py`,
`docs/dev/auth.md`, "API and device tokens"): PK `id` (random, not a secret,
the `actor_token_id` of audit rows), `user_id` (FK `users(id)`, cascade), `name`,
`token_hash` (unique, SHA-256 hex of the `mlt_…` secret; the secret is never
stored), `scopes` (JSON list of permissions, within the owner's role),
`created_at`, `last_used_at` (written at most once a minute), `expires_at`
(NULL: never), `revoked_at`, `origin` (`ui`/`pairing`, CHECK), `remote_revoked_at` (migration 149: since when
the token of a paired device gets no Remote pass any more, `docs/dev/remote.md`, "Paired devices"). At most 100 live
per user. Revoked and expired rows stay, so a later use is audited.
`ApiTokenRepository` (`auth.py`).

### `pairing_codes`

Device pairing codes (migration 112, `app/auth/pairing.py`,
`docs/dev/device-pairing.md`): PK `id` (random, not a secret), `code_hash`
(unique, SHA-256 hex of the `mlp_…` code; the code is never stored),
`created_by` (FK `users(id)`, cascade: the account the device token will
belong to), `label`, `scopes` (JSON list, within the creator's role), `urls`
(JSON list, the addresses of the QR payload), `created_at`, `expires_at` (at
most 10 minutes after creation), `used_at` (NULL until spent; a code works
once), `revoked_at` (cancelled, or every Remote device revoked or the Remote key replaced
meanwhile), `token_id` (FK `api_tokens(id)`, `SET NULL`: the device
token it gave), `device_name`, `extensions` (the opaque JSON object the device
sent, for linked keys). At most 10 pending per user. The hourly housekeeping
deletes rows that hold no token and can no longer give one. Never in the JSON
backup; emptied in the database download. `PairingCodeRepository` (`auth.py`).

### `recovery_codes`

TOTP recovery codes (migration 109, `app/auth/totp.py`, `docs/dev/auth.md`,
"Second factor"): PK `id`, `user_id` (FK `users(id)`, cascade), `code_hash`
(argon2id of the code; the code is never stored), `created_at`, `used_at`
(NULL until spent; a code works once). Ten per enrolment, replaced together
by a regeneration, deleted when the factor is removed. In the JSON full backup
only inside the `users` section; emptied in the database download.
`TotpRepository` (`auth.py`).

### `webauthn_credentials`

Passkeys (migration 110, `app/auth/webauthn.py`, `docs/dev/auth.md`,
"Passkeys"): PK `id`, `user_id` (FK `users(id)`, cascade), `credential_id`
(BLOB, unique across accounts), `public_key` (BLOB, the COSE key; no secret is
stored), `sign_count` (the authenticator's counter, stored after each use with a
conditional `UPDATE`), `transports` (JSON list), `aaguid`, `name` (1-64
characters), `backup_eligible` and `backed_up` (synced passkey flags),
`created_at`, `last_used_at`. At most 20 per account. In the JSON full backup
only inside the `users` section; kept in the database download (public keys).
`PasskeyRepository` (`auth.py`).

### `auth_audit`

Audit trail (`app/auth/audit.py`, `docs/dev/auth.md`, "Audit log"): PK `id`, `ts`, `actor_user_id`, `actor_token_id`
(no foreign keys: a row outlives its actor), `action`, `target`, `ip`, `via`,
`outcome`, `details` (JSON; the repository refuses keys that name a secret).
Retention `auth_settings.audit_retention_days` (366 by default).
`AuthAuditRepository` (`auth.py`).

### `auth_settings`

Single row (`id = 1`) of access settings, kept out of `app_settings` so no auth
secret reaches `AppSettings`: `trusted_networks` (JSON `[{cidr, user_id}]`),
`trusted_proxies` (JSON CIDR list), `public_urls` (JSON), `host_guard_mode`
(`observe`/`enforce`), `ingress_default_role` (`member`), `session_lifetime_days`
(30; 1 to 365 through `PATCH /api/auth/settings`), `audit_retention_days` (366), `lan_login_free` (migration 136, off: the trusted network rules apply only once an admin turns it on; migration 136 also drops the 4.x `basic_imported` column), `ingress_admin_granted` (migration 107: the first Home
Assistant identity was made admin; never cleared), `require_2fa_for_admins`
(migration 109, off: admins with a password and no second factor reach only the
enrolment routes), `device_cookie_key` (migration 119: hex HMAC-SHA256 key of the
known-device cookies, NULL until first use, replaced by `meshloom-admin
rotate-device-key`, cleared in the SQLite download), `addresses_identify_clients`
(migration 134, off: under Docker without a trusted proxy the per-IP login rules
apply only when it is on, `docs/dev/auth.md`, "Login delays"), and the IP ban
settings of migration 135: `ip_ban_enabled` (1), `ip_ban_max_failures` (10, 3 to
1000), `ip_ban_window_minutes` (10, 1 to 1440), `ip_ban_duration_minutes` (60, 1
to 43200), and `ip_ban_max_duration_minutes` (migration 137: 1440, 1 to
43200, the cap of an escalating ban) (`docs/dev/auth.md`, "IP ban"). The CORS list stays `app_settings.auth_allowed_origins`.
`AuthSettingsRepository` (`auth.py`).

### `ip_bans`

Addresses banned after repeated failed sign-ins (migration 135, `app/auth/ip_ban.py`,
`docs/dev/auth.md`, "IP ban"): PK `address` (an IPv4 address or an IPv6 /64 such
as `2001:db8:1:2::/64`), `banned_at`, `expires_at` (epoch seconds), `failures`,
`route`, `strikes` (migration 137: how many bans in a row, 1 for a first
one; it doubles the next ban's length). An expired row is ignored by the gate and
the listing but kept 7 days (`STRIKE_MEMORY_S`) for its strikes, then purged on
the next ban; the table holds at most 10,000 rows (oldest expiry dropped first). `IpBanRepository` (`ip_ban.py`).
Excluded from backups.

### `ip_ban_whitelist`

Networks the IP ban never touches (migration 135): PK `network` (a canonical
CIDR), `note` (at most 200 characters), `created_at`. At most 256 rows. Managed
from Settings > Access, `/api/auth/ban-whitelist` and `meshloom-admin whitelist`.
`IpBanRepository` (`ip_ban.py`). Excluded from backups.

### `oidc_provider`

The OpenID Connect provider of Settings → Connection (migration 140,
`app/auth/oidc.py`, `docs/dev/auth.md`, "OpenID Connect"), one row (`id = 1`):
`enabled` (0 by default), `preset` (`generic`, `google`, `discord`, `keycloak`: the
form's prefill, no behaviour), `label` (the login button, at most 64 characters),
`issuer`, `client_id`, `client_secret` (a `v1:` token of `app/secret_store.py`, AAD
`oidc_provider:1:client_secret`; NULL when none; never answered by the API, cleared in
the SQLite download), `scopes` (space separated, `openid` first), `token_auth_method`
(`client_secret_basic` or `client_secret_post`), `auto_create` (0: only linked accounts
sign in; 1: an unknown identity gets a new `viewer`), `allow_private_network` (0: https
to a public address only; 1: a provider on the local network, http allowed there),
`updated_at`. `OidcProviderRepository` (`oidc.py`). Excluded from backups.

### `oidc_links`

Which external identity signs in which local account (migration 140): PK `id`,
`user_id` (FK `users(id)`, cascade; also deleted by `UserRepository.delete` and by an
accounts restore), `issuer` (the provider it was written for), `subject` (the
provider's `sub`; NULL for an e-mail link until its first sign-in records it),
`email` (lowercased; matched against a verified e-mail claim only), `created_at`,
`last_login_at`. Unique `(issuer, subject)` and `(issuer, email)`; at least one of
the two is set. Index `idx_oidc_links_user`. At most 1000 rows.
`OidcLinkRepository` (`oidc.py`). Excluded from backups.

### `email_sign_in`

The SMTP profile of the e-mail code and sign-in links (migration 141,
`app/auth/email_factor.py`, `docs/dev/auth.md`, "E-mail code and sign-in links"), one
row (`id = 1`): `channel_id` (the `notification_channels` id of a native `email`
channel, at most 64 characters; NULL: none, both features refused), `updated_at`. No
foreign key: a deleted or unusable channel makes the features unavailable.
`EmailSignInRepository` (`email_factor.py`). Excluded from backups.

### `user_email_factor`

One row per account that gave an address (migration 141): PK `user_id` (FK `users(id)`,
cascade; also deleted by `UserRepository.delete` and by an accounts restore), `address`
(verified, trimmed, one recipient, at most 254 characters), `otp_enabled` (0/1: the
e-mail code after the password), `magic_link_enabled` (0/1: sign-in links),
`verified_at`, `updated_at`. Every write also moves `users.updated_at`. Codes and links
are never stored (memory only). `EmailFactorRepository` (`email_factor.py`). Excluded
from backups.

### `remote_state`

Meshloom Remote of this instance (migration 138, `app/services/remote.py`,
`docs/dev/remote.md`), one row (`id = 1`): `enabled` (the opt-in, 0 by default),
`slug`, `hostname`, `relay_url` and `registered_at` (the registration, empty while
unregistered), `gate_gen` (the device pass generation, bumped by "revoke every
device"), `last_error` (the last registry error code). `RemoteRepository`
(`remote.py`). Excluded from backups, emptied in a database copy and by every restore.

### `remote_devices`

Devices holding a Remote pass (migration 138): PK `id` (the pass `sub`, 22 base64url
characters), `user_id` (the account the device belongs to, the pass `uid`), `kind`
(`browser` or `client`), `label`, `origin` (`qr`, `approval`, `client`, `pairing`), `gen` (the
generation its pass was signed in), `created_at`, `pass_expires_at` (of its latest pass, moved
by a renewal), `last_seen_at` (the last relayed use, written at most once per 5 minutes; for
display only, `docs/dev/remote.md`, "Last seen"), `revoked_at`, `token_id` (migration 149: the
device token of a paired device, unique, NULL for the others; `docs/dev/remote.md`, "Paired devices"). A revoked row of the current generation is in the relay's revoked list
while its pass may still be presented. `RemoteRepository` (`remote.py`). Excluded from
backups, emptied in a database copy and by every restore. That a paired device
was revoked is also on its token (`api_tokens.remote_revoked_at`), which stays.

### `remote_enroll_tokens`

Enrolment tokens issued for a QR code (migration 138): PK `jti`, `user_id`, `gen`,
`created_at`, `expires_at` (15 min), `used_at` (single use). Expired rows are dropped
when the next one is issued. `RemoteRepository` (`remote.py`). Excluded from backups,
emptied in a database copy and by every restore.

### `community_attestations`

The last Community attestation of each instance key (migration 142,
`app/services/community_attestation.py`, `docs/dev/community-client.md`, "Attestations"): PK
`audience` (`links`, `remote` or, since migration 150, `wake`, CHECK), `instance_key` (the attested key of that service,
64 uppercase hex; a row of another key is never sent), `token` (the attestation, at most
2048 characters, never logged), `issued_at` and `expires_at` (Community's unix seconds),
`fetched_at`. Kept so a restart does not ask Community again. Cleared when Community is
turned off. `CommunityAttestationRepository` (`community_attestations.py`). Excluded from
backups, emptied in a database copy and by every restore.

### `wake_subscriptions`

The wake address of each paired phone (migration 150, `docs/dev/wake.md`): PK `token_id` (the
device token, `ON DELETE CASCADE`), `endpoint` (unique, a secret: never logged nor returned),
`expires_at` (the relay's, 30 days at most), `created_at`. Rows go with the token, at their expiry (hourly step), when wakes are turned
off, or when the relay says the address is gone. `WakeSubscriptionRepository`
(`wake_subscriptions.py`). Excluded from backups, emptied in a database copy.

### `send_keys`

The `Idempotency-Key` of each send (migration 151, `app/services/send_once.py`): PK
`(user_id, key)` (`user_id` FK `users(id)`, cascade), `request_sha256` (route, key and request:
never the text), `created_at`, `message_id` (what the send stored) or `error` (JSON
`{status, detail}` of the refusal it ended with); neither while it runs, or when it was cut
short. Dropped after 24 hours (at the next use of a key, and hourly), at most 2000 per account.
`SendKeyRepository` (`send_keys.py`). Excluded from backups, emptied in a database copy.

### `channel_slot_clears_pending`

Keys of deleted channels whose radio slots are not known to be empty yet (migration 145).
PK `key`. Written in the transaction that deletes the channel and dropped once the
slots are emptied. Otherwise (radio away or silent, a slot not read or cleared, an interruption)
the next connect sync (`radio_sync.sync_and_offload_channels`) empties such a slot without
adopting the channel, unless the channel was added back since, and drops the row once every
slot was read. The drain of queued messages does not adopt such a key either.
`ChannelRepository` (`channels.py`). Holds channel keys: excluded from backups, emptied in a
database copy.

### `plugins`

Plugin instances (migration 103; model and rules in `docs/dev/plugins.md`, "Data
model"): PK `instance_id` (uuid), `plugin_id` (the manifest id; several instances
share one), `label`, `kind` (`bundled`/`store`/`custom`/`local`, CHECK), `version`,
`enabled`, `manifest`, `config_schema` (the plugin's `config.schema.json`: its
`writeOnly` fields are the secrets), `config` (never a secret), `scope`, `granted_permissions`,
`quotas` (JSON), `auto_update`, `source` (a local plugin's code), `archive_sha256`,
`repository`, `installed_at`, `updated_at`, `status`, `last_error`, `attention`
(JSON, NULL when nothing to review), `sort_order`. `PluginRepository` (`plugins.py`).
Migration 122 fills it with the converted bots (`docs/dev/plugins.md`, "Legacy bots").

### `plugin_kv`

Per-instance key-value store: PK `(instance_id, key)`, `value` (JSON), `updated_at`.
No foreign key: uninstalling with "keep data" leaves the rows, owned by a
`plugin_kept_data` record. `PluginKvRepository` (`plugins.py`).

### `plugin_secrets`

Values of the config schema's `writeOnly` fields: PK `(instance_id, field)`, `value`,
`updated_at`. Stored in clear until the Notifications key file exists; never returned
by the repository except `config_for_init()`, never exported, emptied in the database
download. `PluginRepository` (`plugins.py`).

### `plugin_kept_data`

Owners of the data an uninstall with "keep data" left behind (migration 125):
PK `instance_id` (the uninstalled instance), `plugin_id`, `kind`, `repository` (NULL for
bundled), `kept_at` (Unix seconds). A reinstall of the same `plugin_id` + `kind` +
`repository` (never `local`) takes the `plugin_kv` rows and the secrets whose field is
still in the schema; the record is deleted. The hourly cleanup deletes records older
than 90 days together with their `plugin_kv` and `plugin_secrets` rows, and records any
untracked orphan it finds (migration 125 records the orphans of earlier uninstalls with
an empty `plugin_id`, which nothing reattaches). Holds no secret: excluded from the JSON
backup (a JSON restore reuses a kept id only for the same owner), kept in the database
download. `PluginKeptDataRepository` (`plugins.py`).

### `store_repositories`

Custom GitHub repositories of the Store (migration 126): PK `repository`
(lowercase `owner/name`), `display_name` (the case GitHub gives), `added_at`,
`checked_at` (Unix seconds of the last check), `last_error` (error code of the last
check, NULL when it succeeded), and the last good release: `tag`, `plugin_id`,
`version`, `manifest` (JSON), `archive_sha256`, `archive_size`, and `config_schema`
(the archive's `config.schema.json` as JSON or NULL, migration 127: the
update list diffs it without a download; NULL for a release cached before 127), and
`readme` (the archive's README files as JSON `{lang: text}` or NULL, migration 128: the
Store page shows it before the install; NULL for a release cached before 128). A
failed check keeps the last good release. Written only by `app/plugins/custom_repos.py` (add, refresh, remove);
removing a row never touches installed instances. Excluded from the JSON backup, kept in
the database download (no secret).

### `plugin_send_quota`

Send counters of the plugin `messages.send` capability (migration 105): PK
`(instance_id, period)`, `period` (`hour` or `day`, CHECK), `period_start` (Unix
seconds of the fixed window), `count`. A row whose `period_start` is not the current
window reads as zero. Runtime state: excluded from every backup, removed with the
instance. `PluginSendQuotaRepository` (`plugins.py`), rules in `app/plugins/quotas.py`.

### `fanout_configs_bots_archive`

The 4.18.x bots, copied by migration 122 from `fanout_configs` before they were
converted into local `plugins` rows and deleted from `fanout_configs`: the same columns
(`id`, `type`, `name`, `enabled`, `config`, `scope`, `sort_order`, `created_at`). Nothing
reads it; it exists to recover a conversion and is purged after 5.2.0. Excluded from every
backup and from `/api/debug`.

### `plugin_uids`

The uid of each plugin instance under the `setuid` isolation level (migration 121):
PK `instance_id`, `uid` (UNIQUE, CHECK `> 0`, from 40000-49999), `allocated_at`
(Unix seconds). No foreign key: a row outlives its instance until the files its uid left
in the shared temporary directories are purged, then it is deleted
(`PluginUidRepository`, `app/plugins/host.py`). Host state: excluded from every backup. The
same uid is also leased host-wide in the shared temp dirs (`app/plugins/isolation/uid_lease.py`),
keyed by `<data dir>/plugin-install-id`.

### `plugin_send_guard`

Send guards of the plugin `messages.send` capability, for all instances together
(migration 106): PK `(scope, subject)`. `instance` (subject `""`) and `destination`
(`channel:<KEY>` or `contact:<key>`) hold an hourly window in `period_start` (Unix
seconds) and `count`; a row of another window reads as zero. `cooldown` (subject
`<instance_id>|<sender>`) and `quiet` (`<instance_id>|<destination>`) hold the time of
the last reply or send in `period_start`; stamps older than their window are deleted at
the next send. Runtime state: excluded from every backup; an instance's stamps go with it.

### `plugin_send_limits`

The limits the user lowered (migration 106): PK `name` (`instance_per_hour`,
`channel_per_hour`, `contact_per_hour`, CHECK), `value` (at least 1). A missing row is the
default; a value above the default reads as the default. `PluginSendGuardRepository`
(`plugins.py`), rules in `app/plugins/quotas.py`.

## Relationships

All foreign keys point at `contacts(public_key)` (children: advert paths, name
history, both telemetry histories, pane cache, alert state, group members, all
`ON DELETE CASCADE`), at `contact_groups(id)` (members, cascade) or at
`messages(id)` (`raw_packets.message_id`, `SET NULL`), plus `sessions.user_id`,
`api_tokens.user_id`, `recovery_codes.user_id`, `webauthn_credentials.user_id` and `pairing_codes.created_by` on `users(id)` (cascade), and `pairing_codes.token_id` on `api_tokens(id)` (`SET NULL`). `messages.conversation_key`
and `messages.sender_key` are plain text, not foreign keys: a message outlives its
contact or channel. Enforcement requires `PRAGMA foreign_keys = ON`, which
`Database` sets after migrations (migration 049 rebuilt the tables with cascades).

## Indexes

Created by `SCHEMA_INDEXES` after migrations (and by some migrations for existing
databases). The current set:

| Index | On |
|---|---|
| `idx_api_tokens_user` | `api_tokens(user_id, created_at)` |
| `idx_contact_advert_paths_recent` | `contact_advert_paths(public_key, last_seen DESC)` |
| `idx_contact_group_members_key` | `contact_group_members(public_key)` |
| `idx_contact_name_history_key` | `contact_name_history(public_key, last_seen DESC)` |
| `idx_contact_telemetry_pk_ts` | `contact_telemetry_history(public_key, timestamp)` |
| `idx_auth_audit_ts` | `auth_audit(ts)` |
| `idx_pairing_codes_user` | `pairing_codes(created_by, created_at)` |
| `idx_recovery_codes_user` | `recovery_codes(user_id)` |
| `idx_webauthn_credentials_user` | `webauthn_credentials(user_id)` |
| `idx_ip_bans_expires` | `ip_bans(expires_at)` |
| `idx_remote_devices_user` | `remote_devices(user_id)` |
| `idx_remote_devices_token` | unique, `remote_devices(token_id)` where not NULL |
| `idx_contacts_type_last_seen` | `contacts(type, last_seen)` |
| `idx_messages_chan_unattributed_sender` | `messages(sender_name)` where `CHAN` and `sender_key IS NULL` |
| `idx_messages_dedup_null_safe` | unique, `messages(type, conversation_key, text, COALESCE(sender_timestamp, 0))` where `CHAN` |
| `idx_messages_incoming_priv_dedup` | unique, `messages(type, conversation_key, text, COALESCE(sender_timestamp, 0), COALESCE(sender_key, ''))` where incoming `PRIV` |
| `idx_messages_packet_hash` | `messages(packet_hash)` where not null |
| `idx_messages_pagination` | `messages(type, conversation_key, received_at DESC, id DESC)` |
| `idx_messages_received` | `messages(received_at)` |
| `idx_messages_sender_key` | `messages(sender_key)` |
| `idx_messages_type_received_conversation` | `messages(type, received_at, conversation_key)` |
| `idx_messages_feed_type` | `messages(type, received_at)` |
| `idx_messages_feed_outgoing` | `messages(outgoing, received_at)` |
| `idx_messages_feed_type_outgoing` | `messages(type, outgoing, received_at)` |
| `idx_messages_unread_covering` | `messages(type, conversation_key, outgoing, received_at)` |
| `idx_notification_deliveries_channel` | `notification_deliveries(channel_id, created_at)` |
| `idx_plugins_plugin_id` | `plugins(plugin_id)` |
| `idx_push_subscriptions_user` | `push_subscriptions(user_id)` |
| `idx_raw_packets_message_id` | `raw_packets(message_id)` |
| `idx_raw_packets_payload_hash` | unique, `raw_packets(payload_hash)` |
| `idx_raw_packets_payload_type_timestamp` | `raw_packets(payload_type, timestamp)` |
| `idx_raw_packets_timestamp` | `raw_packets(timestamp)` |
| `idx_repeater_pane_cache_pk` | `repeater_pane_cache(public_key)` |
| `idx_repeater_telemetry_pk_ts` | `repeater_telemetry_history(public_key, timestamp)` |
| `idx_send_keys_created` | `send_keys(created_at)` |
| `idx_sessions_expires` | `sessions(expires_at)` |
| `idx_sessions_user` | `sessions(user_id, created_at)` |

## Retention and maintenance

- Housekeeping loop (`services/stale_contacts.py`, hourly): purge non-favorite
  contacts not heard for `stale_contact_days` (off at 0); prune undecrypted raw
  packets older than `raw_packet_retention_days` (off at 0); then a bounded
  `PRAGMA incremental_vacuum` (2048 pages) so freed pages return to the OS.
  The same pass deletes expired and revoked `sessions`
  (`app/auth/sessions.py`, `purge_sessions`), always.
- Inline caps: telemetry histories (30 days, 1000 rows per key), advert paths (10
  per contact), push subscriptions (15 failures), pane cache (7 days on read),
  hop cache (`expires_at` on read).
- Identity change (`wipe_mesh_identity_data` in `services/radio_identity.py`, when the user
  adopts a different radio key and confirms the wipe) wipes `raw_packets`, `messages`, `contacts` (and so their children),
  `contact_groups`, `directory_hop_cache` and both telemetry histories. In the same
  transaction it resets `channels.last_read_at` and `channels.on_radio`, and in
  `app_settings` resets `last_message_times`, `last_advert_time`, empties
  `tracked_telemetry_repeaters` and `tracked_telemetry_contacts`, and strips the
  `contact-*` entries from `push_conversations` and `push_conversation_overrides`.
  A new setting keyed by contact must be added to that reset.
- `auth_audit` rows past `auth_settings.audit_retention_days` (366 by default) are
  deleted by `purge_audit()` (`app/auth/audit.py`) in the hourly housekeeping loop
  (`app/services/stale_contacts.py`).
- `ip_bans` rows that ended more than 7 days ago are deleted when a new ban is
  written; a more recent ended row is only read for its `strikes`.
- Everything else (messages, channels, fanout configs) is kept until the user
  deletes it.

## Backups

Three kinds, all in `services/backup.py` (details, coverage and the restore
order in `app/AGENTS.md`, "## Backups"):

- An SQLite file snapshot via the SQLite backup API (`write_sqlite_backup`,
  `GET /settings/backup/database`), never restored from the UI. The private key
  is not in the database, so not in the snapshot. In the copy (never the live
  database) every `app_settings.*_seed` column, the BLE PIN, the
  previous-transport snapshot, the password and TOTP secrets of `users` and
  `auth_settings.device_cookie_key` are set to NULL, `sessions`,
  `recovery_codes`, `pairing_codes`, `plugin_secrets` and the three `remote_*` tables are
  emptied, the consent `share_enabled` and the share terms acceptance (`share_terms_version`, `share_terms_accepted_at`) are set to 0, and a one-row
  `meshloom_backup_snapshot` marker table is added: a database
  that starts with it is a restored snapshot, so startup runs the restore hooks
  and drops it (`docs/dev/backup.md`). A fresh database never has it.
- `meshloom-backup-v1` (`export_json` / `restore_json`, `GET
  /settings/backup/json`): contacts, channels, settings and groups, Meshloom
  data only. It never holds the radio private key.
- The full backup `meshloom-backup-v2` (`POST /settings/backup/export`): the v1
  fields plus the radio identity (private key), the radio settings, the Wi-Fi
  credentials (password in clear, or an open network Meshloom recorded in
  `app_settings.wifi_prompt_state`) and `meshloom_extra` (integrations, VAPID keys
  and push subscriptions, the radio proxy, settings outside v1). It may be wrapped in a passphrase envelope
  (`services/backup_crypto.py`). Radio reads and writes live in
  `services/backup_radio.py`, the identity decision, inspect and the restore job
  in `services/backup_restore.py`. Optional named `sections` added by other
  features, and the restore hooks: `docs/dev/backup.md`.

## Keeping this file honest

`tests/test_database_doc.py` builds a fresh database, then fails when a table or
an index exists in the schema but not in this file (a `### ` heading with the table
name, an index row in the table above), or the other way round. It does not check
columns: when you add one, update the table's prose by hand.
