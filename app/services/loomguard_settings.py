"""The LoomGuard settings a repeater dashboard can read and edit.

The catalogue follows the LoomGuard CLI settings contract (v1): one entry per key
of its section 3, in its order, grouped as there (``limiter``, ``redundancy``,
``congestion``, ``dedup``, ``stats``, ``energy``). Retired keys are left out, except those of firmware up to ``-lg.2`` that are still
shown when the firmware has them (``flood.limit.wait``, ``soft`` and ``strict``).
``powersaving`` is an upstream command, not a ``get``/``set`` key, but the
contract asks to show it with ``gps.sched``, so it is listed in ``energy`` with
its own commands.

Pure functions only: validation of a value before it reaches the radio, the
``set`` command line, and the parsers of the firmware's replies. The routes and
the radio work live in ``app/services/loomguard.py``.

A build only knows the keys of the lots it carries: a key it does not know
replies ``??: <key>`` to ``get`` and ``unknown config: <key>`` to ``set``, and a
feature this build cannot run replies ``Error, <name> not available on this
firmware``. Such keys are hidden, never shown as errors.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

SettingKind = Literal["enum", "int", "int0", "list", "ro"]
SettingGroup = Literal["limiter", "redundancy", "congestion", "dedup", "stats", "energy"]

GROUPS: tuple[SettingGroup, ...] = (
    "limiter",
    "redundancy",
    "congestion",
    "dedup",
    "stats",
    "energy",
)


@dataclass(frozen=True)
class SettingSpec:
    key: str
    group: SettingGroup
    kind: SettingKind
    values: tuple[str, ...] = ()
    minimum: int | None = None
    maximum: int | None = None
    default: str | None = None
    unit: str | None = None
    # Values the contract keeps to the operator: shown with a warning, never
    # pre-selected nor recommended. For a key whose every value is the operator's
    # (``flood.colocated``), ``operator_only_key`` is set instead.
    operator_only_values: tuple[str, ...] = ()
    operator_only_key: bool = False
    # Written with ``powersaving <value>`` and read with ``powersaving``.
    upstream_command: bool = False
    # A key of firmware up to ``-lg.2`` (``flood.limit.wait``): never read on a
    # firmware that answers ``unknown config``, shown only when the firmware has it.
    legacy_key: bool = False
    # Values only an older firmware takes (``flood.limit``: ``observe``, ``soft``,
    # ``strict`` up to ``-lg.2``; ``gps.sched``: ``auto`` up to ``-lg.3-rc.3``).
    # Accepted by ``validate_value``, offered by ``setting_view`` only to a firmware
    # that is known to be that old.
    legacy_values: tuple[str, ...] = ()


CATALOGUE: tuple[SettingSpec, ...] = (
    # 3.1 limiter (lot 8)
    SettingSpec(
        "flood.limit",
        "limiter",
        "enum",
        values=("off", "on"),
        default="on",
        legacy_values=("observe", "soft", "strict"),
    ),
    # From -lg.3-rc.5: `off` never refuses direct messages (see `lacks_dm_limit`).
    SettingSpec("flood.limit.dm", "limiter", "enum", values=("off", "on"), default="on"),
    SettingSpec(
        "flood.limit.bucket", "limiter", "int", minimum=5, maximum=120, default="15", unit="s"
    ),
    SettingSpec(
        "flood.limit.refill", "limiter", "int", minimum=60, maximum=3600, default="600", unit="s"
    ),
    SettingSpec("flood.limit.newflows", "limiter", "int", minimum=10, maximum=250, default="60"),
    SettingSpec(
        "flood.limit.wait",
        "limiter",
        "int",
        minimum=150,
        maximum=400,
        default="250",
        unit="%",
        legacy_key=True,
    ),
    # 3.2 redundancy (lot 9 to -lg.3-rc.3: removed in -lg.3-rc.4, then hidden)
    SettingSpec(
        "flood.suppress", "redundancy", "enum", values=("off", "observe", "on"), default="observe"
    ),
    SettingSpec("flood.suppress.copies", "redundancy", "int", minimum=2, maximum=5, default="3"),
    SettingSpec("flood.colocated", "redundancy", "list", default="none", operator_only_key=True),
    SettingSpec(
        "flood.colocated.mode",
        "redundancy",
        "enum",
        values=("sector", "same"),
        default="sector",
        operator_only_key=True,
    ),
    # 3.3 congestion (lot 10). From -lg.3-rc.4 only flood.congestion is left: the other
    # keys are for older firmware, hidden when the repeater does not know them.
    SettingSpec("flood.congestion", "congestion", "enum", values=("off", "on"), default="on"),
    SettingSpec(
        "flood.congestion.reserve", "congestion", "int", minimum=0, maximum=16, default="8"
    ),
    SettingSpec(
        "flood.shed", "congestion", "enum", values=("off", "observe", "on"), default="observe"
    ),
    SettingSpec("txq.expiry", "congestion", "int0", minimum=30, maximum=600, default="0", unit="s"),
    SettingSpec("flood.dataprio", "congestion", "enum", values=("on", "off"), default="off"),
    # 3.4 dedup (lot 6 follow-up)
    SettingSpec(
        "flood.dedup.ttl", "dedup", "int", minimum=30, maximum=240, default="30", unit="min"
    ),
    SettingSpec("flood.dedup", "dedup", "ro"),
    # 3.5 stats
    SettingSpec("lgstats", "stats", "enum", values=("off", "admin", "on"), default="on"),
    # 3.6 energy
    SettingSpec("powersaving", "energy", "enum", values=("on", "off"), upstream_command=True),
    # From -lg.3-rc.4 only gps.sched is left, without ``auto``; the other gps keys are for
    # older firmware, hidden when the repeater does not know them (as flood.limit.* above).
    SettingSpec(
        "gps.sched", "energy", "enum", values=("on", "off"), default="on", legacy_values=("auto",)
    ),
    SettingSpec("gps.periodmode", "energy", "enum", values=("time", "fix", "3d"), default="time"),
    SettingSpec("gps.timeout", "energy", "int", minimum=1, maximum=120, default="10", unit="min"),
    # Board default (2850 mV on the SenseCAP Solar): no "restore default" for it.
    SettingSpec("gps.minbatt", "energy", "int0", minimum=2500, maximum=4500, unit="mV"),
    SettingSpec("gps.moved", "energy", "int", minimum=0, maximum=10000, default="50", unit="m"),
)
BY_KEY: dict[str, SettingSpec] = {spec.key: spec for spec in CATALOGUE}

# ``flood.limit`` before ``-lg.3``: ``observe``, ``soft`` and ``strict`` instead of
# ``on``, the operator-only ``strict``, and the ``flood.limit.wait`` key. From
# ``-lg.3`` the firmware retires them (``Error, soft and strict are retired, use
# on``, ``Error, observe is retired, use on or off``); a stored value loads as
# ``on``. The pre-release ``-lg.3-rc.1`` may still report ``observe``: it is shown
# as read, not offered.
LEGACY_LIMIT_VALUES: tuple[str, ...] = ("off", "observe", "soft", "strict")
LEGACY_LIMIT_DEFAULT = "soft"
LEGACY_LIMIT_OPERATOR_ONLY: tuple[str, ...] = ("strict",)


def is_legacy_limiter(values: dict[str, str]) -> bool:
    """True when the replies show a firmware up to ``-lg.2``.

    The settings layer does not know the firmware version, so it reads it from
    the firmware's own answers: ``flood.limit.wait`` exists, or ``flood.limit``
    holds ``soft`` or ``strict``. A legacy firmware that holds ``off`` or
    ``observe`` (so does ``-lg.3-rc.1``) is told apart by ``flood.limit.wait`` alone, which a firmware
    from ``-lg.3`` answers ``unknown config`` (so it is absent from the values).
    """
    return "flood.limit.wait" in values or values.get("flood.limit") in ("soft", "strict")


def has_gps_auto(values: dict[str, str]) -> bool:
    """True when the replies show a firmware up to ``-lg.3-rc.3``, whose ``gps.sched`` takes ``auto``.

    Such a firmware also has ``gps.periodmode``, which a later one does not know.
    """
    return "gps.periodmode" in values or values.get("gps.sched", "").startswith("auto")


def lacks_dm_limit(values: dict[str, str]) -> bool:
    """True when the replies show a firmware up to ``-lg.3-rc.3``, without ``flood.limit.dm``.

    ``-lg.2`` matches ``get flood.limit.dm`` by its prefix and answers the value of
    ``flood.limit``: that answer must not be shown. Those firmwares have the other
    ``flood.limit.*`` keys, removed before ``flood.limit.dm`` appeared.
    """
    older = ("flood.limit.wait", "flood.limit.bucket", "flood.limit.refill", "flood.limit.newflows")
    return any(key in values for key in older) or values.get("flood.limit.dm", "on") not in (
        "on",
        "off",
    )


def setting_view(spec: SettingSpec, values: dict[str, str]) -> dict[str, object]:
    """The choices of a setting for the form: ``values``, ``default``, operator-only values.

    ``values``: what the repeater answered, which tells how old its firmware is.
    """
    if spec.key == "gps.sched" and has_gps_auto(values):
        return {
            "values": [*spec.values, *spec.legacy_values],
            "default": "auto",
            "operator_only_values": [],
        }
    if spec.key == "flood.limit" and is_legacy_limiter(values):
        return {
            "values": list(LEGACY_LIMIT_VALUES),
            "default": LEGACY_LIMIT_DEFAULT,
            "operator_only_values": list(LEGACY_LIMIT_OPERATOR_ONLY),
        }
    return {
        "values": list(spec.values),
        "default": spec.default,
        "operator_only_values": list(spec.operator_only_values),
    }


# Keys read with `get <key>` (lg list does not list `powersaving`).
GET_KEYS: tuple[str, ...] = tuple(s.key for s in CATALOGUE if not s.upstream_command)

_COLOCATED_ITEM = re.compile(r"^(?:[0-9a-f]{2}|[0-9a-f]{4}|[0-9a-f]{6})$")
_DIGITS = re.compile(r"^[0-9]{1,6}$")
_LG_LIST_HEADER = re.compile(r"^(\d+) vars$")
_LG_LIST_NEXT = re.compile(r"^\.\.\. next:(\d+)$")
NOT_AVAILABLE_SUFFIX = " not available on this firmware"


class SettingValueError(ValueError):
    """A value the contract refuses; ``code`` is the API error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def validate_value(key: str, value: str) -> str:
    """Return the canonical text to send, or raise ``SettingValueError``.

    The firmware checks again; this keeps anything but a well-formed value (a
    space, a newline, a second command) from ever reaching the radio.
    """
    spec = BY_KEY.get(key)
    if spec is None:
        raise SettingValueError("loomguard_setting_unknown", f"unknown setting {key!r}")
    text = value.strip()
    if spec.kind == "ro":
        raise SettingValueError("loomguard_setting_read_only", f"{key} is read-only")
    if spec.kind == "enum":
        text = text.lower()
        if text not in spec.values and text not in spec.legacy_values:
            raise SettingValueError(
                "loomguard_setting_invalid", f"{key}: expected one of {spec.values}"
            )
        return text
    if spec.kind in ("int", "int0"):
        if not _DIGITS.match(text):
            raise SettingValueError("loomguard_setting_invalid", f"{key}: expected a number")
        number = int(text)
        if spec.kind == "int0" and number == 0:
            return "0"
        assert spec.minimum is not None and spec.maximum is not None
        if not spec.minimum <= number <= spec.maximum:
            raise SettingValueError(
                "loomguard_setting_invalid",
                f"{key}: expected {spec.minimum}-{spec.maximum}",
            )
        return str(number)
    # list: flood.colocated
    text = text.lower()
    if text == "none":
        return "none"
    items = text.split(",")
    if not 1 <= len(items) <= 6 or not all(_COLOCATED_ITEM.match(item) for item in items):
        raise SettingValueError(
            "loomguard_setting_invalid",
            f"{key}: expected none or up to 6 hex prefixes of 2, 4 or 6 digits",
        )
    deduped: list[str] = []
    for item in items:
        if item not in deduped:
            deduped.append(item)
    return ",".join(deduped)


