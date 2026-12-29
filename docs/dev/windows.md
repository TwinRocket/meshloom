# Meshloom on Windows

The service host, the updater and the installer for Windows x64 (Windows 10 22H2 and 11).
The code is `updater/crates/windows`, on top of `updater/crates/core`, which knows nothing
of Windows (`updater/README.md`).

**State of the work.** Every release builds and publishes the zip and the installer, from
5.2.0-rc.1 on (`docs/dev/releasing.md`, "Windows"). The host tells the app that it runs on
Windows (`MESHLOOM_INSTALL_KIND=windows`, `app/services/install_kind.py`), and **Settings >
Updates** starts the services below (`app/services/windows_services.py`). Extensions are not
available on Windows (`docs/dev/plugins.md`). Windows 10 and a radio over Bluetooth have not
been tried. The user page is `docs/user/{en,fr}/install.md`, "On Windows".

## Layout

```text
C:\Program Files\Meshloom\          administrators and the system write, users read
  current                           the version that runs: "5.2.0"
  settings.json                     {"port":8000,"keep_awake":true,"screen_off":true}
  versions\5.2.0\                   one folder per version, never changed once named
    files.sha256                    its files as unpacked, for a repair
    python\                         private CPython, dependencies in Lib\site-packages
    app\  meshloom_plugin\  frontend\dist\  build_info.json
    bin\                            meshloom-service.exe, meshloom-updater.exe, Meshloom-Setup.exe
    keys\                           release keyring of that version
  versions\.new-5.3.0\              being unpacked, then tried
  versions\.old-5.2.0\              a damaged version that has just been replaced
  state\                            administrators only: lock, last start, channel,
                                    screen.json (what the installer changed in the power plan)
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
inside an existing `data`. Uninstalling removes such a folder when it is empty, and with
`--delete-data` also when it belongs to the administrators. Any other one stays: nobody knows
what is in it.

The logs are dated in local time, like those of the app.

## Services

| Service | Account | Program | Starts |
| --- | --- | --- | --- |
| `Meshloom` | `NT SERVICE\Meshloom` | `meshloom-service.exe` | with Windows |
| `MeshloomUpdate` | LocalSystem | `meshloom-updater.exe service update` | on demand |
| `MeshloomChannelStable` | LocalSystem | `meshloom-updater.exe service channel-stable` | on demand |
| `MeshloomChannelBeta` | LocalSystem | `meshloom-updater.exe service channel-beta` | on demand |
| `MeshloomSettle` | LocalSystem | `meshloom-updater.exe service settle` | on demand, by the host |
| `MeshloomCheck` | LocalService | `meshloom-service.exe check` | on demand, by the updater and the installer |

The app starts the first three updater services and reads `status.json` and `channel.json`.
It needs nothing else.

**The host** (`sys/host.rs`) reads `current` and runs, from the folder of that version:

```text
python\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port <port> --no-proxy-headers
    --loop asyncio:SelectorEventLoop
```

- Environment: every inherited `PYTHON*` variable is dropped, then `PYTHONUTF8=1`,
  `PYTHONUNBUFFERED=1`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`,
  `MESHLOOM_INSTALL_KIND=windows`, `MESHCORE_DATABASE_PATH` (in `data`) and
  `MESHLOOM_UPDATE_STATUS_PATH` (in `update`).
- Privileges: only `SeChangeNotifyPrivilege`. A service account normally also gets the right
  to impersonate its clients, a known way up to the system account.
- Stop: Ctrl+Break, which uvicorn takes as a clean stop, then 30 seconds, then the process is
  ended. All processes are in one job that ends with the host. The service asks for the
  "preshutdown" notice, with 45 seconds: an ordinary shutdown leaves 5.
- Crash: the host stops with an error and the service manager starts it again after 5
  seconds, 30 seconds, then every 2 minutes.
- Keep awake, when chosen in the installer: the computer does not go to sleep while it is
  plugged in (`SetThreadExecutionState`, checked every 30 seconds). No setting changes, and the
  request ends with the host. On battery, Windows' own settings apply. The screen still turns
  off after the display timeout of the power plan: see "Power settings" below.

**The updater services.** The Meshloom account can start and query them, nothing else: it
cannot stop them or change what they run. Arguments given to `StartService` are not read
(`sys/service.rs`). What to do is in the command line of the service.

## Trust

- A version comes from the release page (stable) or from the signed package index (beta), and
  its zip must be listed in the `SHA256SUMS` of that release, signed by the release key. The
  name of the zip contains the version, so the line of another version cannot be reused. A
  version that is not higher than the installed one is refused.
