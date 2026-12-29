# Releasing Meshloom

Developer reference for maintainers. The rules an agent must follow are in the
root `AGENTS.md`, "Releases and signing"; the key procedure and rotation are in
`pkg/keys/README.md`; the scripts are listed in `CONTRIBUTING.md`.

## Key

The key is `pkg/keys/`: primary fingerprint
`D852F2F0892ABF379F52D110FB3EB7BBC43935C8`, RSA-4096, certify only, kept offline.
CI only holds the signing subkey, in the secret `MESHLOOM_REPO_GPG_PRIVATE_KEY`
(see "Who can read the key" below).
Clients and installers trust the public key committed in `pkg/keys` (or embedded
in `install.sh`), never a key fetched at install time. The procedure and the
rotation steps are in `pkg/keys/README.md`.

## Branches

- `main` is the only long-lived branch: every PR targets it, releases and release
  candidates are cut from it (below), and it publishes the `:edge` image.
- What an admin configures, outside the repository files: the `main` and `release-tags`
  rulesets and the `EDGE_DEPLOY_WEBHOOKS` secret (below).

## Chain

1. A release is one command, run by an admin on `main`:
   `scripts/build/publish.sh X.Y.Z`. It builds and publishes nothing itself.
   - Usual flow: write the `[X.Y.Z]` section of `CHANGELOG.md` without
     committing it, then run the script. That edit is the only local change it
     accepts (`release_tree_clean_but_changelog`); it then leaves the section
     as-is. Without a section, it asks for the bullets (or `--notes-file`).
   - It refuses unless you are on `main` equal to `origin/main` and the tag
     exists neither locally nor on origin. It runs the gate, regenerates
     `LICENSES.md`, bumps the version sources (`pyproject.toml`,
     `frontend/package.json`, `meshloom/config.yaml`, the `FROM` tag in
     `meshloom/Dockerfile`), the root version of `frontend/package-lock.json`
     and `uv.lock`, checks them with
     `check_version_consistency.sh`, freezes the migrations this version ships
     (`freeze_migrations.py`, below), commits exactly those files,
     `CHANGELOG.md` and `LICENSES.md` (unless `--skip-licenses`) ("Updating changelog + build for X.Y.Z"), pushes `main`,
     then creates and pushes an annotated, unsigned tag (the artifacts are what
     the release key signs). The tag is pushed only after `main` is.
   - Published migrations never change. `scripts/build/freeze_migrations.py X.Y.Z`
     adds the sha256 of the migrations not listed yet to
     `tests/fixtures/published_migrations.json` and records the version; it refuses,
     writing nothing, when a listed one changed. An rc freezes its migrations too:
     testers ran them, so what an rc got wrong is fixed by a new migration. If you ever
     bump a version without `publish.sh`, run it by hand:
     `tests/test_published_migrations.py` fails when the recorded version is not the one
     in `pyproject.toml`.
   - `scripts/build/tag_release.sh X.Y.Z` is the recovery tool for a run that
     pushed `main` but not the tag. It refuses unless you are on a clean `main`
     equal to `origin/main`, HEAD carries `X.Y.Z` and a CHANGELOG section, the
     `all-quality` check is green on HEAD and the tag is new, then pushes the
     tag after confirmation (`--dry-run` runs the checks only).
   - After publishing, press **Refresh latest release** in the ops console:
     instances learn the version from Community, which otherwise reads GitHub
     only every 24 h.
   - Do not publish a 4.18.x any more. The app shows and holds on what
     Community says, but the root helpers resolve their target themselves: an
     instance applying a 4.18.x while a 5.x is the newest release installs
     that 5.x, across the hold (`app/AGENTS.md`, Updates).