def set_command(key: str, canonical_value: str) -> str:
    spec = BY_KEY[key]
    if spec.upstream_command:
        return f"{key} {canonical_value}"
    return f"set {key} {canonical_value}"


def read_command(key: str) -> str:
    spec = BY_KEY[key]
    return key if spec.upstream_command else f"get {key}"


ReplyState = Literal["value", "absent", "unavailable", "error", "no_reply"]


def is_absent_reply(text: str) -> bool:
    """The firmware does not know this key (a build of an older lot)."""
    return text.startswith("??:") or text.startswith("unknown config:")


def is_unavailable_reply(text: str) -> bool:
    return text.startswith("Error, ") and text.endswith(NOT_AVAILABLE_SUFFIX)


def classify_read(key: str, reply: str | None) -> tuple[ReplyState, str | None]:
    """Classify a ``get`` (or ``powersaving``) reply, its ``> `` prefix already stripped.

    Returns the state and, for ``value``, the value as the form shows it.
    """
    if reply is None:
        return "no_reply", None
    text = reply.strip()
    if text.startswith("> "):
        text = text[2:].strip()
    if not text:
        return "error", None
    if is_absent_reply(text) or text.lower().startswith("unknown command"):
        return "absent", None
    if is_unavailable_reply(text):
        return "unavailable", None
    if text.startswith("Error"):
        return "error", text
    spec = BY_KEY.get(key)
    if spec is not None and spec.upstream_command:
        # `powersaving` answers `on` or `off` with no prefix.
        word = text.split()[0].lower()
        return ("value", word) if word in spec.values else ("error", text)
    return "value", text


