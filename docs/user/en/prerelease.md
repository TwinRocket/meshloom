---
title: Try the pre-release
description: Install or move to a Meshloom release candidate with one command, and how to go back.
level: start
order: 2.9
---

A pre-release (a release candidate, `5.0.0-rc.1` for example) is the next version before it is final. It can have bugs that a stable release would not. A machine only receives one if you run the command below or the installer of a pre-release on Windows, [switch its package source](#switch-the-package-source) or choose the [beta](#choose-the-beta-in-meshloom).

The 5.0 pre-release period is over: 5.0.0 is out. If your machine still runs a 5.0.0 release candidate, see [After the final release](#after-the-final-release).

## Before you start

Copy your data first, or try the pre-release on a new instance. Coming from 4.18, read [Upgrading from 4.18](/en/docs/upgrade-4-18/). What changed and the known limits are in the [release notes](https://github.com/TwinRocket/meshloom/releases).

## Install or move to the pre-release

Paste this into a terminal:

```bash
/bin/bash -c "$(curl -fsSL https://get.meshloom.app/next)"
```

It is the normal installer, with the same questions. When no pre-release is open, it says so and changes nothing.

It works with the `apt` and `dnf` packages on 64-bit machines, and with Docker. 32-bit machines have no package: Docker covers ARMv7 there. ARMv6 and 32-bit x86 have no image.

On Windows, download **Meshloom-Setup.exe** from the pre-release on the [releases page](https://github.com/TwinRocket/meshloom/releases): see [On Windows](/en/docs/install/#on-windows).

## Choose the beta in Meshloom

With a Linux package, an installer-managed Docker install or the Windows installer, open **Settings > Updates** and choose **Beta**: the page then offers pre-releases, and the final release once it is out. Make a [full backup](/en/docs/backup/) first. The change installs nothing by itself, unless automatic updates are on.

Choose **Stable** to go back. Meshloom never installs an older version: the machine keeps its pre-release until the final release is out.

With **Automatic updates** on, pre-releases are installed too, at once if you choose the beta during the chosen hours. If the machine was already on the beta, through the command above for example, automatic updates wait until you confirm the beta on that page. Installing by hand stays possible.

If there is no choice, the page says why: the Home Assistant add-on, a container you run yourself, a copy of the code and 32-bit packages have no beta. An older Docker install only needs the installer once.

## Get a newer pre-release

On the beta, **Settings > Updates** offers it. You can also run the same command again. On stable, the page does not announce pre-releases. It never offers to go back to 4.18.

With Docker, the command also puts the update helper on the [beta channel](/en/docs/deep/install-paths/#update-channel), unless you chose a channel before or locked the beta one: the next update installs the newest pre-release, or the final release once it is out.

## After the final release

**Settings > Updates** offers the final release, and the machine stays on the pre-release until you accept.

- **Docker:** the update pins that final release. The machine stays on the beta channel if it was there, so a later update can install the next pre-release.
- **`apt` or `dnf` package:** the machine stays on the pre-release package source. That source serves the final release until the next pre-release comes out. From then on, an update, from **Settings > Updates** or with `apt upgrade` or `dnf upgrade`, installs that pre-release.

To follow stable releases again, choose **Stable** in **Settings > Updates**. If the page offers no choice, or to do it from the machine:

1. **Docker only:** go back to the stable channel first. If the command answers `Unit meshloom-compose-channel-stable.service not found`, your update helper has no channels: skip this step.

   ```bash
   sudo systemctl start meshloom-compose-channel-stable.service
   ```

2. Run the usual install command, once the final release is out:

   ```bash
   /bin/bash -c "$(curl -fsSL https://get.meshloom.app)"
   ```

The install command moves the package source back to the stable one, and installs the final release if the machine is still on a pre-release, with `apt` and with `dnf` (it upgrades an installed `rpm` package and installs `bubblewrap` if it is missing, so extensions keep their isolation). With Docker, it pins the final release and keeps the channel you chose.

To move only the package source back, see [Switch the package source](#switch-the-package-source).

## Switch the package source

For an `apt` or `dnf` package, from Meshloom 5.1.1. This changes which releases the machine follows and installs nothing; update as usual afterwards:

```bash
sudo /usr/lib/meshloom/set-channel stable   # stable releases
sudo /usr/lib/meshloom/set-channel beta     # pre-releases, then the final release
```

Back on stable, the machine keeps its pre-release until a newer stable release is out: nothing is downgraded by an update from Meshloom, `apt upgrade` or `dnf upgrade`. `dnf distro-sync` is the exception: it goes back to the version of the source, so do not run it then. The command only changes the source written by the installer, and leaves a mirror or a source you edited alone. The beta is not available on 32-bit machines.

To forbid the beta on a machine:

```bash
sudo systemctl mask --now meshloom-channel-beta.path meshloom-channel-beta.service
```

On an older version, edit the source yourself:

```bash
sudo sed -i 's# testing main# stable main#' /etc/apt/sources.list.d/meshloom.list   # apt
sudo sed -i 's#/rpm/testing/#/rpm/#' /etc/yum.repos.d/meshloom.repo                 # dnf
```

## Go back

Two ways:

- Use a new instance, and keep this one as it is.
- Restore your own copy of the data on a fresh install of the stable release you came from. From 4.18, the steps are in [Going back to 4.18](/en/docs/upgrade-4-18/#going-back-to-418).

Never run a 4.18 install script (a copy of its `install.sh` you kept) on a machine running a pre-release or 5.0. It does not know them, and can start 4.18 on the migrated database, without asking for the 5.0 account. With a package, run from a `sudo` account, it can also rewrite `/etc/meshloom/meshloom.env` and drop the lines you added. Running `get.meshloom.app/next` again puts the pre-release back. The installer served since 5.0.0 refuses to go below an installed pre-release or 5.0, and changes nothing.
