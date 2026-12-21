---
title: Install
description: The Linux one-liner, systemd service or Docker, the Windows installer, updates, and why /bin/bash -c must stay.
level: start
order: 2
---

On a Windows PC, go straight to [On Windows](#on-windows). The rest of this page is about Linux and Docker.

The Meshloom server is built for Linux. A machine that stays on makes a much better host than a laptop you close: while the server runs, it listens to the mesh and records what it hears. (A Raspberry Pi works very well. It has its own [ready-made image](/en/docs/rpi/).)

An installation script does the work and asks its questions in English or French. Paste this into a terminal:

```bash
/bin/bash -c "$(curl -fsSL https://get.meshloom.app)"
```

## Why `/bin/bash -c`

This form is not decoration. The script is interactive: it needs your answers. With `/bin/bash -c "$(...)"`, the download finishes first, then the script runs with the terminal free for its questions.

If you pipe it instead (`curl … | bash`), the script's input is busy receiving the download. Its questions have no terminal to use, and the installation goes wrong. Keep the `/bin/bash -c`.

## What the script asks

In this order:

1. **Language.** English or French. Your choice is remembered for the next run, and the default follows your system language.
2. **Method.** The script shows what it detected (your system, whether Docker is present) and offers up to three choices:
   - **Install as a background service.** Meshloom starts with the machine, under systemd. It works with a USB, network or Bluetooth radio. This is the recommended choice on Linux.
   - **Run with Docker.** Meshloom runs in a container. This keeps the installation separate from the rest of the machine, but limits access to hardware. Sharing a USB radio with the container needs Docker running as root on Linux. Without that (Docker Desktop, rootless Docker), the radio must be on the network. If Docker is missing on Linux, the script offers to install it from your system's packages (`docker.io` and Compose on Debian, Ubuntu and Raspberry Pi OS, `docker` on Fedora); if that fails, it points you to Docker's own install guide.
   - **Only open Meshloom in a browser.** Installs nothing. Choose it when Meshloom already runs on another machine. The script only reminds you of the address to type.
3. **Docker only: the folder.** Where to put `docker-compose.yml` and the `data` folder (by default `meshloom` in your home folder, or the folder of an existing install). If several serial devices are plugged in, it also asks which one to share with the container. With a single device, it shares it without asking.
4. **A summary,** then a confirmation, before anything starts. Some steps need administrator rights, and your password may be requested.

The radio itself is never configured by the installer. You choose USB, network or Bluetooth in the web interface afterwards (see [First launch](/en/docs/first-run/)). Details for each link are in [Radio transports](/en/docs/deep/transports/).

On a system that is neither Linux nor Windows (macOS, for example), the service choice is not offered. Use Docker with a radio on the network, or the browser-only choice, and install Meshloom on a Linux machine if you want to plug the radio in by USB or Bluetooth.

For a service, the script installs a package from the signed Meshloom repository (`apt` on Debian and Ubuntu, `dnf` on Fedora). If the repository has nothing for your machine, it falls back to the package attached to the GitHub release, and finally to an installation from the source code. On an ARMv6 board (Raspberry Pi 1, original Zero and Zero W) it stops at once instead: Meshloom does not run there. See [Raspberry Pi image](/en/docs/rpi/).

**Security.** The script asks nothing about security, and the choice matters. Extensions run code on the machine, but none runs until an administrator adds one and accepts its permissions. To lock every extension, set `MESHCORE_DISABLE_PLUGINS=true` (uncomment it in `/etc/meshloom/meshloom.env` for the Linux package and the Raspberry Pi image, add it with Docker or from source, or turn on the `disable_plugins` option of the Home Assistant add-on). Signing in is always required: the first time you open Meshloom it asks you to create the administrator account (see [First launch](/en/docs/first-run/) and [Accounts and access](/en/docs/deep/access/)). See [A trusted network](/en/docs/trust/).

## Open the interface

When the installation ends, the script prints the address. On the machine itself:

```
http://127.0.0.1:8000
```

From another device on the same network, replace `127.0.0.1` with the machine's IP address and keep port `8000`.

The interface needs a recent browser: Chrome or Edge 111, Safari 16.4 (iPhone and iPad: iOS or iPadOS 16.4), Firefox 128, or any later version. An older browser shows the page with a broken layout and wrong colours.

Next, choose the radio link in the interface: [First launch](/en/docs/first-run/).

Do not confuse two nearby addresses. `http://127.0.0.1:8000/docs` is the technical documentation of the API, generated by the server. It is not this documentation.

To check a service:

```bash
sudo systemctl status meshloom
```

## Pre-release

To try the next version before it is final, see [Try the pre-release](/en/docs/prerelease/). A machine that does not ask for one never receives it.

## Update

Open **Settings > Updates**. The page shows your type of install (Linux package, Docker Compose, Home Assistant add-on...) and a **Check now** button. When a new release exists and your install can update itself, **Install now** installs it. **Automatic updates** are off until you turn them on, and you can limit them to chosen days and hours (they follow the server's clock, not your browser's). Some versions, such as a new major version, are not installed automatically: a banner says so, and you start them with **Install now**. This limit needs Meshloom 4.18.3 or later: an older version keeps reading GitHub and installs them, and tools outside Meshloom, such as Watchtower following `:latest`, are not concerned. This only updates Meshloom and never runs a full `apt upgrade` on the system.

The same page has the **Stable** or **Beta** choice: see [Choose the beta in Meshloom](/en/docs/prerelease/#choose-the-beta-in-meshloom).

Updates are signed. The installer carries the Meshloom release key and checks its fingerprint; it never downloads the key, and it never adds an unsigned package source. The Linux package checks the repository signature, and the update helper refuses to run if the Meshloom source is not signature-checked. With Docker, the image is pinned by digest in the `.env` file next to `docker-compose.yml` (`MESHLOOM_IMAGE=…@sha256:…`). The update helper only moves this pin to a newer release whose digest is signed, and never goes back to an older one.

If **Settings > Updates** says you must update manually or re-run the installer, run it again. It keeps your data, replaces an old update helper (the previous one, which **Settings > Updates** flags, trusted files the container can write; the new one is signed) and, for Docker, keeps the previous Compose file as `docker-compose.yml.bak-<date>`. If you edited your `docker-compose.yml` (to add a port, say), the installer shows your changes and offers to keep them, which is the default: it then updates only its own lines (the image and the update helper) and leaves yours alone. If it cannot adapt your file, it leaves it untouched and asks whether to generate a new one. Run the installer with the same account that created the stack: `root` if it lives in `/root/meshloom`.

Two cases update by hand:

- Docker without the update helper (Docker Desktop, rootless Docker, or a folder name with special characters). These stacks follow `latest`.
- A Linux package, if you prefer the terminal.

```bash
sudo apt-get update && sudo apt-get install --only-upgrade meshloom   # Debian / Ubuntu
sudo dnf upgrade --refresh meshloom            # Fedora
sudo docker compose pull && sudo docker compose up -d   # Docker without the helper
```

Your data stays where it was: `/var/lib/meshloom` for the package, the `data` folder next to `docker-compose.yml` for Docker. Database changes are applied automatically at startup. **Coming from 4.18?** The 5.0 upgrade cannot be undone in place: read [Upgrading from 4.18](/en/docs/upgrade-4-18/) first.

## On Windows

Meshloom runs on an ordinary PC with 64-bit Windows 11, or Windows 10 version 22H2. It starts with Windows and works in the background. You use it in your browser.

**This is new.** The first Windows version, `5.2.0-rc.1`, is a [pre-release](/en/docs/prerelease/) for testers. It has been tested on Windows 11 and Windows 10 22H2. Radios over Bluetooth have not been tested yet. [Extensions](/en/docs/deep/plugins/) do not work on Windows.

### Download and install on Windows

1. Open the [releases page](https://github.com/TwinRocket/meshloom/releases). Take the newest version that has **Meshloom-Setup.exe** in its **Assets** list (click **Assets** if the list is folded), and click that file. If Edge holds the download: [what to do](#windows-shows-a-warning). A version marked **Pre-release** is for testers.
2. Open the downloaded file. Windows warns you: [what to do](#windows-shows-a-warning).
3. Leave **Keep this PC awake while plugged in** ticked: a PC that sleeps hears nothing from the mesh. The screen still turns off after 10 minutes. Click **Install** and wait a few minutes. [What these options change](#power-settings-on-windows).
4. Click **Open Meshloom**, create your account, then choose your radio: [First launch](/en/docs/first-run/). Before you do, know that Meshloom removes from the radio the repeaters that are not favorites: [what leaves the radio](/en/docs/deep/radio/#what-leaves-the-radio).

Later, open **Meshloom** from the Start menu.

If the installer says that this version is not available for Windows yet, it is still being published: try again an hour later.

### Power settings on Windows

- **Keep this PC awake while plugged in** changes no Windows setting: while Meshloom runs on mains power, it asks Windows not to sleep. On battery, a laptop sleeps as usual.
- **Still turn the screen off after 10 minutes** sets the screen of the current power plan to turn off after 10 minutes on mains power, if it was set to never or to longer. Battery settings do not change.
- Running the installer again keeps your choices. If you change the screen setting in Windows later, Meshloom leaves it. Untick the option, or uninstall Meshloom, to put back the setting you had before.

### Windows shows a warning

The installer is not signed with a Windows certificate, so Windows does not know who made it. Go on only with a file that comes from the releases page above.

- **Edge says that the file isn’t commonly downloaded**: in the list of downloads, point at the file, click **…**, then **Keep**. In the next window, click the small arrow to the right of **Delete**, then **Keep anyway**.
- **Windows protected your PC**: click **More info**, then **Run anyway**.
- **Unknown publisher**, with a question about changes to your device: click **Yes**. If nothing happens, look for a flashing icon in the taskbar.
- **No button to go on**: Smart App Control, a protection of some Windows 11 PCs, blocks the programs it does not know. We do not advise turning it off, because it protects the whole PC. Install Meshloom on another device, for example a [Raspberry Pi](/en/docs/rpi/).

### Check the download

This is optional. The file `SHA256SUMS` of each version lists the fingerprint of its files. Download it from the same **Assets** list, then open **PowerShell** from the Start menu and paste:

```powershell
cd $HOME\Downloads
(Get-FileHash Meshloom-Setup.exe).Hash
Select-String Meshloom-Setup.exe SHA256SUMS
```

The two long codes must be the same; capital letters do not matter. If they differ, delete the file and download it again.

`SHA256SUMS.asc` is the signature of that list, made with the Meshloom release key, for people who use `gpg`. The installer checks that signature by itself for everything it downloads.

### Open Meshloom on your phone

The phone and the PC must be on the same home network.

1. On the PC, open **Settings > Network & internet**, then the **Properties** of your Wi-Fi or Ethernet. Note the **IPv4 address**, `192.168.1.20` for example.
2. On the phone, open `http://192.168.1.20:8000` in the browser, with your own address. If the installer chose another port than `8000`, use that one.

If the page does not open, Windows probably sees your network as public, and Meshloom stays closed to other devices there. At home, choose **Private network** in the same **Properties** window. Do not do it on the network of a hotel or a café.

The installer opens the Windows firewall on private networks only. If another security program has its own firewall, allow the port of Meshloom in it.

### Update on Windows

Open **Settings > Updates** in Meshloom, as on the other systems. A PC installed with a pre-release follows the beta: it is offered the next pre-releases, then the final version.

Meshloom first tries the new version beside the current one. If Windows blocks it, or if it does not start, the current version keeps running.

If the page asks you to run the installer, download **Meshloom-Setup.exe** again and open it. Your data is kept.

### Your data on Windows

Make a [full backup](/en/docs/backup/) from **Settings > Database**, and keep the file somewhere else than on this PC.

Everything is in the folder `C:\ProgramData\Meshloom\data`, which only administrators can open. To copy all of it, message history included, right-click the Start button, choose **Terminal (Admin)** or **PowerShell (Admin)**, and paste, with your own destination instead of `D:\Meshloom-data`:

```powershell
Stop-Service Meshloom
Copy-Item C:\ProgramData\Meshloom\data D:\Meshloom-data -Recurse
Start-Service Meshloom
```

That copy holds secrets: keep it private.

### Uninstall on Windows

Open **Settings > Apps > Installed apps** (**Apps & features** on Windows 10), find **Meshloom** and choose **Uninstall**. Meshloom then asks what to do with your data:

- **Keep my messages, settings and accounts for a later installation**: already chosen. They stay on the PC, and a new installation finds them.
- **Delete everything permanently**: nothing can bring them back, so Meshloom asks you to confirm. Make a [full backup](/en/docs/backup/) first if you are not sure.

If you kept them and want to erase them later, delete the folder `C:\ProgramData\Meshloom`. Windows hides it: paste `C:\ProgramData` into the address bar of File Explorer.

## On Home Assistant

If Home Assistant already runs on the machine that will host Meshloom, install Meshloom as an add-on instead. The interface appears in the Home Assistant sidebar, the database is stored with the rest of Home Assistant's data, and Meshloom starts and stops with it.

[![Add the repository to your Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FTwinRocket%2Fmeshloom)

The button opens the right dialog on your own Home Assistant, with the address filled in. It is only a redirect and learns nothing about you. To do it by hand, go to **Settings > Add-ons > Add-on store > ⋮ > Repositories**, add the repository address, then install **Meshloom** from the store.

A few things work differently there:

**Home Assistant signs you in.** Opened from the sidebar, Meshloom asks for no password and shows no account creation page: the first Home Assistant user to open it becomes its administrator, the next ones get the **Member** role. This includes an add-on updated from 4.18. The `basic_auth_username` and `basic_auth_password` options are removed: Meshloom no longer reads them, so empty them if you had set them. Where you publish the port (below), you now go through the normal first-run setup, from the local network.

**The radio-sharing port is set in Home Assistant, not in Meshloom.** The interface is reached through the sidebar and publishes nothing, so the radio proxy (see [Radio transports](/en/docs/deep/transports/)) is the only thing visible on the network. Change its port in the add-on's **Network** panel. The field inside Meshloom only displays it, because a value typed there would make Meshloom listen where nothing is forwarded.

**Notifications need an address of their own.** The sidebar has no stable public address, so Web Push cannot work through it alone. Give Meshloom a real host name (the Cloudflared add-on can do this without opening a port on your router) and open Meshloom at that address ([Remote access on your own](/en/docs/deep/remote-self-hosted/#home-assistant-add-on)).

This is not the same as [publishing the mesh to Home Assistant over MQTT](/en/docs/deep/home-assistant/), which works from any installation and needs no add-on.

## Other paths

The script covers the common case. For the rest (the Docker image `ghcr.io/twinrocket/meshloom`, Portainer, HTTPS, a manual systemd setup, environment variables, or a cloned repository for development) see [Other install paths](/en/docs/deep/install-paths/).

Next: [First launch](/en/docs/first-run/).
