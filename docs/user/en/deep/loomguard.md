---
title: LoomGuard repeaters
description: The hourly statistics and the settings of a repeater running the LoomGuard firmware.
level: deep
order: 15.5
---

LoomGuard is a repeater firmware built on MeshCore. It keeps a repeater usable when automated traffic floods the mesh, without limiting the network, saves energy, and keeps hourly statistics that can be read over the air. Its version string carries `-lg.`, for example `v1.19.0-lg.1`.

When the firmware version read on a repeater's dashboard (from **Owner Info** or **Radio Settings**) carries `-lg.`, a **LoomGuard** block appears above the console. Official repeaters never answer its requests, so the block stays hidden for them. Sign in first, as described in [Signing in to a repeater or room server](/en/docs/deep/radio/#signing-in-to-a-repeater-or-room-server); **Load All** reads the LoomGuard block too once the version is known.

## Hourly statistics

The repeater keeps one set of statistics per hour of uptime, for the hour in progress and the two before. The buttons **This hour**, **Last hour** and **Hour before** choose which one the block reads; the refresh button reads the same hour again. Meshloom asks only when you click: it does not collect these statistics on its own.

The first part, the summary, is always read first:

| Line | Meaning |
|---|---|
| Hour | Start of the hour, when the repeater's clock was set. |
| Airtime sent / received | Seconds of transmission and of reception during the hour. |
| Duty cycle limit | The airtime share the repeater allows itself. |
| Relayed flood / direct | Packets the repeater sent on for others. |
| Received flood / direct | Packets it heard. |
| Duplicates heard | Copies of flood packets it had already seen. |
| Held back by LoomGuard | Flood packets LoomGuard decided not to relay at all: cancelled because a copy relayed by another repeater was heard first, refused by the flood limiter (`flood.limit` set to `on`; `strict` up to `-lg.2`), left to a co-located repeater, or shed when the channel was congested (firmware with statistics version 3). Packets it only delayed, then sent, are not counted. |
| Dropped | Packets lost: expired, full queues, transmission failures. |
| Noise min / avg / max | Background noise measured on the channel, in dBm. |
| Battery | Lowest and highest battery voltage of the hour, when the board measures it. |
| Modes | The LoomGuard modes running (limiter, suppression, congestion, shedding). |

**Hour in progress** means the hour is not over yet: its counts are provisional. **No statistics for this hour** means it restarted since and lost it. **The hour changed during the read** means the hour rolled over, or the repeater restarted, while the parts were being read: the block keeps only the parts of the hour it started with, and the refresh button reads the hour again.

Below the summary, each detailed part opens on a click: by scope and hops, adverts and requests, by packet type and channel, entry repeaters, flood limiter, redundancy and duplicates, congestion, top talkers, neighbours. They show the field names of the LoomGuard statistics specification, with their units: a name ending in `_ds` is in tenths of a second, `_ms` in milliseconds, `_permille` in thousandths (shown in seconds and percent); one-byte repeater and channel hashes are shown in hex. A part the firmware does not build is not shown, and Meshloom does not ask for it again until the repeater restarts. Within a part, the counters of a feature the firmware does not build yet are left out rather than shown as zeros.

### Administrator and guest

- **Administrator login**: the refresh reads every part of the hour, one after the other, about a second apart.
- **Guest login** (or read-only, read-write): the refresh reads the summary only. Open a part and click **Load** to read it. **Adverts and requests** and **Top talkers** name senders, so the repeater keeps them for administrators and the block does not show them to a guest.
- Without a direct route to the repeater (the route is flood), a guest gets the summary only: the repeater answers nothing else.

The repeater limits guest reads: a few answers every ten minutes, shared by every guest. When it refuses, the block says until when, and every LoomGuard refresh of that repeater stays off until then, so Meshloom does not use up the budget for nothing. This hold lasts until the time shown or until the Meshloom server restarts.

### Top talkers

For an administrator, **Top talkers** lists the senders that used the most airtime during the hour: packet type, the key prefix the repeater kept, packets and airtime. A dot after the type means LoomGuard limited that sender. The **Possibly** column lists the contacts, repeaters and channels Meshloom knows whose key starts with that prefix: to, from, via the first repeater, or the channel. A one-byte prefix usually matches several nodes, so these are candidates, not a certainty. A channel is named only when it is in your channel list.

### Neighbours

**Neighbours** lists the repeaters this one heard relaying flood packets during the hour, by the first byte of their hash: `copies` heard from each, `via_us` the copies of packets this repeater had relayed to it, and the signal of those copies (`snr_*` in dB, `rssi_*` in dBm: lowest, average, highest). `colocated_peer` marks a repeater declared as co-located (`flood.colocated`). `bridge` marks a neighbour that mostly relays what it got from this repeater (at least 10 copies, 80 % of them via this repeater): this repeater is probably its link to the rest of the mesh. Repeaters whose hash starts with the same byte are counted together. The repeater fills this part only while its `flood.suppress` setting is `observe`; otherwise it is empty. From firmware `-lg.3-rc.4` this part and **redundancy and duplicates** no longer exist, so they are not shown. A guest can read it with a direct route.

## Settings

With an administrator login, a **LoomGuard settings** pane shows the settings this firmware knows, grouped as flood limiter, redundancy, congestion, duplicates, statistics and energy. A setting the firmware does not have (an older build, or a feature the board cannot run) is not shown.

From firmware `-lg.3-rc.4`, `flood.suppress`, `flood.colocated`, `flood.colocated.mode`, `flood.shed`, `txq.expiry` and `flood.congestion.reserve` no longer exist (the reserve is always 8 packets): they are shown only for an older firmware.

The flood limiter (`flood.limit`) has two modes from firmware `-lg.3`: `off` (no limit) and `on` (the default: a flow that goes over its airtime quota is refused for the types that can be refused: adverts, data and direct messages; channel messages, acknowledgements, repeater management (logins, requests, responses, paths) and the other types are only counted and still relayed; the first two `-lg.3` pre-releases also refused management packets). `observe`, `soft` and `strict`, and the `flood.limit.wait` setting, belong to firmware up to `-lg.2`: they are offered only when the repeater answers like such a firmware, and the repeater itself refuses them from `-lg.3` (a value it had stored loads as `on`). In the statistics, the limiter mode `soft` of a firmware from `-lg.3` is shown as `on`.

Each field checks the value before it leaves: a list of choices, or a number with its range and default. **Save** sends the change, which applies on the repeater at once, then reads the setting back and shows the repeater's answer. Values marked `*`, and the co-located repeater settings (`flood.colocated`, `flood.colocated.mode`), are for the repeater's operator: change them only if you know why. `flood.dedup` is read-only. **powersaving** turns the board's power saving on or off; `gps.sched` is read again after it changes, since its `auto` value follows it. From firmware `-lg.3-rc.4`, `gps.sched` defaults to `on` (the GPS turns on briefly to set the clock after a power cut, then once a day; `auto` before), and **powersaving** defaults to `on` on nRF52 boards; a saved `on` or `off` is kept, and a saved `auto` becomes `on`. This firmware keeps only four LoomGuard settings (`flood.limit`, `flood.congestion`, `lgstats`, `gps.sched`): the other fields appear only with an older one.

The firmware's own reference for each setting is the LoomGuard settings documentation published with the firmware.
