# Meshloom on Windows

The service host, the updater and the installer for Windows x64 (Windows 10 22H2 and 11).
The code is `updater/crates/windows`, on top of `updater/crates/core`, which knows nothing
of Windows (`updater/README.md`).

**State of the work.** The three programs and the local build script exist. No release
publishes the zip yet, and the app has no Windows install kind: `start_apply`
(`app/services/update_apply.py`) does not start the Windows services, so the button of
**Settings** > **About** does not work there yet. Extensions are not available on Windows (`docs/dev/plugins.md`).

## Layout

```text
C:\Program Files\Meshloom\          administrators and the system write, users read
  current                           the version that runs: "5.2.0"
  settings.json                     {"port":8000,"keep_awake":false}
  versions\5.2.0\                   one folder per version, never changed once named
    python\                         private CPython, dependencies in Lib\site-packages
    app\  meshloom_plugin\  frontend\dist\  build_info.json
    bin\                            meshloom-service.exe, meshloom-updater.exe, Meshloom-Setup.exe
    keys\                           release keyring of that version
  versions\.new-5.3.0\              being unpacked
  state\                            administrators only: lock, last start, channel
  work\                             administrators only: downloads
C:\ProgramData\Meshloom\            the service passes through
  data\                             the service writes: meshcore.db, secrets.key
  logs\                             the service writes: meshloom.log, five files of 5 MB
  update\                           the service reads: status.json, channel.json,
                                    updater.log, install.log
```

`crates/windows/src/layout.rs` holds these names, `sys/security.rs` the rights, written in
SDDL. Both folders are asked from Windows, not from environment variables.

Any user can create `ProgramData\Meshloom` before the installer runs, and would own it. A
folder that does not belong to the administrators or the system, or that is a link, is renamed
`Meshloom.untrusted-<time>` and a new one is created. The installer never changes rights
inside an existing `data`.

## Services

| Service | Account | Program | Starts |
| --- | --- | --- | --- |
| `Meshloom` | `NT SERVICE\Meshloom` | `meshloom-service.exe` | with Windows |
| `MeshloomUpdate` | LocalSystem | `meshloom-updater.exe service update` | on demand |
| `MeshloomChannelStable` | LocalSystem | `meshloom-updater.exe service channel-stable` | on demand |
| `MeshloomChannelBeta` | LocalSystem | `meshloom-updater.exe service channel-beta` | on demand |

**The host** (`sys/host.rs`) reads `current` and runs, from the folder of that version:

```text
python\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port <port> --no-proxy-headers
    --loop asyncio:SelectorEventLoop
```

