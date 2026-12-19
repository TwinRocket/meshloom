# LoomGuard repeaters

LoomGuard is a MeshCore repeater firmware (version string containing `-lg.`). Meshloom
reads its hourly statistics (`LG_STATS`) and its CLI settings from the repeater
dashboard. User page: `docs/user/{en,fr}/deep/loomguard.md`.

Two firmware contracts apply, both published with the firmware: the `LG_STATS`
specification (binary request `0xA0`, spec versions 2 and 3, pages 0 to 9 in v3, golden
vectors) and the CLI
settings contract (keys, values, ranges, replies). Meshloom holds a byte-for-byte copy of
the vectors, `tests/fixtures/lg_stats_v3_vectors.json`, pinned by sha256 in
`tests/test_lg_stats.py`. Refresh it from the specification in a `CONTRACTS:` commit,
never edit it.

## Backend

- `app/services/lg_stats.py`: the pure decoder and `build_request`. `decode(buf,
  tag_included=False)` takes the meshcore `BINARY_RESPONSE` `data` (the library strips the
  4-byte tag; the vectors keep it). Versions 2 and 3 decode fully; any other version
  returns the header only, so `RATE_LIMITED` and `PAGE_UNKNOWN` still read. Fixed pages
  are append-only: fields past `body_len` are absent, trailing unknown bytes are ignored.
  A page header or list that overruns the body raises `DecodeError`. Page 9 (neighbours:
  first byte of the hash, co-located peer and bridge bits, copies, copies via us, SNR and
  RSSI min/avg/max) joined v3 under the specification's "new page" rule, so a firmware
  without it answers `PAGE_UNKNOWN`. `decode` keeps every
  field, as the vectors do; `drop_unbuilt_parts` (applied by `fetch_stats` to every reply,
  outside the reference port) removes the fields of each part of pages 5, 6 and 7 whose
  `parts` bit is 0 (`PART_FIELDS`), because such a field is sent as 0 and means "not
  built": the UI then shows nothing rather than zeros.
- `app/services/loomguard_settings.py`: the settings catalogue (section 3 of the
  settings contract, retired keys left out, `powersaving` listed with the energy group
  because the contract asks so), `validate_value` (the server-side check before anything
  reaches the radio: no space, newline or second command can pass), the `set`/`get`
  command lines and the reply parsers (`lg list` pages, `get` and `set` replies,
  `??:` / `unknown config:` = key unknown, `Error, <name> not available on this firmware`
  = feature off: both hidden).
  `flood.limit` is `off|on` (default `on`) from the final `-lg.3` (`observe` is retired:
  the firmware answers `Error, observe is retired, use on or off`, and a stored
  `observe`, `soft` or `strict` loads as `on`; the pre-release `-lg.3-rc.1` may still
  report `observe`, shown as read and not offered); up to `-lg.2` it was
  `off|observe|soft|strict` (default `soft`, `strict` operator-only) with a
  `flood.limit.wait` key. The settings layer does not know the firmware version, so it
  reads it from the replies (`is_legacy_limiter`: `flood.limit.wait` answers, or
  `flood.limit` holds `soft`/`strict`) and then offers the old choices
  (`setting_view`); otherwise `observe`, `soft` and `strict` are only accepted by
  `validate_value`, which does not know the firmware (the firmware refuses them with `Error, soft and strict are retired,
  use on`). `flood.limit.wait` is shown only when the firmware has it.
  `flood.suppress`, `flood.colocated`, `flood.colocated.mode`, `flood.shed`, `txq.expiry`
  and `flood.congestion.reserve` are removed from `-lg.3-rc.4` (the reserve is a fixed 8
  packets): they stay in the catalogue for older firmware and are hidden on a newer one,
  which answers them as unknown keys. Pages 6 and 9 then answer `PAGE_UNKNOWN`, and
  page 7 keeps only the `parts` it still builds.
  The `gps.sched` default shown is the one of `-lg.3-rc.4` (`on`; `auto` before).
  `auto` is offered only to a firmware up to `-lg.3-rc.3`, recognised by `gps.periodmode` or a
  stored `auto`. `-lg.3-rc.4` keeps four settings, and `-lg.3-rc.5` adds
  `flood.limit.dm` (`off|on`, default `on`; `off` = direct messages are never refused): the
  other keys are hidden as unknown. `-lg.2` matches `get flood.limit.dm` by its prefix and
  answers the value of `flood.limit`, so `read_settings` drops the key when the other
  replies show such a firmware (`lacks_dm_limit`). In `lg_modes`, bit 9 (`0x0200`) means
  `flood.limit.dm off`; the reference decoder leaves it in the raw `lg_modes`, and the
  dashboard reads it there.
  `lg_modes` bits 0-1 decode to `soft` for 2 and `strict` for 3, as the vectors do (the
  decoder is the reference one and knows no version); from `-lg.3` the value 0 is `off`,
  2 means `on`, 1 (`observe`) is no longer sent (only `-lg.3-rc.1` may) and 3 neither, so the dashboard (which knows the firmware version)
  shows 2 as `on` (`frontend/src/utils/loomguard.ts`). Page 5 from `-lg.3`:
  `strict_dropped` = refused, `fallback_*` always 0, `out_profile` = over the quota of a
  refusable type.
