"""Migration 149: the device token a Meshloom Remote pass belongs to, and its refusal.

``remote_devices.token_id`` (``TEXT``, NULL for every existing row): set only for the
client pass a paired device got with its own token (``POST /api/auth/pair/remote-pass``,
``docs/dev/device-pairing.md``). The unique index allows one Remote device per token.

``api_tokens.remote_revoked_at`` (``INTEGER``, NULL for every existing row): since when the
token gets no Remote pass any more, while it still works elsewhere. On the token, so it
also covers a device that never asked for a pass.

Each part is skipped when its table does not exist. Idempotent.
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
    cursor = await conn.execute("PRAGMA table_info(api_tokens)")
    columns = {row[1] for row in await cursor.fetchall()}
    if columns and "remote_revoked_at" not in columns:
        await conn.execute("ALTER TABLE api_tokens ADD COLUMN remote_revoked_at INTEGER")
        logger.info("Added api_tokens.remote_revoked_at")
    await conn.commit()
