"""Migration 151: the instance identifier and the keys of the sends."""

import aiosqlite
import pytest

from app.migrations import get_version, run_migrations, set_version

from .conftest import LATEST_SCHEMA_VERSION


@pytest.mark.asyncio
async def test_adds_the_column_and_the_table_and_is_idempotent():
    from app.migrations import _151_mobile_base_api as migration

    conn = await aiosqlite.connect(":memory:")
    try:
        await conn.execute("PRAGMA foreign_keys = ON")
        await conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        await conn.execute("INSERT INTO users VALUES (1)")
        await conn.execute("CREATE TABLE app_settings (id INTEGER PRIMARY KEY)")
        await conn.execute("INSERT INTO app_settings (id) VALUES (1)")
        await set_version(conn, 150)
        await conn.commit()
        assert await run_migrations(conn) == LATEST_SCHEMA_VERSION - 150
        assert await get_version(conn) == LATEST_SCHEMA_VERSION

        await migration.migrate(conn)  # a second run changes nothing
        async with conn.execute("SELECT id, instance_id FROM app_settings") as cursor:
            assert await cursor.fetchall() == [(1, "")]

        await conn.execute(
            "INSERT INTO send_keys (user_id, key, request_sha256, created_at)"
            " VALUES (1, 'k', 'h', 0)"
        )
        await conn.execute("DELETE FROM users")  # the keys go with their account
        async with conn.execute("SELECT * FROM send_keys") as cursor:
            assert await cursor.fetchall() == []
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_skips_a_database_without_the_tables():
    from app.migrations import _151_mobile_base_api as migration

    conn = await aiosqlite.connect(":memory:")
    try:
        await migration.migrate(conn)
        async with conn.execute("SELECT name FROM sqlite_master") as cursor:
            assert await cursor.fetchall() == []
    finally:
        await conn.close()