- `app/services/loomguard.py`: the radio work.
  - `fetch_stats(contact, slot_offset, pages)`: all pages of a call inside one
    `radio_operation`, sequential, `PAGE_SPACING_S` (1.2 s) apart, because the firmware
    drops a request whose timestamp (whole seconds) is not above the client's previous one.
    `pages=None` reads page 0, then pages 1-9 only when page 0 came back with `ADMIN_VIEW`.
    Never sent: pages 2 and 8 for a non-admin session, any page but 0 for a guest whose
    route is flood (the firmware answers nothing), a page remembered `PAGE_UNKNOWN` for the
    same `boot_id` (a firmware change reboots), pages 5-9 after a version 2 page 0. Two
    silences in a row end a sweep. Pages are kept by the slot their own header names,
    `(boot_id, slot_start_uptime_s)`, never by the request sent (specification 1.6 and
    3.4): the hour can roll over, or the repeater restart, between two pages of a sweep. A
    call keeps the slot of its first page with data; a later page of another slot is
    answered `slot_changed` without its data, the rest of the sweep is skipped
    (`skip_reason: slot_changed`) and the outcome is `partial`.
    A `RATE_LIMITED` reply holds the repeater for
    `RATE_LIMIT_HOLD_S` (600 s; a limited guest gets at least a few replies back by then): until then the route answers
    the hours kept with `outcome: rate_limited` without touching the radio. Holds,
    unbuilt pages and the last `ADMIN_VIEW` live in process memory. The confirmed login role
    decides admin or not when it is known; the last `ADMIN_VIEW` only when it is `unknown`. The response
    has the `pages` of this read, failures included, and `hours`: every hour kept, with its
    pages that have data.
  - `_merge_hours` files each page under the slot of its own header, so a guest's parts add
    up and one hour never overwrites another. It keeps the latest slot and the two before,
    and only those of the boot the last reply named: a restart drops the others. The pane
    cache holds one row with `hours` and without `pages`, so a silence or a refusal is never
    stored as a result. A row written when one hour was kept is still read
    (`_cached_stats`).
  - `annotate_page` adds `candidates` to the rows that name a node or a channel by a few
    bytes: page 2 adverts (6 bytes) and requests (destination and source hash), page 3
    channels, page 4 entry repeaters, page 9 neighbours, and page 8 talkers (ADVERT 6
    bytes; REQ/RESPONSE/TXT_MSG/PATH destination and source hash; ANON_REQ destination and
    5 sender bytes; the first repeater for flood packets with a path). Contacts match by
    key prefix, channels by `SHA256(key)[0]` against the stored channels (names only).
    Pages 4 and 9, and the first repeater, only take contacts of type repeater.
    Candidates, never a match: the 8 most recently heard, with the number of matches in
    `candidate_totals`. This runs once the radio is released, and a failed lookup only
    costs the names.
  - `read_settings` / `write_setting`: through `batch_cli_fetch` and
    `send_contact_cli_command`, so the CLI rules of `server_control` apply (session renewal on silence included). Refused (403
    `loomguard_admin_required`) when the last login is a known non-admin role, or the renewal finds one. `lg list
    [start]` is paged; a build without it (`Unknown command`) falls back to one `get` per
    key. A lost page lists its keys as `unanswered` (named by the cached full list, else
    every known key not read), and a partial read never replaces a cached full list. A write re-reads the key (and `gps.sched` after `powersaving`, `gps.periodmode` with `gps.sched`).
- Routes (`app/routers/repeater_loomguard.py`, permission `repeater_admin`):
  `POST /api/contacts/{key}/repeater/loomguard-stats` (body `{slot_offset: 0-2 = 1,
  pages: [0-9] | null}`, always 200 with an `outcome`), `.../loomguard-settings` and
  `.../loomguard-settings/set` (body `{key, value}`, 400 `loomguard_setting_*` on a value
  the contract refuses). Both panes are cached (`repeater_pane_cache`, panes
  `loomguard_stats` and `loomguard_settings`).
