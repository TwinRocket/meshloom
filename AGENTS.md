# Meshloom

A FastAPI backend drives one MeshCore radio (serial, TCP or BLE, through the
pinned `meshcore` library), stores everything in SQLite and serves a React
frontend, a REST API under `/api` and a WebSocket at `/api/ws`. It can talk to
Meshloom Community (the hosted service at `api.meshloom.app`).

This file is the entry point for every coding agent. Area files, read only when
you work there:

- `app/AGENTS.md`: backend (radio lifecycle, sending, migrations, Community client, updates, telemetry, push).
- `app/net/AGENTS.md`: the egress guard for user-chosen destinations (SSRF, IP pinning), and the one definition of a local client address (`local_address.py`).
- `app/fanout/AGENTS.md`: the fanout bus (MQTT, webhooks, Apprise, SQS, map upload).
- `frontend/AGENTS.md`: frontend (state, WebSocket client, i18n, layout).
- `frontend/src/components/visualizer/AGENTS.md`: the 3D packet visualizer.

Developer reference, `docs/dev/`:

- `database.md`: SQLite schema, migrations, indexes, retention.
- `auth.md`: local accounts (data model, argon2id, the auth gate, providers, permissions, sessions and cookie, CSRF rule, Host guard, tokens, TOTP, passkeys, kiosk, first run, `/api/auth` routes) and the manual checklist for the five install kinds plus the kiosk image, run before the 5.0.0 tag.
- `backup.md`: full backup sections and restore hooks.
- `community-client.md`: the Community client; `frontend-community.md`: its frontend state.
- `releasing.md`: branches, images, the release chain.
- `linux-packages.md`: `apply-update` and `set-channel` of the `.deb`/`.rpm`, a Rust program (`updater/crates/linux`), and the upgrade from the shell helpers.
- `ble-pairing.md`: BLE pairing through BlueZ.
- `feed.md`: the Feed's performance budget and the guards (query plans, store load test, row memoisation).
- `auth-fail-log.md`: the `AUTH_FAIL` log line (one per refused credential), the contract log watchers and the ban follow.
- `device-pairing.md`: device pairing codes and the QR payload, the contract a pairing phone app follows.
- `remote.md`: Meshloom Remote on the instance (identity, registration, device passes, enrolment, access requests, revocation, the relay link interface).
- `wake.md`: content-less wakes of paired phones (the relay, who is woken and when, what may leave).
- `radio-bench.md`: the opt-in live-radio suite.
- `loomguard.md`: LoomGuard repeaters (the `LG_STATS` decoder and its vectors, the settings catalogue, the fetching rules, the dashboard block).
- `windows.md`: Meshloom on Windows (layout, services, rights, trust, the steps of an update and a power cut at each, the installer, testing a build).
- `plugins.md`, `plugins-security.md`, `plugins/`: the plugin system and its isolation.

User docs: `docs/user/` (en, fr). Environment variables for users:
`docs/user/en/deep/environment.md`.

## Working rules

- **Docs and contracts are not authoritative.** Every `AGENTS.md`, README, user
  doc and contract was written by an LLM and may be wrong. Check every claim against
  the code before you rely on it. If a doc is wrong, fix it in the same PR.
- **Keep the docs in sync with every change** (code, config, CI, scripts, infra):
  check the `AGENTS.md` files, READMEs, `CONTRIBUTING.md`, `docs/dev/`, `docs/user/`
  (both languages; the website publishes it), the shared contracts and header
  comments, fix them in the same PR, and list the docs checked or updated in the PR body.
- **Contracts shared with Meshloom Community.** The source of truth is the
  Community API contract. Meshloom holds copies, such as
  `tests/fixtures/community_golden_vectors.json`, a byte-for-byte copy of the
  contract's golden vectors pinned by sha256 in
  `tests/test_community_golden_vectors.py`. The LoomGuard firmware's `LG_STATS`
  vectors (`tests/fixtures/lg_stats_v3_vectors.json`, `tests/test_lg_stats.py`)
  follow the same rule. Change a contract, or its copy here, in a dedicated commit prefixed `CONTRACTS:` and call it out in the PR description.
  Refresh copies, never edit them to make a test pass.
- **No tracker keys in this public repo.** No issue keys of the private tracker, no
  maintainers' hosts, LAN addresses or test stack, no private repository names, no task
  or decision ids of private planning documents: say the reason in plain words (`tests/test_no_private_refs.py` fails otherwise).
