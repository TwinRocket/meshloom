"""Helpers for normalizing MeshCore flood-scope / region names."""

# Canonical persisted marker for "force unscoped/plain flood". Stored verbatim in
# the per-channel ``flood_scope_override`` column to mean "this channel is unscoped
# even if a global region is set" — distinct from NULL, which means "inherit global".
UNSCOPED_OVERRIDE_MARKER = "*"

# All values that denote explicit unscoped/plain flood, matching firmware parity.
_UNSCOPED_SENTINELS = {"", "0", UNSCOPED_OVERRIDE_MARKER}

# Longest region name a repeater holds, in UTF-8 bytes: firmware ``RegionEntry.name``
# is ``char[31]``, the final NUL included.
REGION_NAME_MAX_BYTES = 30


def is_unscoped(scope: str | None) -> bool:
    """True if ``scope`` denotes an explicit unscoped/plain-flood request.

    Note: an empty string counts as unscoped here. Callers that need to treat
    blank as "no opinion / inherit" (e.g. the channel-override API) must check for
    blank *before* calling this.
    """
    return (scope or "").strip() in _UNSCOPED_SENTINELS


def has_region_name_chars(name: str) -> bool:
    """Mirrors firmware ``RegionMap::is_name_char``: ``-``, ``$``, ``#``, digits, or
    any byte ``>= 'A'``. This excludes spaces, dots and commas."""
    return bool(name) and all(c in "-$#0123456789" or ord(c) >= 0x41 for c in name)


def is_valid_region_name(scope: str) -> bool:
    """True if ``scope`` names a region a repeater can hold and a sender can scope to.

    One leading ``#`` is optional. A ``$`` name is a private region: its key is not
    derived from the name, so a name alone cannot scope to it.
    """
    name = scope.strip().removeprefix("#")
    return (
        has_region_name_chars(name)
        and name.isprintable()
        and not is_unscoped(name)
        and not name.startswith(("#", "$"))
        and len(name.encode("utf-8")) <= REGION_NAME_MAX_BYTES
    )


def normalize_region_scope(scope: str | None) -> str:
    """Normalize a user-facing region scope into MeshCore's internal form.

    Region names are user-facing plain strings like ``Esperance``. Internally,
    MeshCore still expects hashtag-style names like ``#Esperance``.

    Backward compatibility / firmware parity:
    - blank/None stays unscoped (``""``)
    - ``"0"`` and ``"*"`` also mean explicit unscoped/plain flood
    - existing leading ``#`` is preserved
    """

    stripped = (scope or "").strip()
    if stripped in _UNSCOPED_SENTINELS:
        return ""
    if stripped.startswith("#"):
        return stripped
    return f"#{stripped}"
