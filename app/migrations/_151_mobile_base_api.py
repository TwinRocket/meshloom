"""Migration 151: what a paired phone needs from its Meshloom (``docs/dev/device-pairing.md``).

- ``app_settings.instance_id`` (``TEXT DEFAULT ''``): the identifier of this database, given to
  paired devices. Created on first use (``AppSettingsRepository.instance_id``).
- ``send_keys``: one row per ``Idempotency-Key`` of a send, for a day
  (``app/services/send_once.py``). It goes with its account.

Each part is skipped when its table does not exist. Idempotent.
"""

import logging

import aiosqlite

logger = logging.getLogger(__name__)

_SEND_KEYS = """CREATE TABLE IF NOT EXISTS send_keys (
    user_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    request_sha256 TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    message_id INTEGER,
    error TEXT,
    PRIMARY KEY (user_id, key),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
)"""
_SEND_KEYS_INDEX = "CREATE INDEX IF NOT EXISTS idx_send_keys_created ON send_keys(created_at)"


async def migrate(conn: aiosqlite.Connection) -> None:
    async with conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'") as cursor:
        tables = {row[0] for row in await cursor.fetchall()}

    if "app_settings" in tables:
        async with conn.execute("PRAGMA table_info(app_settings)") as cursor:
            columns = {row[1] for row in await cursor.fetchall()}
        if "instance_id" not in columns:
            await conn.execute("ALTER TABLE app_settings ADD COLUMN instance_id TEXT DEFAULT ''")
            logger.info("Added app_settings.instance_id")

    if "users" in tables:
        await conn.execute(_SEND_KEYS)
        await conn.execute(_SEND_KEYS_INDEX)
    await conn.commit()
