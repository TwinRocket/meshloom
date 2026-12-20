# Updater

One updater for every kind of installation, in Rust. Today: Windows. The apt/dnf and Compose
backends come later and will replace `pkg/nfpm/apply-update`, `pkg/nfpm/set-channel` and
`scripts/setup/helpers/compose-update`.

- `crates/core`: versions, channels, status files, lock and cooldown, downloads, signatures,
  zip, and the order of an update (`run.rs`). Platform-free.
- `crates/windows`: the Windows service host, updater and installer (`docs/dev/windows.md`).

A platform implements the `Backend` trait of `crates/core/src/run.rs`: what is installed, what
is offered, fetch, install, restart. Everything else is shared.

Rules:

- The privileged side never reads anything the app writes. The app starts it and reads its
  status.
- A version comes only from a source signed with the release key of `pkg/keys`.
- No automatic rollback, on any platform. A version is tried before the running one stops,
  where the platform allows it.
- `status.json` has a `code` when an update failed for a reason the app can explain
  (`Kind::code` in `crates/core/src/error.rs`).
- No job that holds the signing key runs cargo (`tests/test_updater_workspace.py`).
- Few dependencies. `deny.toml` lists the accepted licences and explains each advisory that
  is set aside.

The commands are in `docs/dev/windows.md`, "Checks". They are not part of
`scripts/quality/all_quality.sh`; CI runs them.
