"""``wake_subscriptions`` (migration 150): the wake address of each paired phone.

One row per device token (``token_id``), deleted with it. Rules in ``app/push/wake.py``.
Never in a backup; a database copy empties the table (``SNAPSHOT_EMPTIED_TABLES``). The
address is a secret (whoever knows it can delete it at the relay): never logged, never
returned by a route.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel

from app.database import db


class WakeSubscription(BaseModel):
    token_id: str
    endpoint: str
    expires_at: int


class WakeTarget(WakeSubscription):
    """A subscription that may be woken, with what its token may read."""

    user_id: int
    role: str
    scopes: list[str]


_COLUMNS = "w.token_id, w.endpoint, w.expires_at"
# The switch, read in the same statement as the rows it governs.
_WAKES_ON = "EXISTS (SELECT 1 FROM app_settings WHERE id = 1 AND COALESCE(wake_enabled, 1) = 1)"
_TOKEN_LIVE = "t.revoked_at IS NULL AND (t.expires_at IS NULL OR t.expires_at > ?)"


def _scopes(raw: object) -> list[str]:
    try:
        value = json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        return []
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _subscription(row: Any) -> WakeSubscription:
    return WakeSubscription(
        token_id=row["token_id"], endpoint=row["endpoint"], expires_at=row["expires_at"]
    )


class WakeSubscriptionRepository:
    @staticmethod
    async def put(
        token_id: str, endpoint: str, expires_at: int, *, label: str, language: str, now: int
    ) -> tuple[bool, str | None]:
        """Store the address of a token, replacing the one it had.

        Returns ``(stored, replaced)``: ``stored`` is False when wakes are off or the token is
        no longer live, checked in the statement that writes; ``replaced`` is the token's
        previous address when it differs. An address already held for another token (a phone
        paired again) moves to this one.
        """
        async with db.tx() as conn:
            async with conn.execute(
                "SELECT endpoint FROM wake_subscriptions WHERE token_id = ?", (token_id,)
            ) as cursor:
                row = await cursor.fetchone()
            previous = row["endpoint"] if row is not None else None
            async with conn.execute(
                f"SELECT 1 FROM api_tokens t WHERE t.id = ? AND {_TOKEN_LIVE} AND {_WAKES_ON}",
                (token_id, now),
            ) as cursor:
                if await cursor.fetchone() is None:
                    return False, None
            await conn.execute(
                "DELETE FROM wake_subscriptions WHERE endpoint = ? AND token_id != ?",
                (endpoint, token_id),
            )
            await conn.execute(
                "INSERT INTO wake_subscriptions"
                " (token_id, endpoint, expires_at, label, language, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(token_id) DO UPDATE SET endpoint = excluded.endpoint,"
                " expires_at = excluded.expires_at, label = excluded.label,"
                " language = excluded.language, created_at = excluded.created_at",
                (token_id, endpoint, expires_at, label, language, now),
            )
        return True, previous if previous != endpoint else None

    @staticmethod
    async def get(token_id: str, now: int) -> WakeSubscription | None:
        """The token's subscription, None once expired."""
        async with db.readonly() as conn:
            async with conn.execute(
                f"SELECT {_COLUMNS} FROM wake_subscriptions w"
                " WHERE w.token_id = ? AND w.expires_at > ?",
                (token_id, now),
            ) as cursor:
                row = await cursor.fetchone()
        return _subscription(row) if row is not None else None

    @staticmethod
    async def targets(now: int, token_id: str | None = None) -> list[WakeTarget]:
        """The subscriptions that may be woken now, or that one: wakes on, not expired, the
        token live and its owner enabled."""
        query = (
            f"SELECT {_COLUMNS}, t.user_id, t.scopes, u.role FROM wake_subscriptions w"
            " JOIN api_tokens t ON t.id = w.token_id JOIN users u ON u.id = t.user_id"
            f" WHERE w.expires_at > ? AND {_TOKEN_LIVE} AND u.disabled = 0 AND {_WAKES_ON}"
        )
        params: list[Any] = [now, now]
        if token_id is not None:
            query += " AND w.token_id = ?"
            params.append(token_id)
        async with db.readonly() as conn:
            async with conn.execute(query, params) as cursor:
                rows = await cursor.fetchall()
        return [
            WakeTarget(
                token_id=row["token_id"],
                endpoint=row["endpoint"],
                expires_at=row["expires_at"],
                user_id=row["user_id"],
                role=row["role"],
                scopes=_scopes(row["scopes"]),
            )
            for row in rows
        ]

    @staticmethod
    async def delete(token_id: str, endpoint: str | None = None) -> str | None:
        """Forget a token's subscription and return its address. With ``endpoint``, only when
        it is still that one: an answer about an old address never deletes a new one."""
        query = "DELETE FROM wake_subscriptions WHERE token_id = ?"
        params = [token_id]
        if endpoint is not None:
            query += " AND endpoint = ?"
            params.append(endpoint)
        async with db.tx() as conn:
            async with conn.execute(f"{query} RETURNING endpoint", params) as cursor:
                rows = list(await cursor.fetchall())
        return rows[0]["endpoint"] if rows else None

    @staticmethod
    async def delete_all() -> list[WakeSubscription]:
        async with db.tx() as conn:
            async with conn.execute(
                "DELETE FROM wake_subscriptions RETURNING token_id, endpoint, expires_at"
            ) as cursor:
                rows = await cursor.fetchall()
        return [_subscription(row) for row in rows]

    @staticmethod
    async def of_user(user_id: int) -> list[WakeSubscription]:
        async with db.readonly() as conn:
            async with conn.execute(
                f"SELECT {_COLUMNS} FROM wake_subscriptions w"
                " JOIN api_tokens t ON t.id = w.token_id WHERE t.user_id = ?",
                (user_id,),
            ) as cursor:
                rows = await cursor.fetchall()
        return [_subscription(row) for row in rows]

    @staticmethod
    async def purge(now: int) -> list[WakeSubscription]:
        """Forget the expired subscriptions and those of a token no longer live (revoked by
        another process, expired), and return them."""
        async with db.tx() as conn:
            async with conn.execute(
                "DELETE FROM wake_subscriptions WHERE expires_at <= ? OR token_id NOT IN"
                f" (SELECT t.id FROM api_tokens t WHERE {_TOKEN_LIVE})"
                " RETURNING token_id, endpoint, expires_at",
                (now, now),
            ) as cursor:
                rows = await cursor.fetchall()
        return [_subscription(row) for row in rows]