- **Out of scope until explicitly launched.** Do not start these, and do not "fix"
  them on the side:
  - Plugins: the marketplace (Store, in progress). The plugin host, bundled and local extensions are in, and the bots' `exec` is gone (`docs/dev/plugins.md`, `docs/dev/plugins-security.md`); custom repositories (GitHub `owner/name`, tier `custom`, unsigned) are in; the index Store and updates from a store are not started.
  - Radio proxy authentication. The proxy must keep binding to `0.0.0.0`.

  Every `/api` route needs a signed-in account
  (`app/auth/middleware.py`, `docs/dev/auth.md`) and declares the permission
  its role must hold (`app/auth/permissions.py`, default deny); CORS is
  same-origin plus the Allowed origins list and unsafe cross-site requests are
  refused. The rest of the posture (extensions running administrator-approved Python, the radio proxy on
  5001 by default (5051 in the HA add-on), unauthenticated and bound to `0.0.0.0` by owner decision, login-free
  trusted network rules, off until an admin turns them on) is described in `SECURITY.md`,
  "Known limits". It is a fact, not a recommendation. The user page is
  `docs/user/{en,fr}/deep/access.md` (same headings in both languages).
- **No environment variable for anything a user tunes.** Settings live in
  `app_settings` and the UI. Retired variables are imported once into an existing
  database, then only warned about (`app/services/legacy_env_settings.py`,
  `app/services/radio_transport.py`). Developer-only variables (table in
  `app/AGENTS.md`) never appear in user docs, READMEs, `.env.example` or example composes.
- Prefer fewer, stronger modules over thin wrappers. Use typed contracts (Pydantic
  models, TS types) at API, WebSocket and repository boundaries. Keep refactors
  behaviour-preserving, with tests around the moved seam.

## Repository map (non-obvious parts)

```
meshloom/             the Home Assistant add-on (not a Python package): config.yaml, run.py,
                      Dockerfile FROM the GHCR image
meshloom_plugin/      plugin child runtime (runner, RPC framing, import policy): stdlib only,
                      shipped next to app/ (docs/dev/plugins.md, "Runner")
pkg/keys/             public release key and its procedure (README.md)
pkg/nfpm/             .deb/.rpm packaging, systemd units, root update helper (built from updater/crates/linux),
                      fail2ban filter and jail (fail2ban/, disabled by default; docs/dev/auth-fail-log.md)
scripts/quality/      all_quality.sh (the gate)
scripts/build/        publish.sh (release), tag_release.sh (recovery); see CONTRIBUTING.md;
                      build_windows_zip.ps1 (local Windows test build, docs/dev/windows.md)
scripts/setup/        install.sh and the embeds it carries (sync_installer_embeds.py)
updater/              the updater in Rust (cargo workspace): shared core and the Windows
                      service host, updater and installer (README.md, docs/dev/windows.md)
docs/user/            user docs, published by meshloom.app from the latest X.Y.Z tag, not from main
docker-compose.dev.yaml  runs ghcr.io/twinrocket/meshloom:edge (never builds; see below)
.github/workflows/    docker.yml (:edge from main, release images), windows-package.yml (Windows zip
                      and installer, called by release.yml); see docs/dev/releasing.md
tests/radio_bench/    opt-in live-radio suite (marker `radio`), docs/dev/radio-bench.md
```

## Architecture invariants

- **Radio in.** `meshcore` events reach `app/event_handlers.py`. Raw RF
  (`RX_LOG_DATA`) goes through `app/packet_processor.py`: parse, decrypt, dedupe,
  store. `CONTACT_MSG_RECV` and similar events are a fallback or supplement.
- **Fan-out.** `broadcast_event()` (`app/websocket.py`) always sends to the
  WebSocket clients. With `realtime=True` it also notifies the radio proxy, the
  fanout modules and Web Push; historical decryption passes `realtime=False`.
- **Radio out.** Routers call services; services take the radio lock
  (`radio_operation()`) and call `meshcore`. Outgoing messages are stored with `outgoing=1`.
- **Background work.** Fire-and-forget work goes through
  `app.background_tasks.spawn()`, never a bare `asyncio.create_task`: `spawn()`
  keeps a strong reference, logs exceptions and is drained at shutdown. A
  long-lived loop may use `create_task` only if it keeps the task in an
  attribute and cancels it at shutdown.
