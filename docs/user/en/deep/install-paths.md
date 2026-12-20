---
title: Other install paths
description: Docker, systemd, Portainer, and a checkout for development.
level: deep
order: 12
---

The one-line installer from [Installation](/en/docs/install/) covers the common case. This page explains what it does, then covers Docker by hand, Portainer, and running from a copy of the code.

## What the installer does

```bash
/bin/bash -c "$(curl -fsSL https://get.meshloom.app)"
```

Use `/bin/bash -c` rather than piping into `bash`: the script asks questions and needs your terminal. It asks for a language (English or French), then how Meshloom should run:

- **Install as a background service** (Linux only, recommended). It starts with the machine.
- **Run with Docker.** Meshloom runs in a container.
- **Only open Meshloom in a browser.** Nothing is installed. Choose it if Meshloom already runs on another machine.

You never choose the radio connection here. USB, network or Bluetooth is picked later in the web interface (see [Radio transports](/en/docs/deep/transports/)). The only radio question the installer may ask concerns Docker and USB: if it finds one serial device, it maps it into the container; if it finds several, it asks which one.

### As a background service

The installer picks the first method that works on your machine:

1. **A signed package from the Meshloom repository** (`apt` or `dnf`), if one exists for your processor.
2. **A package downloaded from the release page**, installed with `apt` or `dnf`.
3. **A copy of the code**: if there is no package for your system, it copies the code of the latest release with `git` into a folder (by default `~/meshloom`) and runs `install_service.sh` from it.

A package installation creates:

- a systemd service called `meshloom`, running as a dedicated `meshloom` user that can use serial and Bluetooth devices;
- the program in `/opt/meshloom`, which the service can read but not change;
- the settings file `/etc/meshloom/meshloom.env`, where `MESHCORE_DISABLE_PLUGINS=true` (commented out by default) locks every extension, kept as you left it when you upgrade or run the installer again;
- the database and your data in `/var/lib/meshloom`.

The package also recommends bubblewrap, which keeps plugins in a sandbox (see [Plugins](/en/docs/deep/plugins/)), and the service may run at most 512 processes and threads in total, plugins included.

Check it with:

```bash
sudo systemctl status meshloom
```

Meshloom listens on port 8000 on every network of the machine.

A copy-of-the-code installation runs as your own user from that folder, and its database is `data/meshcore.db` inside the folder. It does not update itself from the interface: update it by hand (see below).

### With Docker

The installer asks where to keep the Compose file (by default `~/meshloom`), then writes there:

- `docker-compose.yml`, with port 8000, a `./data` folder for the database and, if found, the USB radio and the Bluetooth system connection (D-Bus);
- `.env`, which holds `MESHLOOM_IMAGE`, the image to run.

On a new installation with a USB radio, Meshloom runs in the container as user 10001 instead of root (`MESHLOOM_RUN_AS_USER`, see below). Remove that line if you switch to Bluetooth or if the radio stops answering.

An existing `docker-compose.yml` is backed up first. If you edited it, the installer offers to keep your edits.

#### Update channel

The update helper follows one of two channels: **stable** (final releases only, the default) or **beta** (release candidates, then the final release). Switching installs nothing and never goes back to an older version: after a return to stable, the machine keeps its version until a newer stable release is out. Running the installer again keeps the channel and never moves to a release candidate: on beta, they come with the updates.

On the host, switch with one of these commands. The second shows the result:

```bash
sudo systemctl start meshloom-compose-channel-beta.service     # or meshloom-compose-channel-stable.service
cat ~/meshloom/update-status/channel.json
```

To forbid the beta channel on this machine, whatever an administrator chooses in Meshloom:

```bash
sudo systemctl mask --now meshloom-compose-channel-beta.path meshloom-compose-channel-beta.service
```

A helper installed by Meshloom 5.1.0 or earlier has no channel: run the installer again to update it.

#### Remove the update helper

Before you delete the stack, or to update it by hand from now on:

```bash
for unit in update channel-stable channel-beta; do sudo systemctl disable --now meshloom-compose-$unit.path; done
sudo rm -rf /etc/systemd/system/meshloom-compose-* /usr/lib/systemd/system/meshloom-compose-* /usr/lib/meshloom/compose-update /etc/meshloom/compose-update.env /var/lib/meshloom-compose-update
sudo systemctl daemon-reload
```

## Running `install_service.sh` yourself

From a copy of the code:

```bash
bash scripts/setup/install_service.sh
```

