"""Migration 147: scheduled daily radio reboot.

``app_settings.radio_scheduled_reboot_enabled`` (``INTEGER DEFAULT 0``) and
``app_settings.radio_scheduled_reboot_time`` (``TEXT DEFAULT '04:00'``, host local
``HH:MM``): Settings → Radio → Advanced. Off keeps the historical behaviour; on,
``app/services/radio_scheduled_reboot.py`` reboots the radio once a day at that
time. Added only when ``app_settings`` exists. Idempotent.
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
    columns = {row[1] for row in await col_cursor.fetchall()}
    if "radio_scheduled_reboot_enabled" not in columns:
        await conn.execute(
            "ALTER TABLE app_settings ADD COLUMN radio_scheduled_reboot_enabled INTEGER DEFAULT 0"
        )
        logger.info("Added radio_scheduled_reboot_enabled setting")
    if "radio_scheduled_reboot_time" not in columns:
        await conn.execute(
            "ALTER TABLE app_settings ADD COLUMN radio_scheduled_reboot_time TEXT DEFAULT '04:00'"
        )
        logger.info("Added radio_scheduled_reboot_time setting")
    await conn.commit()