def form_value(key: str, value: str) -> str:
    """The value a form field holds: ``auto (on)`` is written back as ``auto``."""
    if key == "gps.sched":
        return value.split()[0] if value else value
    return value


SetOutcome = Literal["ok", "error", "absent", "unavailable", "no_reply"]


def classify_set(reply: str | None) -> tuple[SetOutcome, str | None]:
    """Outcome of a ``set`` (or ``powersaving <value>``) and the note to show."""
    if reply is None:
        return "no_reply", None
    text = reply.strip()
    if text.startswith("(no response"):
        return "no_reply", None
    if text == "OK":
        return "ok", None
    if text.startswith("OK - "):
        return "ok", text[5:]
    if is_absent_reply(text) or text.lower().startswith("unknown command"):
        return "absent", text
    if is_unavailable_reply(text):
        return "unavailable", text
    if text.startswith("Error"):
        return "error", text
    # `powersaving on|off` replies `on - Immediate effect`, `off`, `Board not supported`...
    lowered = text.lower()
    if lowered == "off" or lowered.startswith("on"):
        note = text.split(" - ", 1)[1] if " - " in text else None
        return "ok", note
    return "error", text


@dataclass
class LgListPage:
    total: int
    values: dict[str, str]
    next_index: int | None


def parse_lg_list(reply: str | None) -> LgListPage | None:
    """Parse one ``lg list [start]`` reply; ``None`` when it is not one.

    Format: ``<N> vars``, then ``key=value`` lines, then ``... next:<i>`` when keys
    remain. ``no vars`` past the end. ``Unknown command`` on a build without it.
    """
    if reply is None:
        return None
    lines = [line.strip() for line in reply.replace("\r", "").split("\n") if line.strip()]
    if not lines:
        return None
    if lines[0] == "no vars":
        return LgListPage(total=0, values={}, next_index=None)
    match = _LG_LIST_HEADER.match(lines[0])
    if match is None:
        return None
    values: dict[str, str] = {}
    next_index: int | None = None
    for line in lines[1:]:
        nxt = _LG_LIST_NEXT.match(line)
        if nxt:
            next_index = int(nxt.group(1))
            break
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip()] = value.strip()
    return LgListPage(total=int(match.group(1)), values=values, next_index=next_index)