- Addresses: `github.com/TwinRocket/meshloom` (then the two hosts GitHub sends its assets to)
  and `twinrocket.github.io/meshloom`. Sizes: 500 MB for the zip, checked by the build script
  too, 64 KB for `SHA256SUMS`.
- The accepted key is the one whose primary fingerprint is in `pkg/keys/FINGERPRINT`, built
  into the programs. The signing subkey can be renewed: each version ships a keyring in
  `keys\`, merged with the built-in one, and only subkeys certified by that primary key count.
  The full policy is at the top of `crates/core/src/openpgp.rs`.
- **An installation that stays off past the expiry of its subkey** cannot check a newer
  release: run the latest `Meshloom-Setup.exe`.
- Nothing the app writes is read by a privileged program. `/api/health` is the one exception
  that cannot be avoided: the answer is cut at 64 KB and 5 seconds, compared, and thrown away.
- The programs are not signed with a Windows certificate (owner decision). SmartScreen warns
  when the installer is opened from the Internet, and Smart App Control, where it is on,
  refuses them: see "Trying a version first".
- The DLLs the programs import are searched in `System32` only, and the C runtime is linked in.

## Update

`crates/windows/src/engine.rs`. The installer runs the same steps. There is no rollback: if
the new version does not start, the status says so and the next update, or the installer,
replaces it. The database may already have been migrated, so going back would not be safe.
That is why a version is tried before the running one stops.

| Step | If the power goes |
| --- | --- |
| 1. Remove leftovers, download the zip to `work\`, check its SHA-256 | The old version runs. Leftovers go at the next update. |
| 2. Unpack to `versions\.new-X`, check the contents, try the programs, flush the disk | Same. |
| 3. Rename to `versions\X`, flush | Same. `versions\X` is whole; the next update unpacks it again. |
| 4. First installation only: list the uninstaller in **Apps & features** | The uninstaller removes what is there. |
| 5. Stop `Meshloom` | The old version starts with Windows. |
| 6. Replace `current` in one step, flush | Old or new version, each whole. |
| 7. Point `Meshloom` at the new host | The old host runs the new version: how a version is started does not change between versions. The same if this step fails. |
| 8. Start, wait for the new version to answer | The new version starts with Windows. |
| 9. Point the updater services, the uninstaller and the shortcut at the new version | Some still use the previous one, which is still there. |
| 10. Delete older versions, except the previous one and any that a service uses | Deleted by the next update. |

A failure in steps 1 to 3 removes the download and the new folder at once, so that a full disk
does not stay full. After a power cut they stay until the next update.

### Trying a version first

Windows can refuse a program that nobody signed (Smart App Control, a policy of an
organisation, the antivirus), and it says so only when the program starts. Meshloom once
switched to a version that Windows then refused, and stayed down. So, at the end of step 2,
while the old version runs (`crates/windows/src/sys/check.rs`):

1. `bin\meshloom-updater.exe check` runs, and does nothing;
2. `bin\meshloom-service.exe check` runs as the `MeshloomCheck` service, under `LocalService`,
   an account with no more rights than the one of Meshloom;
3. it runs `check.py` with `python\python.exe` and the environment of the server. The script
   imports what the app needs, down to its compiled files, the Bluetooth ones included. It opens
   no database and no port, and does not import the app.

`tests/test_updater_workspace.py` compares the compiled files that the script loads with those
that the app loads when it starts and, on Windows, when it looks for a Bluetooth radio. Three
packages (`httptools`, `websockets`, `PyYAML`) have an optional compiled part and work without it:
those are not tried, so that a refusal there does not stop an update.

When Windows accepts `python.exe` but refuses `python313.dll`, Python ends before its first line
with an `NTSTATUS`. It is translated to the Windows error, so the code is `blocked_by_windows`
there too.

Each has a deadline: 1 minute for the updater, 3 for Python, 3 and a half for the service.
Any refusal or failure ends the update: state `failed` with its code, the new folder removed,
the running version never stopped. On a first installation the program folder goes too, and
only `install.log` and the folders of `ProgramData` stay.

The two `check` arguments and the number the service ends with (`Finding`) are read by the
updater of an **older** version: do not change them. The result says which module failed by its
position in `check.py`, because a service can answer only a number.

Not covered: `Meshloom-Setup.exe` itself is not tried, a protection can change its mind after
the check, and the app itself (its own code, the migration of the database) is only tried for
real at step 8.

### After a power cut

`status.json` still says `applying`. Nothing the host could write there would be trusted, as it
runs without privilege. So when it starts Meshloom and sees that word, it starts
`MeshloomSettle`, which takes no input. If an update really runs, it holds the lock and
`MeshloomSettle` ends at once. Otherwise:

- the installed version is the one from before: `failed`, the update can be asked again;
- it is another one: the switch was done. `MeshloomSettle` waits for an answer as in step 8, does
  steps 9 and 10, then says `succeeded`, or `failed` with `new_version_does_not_start`.

`status.json` is in a folder that only administrators and the system write to. When the updater
alone dies and Meshloom does not restart, the app stops believing `applying` 35 minutes after
the last `updated_at`. A slow download goes on writing its percentage, so it does not expire.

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
| `applying` | `preparing`, `downloading`, `installing`, `restarting` | Running, with `percent` while it downloads and unpacks. Unpacking ends at 90: the trial and the start come after |
| `succeeded` | `done` | The new version answers |
| `failed` | where it stopped | `code` for the app, when there is one; `error`, in English, for the log |
| `cooldown` | | Asked less than 120 seconds after the last one |

`code` is there only with `failed`, and only for a reason the app can explain. A reader ignores
a code it does not know.

| `code` | Meaning | What runs |
| --- | --- | --- |
| `blocked_by_windows` | Smart App Control, a policy or the antivirus refused the new programs | the old version |
| `new_version_does_not_start` | It failed its trial, or it was started and does not answer | the version in `version`: the old one after a failed trial (`phase` is then `installing`) |
| `disk_full` | Not enough space | the old version |
| `network` | The download failed | the old version |
| `not_available` | The version has no file for Windows, or its signed list is not online yet | the old version |
| `signature` | Not signed by the release key, or not the signed file | the old version |

The update ends with steps 9 and 10, which can take a minute after the new version has
answered. The app does not wait for them: once it runs the version that was asked, it shows the
update as done (`public_job_for_client`), and still refuses another one until the updater ends.

Two updates never run together: `state\` holds a lock, which the installer takes too. An
installer that does not get it within 5 seconds says so and changes nothing: it must not clean up
after a first installation that another window is doing. The one that has the lock cleans up before it
lets go of it.

## Installer

`Meshloom-Setup.exe` is one window, in French or English like Windows, and asks for
administrator rights. Options and exit codes: `crates/windows/src/setup/args.rs`.

```text
Meshloom-Setup --silent --zip C:\x\meshloom-5.2.0-windows-x64.zip --port 8080 --no-screen-off
Meshloom-Setup --uninstall --silent
Meshloom-Setup --uninstall --delete-data
```

- `--zip` needs `SHA256SUMS` and `SHA256SUMS.asc` beside the file. The zip is copied to
  `work\`, and the copy is checked.
- Same version: the services are repaired and the settings changed. Its files are compared with
  `files.sha256`, and unpacked again when one is missing or damaged: the new folder is tried,
  Meshloom stops, the folders are swapped, Meshloom starts. If a program holds the old folder
  for 30 seconds, nothing changes and the window asks to restart the computer.
- Where it looks: on the channel chosen on this computer. When none was chosen, on the beta
  if this installer came with a release candidate (the build script gives it its version,
  `MESHLOOM_RELEASE_VERSION`), else on stable. Installing a candidate records the beta when
  none was chosen, as `get.meshloom.app/next` does elsewhere.
- A version without a file for Windows is said to be "not available for Windows yet". This is
  also what the minutes between a release and its signed `SHA256SUMS` look like. No version
  before 5.2.0-rc.1 has the file.
- Older version: refused. Without `--zip`, a computer on a beta that follows final releases
  keeps its beta.
- Messages are in the language of Windows and say what to do. The technical detail is in
  `install.log`, in English. With `--silent` it also goes to the console.
- Port already used: the window offers the next free one; `--silent` stops with code 3 and
  names it. An installation keeps its port. The check reads the list of listening ports and
  never listens itself: the Windows firewall would ask about the installer.
- The firewall rule opens the port on private networks only. A repair or an uninstallation
  removes that rule alone (name, direction, profile, protocol and port), not the ones that the
  user named "Meshloom" too. Without the Windows firewall
  service no rule can be added: `install.log` says so and the installation goes on.
- On a network that Windows calls public, phones cannot reach Meshloom. The window says so
  before and after the installation, failed or not, with the setting to change. The installer never changes it.
  It asks the firewall for the profiles in use: with a private network and a public one at the
  same time, it says nothing.
- Uninstalling asks what to keep: the data stays unless the user picks the other choice, then
  confirms it. `--delete-data` picks it on the command line and asks only for the confirmation;
  `--silent` asks nothing and keeps the data unless `--delete-data` is given.
- A program cannot delete itself:
  a copy stays in `Program Files` as `Meshloom-uninstall-<time>.tmp` until the next restart.
- A folder held by another program does not stop the uninstallation. An empty one goes at the
  next restart; one that still has files is named at the end, when everything else is done, with
  exit code 1.
- Windows makes a profile for the account of the service, in `C:\Windows\ServiceProfiles\Meshloom`.
  Meshloom writes nothing in it. Windows keeps it open until the next start of the computer,
  even when the service is gone, so it stays after an uninstallation. An administrator
  can then remove it: **System Properties** > **Advanced** > **User Profiles**, or
  `Get-CimInstance Win32_UserProfile` and `Remove-CimInstance`. The uninstaller does not try:
  the documented call, `DeleteProfileW`, still failed with "in use" two and a half minutes after
  the service was deleted (tried in CI on Windows Server).
- The compiled Python files of the zip are all unchecked-hash `.pyc` (PEP 552): never
  compared with their source, whose date unpacking changes, and never written again. A
  date-based one would be written again by any Python that can write in the folder, such as
  one an administrator starts, and the next repair would take the version for a damaged one.
  This is how 5.2.0-rc.1 shipped 72 of them: compileall kept the files that its own Python had
  just written for the modules it imports. The build now passes `-f`, sets
  `PYTHONDONTWRITEBYTECODE`, and ends with `scripts/build/check_windows_bytecode.py`, which
  refuses any other `.pyc`.
- The icon comes from `frontend/public`. `build.rs` writes the resource file itself, so the build
  needs no resource compiler.

### Power settings

Two options, ticked at a first installation (`Settings::default`, `crates/windows/src/layout.rs`).
A later run, a repair included, starts from what `settings.json` says, so an option the user
unticked stays unticked; `--keep-awake`, `--no-keep-awake`, `--screen-off` and
`--no-screen-off` override it.

| Option | What changes | Uninstalling |
| --- | --- | --- |
| Keep this PC awake while plugged in | Nothing in Windows: the host asks not to sleep while on mains power | Nothing to put back |
| Still turn the screen off after 10 minutes (only with the first) | The display timeout on mains power of the active power plan, set to 10 minutes when it is "never" or longer. Battery settings are not touched | Put back as it was found, unless the user has changed it since |

`crates/windows/src/screen.rs` writes down what it found in `state\screen.json` before it
changes anything, and applies the option once: a timeout the user chooses later in Windows
stays, through repairs and updates. Unticking either option at a later run puts the timeout
back, under the same condition. A laptop on battery sleeps and turns its screen off as Windows
says, so it does not run flat in a bag. The updater does not touch power settings.

## Radio over USB

A COM port has one owner at a time: a second open fails with `PermissionError(13)` ("Windows
refused access") while another handle lives. Auto-detect (`radio_serial_port` empty) probes each
port with a full `MeshCore.create_serial`, then the real connection opens the chosen port again.
The serial transport (`serial_asyncio_fast`) closes the port in a background task, after
`MeshCore.disconnect()` has returned, so `test_serial_device` (`app/radio.py`) waits until the
probe's pyserial handle reports `is_open == False` (2 s at most) before it returns. If Windows
still refuses the port, the real open of an auto-detected port tries again, 4 times in all,
0.5 s apart. An explicit port, and Linux and macOS, open once as before.
`tests/test_serial_autodetect_windows.py` models the exclusive port.

When meshcore gets no answer it reopens the same port with DTR inverted right after closing it
(`MeshCore.create_serial`); on Windows that second open can be refused the same way. That is in the
library, not fixed here.

## Checks

```bash
cd updater
cargo fmt --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --locked --workspace
cargo deny check
```

CI checks the advisories on pull requests only: a release waits for a green `main`, and one
published since the pull request would stop a release whose version is already on `main`.

**RUSTSEC-2023-0071 (`rsa`, the Marvin attack) does not apply.** It measures the time of
operations with a private key; the updater holds none and only verifies signatures
(`crates/core/src/openpgp.rs`). `rsa` 0.10 needs `pgp` 0.23, which renews the whole
cryptography and came out on 2026-12-19: take it in its own change, then clean `deny.toml`.

CI runs them on Linux and Windows (job `updater` of `all-quality.yml`). The steps of an update
are tested on both against a computer in memory that loses power at every step. On Linux,
`crates/core/tests/gpgv.rs` compares the signature check with `gpgv` on throwaway keys.

`crates/windows/tests/services.rs` installs services and writes to `Program Files`, so it runs
only on the throwaway Windows machines of CI (`MESHLOOM_CI_SERVICES`). With a small server
instead of Meshloom, it goes through a first installation, versions that do not work, an update,
a repair, two power cuts and the uninstallation. Everywhere else it does nothing.

Still to test by hand in a virtual machine: the window, a real Smart App Control, a real download
and signature, the firewall rule seen from a phone.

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
