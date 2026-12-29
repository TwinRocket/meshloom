"""Migration 148: the device token of a paired device's Remote pass."""

import sqlite3

import aiosqlite
import pytest

from app.migrations import get_version, run_migrations, set_version

from .conftest import LATEST_SCHEMA_VERSION


@pytest.mark.asyncio
async def test_adds_the_column_and_its_unique_index_and_is_idempotent():
    from app.migrations import _108_api_tokens as token_tables
    from app.migrations import _138_remote_identity as remote_tables
    from app.migrations import _148_remote_device_token as migration

    conn = await aiosqlite.connect(":memory:")
    insert = (
        "INSERT INTO remote_devices (id, user_id, kind, origin, gen, created_at,"
        " pass_expires_at{0}) VALUES (?, 1, 'client', 'client', 0, 1, 2{1})"
    )
    try:
        await token_tables.migrate(conn)
        await remote_tables.migrate(conn)
        await conn.execute(
            "INSERT INTO api_tokens (id, user_id, name, token_hash, scopes, created_at)"
            " VALUES ('t', 1, 'phone', 'h', '[]', 0)"
        )
        await conn.execute(insert.format("", ""), ("old",))
        await set_version(conn, 147)
        await conn.commit()
        assert await run_migrations(conn) == LATEST_SCHEMA_VERSION - 147
        assert await get_version(conn) == LATEST_SCHEMA_VERSION

        await migration.migrate(conn)  # a second run changes nothing
        async with conn.execute("SELECT id, token_id FROM remote_devices") as cursor:
            assert await cursor.fetchall() == [("old", None)]
        async with conn.execute("SELECT id, remote_revoked_at FROM api_tokens") as cursor:
            assert await cursor.fetchall() == [("t", None)]
        await conn.execute(insert.format("", ""), ("other",))  # NULL is not unique
        await conn.execute(insert.format(", token_id", ", 't'"), ("phone",))
        with pytest.raises(sqlite3.IntegrityError):
            await conn.execute(insert.format(", token_id", ", 't'"), ("copy",))
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_skips_a_database_without_the_tables():
    from app.migrations import _148_remote_device_token as migration

    conn = await aiosqlite.connect(":memory:")
    try:
        await migration.migrate(conn)
        async with conn.execute("SELECT name FROM sqlite_master") as cursor:
            assert await cursor.fetchall() == []
    finally:
        await conn.close()
