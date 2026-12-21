# The updater of the Linux packages

The `.deb` and `.rpm` run two root commands, `/usr/lib/meshloom/apply-update` and
`/usr/lib/meshloom/set-channel`. Since this change they are one static program built from
`updater/crates/linux`, on top of `updater/crates/core`, instead of two shell scripts. apt
and dnf still install everything: the program only chooses what they are allowed to do.

What the app sees does not change: the trigger files, the units, `status.json`,
`channel.json`, the arguments, the exit codes and the refusal sentences
(`frontend/src/utils/channelRefusal.ts`) are the ones of the shell helpers. The trust model is
in `app/AGENTS.md`, "Updates"; the channels in `docs/dev/releasing.md`, "Switching a package
install between suites".

## Layout

- `src/main.rs`: one program, two names. It reads the name it was started under
  (`argv[0]`): `apply-update`, `set-channel`, anything else exits 2.
- `src/source.rs`: the package manager (apt or dnf), the checks that the Meshloom source is
  signature-checked (`--check-sources`), the channel a source follows and the rewrite of its
  suite.
- `src/update.rs`: `apply-update`. Cooldown 120 s, lock, `apt-get update` then
  `apt-get install --only-upgrade meshloom` limited to the Meshloom source (dnf: first
  `bubblewrap` from the system repositories when it is missing, then `upgrade` limited to the
  `meshloom` repository), progress in `status.json`, never a downgrade.
- `src/channel.rs`: `set-channel stable|beta|--publish`, one change every 10 s.
- `src/host.rs`: root check, lock, child processes, signals. `MESHLOOM_HELPER_TESTING=1` with
  `MESHLOOM_HELPER_ROOT` moves every path under a test directory; nothing else is read from
  the environment.

The package uses from core only the status files, the lock, the cooldown stamp and the
versions. `core::run::Backend` is not used: apt and dnf fetch, check and install by
themselves, and the program must keep the order and the messages of the old helpers.
core's downloads, signatures and zip are behind its `download` feature, which only the
Windows crate enables, so the Linux program carries no TLS or OpenPGP code.

## Two files, not a link

nFPM installs the same program twice, as two regular files (`pkg/nfpm/nfpm.yaml.tmpl`). dpkg
puts the new symlinks of a package in place at once but renames regular files only at the
end of the unpack, and rpm replaces files one by one. With a link, `set-channel` could point
at the old shell `apply-update` in the middle of an upgrade, or point at nothing after a power
cut. With two files, each name is either the old command or the new one.

## The first update

A machine on 5.1 or 5.2 is updated once more by its shell `apply-update`:

- systemd started it with `sh`, which already has the file open: dpkg and rpm replace it by a
  rename, so the running script goes on reading the old file to its end, and calls no other
  helper after apt or dnf returns;
- the package's scriptlet (`pkg/nfpm/postinstall.sh`) runs the new `set-channel --publish`,
  `systemctl daemon-reload`, and restarts `meshloom.service`, whose `ExecStartPre=` publishes `channel.json` once more;
- the old `set-channel` calls `sh /usr/lib/meshloom/apply-update --check-sources`. If it runs
  in the moment between the two renames, `sh` reads a program and fails: `channel.json` says
  `unsigned_source` until the scriptlet publishes it again, a second later;
- `RuntimeDirectory=` stays in `meshloom-update.service`: the shell helper of 5.2.0 and older
  keeps its pipe there, and the unit reloaded during its own run must not remove it.

Every update after that runs the program. A package upgrade replaces the running program by a
rename too: the process keeps its inode until it exits.

## Lock and interruptions

`/var/lib/meshloom-update/lock` is the same file, with the same `flock(2)`, as before, so an
old shell helper and the program exclude each other. The program leaves the lock open in apt
and dnf: when it is killed, they finish and keep the lock until they exit. `apply-update`
waits 30 s for it, `set-channel` 10 s.

SIGTERM or SIGINT during apt or dnf waits for them to finish, then writes
`update failed (exit N)` and exits 143 or 130. A `kill -9` leaves `status.json` at
`applying`; the next run writes over it. When systemd kills the unit (`kill -9` of its main
process), it kills apt or dnf as well: on Debian dpkg then needs `dpkg --configure -a` before
the next update, as with the shell helper.

## SELinux and hardening

On Fedora both files get the label of `/usr/lib` (`lib_t`), like the shell scripts, and the
targeted policy lets `init_t` run them. The units keep their hardening (`ProtectSystem`,
`ProtectHome`, `NoNewPrivileges` on the channel units, a private `RuntimeDirectory`): the
program needs nothing more than the scripts did.

## Build

`scripts/build/build_linux_updater.sh [--arch amd64|arm64|armhf] --output FILE` cross-builds
a static musl program with `cargo --locked` and rustup's own linker (`rust-lld`): no C
toolchain, no emulation, the toolchain of `updater/rust-toolchain.toml`. About 0.6 MB, 0.3 MB
compressed, a few seconds per architecture once the dependencies are built.

`scripts/build/build_nfpm_packages.sh` builds it when it assembles a tree, or takes it with
`--updater FILE`; `--package-only` takes it from the tree or `--updater`, and refuses a link or
a program for another processor. Release jobs build it in a job of its own with no key, no
write token and no cache (`release.yml`, `linux-updater`; `nfpm-armhf.yml`, `updater`); the
signing jobs only pack it (`tests/test_updater_workspace.py`).

## Checks

`tests/test_update_helpers_exec.py` runs the shell helpers' cases against the program, on
fake machines (stub `apt-get`, `dnf`, `systemctl`), when `MESHLOOM_LINUX_UPDATER` names it.
`scripts/quality/all_quality.sh` builds it on a Linux with rustup; CI always does
(`all-quality.yml`, job `updater`). The Rust checks are those of `docs/dev/windows.md`,
"Checks".

Before merging a change here, try it on real machines: a Debian and a Fedora container with
systemd, the last published package installed, upgraded from a local repository signed with
a throwaway key, then one more update, both channels, and the refusals (bad signature, no
network, masked channel unit, `kill -9` in the middle).