2. A tag `X.Y.Z` triggers `release.yml` (`workflow_dispatch` only re-publishes
   an existing tag: `gh workflow run release.yml --ref X.Y.Z`; the workflow and
   `create_github_release.sh` never create a tag). That workflow first waits
   for All Quality to be green on `main` for the tagged commit ("One test run per code", below), as
   `docker.yml` does on its side, then runs `preflight`: `check_version_consistency.sh` and a check that the secret
   matches `pkg/keys`. Then it builds the frontend zip and the nFPM `.deb`/`.rpm`
   for amd64 and arm64 (`linux-updater` builds the root helper with cargo and
   `nfpm-stage` assembles the tree, both without the key; `nfpm` signs it with nFPM), and the Windows zip and installer ("Windows", below). Once all of
   them are built, it publishes the GitHub release with `install.sh`. Then it calls:
   - `publish-linux-repo.yml`: rebuilds a **signed apt + dnf repository** and
     deploys it to GitHub Pages (`https://twinrocket.github.io/meshloom`), with
     `InRelease`/`Release.gpg`, `repomd.xml.asc`, `meshloom.gpg` and
     `meshloom.asc`. It fails closed on a missing key, a missing package, an
     unsigned package or one of another version in stable. Its `build` job holds
     the key, its `deploy` job the Pages token.
   - `sign-manifest.yml`: attaches `SHA256SUMS(.asc)` (debs, rpms, frontend zip,
     Windows zip and `Meshloom-Setup.exe`, `install.sh`) and `OCI-DIGESTS(.asc)`
     (`ghcr.io/twinrocket/meshloom:X.Y.Z sha256:<index digest>`). It fails
     closed.
   - the Raspberry Pi image job, and a dispatch of `nfpm-armhf.yml`. The armhf
     job reruns the repo publication and the manifest once its package is
     attached. Its `assemble` job ends with the `smoke` stage of
     `Dockerfile.nfpm-armhf`: the tree is imported on a bare trixie with only the
     armhf Depends of `pkg/nfpm/nfpm.yaml.tmpl` (`libc6 (>= 2.38)`, `libffi8`), so
     a compiled extension needing an undeclared library fails the build.
   - both `linux-repo` and `sign-manifest` take the key as a named secret, never
     `secrets: inherit`.
   - `docs-site.yml`: POSTs the Cloudflare deploy hook
     (`DOCS_SITE_DEPLOY_HOOK`) so meshloom.app rebuilds its docs from the new
     tag. A doc change merged on `main` reaches the site only with the next
     release; `workflow_dispatch` on `docs-site.yml` rebuilds it by hand.
3. `docker.yml`, triggered by the same tag push, builds the multi-arch GHCR
   image (amd64, arm64, armv7): `:edge` and `:main` on `main`; `:latest`, `:X.Y.Z` and `:X.Y` on `X.Y.Z`
   tags; `:X.Y.Z-rc.N` alone on `X.Y.Z-rc.N` tags; `:sha-<short>` on all of them. On a tag it names the image
   only once the GitHub release is public ("When a job fails", below). Its `Deploy` job then calls the
   maintainers' deploy webhooks, which live in secrets: on `main` those in
   `EDGE_DEPLOY_WEBHOOKS` (stacks on `docker-compose.dev.yaml`). It runs on `ubuntu-latest` and, when
   `CF_ACCESS_CLIENT_ID` / `CF_ACCESS_CLIENT_SECRET` are set, sends that service
   token for webhooks behind an access gate; a self-hosted runner is not an option
   on a public repository (a fork pull request could run code on a maintainer's
   machine). The call takes no query parameter and never forces an image pull:
   whether a stack pulls the new image is the stack's own setting. An unset webhook
   secret is a notice and a failed call a warning, never a red run.
   Tag builds also get a build provenance attestation. Pull requests build
   without pushing.
4. `install.sh` embeds the public key, its fingerprint, the compose helper and
   the apt pin. After changing any of them, run
   `scripts/setup/sync_installer_embeds.py`; the tests run it with `--check`.

## Windows

`windows-package.yml` runs `scripts/build/build_windows_zip.ps1` on a GitHub Windows
machine and hands over two files, `meshloom-X.Y.Z-windows-x64.zip` and `Meshloom-Setup.exe`
(`docs/dev/windows.md`). `release.yml` calls it for every release, candidates included.

- It runs npm, cargo and uv: no key, no secret, a read-only token, and no cache, neither
  read nor written. The `SHA256SUMS` signed by `sign-manifest.yml` covers both files. Nothing
  carries a Windows signature.
- The same job builds the package on a pull request that changes `updater/`, the build
  script, `uv.lock`, or either workflow. Its artifact stays 14 days and is never published.