- **Community egress.** Opted out means no connection to the Community hosts but
  the public release check (`fetch_meshloom_latest`). Every other egress goes through the guard in
  `app/services/meshloom_community.py` (`community_egress_state()`); never add a
  call path around it. The few bounded exceptions and the "waiting for a
  position" level are in `app/AGENTS.md`. The radio's position leaves only in
  the IATA bind and the on-click IATA suggestion.
- **Share egress.** Sharing off (`share_enabled`, the default) or Community off means no
  connection at all to the share service. Every request goes through
  `share_request()` in `app/services/share.py` (`share_egress_state()`, then the
  egress guard with `SHARE_HOST` as the only allowed host), never a separate path;
  `tests/test_share_off_no_egress.py` sweeps it (`app/AGENTS.md`).
- **Features on TwinRocket infrastructure need Community**. Meshloom Remote
  and Links & Files refuse to turn on while Community is off (409 `remote_community_off`,
  `share_community_off`) and pause, settings kept, when it is turned off
  (`meshloom_community.add_enabled_change_listener`). The live map and the observer
  publisher are Community itself. A new feature backed by TwinRocket servers follows the
  same rule.
- **Remote egress.** Meshloom Remote off (`remote_state.enabled`, the default) or
  Community off means no connection at all to `relay.meshloom.link`. Every registry
  request goes through `_registry()` in `app/services/remote.py` (the opt-in and
  Community, then the egress guard with `RELAY_HOST` as the only allowed host); the relay
  socket (`app/services/remote_relay.py`) opens only while Remote and Community are on
  and Remote is registered, to `wss://<RELAY_HOST>/v1/connect` only.
  `tests/test_remote_off_no_egress.py` and `tests/test_community_off_no_egress.py`
  sweep both directions (`docs/dev/remote.md`).
- **Wake egress.** No registered phone, wakes off (`wake_enabled`) or Community off means no
  connection at all to `wake.meshloom.link`. Only `send_wake` and `delete_wake_address`
  (`app/push/send.py`) go there, called by `app/push/wake.py` after its checks, without a body
  (`docs/dev/wake.md`, `tests/test_wake.py`).
- **Relayed requests.** The relay client dispatches each relayed stream in process
  (`await app(scope, receive, send)`) with `scope["state"]["via"] = "relay"`, the
  visitor's address as `client`, `https`/`wss` and the slug `Host`, after checking
  the device pass again; forwarding headers are dropped. Never mark a request
  `via = relay` anywhere else, and never treat one as LAN.
- **User-chosen destinations.** The notification webhook, Web Push, their
  test routes and the fanout outputs (webhook, Apprise, SQS, map upload) go
  through the egress guard (`app/net/egress_guard.py`, see `app/net/AGENTS.md`):
  validated before any connection, then sent pinned to a validated IP where
  the client allows it (not Apprise, not boto3). Apprise URLs also pass the
  scheme allowlist of `app/net/apprise_urls.py`. A new outbound path to a
  user-chosen URL must use the guard. A caller with a fixed set of hosts (the
  Store client, the plugin `http` capability, the share service client) passes
  a `HostAllowlist` and sends through `follow_checked_redirects` (each redirect
  hop re-validated, bodies capped while streaming).

## Commands

```bash
uv sync                                   # backend deps (Python >= 3.13; CI: 3.13, 3.14)
uv run uvicorn app.main:app --reload --no-proxy-headers  # backend on :8000
cd frontend && npm ci && npm run dev      # Vite on :5173, proxies /api to :8000 (Node 26)

./scripts/quality/all_quality.sh          # THE gate: must be green before any PR
```

`all_quality.sh` autofixes first (`ruff check --fix`, `ruff format`,
`eslint --fix`, `prettier --write`), so it may leave edits behind: commit them.
Then it runs `pyright app/ meshloom_plugin/`, `pytest tests/`, `vitest run`, `tsc` and `vite build`.
CI (`.github/workflows/all-quality.yml`, aggregate job `all-quality`) runs the
same checks in check mode, and the backend tests on Windows too, on every pull request and on pushes to `main`
(a branch without a pull request gets no CI; `main` skips the code that already passed as is on its
pull request, `docs/dev/releasing.md`, "One test run per code"), so an unformatted
file passes locally and fails in CI if you do not commit the autofix. Prettier checks every file under
`frontend/src/`, Markdown included.

