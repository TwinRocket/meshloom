"""Migration 148: the device token a Meshloom Remote pass belongs to.

``remote_devices.token_id`` (``TEXT``, NULL for every existing row): set only for the
client pass a paired device got with its own token (``POST /api/auth/pair/remote-pass``,
``docs/dev/device-pairing.md``). The unique index allows one Remote device per token.
Skipped when ``remote_devices`` does not exist. Idempotent.
"""

import logging

import aiosqlite

logger = logging.getLogger(__name__)


async def migrate(conn: aiosqlite.Connection) -> None:
    cursor = await conn.execute("PRAGMA table_info(remote_devices)")
    columns = {row[1] for row in await cursor.fetchall()}
    if columns:
        if "token_id" not in columns:
            await conn.execute("ALTER TABLE remote_devices ADD COLUMN token_id TEXT")
            logger.info("Added remote_devices.token_id")
        await conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_remote_devices_token"
            " ON remote_devices(token_id) WHERE token_id IS NOT NULL"
        )
    await conn.commit()
