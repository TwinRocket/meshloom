"""Migration 148: is the Community region automatic, or a code the user chose?

``app_settings.community_region_automatic`` (``INTEGER DEFAULT 0``): 1 when Community
derives the region from the radio's position (``PUT /v1/me/iata`` without ``iata``).
Every existing installation stays at 0, "chosen", with its ``community_iata``. Added
only when ``app_settings`` exists. Idempotent.
"""

import logging

import aiosqlite

logger = logging.getLogger(__name__)


async def migrate(conn: aiosqlite.Connection) -> None:
    tables_cursor = await conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    if "app_settings" not in {row[0] for row in await tables_cursor.fetchall()}:
        await conn.commit()
        return

    col_cursor = await conn.execute("PRAGMA table_info(app_settings)")
    if "community_region_automatic" not in {row[1] for row in await col_cursor.fetchall()}:
        await conn.execute(
            "ALTER TABLE app_settings ADD COLUMN community_region_automatic INTEGER DEFAULT 0"
        )
        logger.info("Added community_region_automatic setting")
    await conn.commit()