It needs `uv` and Python 3.13 or newer. If the system Python is older, `uv` downloads a suitable one itself. It asks whether to build the interface with Node.js 22.12 and npm 10 or newer, or to download a ready-made one. It then writes `/etc/systemd/system/meshloom.service`, starts it as your user, and gives the user access to serial and Bluetooth devices.

You can run it again after updating the code: it stops the service, rewrites the unit, reloads systemd and starts it again. It does not set up extensions or a password. To set variables, see [Variables and settings](/en/docs/deep/environment/).

To update such an installation, fetch the new code, then run the script again. It installs the dependencies, rebuilds or downloads the interface, and restarts the service. A copy made by the installer is pinned to a release: replace `X.Y.Z` with the number of the latest version, shown on the [release page](https://github.com/TwinRocket/meshloom/releases).

```bash
cd ~/meshloom
git fetch --depth 1 origin tag X.Y.Z
git checkout X.Y.Z
bash scripts/setup/install_service.sh
```

If you cloned the `main` branch yourself, `git pull` replaces the two `git` lines.

## Docker by hand

The image is `ghcr.io/twinrocket/meshloom`. The repository contains `docker-compose.example.yml`. Its main parts:

- `image: ${MESHLOOM_IMAGE:-ghcr.io/twinrocket/meshloom:latest}`. Without a `.env` file it follows `:latest`. To stay on a given release, write the line `MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:X.Y.Z@sha256:...` in a `.env` file next to it. Every release publishes its digests in a signed `OCI-DIGESTS` file.
- `ports: "8000:8000"`.
- `./data:/app/data`, for the database.
- `devices:`, to give the container a USB radio. The file contains an example path that does not exist on your machine: replace it with the path of your radio, or delete the two lines if your radio is on the network or on Bluetooth, otherwise the container does not start. The radio itself is chosen in the web interface.
- `MESHCORE_DATABASE_PATH: data/meshcore.db`, and `restart: unless-stopped`.

The container runs as root by default. To run it as user number 10001 instead, set `MESHLOOM_RUN_AS_USER: "10001"`. At startup, the container hands `./data` to that user and gives it the groups of the serial devices. If the radio still cannot be opened that way, Meshloom stays root and writes a warning in its log. As user 10001, Meshloom keeps only the two rights it needs to run plugins under their own account (`CAP_SETUID`, `CAP_SETGID`). This mode is the default for new Docker installations with a USB radio. It protects you against mistakes and against plugins, which never get those rights. It does not stop a real attack on Meshloom itself: someone who takes over the Meshloom process could use these rights to become root again inside the container, though not on the host. There is no setting that removes them while keeping plugins under their own account. Without the line, Meshloom runs fully as root, which is no safer. Before opening Meshloom to the Internet, read [Security](/en/docs/deep/security/). Do not use it with Bluetooth. Bluetooth needs more manual setup, described in [Radio transports](/en/docs/deep/transports/).

Plugins run in the container under user numbers 40000 to 49999 (see [Plugins](/en/docs/deep/plugins/)). Docker does not translate user numbers unless you turn on `userns-remap`, so on the host they are the same numbers. Meshloom skips a number that has an account inside the container, but it cannot see the host's accounts: if the host uses numbers in that range (often through a directory such as LDAP), a plugin's processes and the files it leaves in folders shared with the host belong to that account there. Leave the range unused on the host, or turn on `userns-remap`.

Several Meshloom containers on one host share these numbers too. Each Meshloom notes the numbers it uses in a `.meshloom-plugin-uids` folder of its temporary folders (`/tmp`, `/var/tmp`, `/dev/shm`) and never takes, nor cleans, a number another one noted there, so two copies that share `/tmp` or the IPC namespace (`--ipc=host`) stay apart. Copies that share nothing still start at different numbers. If you remove a Meshloom for good while its temporary folders stay (no reboot), its numbers stay taken until you delete its notes in `/tmp/.meshloom-plugin-uids`; Settings → Extensions says so when a number is blocked this way.

A few cases to know when running several Meshloom on one host:

- **A copied data folder.** The data folder holds a `plugin-install-id` file that tells this Meshloom apart from the others. A raw copy of the folder (to run a second Meshloom) carries it: delete `plugin-install-id` in the copy before starting it, and it gets a new one. If a plugin of the copy is then refused because the original holds its number, Settings → Extensions names the note: delete it if the original is gone, or uninstall and reinstall that plugin on the copy.
- **Shared processes, separate temporary folders.** With `--pid=host` but separate `/tmp`, the two Meshloom cannot see each other's notes. They rarely pick the same number, but if they do, a plugin of one could stop the other's plugin processes. Share `/tmp` too, or do not share the process namespace.
- **One Meshloom as root and one with `MESHLOOM_RUN_AS_USER` sharing `/tmp`.** The notes folder belongs to the one that started first; the other refuses to run plugins under their own accounts, for safety. Give them separate temporary folders.
- **A full temporary folder.** If a note cannot be written (for example a plugin filled `/dev/shm`), the plugin does not start and Meshloom says why in its log; the others keep running.

A Compose file written by hand cannot be updated from the interface. The installer's Docker mode adds a small helper that runs as root on the host: it pins the image by its signed digest in `.env` and installs updates when you ask in **Settings → Updates**. It never edits `docker-compose.yml`. Docker Desktop and rootless Docker get no helper: the stack follows `:latest`.

## Portainer

The repository's [`docker-compose.dev.yaml`](https://github.com/TwinRocket/meshloom/blob/main/docker-compose.dev.yaml) is meant for a stack that **follows the development version** (`main`), using the image published for each change (`ghcr.io/twinrocket/meshloom:edge`). In Portainer, point the stack at it and load the variables of `.env.example`:

```text
MESHLOOM_HTTP_PORT=8123
MESHLOOM_DATA_PATH=/opt/docker/meshloom/data
MESHCORE_DATABASE_PATH=data/meshcore.db
MESHCORE_DISABLE_PLUGINS=false
```

The file also publishes port 5001 (`MESHLOOM_PROXY_PORT`), used by the radio proxy once you enable it. `docker-compose.example.yml` does not publish it: add the port yourself if you turn the proxy on. To stay on released versions, use `docker-compose.example.yml` instead.

Nothing is built on your server. The image is published a few minutes after each change, but Portainer updates the stack as soon as it sees the change, so it usually fetches the previous image and keeps it until the next change. To get the latest one, redeploy the stack by hand a few minutes later: Meshloom fetches the newest image at each deployment. Portainer Business Edition can also do it on its own with **Force redeployment**.

Older versions of this file built the image on the server. Portainer copies each new version over the old files without deleting the ones removed from the repository, and such a leftover could make the build fail (`npm run build` ending with `exit code: 2`). A stack stuck on that error gets the new file at its next update. If it still fails, delete the stack and create it again with the same variables and data folder: your database is not touched.

The push notification contact is set in **Settings → Notifications**, and the radio's address and port in the web interface. A new, empty data folder starts with Community off: join it in the settings. See [Meshloom Community](/en/docs/deep/community/).

## From a checkout, for development

```bash
uv sync
uv run uvicorn app.main:app --reload --no-proxy-headers
```

`uv sync` creates the project's own `.venv`. Do not install these dependencies with `apt` or `dnf`. If `uv run uvicorn` stops with `ModuleNotFoundError: No module named 'meshcore'`, start here. See [Troubleshooting](/en/docs/deep/troubleshooting/).

For work on the interface:

```bash
cd frontend
npm install
npm run dev
```

The development server listens on `http://localhost:5173` and passes `/api` calls to port 8000. For production, build the interface once, then start the server:

```bash
cd frontend && npm install && npm run build && cd ..
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-proxy-headers
```

The server serves `frontend/dist` if it exists, otherwise `frontend/prebuilt` (a ready-made interface that `scripts/setup/fetch_prebuilt_frontend.py` downloads). If neither exists, it only serves the API. Run the repository's quality checks from its root:

```bash
./scripts/quality/all_quality.sh
```

### On Windows

To simply use Meshloom on Windows, take the [Windows installer](/en/docs/install/#on-windows). This part is for working on the code.

Meshloom also runs from a checkout on Windows, in PowerShell. Install [uv](https://docs.astral.sh/uv/) and Node.js first, then build the interface, one command at a time:

```powershell
cd frontend
npm.cmd install
npm.cmd run build
cd ..
```

`npm.cmd` rather than `npm`, because PowerShell may refuse to run scripts. Then start the server with one more option:

```powershell
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-proxy-headers --loop asyncio:SelectorEventLoop
```

Without `--loop asyncio:SelectorEventLoop`, MQTT integrations do not work; everything else does. A checkout has no update from the interface: update the copy of the code. [Extensions](/en/docs/deep/plugins/) are not available there.

## Database and updates

| Installation | Database |
|--------------|----------|
| Linux package | `/var/lib/meshloom/meshcore.db` |
| Docker | `./data`, mounted at `/app/data` |
| Windows installer | `C:\ProgramData\Meshloom\data\meshcore.db` |
| Copy of the code | `data/meshcore.db` in the folder |

`MESHCORE_DATABASE_PATH` moves it. An update never replaces your database: the structure is upgraded at startup, step by step.

With the Linux package, other accounts on the machine cannot read `/var/lib/meshloom`: use `sudo` to look at it or copy it. With the Windows installer, only administrators can open the data folder: see [Your data on Windows](/en/docs/install/#your-data-on-windows).

Next to the database, the `secrets.key` file holds the key that encrypts the secrets of your notification channels and integrations in the database (passwords, tokens, webhook and Apprise addresses). Meshloom creates it at its first start, readable by its own user only (mode 0600; on Windows, also by SYSTEM and administrators), and never shows it. The database alone cannot decrypt those secrets.

**Move an installation.** Stop Meshloom, then copy `meshcore.db` **and** `secrets.key` (the whole data folder is simplest) to the new place. Without `secrets.key`, Meshloom still starts and everything else works, but each notification channel and integration with a stored secret is switched off and marked *cannot be decrypted*: put the file back next to the database and restart, or type those secrets again. Meshloom then creates a new `secrets.key`. There is no way to change the key, and losing it loses only those secrets.

Next to the database, the `share-cache` folder keeps the shared images Meshloom has already downloaded (for example `/var/lib/meshloom/share-cache`), so a second view sends no request. It holds about 200 MiB at most (the images, their index and the database journal; the limit is approximate), drops the least recently viewed images first and keeps each one for 1 hour at most. An encrypted photo is kept there as sealed bytes only, never in clear. Deleting it is harmless, and Home Assistant backups leave it out.

The `share-tmp` folder, next to it, holds an image only while you share it: Meshloom checks it there (type, size, dimensions) before sending it, then deletes it, whether the upload worked or not. It is readable by Meshloom alone, emptied at every startup, and Home Assistant backups leave it out.

The recovery command `meshloom-admin` reads the same file; how to run it for each installation is in [Accounts and access](/en/docs/deep/access/).

**Settings → Updates** shows the update status and can check for a new version (**Check now**). Where it is supported, it installs the update from a signed source, either on request (**Install now**) or by itself inside a time window and on the days you choose. This works for a Linux package, for a Docker stack managed by the helper and for the Windows installer. A copy of the code is updated as described above. Elsewhere, update by hand:

```bash
sudo apt-get update && sudo apt-get install --only-upgrade meshloom
sudo dnf upgrade --refresh meshloom
sudo docker compose pull && sudo docker compose up -d
```

The first line is for Debian, Ubuntu and Raspberry Pi OS, the second for Fedora and similar systems, the third for Docker.

With `apt`, upgrade with `apt-get install`, `apt upgrade` or `apt-get full-upgrade`, not `apt-get upgrade`: since 5.0 the package recommends `bubblewrap`, and `apt-get upgrade` keeps back a package that brings a new one, without an error. In a script, without a terminal, `sudo apt-get -y -o Dpkg::Options::=--force-confold install --only-upgrade meshloom` keeps your `meshloom.env` without asking. With `dnf`, if you install `bubblewrap` by hand, restart Meshloom afterwards (`sudo systemctl restart meshloom`): it looks for it only when it starts.

Started by hand without `--host`, Meshloom answers only on the machine itself, at `http://127.0.0.1:8000`. The page at `/docs` documents the programming interface (API). It is not this website.

### The copy made before an upgrade

When an upgrade has to change the structure of your database, Meshloom first makes a copy of it, in the same folder, under a name that says which structure it holds and which version made it: for example `meshcore.db.schema95.before-5.0.0.db` from 4.18.3, or `meshcore.db.schema95.before-5.0.0-rc.1.db` on a release candidate (schema 87 for 4.18.0 to 4.18.2, schema 95 for 4.18.3, the last 4.18). When a `secrets.key` file exists, it is copied too, as `meshcore.db.schema144.before-5.1.0.secrets.key`. A new installation, or a start with nothing to upgrade, makes no copy.

- **Size.** The copy is as large as the database, and takes up to a few minutes on a Raspberry Pi with a large database (the log shows its progress). Meshloom asks for the size of the database plus a quarter of it, 64 MB at least, free in that folder.
- **If the copy fails.** Meshloom does not upgrade and does not start, and the log says why and how much space it needs. Your database is left as it was. Free some space and start again. An upgrade cannot be undone, so Meshloom prefers a start that waits to an upgrade with no way back.
- **How many.** Three at most: the oldest, your way back to the version you started from, the latest, and, if you follow release candidates, the one made from your last final version, kept until the next final version has started. A fourth can stay until then when Meshloom cannot tell which one that is. Delete them yourself when you no longer need to go back.
- **Private.** Each file can be read by Meshloom's user only (mode 0600). A copy holds everything the database holds, with its secrets. The full backup does not include it, and Home Assistant backups leave it out. If you back up the data folder yourself, leave out `meshcore.db.schema*` to save space, or protect it like the database.

### Going back to an older version

Meshloom 5.0 and later refuse to start on a database made by a newer version, and leave it untouched. **4.18 does not**: it opens a database that 5.0 migrated and runs on it without a word, so the copy must be put back before 4.18 starts. To go back, put the copy back. Everything received or changed since the upgrade is lost.

Go back to **4.18.3**, the last 4.18. Before you start 4.18, turn off automatic updates in its **Settings → Updates**, and hold the package so that nothing moves you to 5.0 again: `sudo apt-mark hold meshloom` (with `dnf`, `sudo dnf versionlock add meshloom`, which needs the versionlock plugin). With Docker, the pinned image below is enough. Do not run the usual install command afterwards: it installs 5.0 and migrates your database again. With the package held, it may also fail on that package.

1. Stop Meshloom.
2. In the data folder, put the copy in place of the database and remove the files that go with the old one (if the files are not yours, open a root shell first with `sudo -s`: with the Linux package `/var/lib/meshloom` is closed to other accounts, so a `sudo cp` from your own shell cannot expand the `*`):

   ```bash
   cp -p meshcore.db.schema95.before-*.db meshcore.db &&
     rm -f meshcore.db-wal meshcore.db-shm meshcore.db.migration-in-progress \
       meshcore.db.copy-in-progress.lock
   ```

   The number in the name is the schema of the version you go back to: `schema95` for 4.18.3, `schema87` if you went back to 4.18.0, 4.18.1 or 4.18.2. With several copies matching, or none, the command fails and the database stays as it was: list the copies with `ls meshcore.db.schema*` and name the file you want.

   Going back to 5.0 or later, also put back the key if the copy has one: `cp -p meshcore.db.schema144.before-5.1.0.secrets.key secrets.key`.
3. Install the older version, then start it:
   - Docker: in `.env`, set `MESHLOOM_IMAGE=ghcr.io/twinrocket/meshloom:4.18.3@<digest>`, with the digest from the `OCI-DIGESTS` file of that release (it starts with `sha256:`), then `docker compose up -d`. Without the digest, **Settings > Updates** cannot update this stack.
   - Linux package: download the package from the [releases page](https://github.com/TwinRocket/meshloom/releases), then `sudo apt install --allow-downgrades ./<file>.deb` or `sudo dnf downgrade ./<file>.rpm`.
   - Copy of the code: `git checkout 4.18.3`, then run `install_service.sh` again.
   - Home Assistant: restore the add-on from the backup Home Assistant offers to make before an update, and skip step 2: that backup holds the old database. This backup is optional, and without it Home Assistant cannot reinstall an older add-on, so leave the option ticked when you update. The restore replaces the add-on's whole folder and deletes the copies, since backups leave them out.

**If this machine went through `get.meshloom.app/next`:** with a Linux package, the machine is still on the pre-release package source, and an upgrade would install a pre-release and migrate your database again. Once 4.18 runs again with the copy in place, move the source back to stable right away, before any `apt upgrade` or `dnf upgrade`:

```bash
sudo sed -i 's# testing main# stable main#' /etc/apt/sources.list.d/meshloom.list   # apt
sudo sed -i 's#/rpm/testing/#/rpm/#' /etc/yum.repos.d/meshloom.repo                 # dnf
```

Do not use the usual install command for this: it also moves the source back to stable, but installs 5.0. Keep the package held. With Docker, the pin above is enough.

Your bots are back as they were on 4.18, and the `secrets.key` file left in the folder is simply not used. When you upgrade again, Meshloom makes a new copy and converts the bots again.
