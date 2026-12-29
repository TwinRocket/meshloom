---
title: Variables and settings
description: What lives in the environment, what lives in the database.
level: deep
order: 14
---

Meshloom has two places where it is configured, and they do not overlap.

The **environment** holds what must be known before anything starts: where to write the database, whether extensions are allowed, whether a password protects the page, and which diagnostic switches are on. Changing it requires a restart.

**Settings** live in the database. You change them in the web interface, and they apply immediately. The radio connection is one of them: it is a setting, not an environment variable. See [Radio transports](/en/docs/deep/transports/).

## Where variables go

| Installation | Where | After a change |
|--------------|-------|----------------|
| Linux package (`.deb` / `.rpm`) | `/etc/meshloom/meshloom.env`, owned by root: edit it with `sudo` | `sudo systemctl restart meshloom` |
| Service installed from a source checkout | No file. Add `Environment=NAME=value` lines under `[Service]` with `sudo systemctl edit meshloom` | `sudo systemctl restart meshloom` |
| Docker | `environment:` block of the Compose file, or a `.env` next to it | `docker compose up -d` |
| Checkout run by hand | The environment of the shell that runs `uv run uvicorn` | Restart the command |
| Windows installer | No variable to edit: what you can change is in the interface | |
| Home Assistant add-on | No variable to edit: the add-on's options (log level, lock of extensions) become variables, and the add-on sets the others itself. See [On Home Assistant](/en/docs/install/#on-home-assistant) | Restart the add-on |

Re-running `install_service.sh` rewrites the main systemd unit of a source install. A drop-in created with `systemctl edit` is kept, and `meshloom.env` is not involved.

## Radio connection

The connection is chosen in **Settings → Radio** and stored in the database:

| Setting | Default | Description |
|---------|---------|-------------|
| `radio_transport` | *(not set: paused)* | `serial`, `tcp` or `ble` |
| `radio_serial_port` | empty | Serial port. Empty means auto-detect |
| `radio_serial_baudrate` | `115200` | Serial speed |
| `radio_tcp_host` | empty | Address of the radio on the network |
| `radio_tcp_port` | `5000` | TCP port |
| `radio_ble_address` | empty | Bluetooth address of the radio |
| `radio_ble_pin` | empty | Bluetooth PIN, required with Bluetooth. On Linux, Meshloom pairs with it (1 to 6 digits) |

Until a connection is chosen, the radio stays paused. Do not set `MESHCORE_SERIAL_PORT`, `MESHCORE_TCP_HOST` or `MESHCORE_BLE_ADDRESS` (nor their companions `MESHCORE_SERIAL_BAUDRATE`, `MESHCORE_TCP_PORT` and `MESHCORE_BLE_PIN`). A new database ignores them. An existing database without a saved connection copies them once, to carry over an old setup, and never reads them again. If more than one of the three is set, none is copied.

## Server and data

