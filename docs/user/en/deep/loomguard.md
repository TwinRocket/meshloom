---
title: LoomGuard repeaters
description: The hourly statistics and the settings of a repeater running the LoomGuard firmware.
level: deep
order: 15.5
---

LoomGuard is a repeater firmware built on MeshCore. It keeps a repeater usable when automated traffic floods the mesh, without limiting the network, saves energy, and keeps hourly statistics that can be read over the air. Its version string carries `-lg.`, for example `v1.19.0-lg.1`.

When the firmware version read on a repeater's dashboard (from **Owner Info** or **Radio Settings**) carries `-lg.`, a **LoomGuard** block appears above the console. Official repeaters never answer its requests, so the block stays hidden for them. Sign in first, as described in [Signing in to a repeater or room server](/en/docs/deep/radio/#signing-in-to-a-repeater-or-room-server); **Load All** reads the LoomGuard block too once the version is known.

## Hourly statistics

The repeater keeps one set of statistics per hour, for the hour in progress and the two before. Its hours count from when it started, so they rarely begin on the hour: each button shows the real times, such as 18:25 – 19:25, in your local time. When neither the repeater's clock nor its uptime is known, the buttons say **In progress**, **1 h ago** and **2 h ago** instead.

Meshloom keeps each hour it read, and the button says when. Going back to such an hour shows it at once and sends nothing over the radio. Only an hour never read, or the refresh button, asks the repeater: Meshloom does not collect these statistics on its own. The hour in progress keeps growing, so refresh it to bring its figures up to date. If it ended since you read it, the block says so.

### The summary

The first line says how the hour went. It asks you to take a look only when at least 5 % of the packets the repeater had to send did not get out. Below it:

| Line | Meaning |
|---|---|
| Channel busy | Share of the hour this repeater spent sending or receiving. Transmissions it could not decode are not counted. |
| Relayed | Packets sent on for others. |
| Refused | Packets LoomGuard chose not to relay, mostly because their sender went over its share of the airtime. This is the firmware doing its job, not a fault. |
| Lost | Packets the repeater meant to send but had to drop, mostly because its queue was full. The reasons are listed just below. |
| Send failures | Transmissions the radio could not complete. |
| Battery | Lowest and highest voltage of the hour, when the board measures it. |
| Power saving, GPS on only when needed | Whether each one is on. |

**No statistics for this hour** means the repeater was not running yet, or restarted since. If the hour changes while the block is being read, some parts say so: refresh to read the hour again.

### The details

Each section opens on a click:

- **What takes the airtime**: the airtime asked for by each kind of packet, then by channel. "Not sent" counts the packets refused, lost or failed.
- **Who sends the most**: the senders and channels that used the most airtime, the nodes that advertised, and who sent requests to whom. Administrators only.
- **What was refused, and why**: what the limiter does, the quota, and how many packets were within it, over it but relayed anyway, or refused.
- **Where the packets come from**: the distance they travelled, their region, and the repeaters that brought them in.
- **How it coped with busy moments**: what happened when the queue filled up or airtime ran short.
- **Repeaters around**: how often other repeaters relayed the same packets, and how well they are heard. Only up to firmware `-lg.3-rc.3`.
- **Radio details**: airtime, packets received, background noise and radio settings.

Lines with nothing to report are left out, and so is what the firmware does not measure. A part that did not arrive says why, and is never shown as zero.

### Names

The repeater keeps only the first bytes of a key, often a single one. Meshloom shows the contacts, repeaters and channels it knows that match, so a name is a likely match, not a certainty: "or 2 others" means several nodes fit. An unknown node or channel shows those first bytes instead. A channel is named only when it is in your channel list.

### Administrator and guest

- **Administrator login**: the refresh reads every part of the hour, about a second apart.
- **Guest login** (or read-only, read-write): the refresh reads the summary only. Open a section and click **Load** to read it. **Who sends the most** names senders, so the repeater keeps it for administrators.
- Without a known route to the repeater, a guest gets the summary only.
- A part read later than the summary says when it was read.

The repeater limits the answers it gives to guests, all of them together. When it refuses, the block says when to try again, and the refresh stays off until then, or until the Meshloom server restarts. The hours already read stay available.

## Settings

With an administrator login, the **LoomGuard settings** pane shows the settings this firmware has. **Save** applies the change on the repeater at once, then reads the setting back. The name of each setting on the repeater's console is written under it.

| Setting | On the console | What it does |
|---|---|---|
| Airtime limiter | `flood.limit` | Gives each sender a share of the airtime and refuses what goes beyond it. On by default. |
| Limit direct messages too | `flood.limit.dm` | On by default. When off, direct messages are never refused. From firmware `-lg.3-rc.5`. |
| Protection for busy moments | `flood.congestion` | When the queue fills up, nearby packets and messages go first. |
| Who can read the statistics | `lgstats` | Everyone, administrators only, or nobody. The lists of senders stay reserved for administrators. |
| Power saving | `powersaving` | The board sleeps between packets. |
| GPS on only when needed | `gps.sched` | The GPS turns on briefly to set the clock after a power cut, then once a day. |

The limiter can refuse only adverts, channel data and direct messages. Channel messages, acknowledgements and repeater management (logins, requests, responses, routes) are always relayed; the first two `-lg.3` pre-releases also refused management.

An older firmware has more settings, and other choices for the limiter: they appear when the repeater has them. Those marked as reserved for the repeater's operator should be changed only if you know why.

The firmware's own reference for each setting is the LoomGuard settings documentation published with the firmware.