- `sign-manifest.yml` requires the two files for any tag that has `windows-package.yml`, and
  not for an older one, which the armhf workflow may still sign again.

## One test run per code

`scripts/ci/tested_code.py` keeps All Quality from testing the same code twice.

- A pull request always runs everything, on its merge with its base. When all is green, the
  `all-quality` job leaves an artifact named after the Git tree it tested
  (`tested-tree-<tree>`, 14 days).
- A push to `main` looks for its own tree. If a green run of this repository (not of a fork)
  tested exactly it, every job is skipped and `all-quality` is green in seconds. If `main` had
  moved since the pull request ran, the tree is different and everything runs. So does it at any
  doubt: API error, expired artifact.
- The commit of `publish.sh` changes the version, so its tree is new and `main` tests it in full.
  `release.yml` and `docker.yml` do not test it again: each waits for that run (up to 75 minutes)
  and stops unless it is green.

## When a job fails

- **All Quality is red on `main` for the release commit**: Release and Docker stop at "All Quality
  on main". Re-run the failed jobs of All Quality, then, once green, repair as below. GitHub
  re-runs a run for 30 days only: past that, a red one means a new version. Publishing an old
  tag again needs that green run too.

- **Before `publish`** (tests, `preflight`, packages, Windows): no GitHub release, no
  package, no image. For a final, one thing is public all the same: the add-on, below. A
  release without its Windows package does not go out, as without a `.deb`: a Windows computer
  follows the same version numbers as the others, and would find a version that it cannot
  install. To go out without it all the same, cut the release from a commit that takes
  Windows out of `release.yml` and `list_release_assets.sh` and deletes
  `windows-package.yml`.
- `docker.yml` starts on the same tag and used to publish `:latest` when `release.yml` had
  stopped on a test (5.1.1). Its `release` job now waits for the public GitHub release
  (`scripts/build/wait_for_github_release.sh`) and fails when the Release run has ended
  without one.
- **After `publish`** the release is public and the rest follows: the image, then `SHA256SUMS`,
  the apt/dnf repository, the Pi image. A failure there is repaired by re-running the job.
  Until `SHA256SUMS.asc` is up, a Windows computer and the Docker helper that look for this
  version install nothing and say so.
- **`nfpm-armhf.yml` takes its recipe from `main`, not from the tag.** A re-run of a run older
  than the Rust updater (5.2.0 and before) stops with "No updater at": the old workflow does
  not build it. A new dispatch works, but replaces the published armhf package of that version
  with one that has the helpers of `main`: do it only if that package is missing.

### Repair a release that stopped before `publish`

1. Re-run the failed jobs of Release.
2. As soon as they have started, without waiting for the end, re-run the failed jobs of
   Docker. Its `release` job waits again, up to 100 minutes. Re-run before Release has
   started, it fails again at once.
3. If Docker was forgotten, `sign-manifest` waits 90 minutes for the image and shows a warning
   with the link of the Docker run to re-run. Past that, or when Docker failed on
   anything else than that wait, it fails: re-run the failed jobs of Docker, then
   `sign-manifest`.

The files that one job leaves for the next are kept 14 days. After that, re-run all the jobs
of both workflows instead of the failed ones.

### Home Assistant while a final is stopped

`publish.sh` pushes `main` before the tag, with the new version in `meshloom/config.yaml` and
in the `FROM` of `meshloom/Dockerfile`, and Home Assistant reads `main`. From that push until
the image exists, it offers the new version and the update fails to build, because the base
image is not there; the installed version stays. That is the length of a build when all
goes well, and lasts as long as the release is stopped otherwise. A candidate does not touch the
add-on.

So repair quickly. If it takes more than a few hours, put the `version:` line of `config.yaml`
and the `FROM` tag of `Dockerfile` back to the previous stable version on `main`, in one pull
request, and leave `pyproject.toml` and the rest alone. The tests accept an add-on on an
earlier stable version when both files name the same one (`check_version_consistency.sh
--addon-may-lag`); a tag is still refused unless all versions are equal. The release is not
affected: every job reads the tag. Once the image is out, put the new version back the same
way. If the version is abandoned, the next final `publish.sh` writes both files.