- Environment: every inherited `PYTHON*` variable is dropped, then `PYTHONUTF8=1`,
  `PYTHONUNBUFFERED=1`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`,
  `MESHCORE_DATABASE_PATH` (in `data`) and `MESHLOOM_UPDATE_STATUS_PATH` (in `update`).
- Privileges: only `SeChangeNotifyPrivilege`. A service account normally also gets the right
  to impersonate its clients, a known way up to the system account.
- Stop: Ctrl+Break, which uvicorn takes as a clean stop, then 30 seconds, then the process is
  ended. All processes are in one job that ends with the host. The service asks for the
  "preshutdown" notice, with 45 seconds: an ordinary shutdown leaves 5.
- Crash: the host stops with an error and the service manager starts it again after 5
  seconds, 30 seconds, then every 2 minutes.
- Keep awake, when chosen in the installer: the computer does not go to sleep while it is
  plugged in. The screen still turns off.

**The updater services.** The app can start and query them, nothing else: it cannot stop them
or change what they run. Arguments given to `StartService` are not read
(`sys/service.rs`). What to do is in the command line of the service.

## Trust

- A version comes from the release page (stable) or from the signed package index (beta), and
  its zip must be listed in the `SHA256SUMS` of that release, signed by the release key. The
  name of the zip contains the version, so the line of another version cannot be reused. A
  version that is not higher than the installed one is refused.
- The accepted key is the one whose primary fingerprint is in `pkg/keys/FINGERPRINT`, built
  into the programs. The signing subkey can be renewed: each version ships a keyring in
  `keys\`, merged with the built-in one, and only subkeys certified by that primary key count.
  The full policy is at the top of `crates/core/src/openpgp.rs`.
- **An installation that stays off past the expiry of its subkey** cannot check a newer
  release: run the latest `Meshloom-Setup.exe`.
- Nothing the app writes is read by a privileged program. `/api/health` is the one exception
  that cannot be avoided: the answer is cut at 64 KB and 5 seconds, compared, and thrown away.
- The programs are not signed with a Windows certificate (owner decision). SmartScreen warns
  when the installer is opened from the Internet.
- DLLs are searched in `System32` only, the C runtime is linked in.

## Update

`crates/windows/src/engine.rs`. The installer runs the same steps. There is no rollback: if
the new version does not start, the status says so and the next update, or the installer,
replaces it. The database may already have been migrated, so going back would not be safe.

| Step | If the power goes |
| --- | --- |
| 1. Remove leftovers, download the zip to `work\`, check its SHA-256 | The old version runs. Leftovers go at the next update. |
| 2. Unpack to `versions\.new-X`, check the contents, flush the disk | Same. |
| 3. Rename to `versions\X`, flush | Same. `versions\X` is whole; the next update unpacks it again. |
| 4. First installation only: list the uninstaller in **Apps & features** | The uninstaller removes what is there. |
| 5. Stop `Meshloom` | The old version starts with Windows. |
| 6. Replace `current` in one step, flush | Old or new version, each whole. |
| 7. Point `Meshloom` at the new host | The old host runs the new version: how a version is started does not change between versions. The same if this step fails. |
| 8. Start, wait for the new version to answer | The new version starts with Windows. |
| 9. Point the updater services, the uninstaller and the shortcut at the new version | Some still use the previous one, which is still there. |
| 10. Delete older versions, except the previous one and any that a service uses | Deleted by the next update. |

After a power cut `status.json` still says `applying`; the app stops believing it after 20
minutes. The next update starts normally.

**"The new version answers"** means: `/api/health` answers 200, the version in it, when there
is one, is the right one, and the process that listens on the port was started by the
`Meshloom` service. The version alone is not enough: an anonymous caller is told it only
before the first account exists, and another program could listen on the port. The wait is 10
minutes by the clock, because a large database can take minutes to migrate, and ends at the
third stop. A first installation that fails stays in place, with its uninstaller in
**Apps & features**.

**How the updater updates itself.** Services point straight at the program in the version
folder, and are pointed at the new one at step 9. The other choice was a small fixed program
that starts the right updater. It would never change, so a defect in it could not be fixed
without the same problem one level up. Changing the command line of a service is one value
replaced in one step, the previous program stays on the disk, and the updater that runs is
always one that came with a version that has started.

### States

`status.json` and `channel.json` have the format of the Linux helpers, which
`app/services/update_apply.py` reads.

| `state` | `phase` | Meaning |
| --- | --- | --- |
| `applying` | `preparing`, `downloading`, `installing`, `restarting` | Running, with `percent` while it downloads and unpacks |
| `succeeded` | `done` | The new version answers |
| `failed` | where it stopped | `error` says why; `updater.log` has the rest |
| `cooldown` | | Asked less than 120 seconds after the last one |

Two updates never run together: `state\` holds a lock, which the installer takes too.

## Installer

`Meshloom-Setup.exe` is one window, in French or English like Windows, and asks for
administrator rights. Options and exit codes: `crates/windows/src/setup/args.rs`.

```text
Meshloom-Setup --silent --zip C:\x\meshloom-5.2.0-windows-x64.zip --port 8080 --keep-awake
Meshloom-Setup --uninstall --silent
Meshloom-Setup --uninstall --delete-data
```

- `--zip` needs `SHA256SUMS` and `SHA256SUMS.asc` beside the file. The zip is copied to
  `work\`, and the copy is checked.
- Same version: the services are repaired and the settings changed. Older version: refused.
- Port already used: the window offers the next free one; `--silent` stops with code 3 and
  names it. An installation keeps its port. The check reads the list of listening ports and
  never listens itself: the Windows firewall would ask about the installer.
- The firewall rule opens the port on private networks only. Without the Windows firewall
  service no rule can be added: `install.log` says so and the installation goes on.
- Uninstalling keeps `data` unless `--delete-data` is given. A program cannot delete itself:
  a copy stays in `Program Files` as `Meshloom-uninstall-<time>.tmp` until the next restart.
- A folder held by another program does not stop the uninstallation. An empty one goes at the
  next restart; one that still has files is named at the end, with exit code 1.

## Checks

```bash
cd updater
cargo fmt --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --locked --workspace
cargo deny check
```

CI runs them on Linux and Windows (job `updater` of `all-quality.yml`). The steps of an update
are tested on both against a computer in memory that loses power at every step. On Linux,
`crates/core/tests/gpgv.rs` compares the signature check with `gpgv` on throwaway keys. No
test installs a service or writes to `Program Files`: that part is tested in a virtual machine.

## Test a build

On Windows x64, with uv, rustup and Node. A test build trusts a throwaway key instead of the
release key, and its window and its log say `TEST BUILD`. Never publish one.

```bash
export GNUPGHOME="$(mktemp -d)"
gpg --batch --passphrase '' --quick-gen-key "Meshloom test" ed25519 cert never
FPR=$(gpg --with-colons -k | awk -F: '/^fpr/ {print $10; exit}')
gpg --batch --passphrase '' --quick-add-key "$FPR" ed25519 sign 1y
gpg --export "$FPR" > test.gpg
```

```powershell
scripts\build\build_windows_zip.ps1 -Version 5.2.0 -OutputDir out -TestKeyring test.gpg -TestFingerprint $FPR
```

Sign the list (`gpg --armor --detach-sign out/SHA256SUMS`), copy `out` to the virtual machine
and run `Meshloom-Setup.exe --zip meshloom-5.2.0-windows-x64.zip`.

To test an update too, build with `-TestOrigin https://host`. The programs then read
`https://host/repo/releases/latest`, `https://host/repo/releases/download/X.Y.Z/` and, for the
beta channel, `https://host/pages/`, laid out like the real ones. The certificate of that host
must be trusted by the virtual machine.