`dbus-fast` is a runtime dependency on Linux only, but the dev group installs it
on every platform so pyright resolves the BlueZ imports on macOS too.

Backend lint and format are plain `uv run ruff check` and `uv run ruff format --check`
over the whole repo, with no path arguments, so local and CI run the same thing. Ruff
also formats the Python code blocks inside Markdown (`docs/**/*.md`): format them
(`uv run ruff format`) when you edit a doc. The backend CI job runs
pytest quietly with `-rfE --tb=short`, appends the failed tests to the job
summary (`scripts/ci/junit_summary.py`) and uploads `pytest-report.xml` as an
artifact, so a failure stays visible even if the raw log is cut short.

The `test_db` fixture (`patched_database()`, `tests/conftest.py`) loads each `:memory:` database
from a fully migrated image built once per process by a real `Database.connect()`
(`Database.export_snapshot` / `connect_from_snapshot`); file paths still replay the real
migrations. `tests/test_database_snapshot.py` pins the two to the same schema. A new migration
needs nothing; a test that needs a half-migrated database opens its own `Database(path)`.

The backend also runs on Windows, from source and without plugins. Start it there with
`--loop asyncio:SelectorEventLoop` (MQTT needs it, `app/windows_loop.py`). Import a
POSIX-only module (`pwd`, `grp`, `fcntl`) only where Linux is already known, open binary
files with `os.open` through `app/private_file.py` (or with `O_BINARY`), and always name the
encoding of a text file. A test Windows cannot run says why with `tests/platform_support.py`.

Targeted runs:

```bash
PYTHONPATH=. uv run pytest tests/test_x.py -q
cd frontend && npm run test:run && npm run lint && npm run typecheck && npm run build
uv run python scripts/setup/sync_installer_embeds.py --check   # install.sh embeds in sync
scripts/build/check_signing_keys.sh                              # pkg/keys consistent
```

`updater/` (Rust) is checked by its own CI jobs, not by `all_quality.sh`. After a change there,
run in `updater/`: `cargo fmt`, `cargo clippy --locked --workspace --all-targets -- -D warnings`,
`cargo test --locked --workspace` (rustup installs the pinned toolchain).

The e2e tests (`tests/e2e`, Playwright) need a real radio and are not part of
the gate (`CONTRIBUTING.md`). Neither is the radio bench (`tests/radio_bench`,
skipped unless `MESHLOOM_RADIO_BENCH_URL` is set): it drives a running instance
and its radio through the API and the radio proxy, restores every setting it
changes and checks they are back (`docs/dev/radio-bench.md`):

```bash
MESHLOOM_RADIO_BENCH_URL=http://host:8010 MESHLOOM_RADIO_BENCH_PROXY=host:5011 \
  uv run pytest tests/radio_bench -m radio -n 0
```

## Conventions and pitfalls

- **Packet identities.** `raw_packets.id` is deduplicated by payload hash, path
  bytes excluded. The WebSocket-only `observation_id` is unique per RF arrival;
  the frontend renders and dedupes on it. The packet hash rule
  (`app/path_utils.py`, `calculate_packet_hash`) is shared with Community through
  the golden vectors, which must all pass.
- **Message dedup** is done by unique indexes, not time windows:
  `idx_messages_dedup_null_safe` on `(type, conversation_key, text,
  COALESCE(sender_timestamp,0))` for `CHAN`, `idx_messages_incoming_priv_dedup`
  on incoming `PRIV` plus `sender_key`. A duplicate channel insert adds a path,
  and for an outgoing message bumps the echo count. Same sender + text + second
  on a channel is indistinguishable from an echo: accepted, not a bug.