## Release candidates

`scripts/build/publish.sh X.Y.Z-rc.N`, by an admin on `main` equal to
`origin/main`, after writing the `[X.Y.Z-rc.N]` section of `CHANGELOG.md`.
It pushes `main`, then the tag. Only this form is accepted: `rc.N` with `N`
from 1, no leading zero, no `beta`. `tag_release.sh` recovers it the same way.

It bumps `pyproject.toml`, `frontend/package.json`, the root version of
`frontend/package-lock.json` and `uv.lock` (which records
the PEP 440 form, `5.0.0rc1`), and freezes its migrations like a final. `meshloom/config.yaml` and the `FROM` of
`meshloom/Dockerfile` stay on the last stable release, and
`check_version_consistency.sh` requires that: Home Assistant reads `config.yaml`
from the default branch, and bumping it would offer the rc to every add-on user.

### What an rc publishes

| Channel | `X.Y.Z-rc.N` |
|---|---|
| GitHub release | Flagged pre-release, `--latest=false`, at creation and at every edit |
| Packages | `meshloom_X.Y.Z~rc.N-1_{amd64,arm64}.deb`, `meshloom-X.Y.Z~rc.N-1.{x86_64,aarch64}.rpm`, signed. GitHub turns `~` into `.` in the asset name; the version inside does not change. No armhf |
| Other assets | `install.sh`, the prebuilt frontend zip, `meshloom-X.Y.Z-rc.N-windows-x64.zip`, `Meshloom-Setup.exe`, `SHA256SUMS(.asc)`, `OCI-DIGESTS(.asc)`, the Pi Lite image and its manifest |
| Image | `ghcr.io/twinrocket/meshloom:X.Y.Z-rc.N` and `:sha-<short>`, with a provenance attestation |
| apt/dnf | Suite `testing` |

Nothing else moves: not `:latest`, not `:X.Y`, not the apt `stable` suite, not
`releases/latest` (so neither `get.meshloom.app`, nor the updater, nor the
Community mirror, which rejects pre-releases), not the add-on, not the site
(`release.yml` skips `docs-site.yml`, which also ignores a hand-published
pre-release). A dispatch of `docker.yml` on an rc tag is just as safe: `:latest`
depends on the ref being a strict `X.Y.Z` tag, and it refuses any tag `release.yml`
would refuse (`-rc.0`, `-beta.1`).

`publish` attaches exactly the assets above (`list_release_assets.sh`): anything
else in its artifacts stops the release.

`nfpm-armhf.yml` and `rpi-image.yml` refuse an rc. Their recipe comes from the
default branch, not from the rc's commit. The rc's image comes from the
`rpi-image` job of `release.yml`; to redo it, re-run that job.

Versions order correctly everywhere: `4.18.2-1 < 5.0.0~rc.1-1 < 5.0.0~rc.2-1 <
5.0.0-1` for dpkg and rpm, and PEP 440 reads `5.0.0-rc.1` as a pre-release of
`5.0.0`.

### The rc's notes

`[X.Y.Z-rc.N]` in `CHANGELOG.md` becomes the body of the GitHub release
(`create_github_release.sh`) and the annotation of the tag (`publish.sh`,
`git tag -F`, whose default cleanup drops every line starting with `#`, so the tag
has no headings; the GitHub release keeps them). `release_extract_changelog_section`
takes everything from the line starting `## [X.Y.Z-rc.N]` up to the next `## [`.

- Write it for a tester: `### Known limits of this pre-release` near the top, then what a
  user notices, then a `### Français` part with the same content, as in stable sections.
- Keep it well under GitHub's limit of 125,000 characters for a release body. Past it,
  `gh release create` fails after the tag is pushed, with the assets built.
- Links are absolute, to the tag (`.../blob/X.Y.Z-rc.N/docs/...`): a release body does not
  resolve a relative path, and the site is not rebuilt for an rc.
- `publish.sh` leaves an existing section as it is, date included: fix the date before
  running it. The section may already be committed.
