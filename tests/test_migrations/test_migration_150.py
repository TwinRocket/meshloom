"""Migration 150: wakes of paired phones."""

import sqlite3

import aiosqlite
import pytest

from app.migrations import get_version, run_migrations, set_version

from .conftest import LATEST_SCHEMA_VERSION


@pytest.mark.asyncio
async def test_adds_the_settings_the_table_and_the_audience_and_is_idempotent():
    from app.migrations import _108_api_tokens as token_tables
    from app.migrations import _142_community_attestations as attestation_tables
    from app.migrations import _150_wake_relay as migration

    conn = await aiosqlite.connect(":memory:")
    attestation = "INSERT INTO community_attestations VALUES (?, 'K', 'tok', 1, 2, 3)"
    try:
        await conn.execute("PRAGMA foreign_keys = ON")
        await conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        await conn.execute("INSERT INTO users VALUES (1)")
        await conn.execute("CREATE TABLE app_settings (id INTEGER PRIMARY KEY)")
        await conn.execute("INSERT INTO app_settings (id) VALUES (1)")
        await token_tables.migrate(conn)
        await attestation_tables.migrate(conn)
        await conn.execute(
            "INSERT INTO api_tokens (id, user_id, name, token_hash, scopes, created_at)"
            " VALUES ('t', 1, 'phone', 'h', '[]', 0)"
        )
        await conn.execute(attestation, ("links",))
        with pytest.raises(sqlite3.IntegrityError):
            await conn.execute(attestation, ("wake",))
        await set_version(conn, 149)
        await conn.commit()
        assert await run_migrations(conn) == LATEST_SCHEMA_VERSION - 149
        assert await get_version(conn) == LATEST_SCHEMA_VERSION

        await migration.migrate(conn)  # a second run changes nothing
        async with conn.execute(
            "SELECT wake_enabled, wake_instance_seed FROM app_settings"
        ) as cursor:
            assert await cursor.fetchall() == [(1, "")]
        async with conn.execute("SELECT * FROM community_attestations") as cursor:
            assert await cursor.fetchall() == [("links", "K", "tok", 1, 2, 3)]
        await conn.execute(attestation, ("wake",))
        with pytest.raises(sqlite3.IntegrityError):
            await conn.execute(attestation, ("other",))

        await conn.execute(
            "INSERT INTO wake_subscriptions (token_id, endpoint, expires_at, created_at)"
            " VALUES ('t', 'e', 1, 0)"
        )
        await conn.execute("DELETE FROM api_tokens")  # the address goes with its token
        async with conn.execute("SELECT * FROM wake_subscriptions") as cursor:
            assert await cursor.fetchall() == []
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_skips_a_database_without_the_tables():
    from app.migrations import _150_wake_relay as migration

    conn = await aiosqlite.connect(":memory:")
    try:
        await migration.migrate(conn)
        async with conn.execute("SELECT name FROM sqlite_master") as cursor:
            assert await cursor.fetchall() == []
    finally:
        await conn.close()