- **Hashtag rule (decided, #71/#73).** Key derivation hashes the exact name,
  `SHA256("#name")[:16]` (`hashtag_key_from_name`, `app/data/meshcore_channels.py`):
  no trim, no lowercasing, only one leading `#` dropped then re-added. The official
  MeshCore app normalisation (trim, lowercase, `^#[a-z0-9-]+$`, 30 bytes) applies
  **only to user input in the UI** (`frontend/src/utils/hashtagInput.ts`). Names
  from the Community catalogue, the cracker, imports or the API are never normalised.
- **Keys.** Channel keys are 16 bytes, stored as 32 uppercase hex characters.
  Public keys are 64 hex characters; prefix lookups (`LIKE 'prefix%'`) must be unambiguous.
- **Deployments that never delete files.** A Portainer GitOps stack copies each
  new commit over its old tree and never removes a file deleted upstream. That is
  why `docker-compose.dev.yaml` pulls `:edge` instead of building: once, the old
  `useCommunityLeave.ts` shadowed the new `.tsx` and broke `tsc` while CI was
  green. Anyone may still build from such a tree, so:
  - `npm run build` type-checks only what `src/main.tsx` reaches
    (`frontend/tsconfig.build.json`); `npm run typecheck` checks everything.
  - Never rename or delete a file discovered on disk: `app/migrations/_NNN_*.py`
    (the runner refuses two files with one number) and
    `frontend/src/i18n/locales/slices/*.json` (read by `import.meta.glob`).
  - Never change a module's extension (`.ts` to `.tsx`): resolution prefers `.ts`.

## Delivery flow

1. Outside contributors open or reuse an issue first (`CONTRIBUTING.md`). The
   repository owners may open a PR directly.
2. Branch off up-to-date `origin/main`, one branch per lot (`fix/…`, `docs/…`, `feat/…`).
   Branches and images: `docs/dev/releasing.md`, "Branches".
3. Small, atomic commits that each pass the tests: history is kept, bisect relies on it.
4. Get `./scripts/quality/all_quality.sh` green locally.
5. Open a PR that links the issue (`Closes #N`, when there is one) and states
   what was left out on purpose.
6. `main` is protected by a ruleset: PR required, checks `all-quality`,
   `analyze (python)` and `analyze (javascript-typescript)` green, merge commit
   only, no deletion or force-push. Admins bypass it (that is how `publish.sh`
   pushes the release commit). The
   `release-tags` ruleset reserves `X.Y.Z` and `X.Y.Z-rc.N` tags to admins. No workflow pushes
   a branch or creates a tag.
7. Merge with a **merge commit**, only after a human approves (a convention: the
   ruleset requires no review).

## Releases and signing

- A release is `scripts/build/publish.sh X.Y.Z`, run by an admin on `main`
  equal to `origin/main`, after writing the `[X.Y.Z]` section of `CHANGELOG.md`.
  It bumps the version sources, pushes `main`, then the tag; CI builds, signs and
  publishes everything. Never bump versions or push tags by hand
  (`scripts/build/tag_release.sh` is the recovery tool). The whole chain is in
  `docs/dev/releasing.md`; the key procedure is in `pkg/keys/README.md`.
- A release candidate is `scripts/build/publish.sh X.Y.Z-rc.N`, on `main`:
  a signed GitHub pre-release, `:X.Y.Z-rc.N`, and the apt/dnf
  `testing` suite. Testers install it through `get.meshloom.app/next`
  (`docs/dev/releasing.md`). It must reach no stable user: no `:latest`, no `:X.Y`, no
  `stable` suite, no add-on bump, no site rebuild, no armhf. Keep that true, and
  covered by `tests/test_release_flow.py`.
- No job that runs third-party code (npm, `uv sync`, cargo, a Docker build) may hold the
  signing key or a write token; key-holding jobs declare
  `environment: release-signing` and receive the key as a named secret, never
  through `secrets: inherit`.
- Clients trust only the public key committed in `pkg/keys` (fingerprint
  `D852F2F0892ABF379F52D110FB3EB7BBC43935C8`) or embedded in `install.sh`, never
  a key fetched at install time. CI holds only the signing subkey.
- `install.sh` embeds the public key, its fingerprint, the compose helper and
  the apt pin. After changing any of them, run
  `scripts/setup/sync_installer_embeds.py`; the tests run it with `--check`.
  Keep `install.sh` under 126 000 bytes: `bash -c "$(curl ...)"` passes it as one
  argument, and Linux caps that at 128 KiB.
- A doc change in `docs/user/` reaches meshloom.app only with the next release. Their frontmatter must be valid YAML (quote a `description` that contains ": "): `tests/test_docs_frontmatter_yaml.py` checks it, because an invalid file in a tag breaks every site build and a tag cannot be rewritten.
- **Updater: the root side never reads anything the app writes.** The app only
  writes a trigger file; the root helper upgrades only from the signed source and
  publishes a status file the app only reads. Details in `app/AGENTS.md`, "Updates".
