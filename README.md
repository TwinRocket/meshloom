# Meshloom

[![All Quality](https://github.com/TwinRocket/meshloom/actions/workflows/all-quality.yml/badge.svg)](https://github.com/TwinRocket/meshloom/actions/workflows/all-quality.yml)
[![Release](https://img.shields.io/github/v/release/TwinRocket/meshloom?logo=github)](https://github.com/TwinRocket/meshloom/releases)
[![License: FSL-1.1-ALv2](https://img.shields.io/badge/license-FSL--1.1--ALv2-blue)](LICENSE.md)

Web interface for a MeshCore companion radio: messages, contacts, and mesh observation in the browser. The server talks to the radio over USB, TCP, or Bluetooth and keeps history beyond the device’s memory.

Fork of [Jack Kingsman’s MeshCore web client](https://github.com/jkingsman/Remote-Terminal-for-MeshCore), via [Ian Langworth](https://github.com/statico/remoteterm-meshcore). The original MIT notice remains in [LICENSES/MIT-upstream.md](LICENSES/MIT-upstream.md).

**Trusted network only.** From 5.0 every page and API route needs a signed-in account (four roles: administrator, member, viewer, kiosk; optional two-factor authentication and passkeys; Home Assistant signs its users in itself), but accounts are keys, not walls: an administrator can make the machine run code through extensions, and the optional radio proxy on port 5001 by default has no login. Put Meshloom behind HTTPS beyond a network you know, never expose it directly to the Internet, and set `MESHCORE_DISABLE_PLUGINS=true` to lock extensions. Up to 4.18 there were no accounts and an optional shared Basic login; 5.0 removes HTTP Basic auth, and the first administrator is created from the local network. Details and recovery (`meshloom-admin`): [Accounts and access](docs/user/en/deep/access.md).

Meshloom takes over radio contacts and channels. A poor fit if you swap radios and expect the device to keep its own favorites independently of the app.

![Screenshot of the web interface](app_screenshot.png)

## Install

On Linux the installer offers a background service (a signed `.deb` or `.rpm` package where one exists for your machine, otherwise a source install; it refuses ARMv6 boards such as the Pi 1 and the original Pi Zero) or Docker. On macOS and other systems it offers Docker with a radio on the network, or simply points you to a Meshloom already running elsewhere. Radio transport is configured in the web UI after install. Use `bash -c` so prompts still have a terminal — do not pipe into `bash`.

```bash
/bin/bash -c "$(curl -fsSL https://get.meshloom.app)"
```

Then open http://127.0.0.1:8000 and choose the radio under **Settings > Radio**. Meshloom Community is optional and off on a new install: join it by entering an IATA code under **Settings > Meshloom Community**. User-facing docs live in [`docs/user/`](docs/user/) and are published at https://meshloom.app/docs/.

A **Raspberry Pi** can skip the one-liner: flash `meshloom-rpi-lite-arm64.img.xz` from the release (Lite 64-bit, Pi 3 and later). The Release workflow builds that image after the arm64 `.deb`. Open the shipped `meshloom.rpi-imager-manifest` in **Raspberry Pi Imager 2.0.6+** so Wi-Fi, user, and SSH are written (`Use custom` alone skips them). A connected screen shows `http://meshloom.local:8000`. Details: [Raspberry Pi image](docs/user/en/rpi.md).

From a checkout (development): [CONTRIBUTING.md](CONTRIBUTING.md). Docker image: `ghcr.io/twinrocket/meshloom`. Portainer, HTTPS and systemd: [README_ADVANCED.md](README_ADVANCED.md). Environment variables: [Variables and settings](docs/user/en/deep/environment.md).

### On Windows

64-bit Windows 11, or Windows 10 22H2. New, for testers: the first version is the release
candidate 5.2.0-rc.1. Download `Meshloom-Setup.exe` from the newest
[release](https://github.com/TwinRocket/meshloom/releases) that has it and open it. The
installer is not signed with a Windows certificate, so Windows warns about an unknown
publisher, and Smart App Control blocks it where it is on. No extensions on Windows. The whole
guide, from the warning to the phone: [On Windows](docs/user/en/install.md#on-windows).

### On Home Assistant

Meshloom runs as an add-on. The button opens the dialog on your own instance with
the repository filled in — it is a redirector and learns nothing about you:

[![Add the repository to your Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FTwinRocket%2Fmeshloom)

Or add `https://github.com/TwinRocket/meshloom` by hand under **Settings → Add-ons →
Add-on store → ⋮ → Repositories**, then install **Meshloom**.

The web interface arrives in the sidebar; the radio proxy is the only thing
published on the host. Options, the radio proxy port and reaching Meshloom from outside:
[`meshloom/DOCS.md`](meshloom/DOCS.md).

This is not the same as [publishing to Home Assistant over MQTT](README_HA.md),
which works from any install and needs no add-on.

## Update

On a package, an installer-managed Docker install or Windows, **Settings → Updates** can install the new, signed Meshloom release (optional automatic updates). That upgrades Meshloom only. **Coming from 4.18?** The 5.0 upgrade changes the database and cannot be undone in place: read [Upgrading from 4.18](docs/user/en/upgrade-4-18.md) first.

Otherwise update by hand, or re-run the installer so it can install the apply helper if it is missing:

```bash
sudo apt-get update && sudo apt-get install --only-upgrade meshloom   # Debian / Ubuntu (Meshloom only)
sudo dnf upgrade --refresh meshloom                                    # Fedora
sudo docker compose pull && sudo docker compose up -d
```

With Docker, `pull` only moves when the image reference does: if `.env` pins
`MESHLOOM_IMAGE` to a version and digest, change it first (the digest of each
release is in its signed `OCI-DIGESTS` asset).

Home Assistant: update the add-on there (the in-app updater only reports a new version). The database stays in place (`/var/lib/meshloom` for the package, `./data` for Docker, the add-on's own config folder for Home Assistant). Schema migrations run on startup.

## License

From 5.0.0, Meshloom is source-available under the [Functional Source License, Version 1.1, ALv2 Future License](LICENSE.md) (FSL-1.1-ALv2): you can use, modify and self-host it freely, but not offer it as a competing commercial product or service; each version becomes Apache 2.0 two years after its release. The plugin SDK and the official plugins (`meshloom_plugin/`) are Apache 2.0. Versions before 5.0.0 remain under the MIT license. Third-party licenses: [LICENSES.md](LICENSES.md).

## More

- User docs (source): [`docs/user/`](docs/user/) — published at https://meshloom.app/docs/
- Security: report a vulnerability privately, see [SECURITY.md](SECURITY.md)
- Lost the administrator password? `meshloom-admin` recovers access from the host, for every install kind: [`docs/user/en/deep/access.md`](docs/user/en/deep/access.md)
- API docs once the server is up: http://127.0.0.1:8000/docs
- Home Assistant — publishing the mesh over MQTT: [README_HA.md](README_HA.md)
- Home Assistant — running Meshloom as an add-on: [`meshloom/DOCS.md`](meshloom/DOCS.md)