| Variable | Default | Description |
|----------|---------|-------------|
| `MESHCORE_DATABASE_PATH` | `data/meshcore.db` | Path of the SQLite database. The Linux package sets `/var/lib/meshloom/meshcore.db`, the Home Assistant add-on `/config/meshcore.db` |
| `MESHCORE_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. The private key, Wi-Fi passwords and the passwords of repeaters and rooms are redacted even at `DEBUG`, and the Bluetooth library's debug output stays off |
| `MESHCORE_MANAGED_PORTS` | `false` | Set by a host that decides the listening ports itself, such as the Home Assistant add-on. Settings then shows the proxy port as read-only |
| `MESHCORE_RADIO_PROXY_PORT` | *(not set)* | Port of the radio proxy chosen by the host. Only used with `MESHCORE_MANAGED_PORTS=true`, where it replaces the saved port at every start. The Home Assistant add-on sets it to `5051` |
| `MESHCORE_EMBEDDABLE_SAME_ORIGIN` | `false` | Lets a page from the same origin show Meshloom in a frame. Home Assistant's sidebar does exactly that. By default Meshloom refuses to be framed, which looks like a blank panel while the log shows a healthy `200` |

The contact address of push notifications (VAPID subject) is not a variable: set it in **Settings → Notifications**. Apple requires a real `mailto:` or `https:` address and rejects the `.local` default with `403 BadJwtToken`. See [Push notifications](/en/docs/deep/push/).

## Meshloom Community

No variable sets Community: you join and leave in **Settings → Meshloom Community**, and a new database starts with it off. Its servers are fixed (`mqtt.meshloom.app`, `api.meshloom.app`).

The former `MESHLOOM_COMMUNITY*` variables are listed under **Retired variables** below.

See [Meshloom Community](/en/docs/deep/community/).

## Security

| Variable | Default | Description |
|----------|---------|-------------|
| `MESHCORE_DISABLE_PLUGINS` | `false` | Host lock of the plugin system: when `true`, no plugin can be installed, changed or started, whatever the settings say; viewing, deleting and pausing all plugins still work, and plugins restored from a backup come back turned off and stay so. The Linux package does not set it: add the line to `/etc/meshloom/meshloom.env` yourself. The bot lock variable of 4.18 and earlier no longer does anything: Meshloom logs a warning naming this variable if it is still set (see [Plugins](/en/docs/deep/plugins/#bots-from-418-and-earlier)). In the Home Assistant add-on, it is the `disable_plugins` option |

`MESHCORE_BASIC_AUTH_USERNAME` and `MESHCORE_BASIC_AUTH_PASSWORD` are retired (also listed under **Retired variables**): Meshloom no longer imports them as an account and no longer accepts `Authorization: Basic`; it logs a warning at every start while they are set (accounts are managed in **Settings → Users & Access**, scripts use an API token). An installation that relied only on the Basic login goes through the first-run setup, from the local network, which also asks for that 4.x user name and password while they are set: remove them once the administrator exists. What each option does and does not protect is explained in [Security](/en/docs/deep/security/).

## Installation and updates

The installer sets these for you. You rarely edit them by hand.

| Variable | Description |
|----------|-------------|
| `MESHLOOM_INSTALL_KIND` | How Meshloom was installed: `package`, `compose`, `addon`, `container` or `source`. It decides whether **Settings → Updates** can install an update |
| `MESHLOOM_UPDATE_HELPER` | `compose` for a Docker stack managed by the update helper, `none` to turn installing from the interface off |
| `MESHLOOM_RUN_AS_USER` | Docker only. A number such as `10001` runs Meshloom as that user instead of root. See [Other install paths](/en/docs/deep/install-paths/) |
| `MESHLOOM_IMAGE` | Docker only. The image Compose starts, ideally pinned by digest |

## Notifications

Notifications are set in **Settings → Notifications** and stored in the database, not in variables (see [Notifications](/en/docs/deep/notifications/)). The channels (their settings, secrets and limits) live in their own tables; the settings below are in the settings table:

| Setting | Default | Description |
|---------|---------|-------------|
| `notification_language` | `auto` | `auto`, `fr` or `en`. The language of the instance for notifications (a channel can set its own); `auto` follows the browsers subscribed to push (English only with a strict majority of English browsers, a tie is French) |
| `notification_rules` | `{}` | The notification rules (which channel receives which event, per-conversation exceptions). Written by the 4.18 to 5.0 import, the rules table, the bell, **Do not disturb** and the channels' deletion; `paused_until` (the pause) and the options of the table (`mention_whole_word`, `emit_ws_events`: send the matched events to the open web pages, on by default) are in it |
| `radio_offline_grace_s` | `60` | Seconds the radio may stay unreachable before **Radio offline** is sent (0 to 3600; 0 notifies at once). Set under the **Radio offline** row of the rules table |
| `push_allow_private_endpoints` | `false` | Accept Web Push endpoints on a private network, for a self-hosted UnifiedPush distributor. See [Push](/en/docs/deep/push/#push-services-on-a-private-network) |

## Retired variables

These variables no longer change anything. Their settings are in the interface:

| Variable | Now in |
|----------|--------|
| `MESHCORE_VAPID_SUBJECT` | **Settings → Notifications**, VAPID subject field |
| `MESHCORE_ENABLE_MESSAGE_POLL_FALLBACK` | **Settings → Radio → Advanced**, "Check for messages every 10 seconds" |
| `MESHCORE_FORCE_CHANNEL_SLOT_RECONFIGURE` | **Settings → Radio → Advanced**, "Rewrite the channel before every send" |
| `MESHCORE_LOAD_WITH_AUTOEVICT` | **Settings → Radio → Advanced**, "Let the radio evict its oldest contacts" |

If one is still set when you update, Meshloom copies it into its database once, at the first start: the VAPID subject only when the field in Settings is empty, a workaround only when the variable is `true`. Your setup keeps working as before. After that Meshloom never reads them again and writes a warning in its log at each start while one is still set: remove it from your environment, and change the setting in the interface from now on.

Meshloom Community no longer reads any variable either:

| Retired variable | What happens to it |
|----------|---------|
| `MESHLOOM_COMMUNITY` | Ignored. It only ever applied to a brand-new database, which now starts with Community off |
| `MESHLOOM_COMMUNITY_IATA` | On an existing installation, copied once into the settings at the first start after the upgrade, then ignored. Change the code in the settings |
| `MESHLOOM_COMMUNITY_BROKER_HOST` | Ignored. The status left on a custom broker is cleared once after the upgrade |
| `MESHLOOM_COMMUNITY_API_BASE` | Ignored |

Meshloom writes the same warning at each start while one of them is still set.

| Retired variable | What happens to it |
|----------|---------|
| `MESHCORE_BASIC_AUTH_USERNAME`, `MESHCORE_BASIC_AUTH_PASSWORD` | Not imported as an account, and `Authorization: Basic` is no longer accepted (use an API token). Until the first account exists, the setup page asks for them. Meshloom logs a warning at each start while one is set. Accounts are managed in **Settings → Users & Access** |
| `MESHCORE_DISABLE_BOTS` | The Python bots are extensions since 5.0.0. Read one last time by the migration of the bots (`true` stores every converted extension switched off), then ignored, with a start-up warning that names `MESHCORE_DISABLE_PLUGINS` (a package install that still has the shipped `true` gets an information line instead). It locks nothing in 5.0. To lock every extension, set that variable (see [Plugins](/en/docs/deep/plugins/#bots-from-418-and-earlier)) |
| `MESHCORE_ENABLE_LOCAL_PRIVATE_KEY_EXPORT` | Ignored, with the same warning. The radio's private key can always be read back: through `GET /api/radio/private-key` and in the full backup (**Settings → Database**, see [Back up your radio](/en/docs/backup/)). See [Security](/en/docs/deep/security/#the-nodes-private-key) |

## Settings stored in the database

You change these in the web interface. Nothing here is set through the environment.

| Where | What it controls |
|-------|------------------|
| **Radio** | The connection (see above). **Messaging** tab: `max_radio_contacts`, `flood_scope`, `known_regions`, `auto_resend_channel`, `keep_channels_on_radio`. **Advertising** tab: `advert_interval` (set in hours in the interface, stored in seconds; `0` turns it off, any other value is at least 1 hour). **Advanced** tab: `enable_message_poll_fallback`, `force_channel_slot_reconfigure`, `load_with_autoevict`, `auto_clock_wraparound` |
| **Database** | `auto_decrypt_dm_on_advert` |
| **Radio-App Management** | `blocked_keys`, `blocked_names`, `discovery_blocked_types`, `tracked_telemetry_repeaters`, `tracked_telemetry_contacts` (8 of each at most), `telemetry_interval_hours`, `telemetry_routed_hourly`, `stale_contact_days` |
| **Alerts** | `telemetry_alert_rules` |
| **Notifications** | `push_defaults`, `push_conversation_overrides`, `vapid_subject`, `notification_destinations` (e-mail, webhook and Apprise, the 4.18.x destinations), `notification_language`, `notification_rules`, `radio_offline_grace_s`, `push_allow_private_endpoints`; the new tables `notification_channels`, `notification_deliveries`, `notification_counters` and `notification_state` |
| **Updates** | `auto_update`, `auto_update_window_start`, `auto_update_window_end`, `auto_update_weekdays` |
| **Users & Access** | `public_urls` (**Public addresses**: the names Meshloom answers to from outside, declared by an administrator; no environment variable exists for them), `host_guard_mode` (observe or enforce; switched to enforce when the first public address is declared) |
| **Local Configuration** and **Navigation** | `ui_preferences`: theme, label of the instance, left rail; `auth_allowed_origins`: the other sites allowed to call the API (**Allowed origins**) |
| Discovered channels | `rejected_channels`: the channels you refused |
| Not in the interface | `raw_packet_retention_days`: automatically deletes unreadable packets older than this many days (`0` keeps everything). Set it through `PATCH /api/settings` |

The VAPID key pair (`vapid_private_key` and `vapid_public_key`) is created on first start. The interface is the supported way to change settings; some of them can also be read and changed with `GET` and `PATCH /api/settings`.

Integrations (MQTT, webhooks, Apprise, SQS) are stored apart, in `fanout_configs`. Meshloom Community has its own endpoint, `/api/community`. See [Fanout](/en/docs/deep/fanout/), [Meshloom Community](/en/docs/deep/community/) and [Radio, contacts and channels](/en/docs/deep/radio/).