- `## [Unreleased]` stays on top for what lands next. Each rc gets its own section while
  the cycle runs. For the final, the rc sections are removed from `CHANGELOG.md` and
  replaced by one rewritten `X.Y.Z` section, without the pre-release parts (done for
  5.0.0). The rc notes stay in git history, in the `CHANGELOG.md` of the rc commits.
- `create_github_release.sh` runs only on the commit an existing tag points at, where
  `CHANGELOG.md` still has that rc's section. Once an rc's tag is deleted, it cannot be
  re-published.
- The 5.0 cycle's development log, per feature, is no longer in the file: 5.0.0-rc.1's
  section replaced it, and that section was removed in turn. Read it in `CHANGELOG.md` at
  commit `3003b5511ef5450762fa3369ddc00637f922b066`, the rc sections in the rc commits. Not
  revised, so some entries were superseded later. Check any of it against the code.
- The links of `docs/user/*/prerelease.md` and `docs/user/*/upgrade-4-18.md` are site
  paths (`/en/docs/...`, `/docs/...` in French), like the other pages, and resolve once the
  site carries the 5.0 documentation. A tester who reads them on GitHub before the final gets
  a 404. In a changelog section, user pages are absolute `https://meshloom.app/en/docs/...`
  links and other files are absolute links to the tag.
- A section written ahead of the tag is dated `Unreleased`. `publish.sh`
  never dates an existing section: an `Unreleased` header ships as-is in the tag and the
  GitHub release. Date it before running `publish.sh`, and commit it or leave it as the
  one local change `publish.sh` accepts.

### How a tester gets an rc

`get.meshloom.app/next` redirects to the `install.sh` of the rc that the `testing`
suite serves (the get.meshloom.app service reads
`apt/dists/testing/main/binary-amd64/Packages`), and answers with a script that changes
nothing when that suite serves a stable version.

- The rc's `install.sh` is `scripts/setup/install.sh` with one line changed, which names
  the rc (`scripts/build/stage_install_sh.sh`). A stable release attaches the file byte
  for byte.
- Packages: it moves the apt or dnf source to `testing` and installs from there, with no
  fallback. armhf is refused: `testing` has no `binary-armhf`. Docker: it pins the rc by
  the digest in its signed `OCI-DIGESTS`, without the helper's `--bootstrap`, which pins
  the latest stable release.
- Windows: `Meshloom-Setup.exe` from the GitHub pre-release. It follows the beta on a
  computer that has chosen no channel (`docs/dev/windows.md`, "Installer").
- Updates: what the app announces comes from Community (`app/AGENTS.md`, "Updates"). A
  tester gets a newer rc by running `/next` again, or from the beta channel below. `compose-update` refuses to go to an older version, rc numbers included, and
  `apply-update` only ever upgrades.
- Every installer from this version on refuses, before writing anything, to go below an
  installed rc, or to a lower major than the one installed (a 4.18 target on a 5.0, the
  message `major_below`). Below an rc, the message says to run `/next` again (it refreshes
  the Docker update helper) or to wait for the final. A stable target below the installed stable of the same major is
  left alone. The 4.18 installers do not refuse: under Docker they pin 4.18 over the migrated
  database. `docs/user/{en,fr}/prerelease.md` says not to run them there.
- After the final, an apt or dnf machine stays on `testing`, which serves that final until
  a later rc is published: the updater then announces the stable release and installs that
  rc. The regular installer or `set-channel stable` (below) puts the source back on
  `stable`. Docker keeps its rc pin until the helper applies the release, then goes on
  following its channel.
- Known limits:
  - With no answer from `releases/latest`, the regular installer has no target, so it does not refuse.
  - On dnf, that missing answer exits 0 with the source on `stable`; `/next` restores it.
  - A stale `installer.conf` can refuse a fresh stack after an rc above stable.
  - It can also refuse after the documented return from a 5.1 rc to 5.0.0: treat before the 5.1 cycle.
  - A failed `up` keeps the rc's pin, and its message does not say to run `/next` again, which repairs it.
  - After a failed `up` the helper stays disabled until `/next` is run again.
  - On Docker, the stable installer refuses a host whose `.env` pins an rc
    above stable, even after a return to the stable channel: `/next` refreshes its helper.
- There is no return command: testers restore their own copy on a fresh 4.18 install or
  use a new instance (`docs/user/{en,fr}/upgrade-4-18.md`).
