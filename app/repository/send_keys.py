"""``send_keys`` (migration 151): the ``Idempotency-Key`` of each send, for a day.

Rules: ``app/services/send_once.py``. A row holds no text: the hash of the request, then the
id of the message it stored or the error it ended with. Neither: the outcome is not known.

**The clock.** ``created_at`` is the wall clock, the only one that survives a restart. On a machine
without a battery-backed clock (a Raspberry Pi), a boot may start with a wrong time, corrected once
NTP answers. A jump of more than the window, either way, forgets the keys written before it, and a
repeat of one of those sends transmits again. Accepted: it takes a lost answer, a restart and a
jump of a day between the two attempts, while keeping rows dated in the future would fill the
account's limit until that date comes.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.database import db


class SendKeyLimitError(Exception):
    """The account holds ``max_keys`` keys. ``retry_after``: seconds until one ends."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(retry_after)
        self.retry_after = retry_after


@dataclass(frozen=True)
class SendKey:
    request_sha256: str
    message_id: int | None
    # JSON ``{"status", "detail"}`` of the refusal the first request got.
    error: str | None


def _outside(window: int, now: int) -> tuple[str, tuple[int, int]]:
    """Rows past the window, and those dated by a clock that was far ahead."""
    return "created_at <= ? OR created_at > ?", (now - window, now + window)


class SendKeyRepository:
    @staticmethod
    async def claim(
        user_id: int, key: str, request_sha256: str, *, now: int, window: int, max_keys: int
    ) -> SendKey | None:
        """Take ``key`` for a new send (None), or return what the account already has under
        it. Raises ``SendKeyLimitError``."""
        condition, bounds = _outside(window, now)
        async with db.tx() as conn:
            await conn.execute(f"DELETE FROM send_keys WHERE {condition}", bounds)
            async with conn.execute(
                "SELECT request_sha256, message_id, error FROM send_keys"
                " WHERE user_id = ? AND key = ?",
                (user_id, key),
            ) as cursor:
                row = await cursor.fetchone()
            if row is not None:
                return SendKey(row["request_sha256"], row["message_id"], row["error"])
            async with conn.execute(
                "SELECT COUNT(*) AS held, MIN(created_at) AS oldest FROM send_keys"
                " WHERE user_id = ?",
                (user_id,),
            ) as cursor:
                held = await cursor.fetchone()
            if held is not None and held["held"] >= max_keys:
                raise SendKeyLimitError(max(1, held["oldest"] + window - now))
            await conn.execute(
                "INSERT INTO send_keys (user_id, key, request_sha256, created_at)"
                " VALUES (?, ?, ?, ?)",
                (user_id, key, request_sha256, now),
            )
        return None

    @staticmethod
    async def settle(
        user_id: int, key: str, *, message_id: int | None = None, error: str | None = None
    ) -> None:
        """Keep how the send ended."""
        async with db.tx() as conn:
            await conn.execute(
                "UPDATE send_keys SET message_id = ?, error = ? WHERE user_id = ? AND key = ?",
                (message_id, error, user_id, key),
            )

    @staticmethod
    async def release(user_id: int, key: str) -> None:
        """Nothing was transmitted: the key may be used again."""
        async with db.tx() as conn:
            await conn.execute(
                "DELETE FROM send_keys WHERE user_id = ? AND key = ?", (user_id, key)
            )

    @staticmethod
    async def purge(*, now: int, window: int) -> int:
        condition, bounds = _outside(window, now)
        async with db.tx() as conn:
            async with conn.execute(f"DELETE FROM send_keys WHERE {condition}", bounds) as cursor:
                return cursor.rowcount