- Left out on purpose: hourly automatic collection of zero-hop repeaters, and the
  specification's 12 h back-off after a complete silence (it targets automatic collection;
  manual reads stay on demand).

## Frontend

- `utils/loomguard.ts`: `isLoomGuardFirmware`, `detectedFirmwareVersion` (owner info,
  then radio settings).
- `hooks/useRepeaterDashboard.ts`: panes `loomguardStats` and `loomguardSettings`
  (`loomguardSettings` in `ADMIN_ONLY_PANES`). **Load All** appends them once the version
  read so far says LoomGuard (only the stats for a known non-admin role).
  `loadLoomGuardStats(request)` and `refreshPane('loomguardStats')` (so **Load All** too)
  send one request without retry, whatever the error (`SINGLE_ATTEMPT_PANES`: each request
  spends the guest budget); `setLoomGuardSetting` updates the form and drops a key the firmware turns out
  not to know. A dashboard persisted before these panes existed is completed with
  defaults (`clonePaneData`, `normalizePaneStates`).
- `utils/loomguardHours.ts`: which reading belongs to which hour, and when that hour was.
  Slots follow the repeater's start, and the offset of a request slides as time passes, so a
  reading is never looked up by offset. `hourTabs` works out when the repeater started: from
  the latest of its uptime in the status pane and the length of its hour in progress, else
  from its clock when it trusts it and the replies allow it. Each reply bounds the start
  within an hour; a later status that gives a start after these bounds is a restart, and the readings go.
  Without an exact start it takes the latest one the bounds allow: no time is shown, the
  buttons use words, and a reading may keep its place up to an hour too long, never leave it
  too soon. Hours before an exact start are known to be missing without a request.
- Picking an hour (`selectLoomGuardHour`) never sends a request by itself: the pane sends one
  only for an hour with no reading. **Load All** and the refresh button read the hour shown.
  A read clears the pick, and the block shows the hour that came back; a read without any
  figure pins the hour asked. The offset is worked out when the request is sent. At opening, the
  server's copy replaces the browser's when it is the later one.
- `components/repeater/RepeaterLoomGuardPane.tsx`: `LoomGuardBlock`, rendered above the
  console by `RepeaterDashboard` only for a LoomGuard version. It holds the two panes:
  - `RepeaterLoomGuardStatsPane.tsx`: hour buttons, the summary (page 0), then one
    `<details>` per question, not per page: airtime (3), senders (8 and 2, hidden from a
    guest), limiter (5), origins (1 and 4), busy moments (7), repeaters around (6 and 9,
    offered only up to `-lg.3-rc.3`, since a guest pays for a `PAGE_UNKNOWN` answer),
    radio (0). Unbuilt pages are hidden. **Load** asks only
    for the pages a section misses; a page without data shows its status, never zeros.
    While a guest limit holds, its end time is shown and refreshes are off.
  - `RepeaterLoomGuardSettingsPane.tsx`: the settings form, for a session that is not a
    known non-admin. Each setting has a plain label and its console key in small print; a
    local check, `settingValueError`, mirrors the server's.
- `utils/loomguardStats.ts`: pure readers from a decoded page to what is shown
  (`readOverview`, `verdictOf`, `readTypes`, ...). No wire field name or bare packet type
  reaches the screen: a test renders every golden vector and checks it. Things that are
  easy to get wrong:
  - `lost` on pages 1 and 3 includes the packets the limiter refused, so it is labelled
    "not sent"; only the page 0 drop counters are "lost".
  - Refused (a choice), lost (dropped) and send failures (radio) stay three figures. The
    verdict ignores refusals and asks for a look from `MANY_LOST_SHARE` (5 %).
  - `drop_rx_pool_full` also counts copies of packets already seen, so "lost" is an upper
    bound. Losses to a full queue are on page 0 only: page 7 alone cannot say "all quiet".
  - `lg_modes` is the state at the end of the hour: with the limiter off, refusals made
    earlier are still shown. In `observe`, `fallback_*` are hypothetical and not shown.
    A mode changed during the hour cannot be split: the summary says a setting changed.
  - "Channel busy" is sent plus decoded reception, so it is a lower bound.
  - On page 5, `exempt` means never limited up to `-lg.2`, and over the quota but relayed
    from `-lg.3`.
- Strings: slice `loomguard` (`loomguard.*`, `errors.loomguard_*`). Tests:
  `src/test/loomguardBlock.test.tsx`, the LoomGuard cases of `repeaterDashboard.test.tsx`
  and `useRepeaterDashboard.test.ts`; backend `tests/test_lg_stats.py`,
  `tests/test_loomguard.py`.