- `install.sh` must stay under Linux's limit for one argument (128 KiB, `MAX_ARG_STRLEN`):
  `bash -c "$(curl ...)"` passes the whole file as one, and above it the command does not
  start, with `Argument list too long`. `tests/test_install_prerelease.py` holds it under
  126 000 bytes.

### Switching a package install between suites

`/usr/lib/meshloom/set-channel stable|beta` (root, `updater/crates/linux/src/channel.rs`) rewrites the
suite of the apt or dnf source and installs nothing: channel `beta` is suite `testing`.
`apply-update` then installs from there. Nothing goes down on the way back: the host keeps
its release candidate until `stable` serves something higher, with `apply-update`, `apt
upgrade` and `dnf upgrade` alike.

- The app asks by touching `/var/lib/meshloom/request-channel-stable` or
  `request-channel-beta`. Each has its own `meshloom-channel-<channel>.path` and
  `.service`, the channel is a literal in `ExecStart=`, and root never reads, deletes or
  chowns the file. Polkit lets `meshloom` start those two services, as a fallback.
- The package source is the only truth. `/var/lib/meshloom-update/channel.json` reports it
  (its shape is in `channel.rs`); postinstall and every start of
  `meshloom.service` publish it again (`--publish`), so an edit by hand or by the installer
  shows after a restart. `--publish` keeps an error less than 10 minutes old, so the
  restart that ends an update does not hide a request refused because of it. No file
  means a package older than the helper.
- Only the exact source `install.sh` and `postinstall.sh` write is changed, after the
  signature checks of `apply-update` (`--check-sources`). Anything else is refused
  (`custom_source`, `unsigned_source`, `no_source`), and so is beta on armhf (`armhf`).
  The form of the source lives in those two files and in `updater/crates/linux/src/source.rs`: change the three together.
- It shares a lock with `apply-update` and allows one change every 10 s.
- postinstall may make a source signed, but keeps its suite: only `set-channel` and the
  installers move a host.
- To forbid a channel on a host, mask both units:
  `systemctl mask --now meshloom-channel-beta.path meshloom-channel-beta.service`.
  Upgrades keep the mask.

### Update channel on Docker

`scripts/setup/helpers/compose-update` follows `stable` (the `releases/latest` redirect) or
`beta`: the higher of that release and the `meshloom` version of the apt `testing` suite.

- Beta reads no GitHub API and parses no JSON: `InRelease` (`gpgv`, with the embedded keyring
  and the pinned primary fingerprint), the SHA-256 it gives for
  `main/binary-amd64/Packages`, then the one `meshloom` version there (`~rc.` read as
  `-rc.`). amd64 stands for every architecture: the image is one index. The digest then
  comes from that tag's signed `OCI-DIGESTS`, as for stable. Anything missing or doubtful
  is an error that leaves the pin as it is, for example an rc whose `OCI-DIGESTS` is not up yet.
- The choice is one word in `/var/lib/meshloom-compose-update/channel` (root only; no file
  means `stable`), written by `compose-update --channel stable|beta`. The app asks with an
  empty `data/request-channel-stable` or `-beta`; the unit that fires carries the channel
  (`meshloom-compose-channel-{stable,beta}.{path,service}`) and nothing under `data/` is
  read. A switch installs nothing and shares a lock with the update.
- The helper publishes `update-status/channel.json`: `{"schema":1,"channel","supported",
  "reason","error","updated_at"}`. `reason` is `custom_source` (the image in `.env` is not a
  signed pin) or `unsigned_source` (no release key or no `gpgv`). No file means a helper
  without channels.
- The channel units live in `/usr/lib/systemd/system`, so that `systemctl mask` can lock the
  beta ones and the installer, run again, leaves the lock in place.
- The installer keeps the channel. `/next` sets `beta` when none was chosen and the beta units
  are not masked. `--bootstrap` pins the stable release whatever the channel, as the installer
  announced, and keeps a pin that is above it: an rc only comes from `/next` or an update.
- `error` in `channel.json` is about the last switch. An update that ends keeps the error of a
  switch it made wait too long; the next run clears it.
