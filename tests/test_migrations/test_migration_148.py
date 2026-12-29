"""Migration 148: the Community region of an existing installation stays "chosen"."""

import aiosqlite
import pytest

from app.migrations import get_version, run_migrations, set_version

from .conftest import LATEST_SCHEMA_VERSION


@pytest.mark.asyncio
async def test_existing_installation_stays_chosen_with_its_code():
    from app.migrations import _148_community_region_automatic as migration

    conn = await aiosqlite.connect(":memory:")
    try:
        await conn.execute(
            "CREATE TABLE app_settings (id INTEGER PRIMARY KEY CHECK (id = 1),"
            " community_enabled INTEGER DEFAULT 0, community_iata TEXT DEFAULT '')"
        )
        await conn.execute("INSERT INTO app_settings VALUES (1, 1, 'CDG')")
        await set_version(conn, 147)
        await conn.commit()
        assert await run_migrations(conn) == LATEST_SCHEMA_VERSION - 147
        assert await get_version(conn) == LATEST_SCHEMA_VERSION

        await migration.migrate(conn)  # a second run changes nothing
        async with conn.execute(
            "SELECT community_enabled, community_iata, community_region_automatic FROM app_settings"
        ) as cursor:
            assert await cursor.fetchall() == [(1, "CDG", 0)]
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_skips_a_database_without_app_settings():
    from app.migrations import _148_community_region_automatic as migration

    conn = await aiosqlite.connect(":memory:")
    try:
        await migration.migrate(conn)
        async with conn.execute("SELECT name FROM sqlite_master WHERE type='table'") as cursor:
            assert await cursor.fetchall() == []
    finally:
        await conn.close()
