"""Migration 150: content-less wakes of paired phones (``docs/dev/wake.md``).

- ``app_settings.wake_instance_seed`` (``TEXT DEFAULT ''``): the wake instance identity seed
  (``app/services/instance_identity.py``), created at the first wake credential.
- ``app_settings.wake_enabled`` (``INTEGER DEFAULT 1``): the administrator's switch.
- ``wake_subscriptions``: one wake address per device token. It goes with its token.
- ``community_attestations``: the audience ``wake`` joins ``links`` and ``remote``. SQLite cannot
  change a CHECK, so the table is rebuilt with its rows.

Each part is skipped when its table does not exist. Idempotent.
"""

import logging

import aiosqlite

logger = logging.getLogger(__name__)

_SUBSCRIPTIONS = """CREATE TABLE IF NOT EXISTS wake_subscriptions (
    token_id TEXT PRIMARY KEY,
    endpoint TEXT NOT NULL UNIQUE,
    expires_at INTEGER NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    FOREIGN KEY (token_id) REFERENCES api_tokens(id) ON DELETE CASCADE
)"""

_ATTESTATIONS = """CREATE TABLE community_attestations_new (
    audience TEXT PRIMARY KEY CHECK (audience IN ('links', 'remote', 'wake')),
    instance_key TEXT NOT NULL,
    token TEXT NOT NULL,
    issued_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    fetched_at INTEGER NOT NULL
)"""
_ATTESTATION_COLUMNS = "audience, instance_key, token, issued_at, expires_at, fetched_at"


async def migrate(conn: aiosqlite.Connection) -> None:
    async with conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'") as cursor:
        tables = {row[0]: row[1] or "" for row in await cursor.fetchall()}

    if "app_settings" in tables:
        async with conn.execute("PRAGMA table_info(app_settings)") as cursor:
            columns = {row[1] for row in await cursor.fetchall()}
        for column, definition in (
            ("wake_instance_seed", "TEXT DEFAULT ''"),
            ("wake_enabled", "INTEGER DEFAULT 1"),
        ):
            if column not in columns:
                await conn.execute(f"ALTER TABLE app_settings ADD COLUMN {column} {definition}")
                logger.info("Added app_settings.%s", column)

    if "api_tokens" in tables:
        await conn.execute(_SUBSCRIPTIONS)

    if "community_attestations" in tables and "'wake'" not in tables["community_attestations"]:
        await conn.execute("DROP TABLE IF EXISTS community_attestations_new")
        await conn.execute(_ATTESTATIONS)
        await conn.execute(
            f"INSERT INTO community_attestations_new ({_ATTESTATION_COLUMNS})"
            f" SELECT {_ATTESTATION_COLUMNS} FROM community_attestations"
        )
        await conn.execute("DROP TABLE community_attestations")
        await conn.execute(
            "ALTER TABLE community_attestations_new RENAME TO community_attestations"
        )
    await conn.commit()