- The helper pulls before it writes `.env`, and the installer puts `.env` back after a
  failed pull: the pin is never on an image the host does not have.
- `install.sh` carries the helper and its units without their comment lines.

### The repository's suites

GitHub Pages replaces the whole site on every deployment, so **every** run of
`publish-linux-repo.yml` rebuilds both suites from the published releases
(`scripts/build/resolve_linux_repo_channels.py`), whichever release started it.

```
apt/dists/stable/    pool/main/       the X.Y.Z asked for, else GitHub's latest release
apt/dists/testing/   pool/testing/    the newest complete rc newer than stable
                     pool/main/       stable's packages, when there is no such rc
rpm/$basearch/                        stable
rpm/testing/$basearch/                testing
```

- Client lines: `deb [signed-by=...] https://twinrocket.github.io/meshloom/apt testing main`,
  and `baseurl=https://twinrocket.github.io/meshloom/rpm/testing/$basearch`.
- Same key and same `Origin` as stable. The apt pin (`meshloom.pref`) goes by
  host, so a source on `testing` needs no change there.
- `testing` has no `binary-armhf` during an rc.
- An rc in `stable` is refused three times: the resolver takes only a strict
  `X.Y.Z` not flagged pre-release (a tag `5.0.0` flagged pre-release is refused
  too, it used to reach every stable user), `check_linux_repo_packages.sh` requires
  each `.deb` to be exactly `X.Y.Z-1` and each `.rpm` to have that release's name,
  and the two trees are scanned apart.
- Every package served is signed. `check_deb_signed.py` verifies a `.deb`'s origin
  signature against `pkg/keys` (a `.deb` released since 4.18 carries one; dpkg and
  apt never read it), and `check_rpm_signed.py` checks that an `.rpm` has a signature
  header.
- An rc that is incomplete, unflagged, unsigned, of the wrong version or too large
  is left out with a warning, and `testing` serves stable, unless the run asked for
  that rc by name: a broken candidate must not stop a stable publication
  (`fetch_linux_repo_packages.sh`). Stable always fails closed.
- A run that fails deploys nothing, and the live repository stays as it was.
- To withdraw an rc: delete its GitHub release, then re-run the publication.
- A rollback with `-f version=4.18.1` holds only until the next run that names no
  stable release, and an rc is such a run: stable goes back to GitHub's `latest`.
  Move `latest` to the rollback target as well (`gh release edit 4.18.1 --latest`),
  or the next rc undoes it.
- `Date:` in `dists/stable/Release` changes on every deployment, also for an rc.
  To check that stable did not move, compare the hash of
  `dists/stable/main/binary-*/Packages`.

The size of the site is the other limit: GitHub allows 1 GB for a Pages site, and
measured on 4.18.2 and a 5.0 candidate it is 556 MiB without an rc, 716 MiB with one.
Above 950 MiB of packages, which leaves 50 MiB for the metadata and the keys, the
rc is left out before anything is built, under the rule above.
`build_linux_repo.sh` warns above 900 MiB in any case.

### After the final

Once the `testing` suite serves the final (`apt/dists/testing/main/binary-amd64/Packages`
and `rpm/testing/` name `X.Y.Z-1`) and `get.meshloom.app/next` answers that no
pre-release is open, an admin may delete the rc releases and tags (the `release-tags`
ruleset allows deletion only through the admin bypass):
`gh release delete X.Y.Z-rc.N --cleanup-tag --yes` for each. If `testing` still served an
rc, re-run the publication for the final:
`gh workflow run publish-linux-repo.yml -f version=X.Y.Z`. The
`ghcr.io/twinrocket/meshloom:X.Y.Z-rc.N` images stay until removed separately.

### The channel in the app

Settings > Updates lets an administrator follow the beta (the `testing` suite, or the
beta channel of the Docker helper) or go back to stable; how it works is in
`app/AGENTS.md`, "Updates". For a release candidate:

- Beta machines are told about it through Community (`prerelease` of
  `GET /v1/meshloom/latest`). Its own `auto_update_hold` stops them from installing it on
  their own, rc numbers included (`below: 5.2.0-rc.3` holds rc.1 and rc.2).
- A machine that was on the beta before it was chosen in the app, through `/next` for
  example, is told but installs nothing on its own until an administrator confirms.

