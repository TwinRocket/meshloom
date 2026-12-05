"""Migration 147: scheduled radio reboot settings, off by default at 04:00."""

import aiosqlite
import pytest

from app.migrations import get_version, run_migrations, set_version

from .conftest import LATEST_SCHEMA_VERSION


@pytest.mark.asyncio
async def test_adds_the_columns_with_defaults_and_is_idempotent():
    from app.migrations import _147_radio_scheduled_reboot as migration

    conn = await aiosqlite.connect(":memory:")
    try:
        await conn.execute("CREATE TABLE app_settings (id INTEGER PRIMARY KEY CHECK (id = 1))")
        await conn.execute("INSERT INTO app_settings (id) VALUES (1)")
        await set_version(conn, 146)
        await conn.commit()
        assert await run_migrations(conn) == LATEST_SCHEMA_VERSION - 146
        assert await get_version(conn) == LATEST_SCHEMA_VERSION

        await migration.migrate(conn)  # a second run changes nothing
        async with conn.execute(
            "SELECT radio_scheduled_reboot_enabled, radio_scheduled_reboot_time FROM app_settings"
        ) as cursor:
            assert await cursor.fetchall() == [(0, "04:00")]
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_skips_a_database_without_app_settings():
    from app.migrations import _147_radio_scheduled_reboot as migration

    conn = await aiosqlite.connect(":memory:")
    try:
        await migration.migrate(conn)
        async with conn.execute("SELECT name FROM sqlite_master WHERE type='table'") as cursor:
            assert await cursor.fetchall() == []
    finally:
        await conn.close()