## A bad 5.0.x

Always fix forward: cut 5.0.1 (or the next patch) from `main`, as any release.

- Never move GitHub `latest`, the stable apt/dnf suite or GHCR `:latest`/`:5.0` to
  anything below 5.0.0, not even with the rollback of "The repository's suites"
  (`-f version=4.18.3`). `get.meshloom.app` serves the `install.sh` of `latest`: a 4.18
  `latest` hands every new run the 4.18 installer, which does not know 5.0 and starts
  4.18 on a database 5.0 migrated (4.18 opens it without a word). The installers from
  5.0.0 on refuse to go below an installed 5.0 (`refuse_going_below_a_prerelease`), the
  4.18 ones do not. A 4.18 stable suite would also strand package users on a version
  apt and dnf never go back to.
- Moving `latest` back to an earlier 5.0.x is possible but no help: nothing installs
  below what a machine runs (`compose-update` and `apply-update` only upgrade).
- While the fix is cut, Community can stop instances from applying the bad release on
  their own: the hold Community publishes (`auto_update_hold`), a constant set in its
  code, holds auto-apply when `current < below <= latest`. Set `below` to the bad
  version, then back once the fix is out: with `below` under `latest`, the hold keeps
  applying to every instance below it. The current hold (`below` 5.0.0) carries a reason
  about accounts, shown to users: rewrite it when you move `below` to a bad 5.0.x. A manual apply stays
  allowed, and the helpers resolve their target themselves (`app/AGENTS.md`, Updates).

## Who can read the key

No job that runs third-party code holds the key or a write token:

| Workflow | Without the key | With the key |
|---|---|---|
| `release.yml` | `frontend` (npm), `linux-updater` (cargo), `nfpm-stage` (`uv sync`), `windows` (npm, cargo, `uv sync`) | `preflight`, `nfpm` |
| `nfpm-armhf.yml` | `frontend` (npm), `updater` (cargo), `assemble` (build backends, under QEMU) | `package` |
| `publish-linux-repo.yml` | `deploy` (Pages token) | `build` |
| `sign-manifest.yml` | | `sign-manifest` |

Between importing the key and erasing it, these jobs run only the checked-out
scripts, `python3 -I` on `check_rpm_signed.py`, `gpg` and nFPM. Every other step,
the third-party actions included (`docker/login-action`, `attest-build-provenance`,
`upload-artifact`, `upload-pages-artifact`), runs before the import or after the
erasure. nFPM (`install_nfpm.sh`) and the standalone Python (`build_nfpm_packages.sh`)
are checked against a pinned sha256, and `setup-uv` has a pinned version: bump the
digest with the version. The assembled tree reaches the signer as data, one tarball
unpacked outside the workspace: a compromised build dependency can end up in the
package, but cannot read the key or replace what handles it. A branch cannot stand
in for a release: these workflows check out `refs/tags/<version>`.

These jobs declare `environment: release-signing`. Before any job naming it,
`release.yml` runs `signing-environment` (`check_signing_environment.py`, no key,
no privilege) and stops unless that environment exists and is limited to selected
refs: GitHub creates a missing environment by itself, with no protection at all.
This applies to stable tags too. It only covers
`release.yml`: dispatching another of these workflows by hand before the setup below
would create the environment unprotected.

**Setup, by the owner, in this order:**

1. Settings > Environments > New environment: `release-signing`.
2. Deployment branches and tags > Selected branches and tags. Add the branch `main`
   and the tag pattern `[0-9]*.[0-9]*.[0-9]*`.
3. Add the secret `MESHLOOM_REPO_GPG_PRIVATE_KEY` to that environment, then delete the
   repository secret of the same name. While the environment has no secret of that name,
   its jobs read the repository secret. Its value is the CI subkey,
   rebuilt from the offline backup ("Rebuild the CI subkey" in `pkg/keys/README.md`).
   Never `public/meshloom.asc`: a public key imports without error, and `preflight`
   stops with an empty fingerprint in `CI secret key fingerprint ( ) does not match`.

An environment secret takes over from a repository secret of the same name, so a wrong
value there stops the release even with a good repository secret.
