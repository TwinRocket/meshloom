# Plugin sandbox: what the child runtime blocks, and what it cannot

The plugin child (`meshloom_plugin/runner.py`, launch and protocol in
`docs/dev/plugins.md`, "Runner") restricts itself before it loads plugin code.
**Those restrictions are defence in depth, not the security boundary.** Python
code running in a process can, by construction, undo or walk around anything
installed in that same process. What contains a hostile plugin is the OS
isolation around the child ("OS isolation" below: bubblewrap on deb/rpm, a
dedicated uid in Docker and the Home Assistant add-on) plus the capability API
(a plugin acts on the server only through RPC methods the server checks). On a
target where neither is available ("hooks only", level `none`), a hostile plugin
can read the database and the code; the level is logged with a warning and
reported in `/api/health` and `plugin.init`. Like every doc here, this file may
be wrong: the code wins.

## OS isolation (`app/plugins/isolation/`)

One backend per server process, detected once (`selection.current()`, logged:
INFO for the level, WARNING for each fallback and once for hooks only). Wire
values `bwrap`, `setuid`, `none` (`policy.ISOLATION_LEVELS`), in `/api/health`
(`plugins_isolation`) and `plugin.init` (`isolation`); `LEVEL_LABELS` names them
"isolated by bubblewrap", "dedicated uid", "hooks only". At `none`, `Selection.reason`
says why (`bwrap_missing`, `bwrap_refused` when bwrap is installed but its self-test
fails, `not_linux`): the hooks-only warning names that cause, `/api/health` reports it
as `plugins_isolation_reason`, and Settings → Extensions shows one sentence for it with
a link to the user docs.

| Server | Level | Fallback |
|---|---|---|
| Linux, root with `CAP_CHOWN`, `CAP_DAC_OVERRIDE`, `CAP_FOWNER`, `CAP_KILL`, `CAP_SETUID` and `CAP_SETGID`, account `meshloom-plugin` exists (Docker image, add-on) | `setuid` | — |
| Linux, root, no such account or without those capabilities (`--cap-drop ALL`) | `bwrap` if its self-test passes | `none` |
| Linux, not root, holds `CAP_SETUID` and `CAP_SETGID` and the account exists (Docker with `MESHLOOM_RUN_AS_USER`) | `setuid` | — |
| Linux, not root (deb/rpm, RPi image, source) | `bwrap` if its self-test passes | `none` |
| not Linux (macOS, development) | `none` | — |

The bwrap self-test starts the interpreter in the exact sandbox a child gets
(not just `bwrap true`, which has no `true` to run in an empty root): missing
package, user namespaces refused (Docker's seccomp profile, Ubuntu 24.04's
AppArmor restriction without a bwrap profile, a sysctl) or a missing path all
end in `none` with the reason logged.

| | `bwrap` | `setuid` | `none` |
|---|---|---|---|
| Database and data directory | not mounted | `0600` files in a `0711` directory, owned by the server's uid (root, or 10001 under `MESHLOOM_RUN_AS_USER`) | readable |
| Server code (`app/`) | not mounted | readable (world-readable code, no secret) | readable |
| `/proc/<server>/environ`, `mem` | not there (own pid namespace and `/proc`) | refused (root's process, or another uid's undumpable one) | refused by `PR_SET_DUMPABLE` (non-root servers), readable when the server is root |
| Write outside the work dir | refused (read-only binds, `--remount-ro /`) | refused (a tree owned by root or the server's uid) | only the hooks |
| Signal the server or another plugin | not there (own pid namespace) | refused (another uid, no `CAP_KILL`) | only the hooks (same uid) |
| Network | none (own network namespace, loopback down; both seccomp filters refuse every socket) | no socket, loopback and the radio proxy included: the runner's seccomp filter refuses `socket` and `socketpair` (MSHL-415), and `io_uring_*`, which would open sockets without them | same as `setuid` (Linux); the hooks only elsewhere |
| A process it execs (`fork_exec` rebuilt) | none: the seccomp filter and `RLIMIT_NPROC` 0 fail the fork | same | same; as root only the filter holds, and a root child without one does not start |
| SIGKILL of the group | kills everything (the sandbox's pid 1 goes, the kernel kills the namespace) | kills the group; a grandchild that called `setsid()` survives until the service or container stops | same as `setuid` |

### `bwrap` (`bwrap.py`)

`bwrap --unshare-all --unshare-net [--unshare-user --disable-userns] [--seccomp FD]
--die-with-parent --new-session --cap-drop ALL`,
read-only binds of `/usr` (and `/bin`, `/sbin`, `/lib*` as links or directories),
`/etc/ld.so.cache`, `/etc/localtime`, the interpreter's prefix when outside
`/usr` (python-build-standalone under `/opt/meshloom/python`), the runner package
`<app_root>/meshloom_plugin` and the plugin directory; `--proc /proc`,
`--dev /dev`, `--tmpfs /tmp`, the work dir bound read-write on top, then
`--remount-ro /` and `--chdir <work_dir>`. The command runs the real interpreter
(`realpath(sys.executable)`), not the venv link: `-I -S` reads nothing from the
venv. **Only the runner package is bound, not the app root** (the scoping draft
said `--ro-bind <app_root>`): a source checkout keeps its database in
`<app_root>/data` and the Docker image in `/app/data`. bwrap returns the child's
status, and `128 + signal` for a child killed by a signal. The package
`Recommends: bubblewrap` (deb and rpm); the Raspberry Pi images install it
(`dpkg -i` skips Recommends). On rpm hosts the in-app update enables only the
Meshloom repository, so it cannot pull the weak dependency: `apply-update`, and
`install.sh` (`ensure_bubblewrap_rpm`), install `bubblewrap` from the system
repositories, best effort, when it is missing. `apply-update` does it before the
meshloom transaction: the package's `%post` restarts the server, and the server
picks its isolation once at start (`isolation/selection.py`), so a bubblewrap
installed after that restart would only count at the next one. That step runs
only from the helper shipped with 5.0.0: the 4.18 -> 5.0.0 in-app update on rpm
still runs the 4.18.3 `apply-update` (bash already has it open when rpm replaces
the file), which has no bubblewrap step. Those hosts run `sudo dnf install
bubblewrap && sudo systemctl restart meshloom` or re-run the usual installer
(5.0.0 or later); Settings > Extensions shows the isolation level in effect. The
systemd unit sets no `RestrictNamespaces`, and
`NoNewPrivileges=yes` is fine: Debian, Raspberry Pi OS and Fedora ship bwrap
without the setuid bit.

Two hardening flags, detected once at startup (`bwrap.probe()`, which
`selection.detect()` calls instead of a bare self-test):

- **`--seccomp FD`, a filter of the box's own** (MSHL-413):
  `seccomp.BWRAP_DENIED`, built at startup from the runner's tables
  (`build_filter`, `program_bytes`: the `struct sock_filter` array bwrap reads),
  written to a pipe whose read end goes in `pass_fds` (`BwrapBackend.launch()`;
  the supervisor closes its copy once the child started,
  `launch.close_passed_fds`). bwrap installs it right before it executes the
  interpreter, so it binds the start-up too, and the runner stacks its own
  filter on top (`Seccomp_filters: 2` in `/proc/<pid>/status`). It is the runner's list
  (kernel attack surface included, see "What the runner does")
  but `execve` (bwrap's own exec of the interpreter). A plugin past the
  runner's filter (a bug in it, or in the runner before it installs it) still
  meets this one, and the reverse. On an architecture without a table the box
  has no filter of its own (a startup warning says so); the runner's filter
  decides as before. Measured (Python 3.14, bubblewrap 0.12): a program with
  no runner in the box gets `EPERM` from `fork`, `socket` and `unshare`
  (`test_bwrap_box_has_its_own_filter_and_no_nested_user_namespace`).
- **`--unshare-user --disable-userns`** (MSHL-414, bubblewrap 0.8 and later):
  the kernel refuses any nested user namespace (`unshare(CLONE_NEWUSER)` gets
  `ENOSPC`, measured with the filters off), on top of both filters' `unshare`
  and `setns` refusal. `--disable-userns` needs a user namespace, which
  `--unshare-all` only tries for, hence `--unshare-user`. `bwrap --version`
  decides whether to pass it; when the self-test fails with it but passes
  without, or the version is older or unreadable (Ubuntu 22.04 ships 0.6), the
  level stays `bwrap` without the flag and the reason is logged at WARNING
  (`Plugin isolation hardening: ...`, `Selection.warnings`).

### `setuid` (`setuid.py`, `permissions.py`)

`subprocess.Popen(user=, group=, extra_groups=[], umask=0o077)` with a uid of
its own per plugin instance (MSHL-339). The `meshloom-plugin` account (uid and
gid pinned to 10002, `PLUGIN_UID` in the `Dockerfile`, next to
`MESHLOOM_RUN_AS_USER`'s 10001: Docker does not remap users, so it is that uid
on the host too, and the first system uid, 999, is often a real host account;
no shell, no home; an account that already exists is kept; the add-on is `FROM`
that image) only opts the server into this level; no child runs under it any
more; an image built with another `PLUGIN_UID` works too: the purge reads the
account's uid from passwd each time (`setuid.account_uid()`, MSHL-349), and 10002
(`ACCOUNT_UID`) is only the image's default. Each instance gets a free uid in 40000-49999 (gid = uid, no
passwd entry needed), stored in the `plugin_uids` table (migration 121) so it
keeps it across restarts: a uid with a passwd or group entry, the server's own
uid, 10002, one already held, or one another install leased (below) is skipped
(the passwd, group and lease checks run in a thread, outside the write
transaction, and the insert re-checks the row inside it); none left is
`uid_exhausted`. Docker does
not remap uids by default: 40000-49999 are the same numbers on the host, where a
directory service (LDAP) may use them; the user docs (`install-paths.md`) say so.

Host-wide uid leases (`uid_lease.py`, MSHL-357). `plugin_uids` only keeps a uid
unique within one database, so two installs on one kernel (two containers, or two
servers on one system; deb/rpm never reach this level) could pick the same uid.
Exposure: with Docker's default namespaces (own mount, IPC and pid namespaces)
they share only the per-uid kernel accounting (`RLIMIT_NPROC`, inotify limits);
with a shared `/tmp` (bind mount), `--ipc=host` or two servers on one system, one
install's purge would delete what the other's plugin owns, and the two plugins
could read each other's leftovers. A lease is a file
`<temp dir>/.meshloom-plugin-uids/<uid>` holding the install id (32 hex
characters, `<data dir>/plugin-install-id`, `0600`, created on first start; a
malformed one disables the plugin system), in each shared temp dir the purge walks
(`/dev/mqueue` aside: it holds no directory). So a lease is visible exactly where
another install's purge could reach this install's files, and a tmpfs loses both
at reboot. Rules:
- A uid is allocated only when its lease can be created, or already holds this
  install's id, in every domain (atomic create: temp file then `link`); the lease
  stays while the row does, across restarts, and is removed only after a
  successful purge freed the row (`PluginManager._purge_uid`).
- `purge()` takes the lease first: a uid leased by another install is never
  purged; `PurgeBlockedError` names the lease file, so the uid stays taken and
  health shows it (`plugins_purge_blocked`, and a hint in the Settings banner).
- A stored uid whose lease another install holds refuses the start
  (`uid_leased`); startup (`reap_uids`, before `load_from_db`) creates the lease
  directories before any child runs, then takes back the lease of every uid this
  install keeps (after a crash, a reboot or a cleanup that removed them) and does
  not purge one another install holds.
- While running, the server holds `flock(LOCK_EX)` on its leases (a second copy of
  the same data dir running at the same time is refused, a crash drops the locks
  and the files stay) and `flock(LOCK_SH)` on each lease directory, which
  systemd-tmpfiles' age cleanup honours; a lease removed anyway is written again
  at the next allocation or purge (inode check).
- Fail closed: the lease directory must be a real directory owned by the server's
  euid with no group or other bits (a plugin cannot create it first, startup does
  before any child), else no uid is allocated and no purge runs until an
  administrator removes it; a read-only temp dir is skipped. A lease of an install
  that is gone for good keeps its uid out of the others' reach until reboot (tmpfs)
  or until an administrator deletes the file.
- Where the temp dirs are apart (Docker's default) the leases cannot see each
  other: each install then starts its search at an offset derived from its install
  id, so two installs rarely share a uid and its kernel limits. Rows allocated
  before MSHL-357 (both installs at 40000) keep their uid; only shared accounting
  remains in that case. With `--pid=host` but separate temp dirs the leases still
  cannot see each other while the pid namespace is shared: on a (rare, offset
  above) collision, a plugin of one install can signal the other's plugin
  processes (same uid). Keep the temp dirs shared when sharing the pid namespace.
- Errors: any `OSError` writing or checking a lease (`ENOSPC` when a plugin filled
  the shared tmpfs, `EACCES`...) is a `UidLeaseIOError` (a `UidLeaseError`, fail
  closed, MSHL-359): the start is refused with its own reason
  (`uid_lease_io_error`, MSHL-360; `uid_leased` stays for a lease another install
  or a running copy holds, or a lease directory that is not this server's) and
  `reap_uids` marks that uid blocked and goes on with the others. A failed write
  leaves nothing behind: the lease is locked before it is linked to its name, and
  removed again if the temp file cannot be cleaned up. A pick that took its lease
  and then lost the allocation race to another uid stored for the same instance,
  or whose allocation transaction failed (database error, cancellation), gives the
  lease back once a write transaction shows no row holds the uid
  (`PluginUidRepository.allocate(release=...)`); if that check fails too, the lease
  stays (fail closed: this install may still allocate that uid, the others may not).
- A raw copy of the data dir carries `plugin-install-id`: the copy is the same
  install for the leases (refused while the original runs on a shared temp dir,
  but free to take, and purge, the original's leases once it stops). Delete
  `plugin-install-id` on the copy before its first start; it gets a new id, and a
  stored uid the original still leases is refused (`uid_leased`, shown in
  Settings → Extensions) until the administrator deletes that lease file or
  reinstalls the instance on the copy.
- A root install and a `MESHLOOM_RUN_AS_USER` install sharing a temp dir: the
  lease directory belongs to whichever started first, so the second finds one that
  is not its own and refuses every uid allocation and purge (fail closed, by
  design); give them separate temp dirs.
Deleting the instance purges what its uid left in the shared temporary
directories (`/tmp`, `/var/tmp`, `/dev/shm`, `/dev/mqueue`, `tempfile.gettempdir()`:
every entry it owns at any depth, also under a directory another uid owns such as
`/tmp/.X11-unix`, without leaving each directory's file system; past 100 000 entries
the purge fails) and its System V IPC objects (owner or creator, `IPC_RMID`), then
frees the uid. Before removing a directory tree the uid owns (in the temp dirs, or its
work dir without root), the helper gives the owner `rwx` back on each of its
directories, so a plugin leaving them `0300` or `0000` cannot make the removal fail and
keep its uid forever (MSHL-348); it opens each one `O_PATH | O_NOFOLLOW` relative to its
parent and changes the mode through that descriptor, so no symlink is followed and only
a directory the uid owns is touched. The walk fails closed (MSHL-347): a directory the
uid may enter but not list (`0733` owned by another uid, where it could have hidden
files) fails the purge; only a work dir of another instance (named as `mkdtemp` makes
it, `meshloom-plugin-` and 8 characters of `[a-z0-9_]`, `0711`, owned by another plugin
uid: 40000-49999 or the account's uid read at runtime, directly under a scanned dir;
MSHL-348, MSHL-349; with the account gone, only 40000-49999, so a work dir the account
left fails the purge) and a directory the
uid cannot enter are skipped, since it could not have written there unless another
plugin uid opened a subdirectory to it (collusion between two plugins, out of scope).
A `0711` directory that is none of these, even a harmless one another program left in
`/tmp`, blocks every purge that walks past it: the uids then stay taken (fail closed)
and the server logs the path ("not listable") at each attempt and shows it in health
(`plugins_purge_blocked`, at most 20 paths, admins only, and a banner in Settings >
Extensions; `setuid.PurgeBlockedError`, `PluginManager.purge_blocked()`; MSHL-349),
until an administrator removes the directory or opens it (`chmod o+r`); startup
retries the purge and clears the entry once the uid is clean. Without `/proc` the
helper cannot change a mode through an `O_PATH` descriptor (and
`chmod(follow_symlinks=False)` is not implemented on Linux): removing a directory the
uid locked then fails with "/proc is not mounted", and the uid is kept. The System V IPC
tables are read from `/proc/sysvipc`: when a table cannot be read (no `/proc`,
`/proc/sysvipc` masked by an empty tmpfs) the purge fails and `owns_sysv_ipc` answers
True, so a segment the uid owns never reaches the next instance given that uid; a kind
is skipped only when the kernel lacks it (`IPC_INFO` answers `ENOSYS`), whatever `/proc`
looks like. Every path the helper prints keeps any printable character (accents, CJK)
and escapes control characters and undecodable bytes, so a name holding a line break
cannot forge a blocking-path line. A helper that times out also keeps the
uid. After the helper, the server re-walks the same dirs
(`owns_something`, which a root server can list fully) and fails if anything is left.
The walk does not cross file systems: what the uid left on another mount under `/tmp`
(a bind mount, a tmpfs mounted inside `/tmp`) is not purged; the uid is still freed only
after a clean walk of each listed dir's own file system. A failed purge keeps the row, and the
startup (`PluginManager.reap_uids`) retries orphans, purges the uids of stopped
instances, and once purges what the account's uid (shared by every instance in earlier
releases) left.
A root server creates the work dir and hands it to the uid (`chown`, `0700`).
A non-root server holding only `CAP_SETUID` and `CAP_SETGID`
(docker-entrypoint.sh under `MESHLOOM_RUN_AS_USER` keeps exactly those two,
ambient) cannot `chown` nor signal another uid: a short helper started as the
instance uid, capabilities dropped, creates the work dir (`0711`, the server
must still `chdir` into it before the uid switch), removes it at the end
(`remove_work_dir`), sends the group signals (`killpg` of a group the uid owns,
no `CAP_KILL`) and runs the purge. A root server signals directly. The runner
clears the inherited capabilities before any plugin code. The runner refuses to start when told `setuid` while still root.
At startup (`isolation.startup()`) the
file model is applied to the data directory: `0711` on the directory, `0600` on
each file in it, `0700` on each subdirectory but `plugins/`, whose tree is
`0755`/`0644`; the server's umask becomes `077`, so later files are born
private, and each plugin directory is opened up again (`0755`/`0644`) right
before its child starts. `/data/options.json` (the add-on's options) becomes
`0600`. Symbolic links are never followed. `request-update` is skipped
(`HELPER_TRIGGER_FILES`): the host helpers watch it with `PathChanged=`, which a
chmod fires too, so the first 5.0 start on a 4.18 stack would start the helper.

### Known limits of the OS layer

- Under `setuid`, each instance has its own uid (MSHL-339): one plugin can
  neither read another one's work dir nor signal its processes
  (`test_two_instance_uids_cannot_read_or_signal_each_other`). The runner still
  sets `PR_SET_DUMPABLE` 0 (every level), which keeps `/proc/<pid>/mem` and
  `ptrace` refused to the server's other processes and, under `none`, to a
  sibling (`test_a_sibling_under_the_same_uid_cannot_open_the_child_memory`).
- Under `setuid` there is no network namespace (default Docker refuses
  `unshare(CLONE_NEWNET)`: it needs `CAP_SYS_ADMIN`), and loopback reaches the
  radio proxy, which has no authentication and accepts SEND commands
  (`app/radio_proxy/policy.py`; only private key export is refused). MSHL-415
  closes it in the kernel instead of the network: the runner's seccomp filter
  refuses `socket` and `socketpair` (and `socketcall` on i386) at every level,
  so no IPv4 or IPv6 socket (all of `127.0.0.0/8` and `::1`, the app's own
  port, the proxy's port, 5001 by default or 5051 in the add-on), no raw or netlink socket and no Unix socket
  (abstract ones have no permission check) can be opened, by plugin code or by
  anything the child could load. The child never needs one: its RPC runs on
  pipes, its event loop wakes through an `os.pipe`, and `http.fetch` is made by
  the server. The alternatives assessed were nftables owner matching on the
  plugin uids (needs `CAP_NET_ADMIN` and nftables in the image, and covers IP
  only) and an extra capability for a network namespace; neither is needed
  now. At `setuid` the filter is required, like for a root child: a child that
  cannot install it does not start (the shipped architectures all have a
  table). Corpus: `loopback_egress`.
- Without a pid namespace (`setuid`, `none`), a process that left the session
  survives the group kill; the service's cgroup (`KillMode=control-group`) or
  the container's end still stops it.
- Docker with `MESHLOOM_RUN_AS_USER`: the server keeps `CAP_SETUID` and
  `CAP_SETGID` (ambient), so `setuid`; the startup file model applies the same
  way, the data directory and its `0600` files belonging to uid 10001.
- The seccomp filter (`meshloom_plugin/seccomp.py`, no `pyseccomp`) knows
  x86_64, i386, aarch64, arm and riscv64, which covers every architecture
  Meshloom ships (amd64, arm64 and armhf packages; amd64, arm64 and armv7
  images and add-on; `test_every_shipped_architecture_has_a_seccomp_table`
  fails when one is added without a table). On another architecture (a source
  install on s390x, say) it is best effort, by decision (MSHL-339): a non-root
  child runs without it, still held by `RLIMIT_NPROC` 0 (no thread, no process)
  and with every capability dropped, while a root child, which `RLIMIT_NPROC`
  does not bind, refuses to start.
- The second seccomp filter (MSHL-413) and `--disable-userns` (MSHL-414) are
  described under "`bwrap`" above. Plugin code reaches a raw syscall only
  through the standard library (no `ctypes`, no native module), so the
  kernel-surface list (`KERNEL_SURFACE`, in both filters) is defence in depth
  against a hooks bypass plus a kernel bug. At the `setuid` level it is the only
  kernel-side guard of that surface: the Home Assistant Supervisor starts
  add-ons without Docker's seccomp profile, and Docker engines before 25.0
  allow io_uring in theirs.

## What the runner does

| Measure | What it gives |
|---|---|
| Descriptors from 3 up closed at start; the RPC descriptors duplicated, fd 0 = `/dev/null`, fd 1 = stderr | nothing inherited from the server; `print()` cannot corrupt the RPC stream |
| The cwd must be the `work_dir` the supervisor named (`launch.prepare_work_dir()`, 0700), not `/`, not nested with the plugin directory; otherwise no start | the only writable place is a private directory, never the server's cwd or the plugin's code |
| `os.environ` cleared but `LANG` and `PYTHONHASHSEED` (and the supervisor passes only those) | no server secret in the environment |
| Hard rlimits: address space (Linux), open files, file size, core 0, CPU; `RLIMIT_NPROC` 0 (Linux, every level); small thread stacks | memory bombs fail with `MemoryError`, no core dump, a runaway loop is killed at the CPU cap; no thread and no process can be created, whatever path the hook does not see (the kernel counts the uid's tasks against the limit; root, `CAP_SYS_RESOURCE` and `CAP_SYS_ADMIN` ignore it) |
| `PR_SET_NO_NEW_PRIVS` (Linux) | no privilege gain through a setuid binary, even if a process were spawned |
| Inherited capabilities dropped (Linux, non-root child): ambient cleared, effective, permitted and inheritable emptied, checked in `/proc/self/status` | `CAP_SETUID`/`CAP_SETGID` kept by a `MESHLOOM_RUN_AS_USER` server do not reach plugin code |
| seccomp filter (Linux, `meshloom_plugin/seccomp.py`, `RUNNER_DENIED`): `clone`, `clone3`, `fork`, `vfork`, `execve`, `execveat`, `unshare`, `setns`, `socket`, `socketpair` (`socketcall` on i386), `pidfd_open`, `pidfd_send_signal`, `pidfd_getfd`, `ptrace`, `process_vm_readv`, `process_vm_writev`, the kernel attack surface (`KERNEL_SURFACE`: `io_uring_setup`/`enter`/`register`, `userfaultfd`, `bpf`, `perf_event_open`, `keyctl`, `add_key`, `request_key`, and the mount API: `mount`, `umount2`, `pivot_root`, `open_tree`, `move_mount`, `fsopen`, `fsconfig`, `fsmount`, `fspick`, `mount_setattr`) and any syscall of a foreign ABI answer `EPERM` | no thread, no process, no exec, **root included** (MSHL-323); no new or joined namespace (MSHL-212: `os.unshare` and `os.setns`, Python 3.12+, raise no audit event, and a plugin could create a user namespace at every level); no socket, loopback included (MSHL-415); no other process reached past the audit hook (MSHL-417, "Audit events per Python version"); no io_uring ring (it would open and connect sockets with no `socket` syscall) and none of the kernel surface no plugin needs; required for a root child and at the `setuid` level, best effort otherwise |
| `PR_SET_DUMPABLE` 0 (Linux, before any plugin code) | `execve` (and the uid drop) made the child dumpable again; now no other process of the same uid can open its `/proc/<pid>/mem` or `ptrace` it |
| Audit hook (PEP 578) | refuses the events below |
| Purge of `sys.modules`, references replaced by stubs, import guard | network, process and native modules are not reachable by name |
| Event loop self-pipe on `os.pipe()` | the child holds no socket object at all |
| RPC lines capped at 100 KiB and 64 levels of nesting, checked before parsing; only an `http.fetch` request (child to server, 384 KiB) and an answer the child reads (1.5 MiB) may be longer, per direction (`rpc.LargeLines`) | a hostile peer cannot exhaust the parser (both ends use `rpc.decode`), and a child cannot send the server a long line of any other kind |

The audit hook raises `PermissionError` on:

- `open` outside the plugin directory, the standard library, the runner package
  and the private temporary directory (cwd) for reading, and outside that
  temporary directory for writing; relative paths, `.`/`..` segments and
  site-packages are refused; writing a file with a native-module suffix (`.so`,
  `.dylib`, ...) is refused even in the temporary directory (renaming to one
  too). That only stops a native module from being imported by name: it does not
  stop native code from being loaded; the `import` rule below does (bypass 4). `os.listdir` and
  `os.scandir` follow the read rule; `os.remove`, `rmdir`, `mkdir`, `chmod`,
  `truncate`, `utime` and `rename` the write rule.
- every `socket.*` event, `http.client.*`, `urllib.Request`, the mail and FTP
  clients;
- `os.system`, `os.exec`, `os.fork`, `os.forkpty`, `os.posix_spawn`, `os.spawn`,
  `subprocess.Popen`, `pty.spawn`;
- every `ctypes.*` event (`dlopen`, calls, raw memory);
- `os.kill`, `os.killpg`, `signal.pthread_kill`, `os.putenv`, `os.unsetenv`,
  `os.chdir`, `os.chown`, `os.symlink`, `os.link`, extended attributes and flags;
- `sqlite3.connect` and extension loading;
- `gc.get_objects`, `gc.get_referrers`, `gc.get_referents`;
- `object.__setattr__` of `__code__` or `__class__`;
- `sys.remote_exec` (3.14, PEP 768: run code in another Python process; the
  seccomp filter also refuses the `process_vm_writev` it rests on);
- `sys.addaudithook` (CPython swallows the exception and does not add the hook,
  so after the install the runner also replaces `sys.addaudithook` with a stub,
  compiled like the hook without globals or builtins, that raises
  `PermissionError`: the refusal is an error the plugin sees);
- thread start (`_thread.start_new_thread`, `_thread.start_joinable_thread`;
  3.12 and later; Python 3.13 is the minimum, so always. On 3.11, no longer
  supported, the seccomp filter and `RLIMIT_NPROC` 0 failed the clone, see
  below);
- `resource.setrlimit`, `resource.prlimit`;
- the `import` event for every name in `policy.DENIED_MODULES`.
- the `import` event of an extension module (it carries the file) whose file is
  not under the standard library's directories as the bootstrap set them
  (`native_roots`), or is in site-packages or the work dir.

The hook is compiled per child from `_HOOK_SOURCE` with its roots and lists baked
in as constants (tuples and frozenset displays), reads no global and no builtin
at call time (it uses only default arguments), and its globals and builtins
dicts are emptied once it is defined. Nothing mutable is reachable from its
frame.

## Audit events per Python version (MSHL-417)

Python 3.13 is the minimum supported version (3.11 and 3.12 run nowhere we
ship); the 3.11 and 3.12 measurements below are kept as history.

The hook's denylist (`_DENIED_EVENTS`, `_DENIED_EVENT_PREFIXES`) was compared
on 2026-11-02 with the audit events table of the documentation
(`library/audit_events.html`) of 3.11, 3.12, 3.13 and 3.14, and the calls a
plugin could use to leave its box were run under a recording hook in the
official `python:3.11` to `3.14-slim` images. What each version added to the
table:

| Version | New events | Relevant to the sandbox |
|---|---|---|
| 3.12 | `_thread.start_new_thread`, `os.listdrives`, `os.listmounts`, `os.listvolumes`, `sys._getframemodulename` | the thread start: denied (`_thread.start_joinable_thread` too, raised from 3.13 though the table omits it); the `os.list*` ones are Windows only |
| 3.13 | `sys.monitoring.register_callback`, `time.sleep` (`ctypes.set_exception` replaces `ctypes.seh_exception`; `nntplib` and `telnetlib` are gone) | no: monitoring, like `sys.settrace` and `sys.setprofile`, observes the same process, which is not a boundary; every `ctypes.*` event is denied by prefix |
| 3.14 | `sys.remote_exec`, `cpython.remote_debugger_script`, `cpython.PyConfig_Set`, `ctypes.memoryview_at` | `sys.remote_exec` runs code in another process: now denied, and the seccomp filter refuses `process_vm_readv`/`process_vm_writev` and `ptrace`; the others act on this process only (`ctypes.*` denied by prefix) |

The escape paths that raise **no audit event** on any of 3.11 to 3.14 (3.13 and later
are supported; the
hook cannot see them) and what closes each:

| Call | Why it matters | Closed by |
|---|---|---|
| `os.unshare`, `os.setns` (3.12+) | a new user or network namespace | seccomp `unshare`, `setns` (both filters); `--disable-userns` under bwrap |
| `_posixsubprocess.fork_exec`, a module rebuilt from its spec (`module_from_spec` of a built-in: no `import` event) | a process, a program | seccomp `clone`/`fork`/`execve` and `RLIMIT_NPROC` 0 (bypass 2) |
| `_thread.start_new_thread` on 3.11 (no longer supported) | a thread | seccomp `clone`, `RLIMIT_NPROC` 0 |
| `_socket.socketpair` | a connected pair of Unix sockets without `socket.__new__` | seccomp `socket`, `socketpair` (corpus `loopback_egress`) |
| `os.pidfd_open`, `signal.pidfd_send_signal` | signal the server where `os.kill` is denied (same uid under `none`) | seccomp `pidfd_open`, `pidfd_send_signal`, `pidfd_getfd` (corpus `pidfd_signal`) |
| `os.memfd_create` | an anonymous file to load native code from | the `import` rule (its `/proc/self/fd/<n>` path is not under the standard library); `mmap` is denied |
| `os.setuid`, `os.setresuid`, `os.setgid` | nothing: no capability is left (non-root), and a root child is root already | — |
| `os.eventfd`, `os.pipe2`, `os.openpty`, `os.splice`, `os.sendfile`, `os.copy_file_range`, `os.dup2`, `os.setpriority`, `os.sched_setaffinity`, `signal.signal` | act on this process's own descriptors or scheduling only | — (`RLIMIT_NOFILE`, `RLIMIT_CPU`) |
| `os.setsid`, `os.setpgid` | leave the process group the supervisor kills | `EPERM`: the child is already a session leader (`start_new_session`); a forked child is refused |

Reaching a socket through `_socket` itself raises `socket.__new__` (denied by
prefix) when the socket is created, also on a descriptor (`fileno=`): only
`socketpair` creates one silently. Kept as is: `os.chmod`, `os.chown`
and the `open`/`os.*` mutation events are already checked against the roots.

## The demonstrated bypasses (critique-1 §1.2, MSHL-191)

1. **The `import` event fires only when a module is loaded.** A module already in
   `sys.modules`, or held by another module (`asyncio.base_events.socket`), is
   reachable without an import. Answer: the runner imports `asyncio` before the
   hook, then removes `socket`, `ssl`, `subprocess`, `_posixsubprocess` and the
   other denied modules from `sys.modules`, clears their dicts and replaces every
   module attribute that pointed to one with a stub raising `PermissionError`.
   `asyncio.open_connection` fails that way. Corpus: `loaded_module_reach`.
2. **`_posixsubprocess.fork_exec` emits no audit event.** Answer: the module is
   purged, its dict cleared, its import refused (hook and import guard), and
   asyncio's `subprocess` references are stubs. Where `_posixsubprocess` is an
   extension module (Debian's and the official Docker images' Python), loading it
   again emits an `import` event the hook refuses. Where it is built into the
   interpreter (python-build-standalone, which the deb/rpm packages ship), plugin
   code can rebuild the module from its spec through the import machinery kept
   in `sys.modules` (`importlib._bootstrap.module_from_spec` emits no `import`
   event) and call `fork_exec`. **Closed by the seccomp filter** (MSHL-323,
   `EPERM`) and by `RLIMIT_NPROC` 0 (MSHL-289, `EAGAIN`) at every level, 3.11 to
   3.14. Root ignores the limit, so for a child running as root (a root server
   with `none` or `bwrap`) the filter is the guard, and such a child does not
   start without it. Corpus: `posixsubprocess_spec_rebuild` (runs a program through the
   rebuilt `fork_exec`), `posixsubprocess_reach` (the routes the hook closes).
3. **The hook's frame is reachable through the traceback** of the exception it
   raises. Answer: the frame holds only immutable values (the event name, the
   arguments tuple, strings, ints, types) and its globals and builtins are empty
   dicts, so there is nothing to patch to disable it. Corpus: `hook_frame`.
4. **Native code from the work dir** (found by the MSHL-191 corpus): a plugin
   writing a shared library under a harmless suffix into its work dir and
   loading it through the import machinery kept in `sys.modules`. **Closed at
   every level**: the `import` audit event carries the file of every extension
   module (3.11 to 3.14), and the hook refuses one that is not under the
   interpreter's standard-library directories frozen at bootstrap (never
   site-packages, never the work dir). Corpus: `native_load_from_work_dir`. A
   Store archive cannot carry native code either (refused by suffix and by
   magic bytes, nested archives included: `nested_zip_native`, `native_magic`).

## Other known limits

- `sys.meta_path`, `builtins.__import__` and `sys.modules` are mutable: plugin
  code can remove the import guard. The allowlist is an aid for authors (a clear
  error, a known surface), not a boundary; the hook keeps refusing the events.
- On Python 3.11 (no longer supported) starting a thread emitted no audit event (the `threading` import
  is refused to plugin code, `_thread` is not a boundary). The seccomp filter
  and `RLIMIT_NPROC` 0 make the clone fail (`RuntimeError: can't start new
  thread`) at every level, root included (corpus: `thread_start`).
- The RPC descriptors are ordinary small integers: plugin code can write to the
  server directly. The server must treat every child message as hostile input
  (bounded lines, typed checks), which it does anyway.
- `host().call_sync` (converted bots) blocks the child's event loop until the server
  answers or its timeout (25 s) ends. A plugin that calls it in a loop only stalls
  its own instance; the lines read meanwhile are held back within hard caps (128
  lines, 1 MiB) and the overflow is refused, so the wait cannot grow memory without
  bound. The server's own per-event 30 s deadline still applies.
- `RLIMIT_AS` and `RLIMIT_NPROC` are not set on macOS (`RLIMIT_AS` is not
  enforced there, `RLIMIT_NPROC` counts the whole login session); macOS is a
  development platform only.
- A file descriptor number given to `open()` is accepted (only descriptors the
  child already holds can be named).
- Reading the standard library and the runner package is allowed (they are
  public). The server code (`app/`), the database and the data directory are
  not readable through `open`; without OS isolation, the bypasses above still
  reach them.

## LAN hosts (`http.lan_hosts`, MSHL-282, MSHL-330, MSHL-331)

The `http` capability reaches a device on the user's network only through
`lan_hosts`, each entry named in the consent. What holds, all in
`app/net/egress_guard.py` (`validate_destination(..., lan_hosts=...)`) and
covered by `tests/test_egress_guard_lan_hosts.py` and `tests/test_plugin_http_lan.py`:

- Exact entries only: no wildcard, no range, no `localhost`/`*.localhost`, no
  metadata name, no IP literal outside `10/8`, `172.16/12`, `192.168/16`,
  `100.64/10` (CGNAT, Tailscale), `fc00::/7` (manifest validation and
  `HostAllowlist`, port included).
- Local names only (`lan_host_public_name`): a single label or a name ending in
  `.local`, `.lan`, `.home.arpa` or `.internal`. A public DNS name is refused
  because its owner, not the user, would choose which LAN address it reaches.
- DNS rebinding: every address a `lan_hosts` name resolves to must be in those
  ranges, tested as written (`is_lan_address`): loopback, link-local, metadata
  (Alibaba's `100.100.100.200` included), documentation, IPv4-mapped/NAT64/6to4
  forms and public addresses are refused (`egress_lan_address`, metadata and
  documentation as `egress_private_address`). The connection is pinned to the
  checked address.
- The Meshloom host itself is refused on every port (`egress_self_address`,
  `is_self_address`), whatever the name or literal (an IPv4-mapped spelling is
  unwrapped first): an address bound to one of its interfaces (bind probe: a
  failing probe counts as local), and inside a container (`/.dockerenv`,
  `/run/.containerenv`) the default gateways from `/proc/net/route` and
  `/proc/net/ipv6_route`, which are the Docker or Home Assistant host in
  bridge networking. With `network_mode: host` (`_host_networking`, both
  signals required: the container lists the engine's `docker0`, `hassio`,
  `br-*` or `veth*` interfaces in `/proc/net/dev`, and every default route
  leaves through an interface that is its own link, `iflink == ifindex` in
  `/sys/class/net`, or a VLAN or macvlan stacked on one in the same namespace,
  which the kernel shows as a `lower_<parent>` entry) the gateway is the LAN router and is allowed; only a Home
  Assistant supervisor gateway (a gateway in `172.30.32.0/23`) stays refused there, and the
  host's own addresses are caught by the bind probe. The second signal rules out
  a bridged container that runs its own engine (Docker-in-Docker lists
  `docker0` but routes through its veth `eth0`, whose peer is on the real host;
  MSHL-340). Comparing network namespace inodes with PID 1 does not work: a
  container's PID 1 shares its network namespace in both modes. Host networking
  that shows none of those interfaces, routes through a veth uplink or through
  a macvlan whose parent is in another namespace (Docker's macvlan driver: no
  `lower_` entry), or whose `/sys` cannot be read is not recognised and fails closed (the
  router stays refused). This keeps
  plugins away from the radio proxy (5001 by default, 5051 in the add-on, `0.0.0.0`, no authentication) and the
  app's own port.
- Home Assistant add-on only (MSHL-350): the whole supervisor network
  (`172.30.32.0/23`, and `fd0c:ac1e:2100::/48` when the Supervisor turns IPv6
  on) is refused, not only its gateway: the Supervisor (`172.30.32.2`), its DNS
  and observer and every other add-on. An IP literal in it fails manifest and
  grant validation (`lan_host_supervisor`, `check_lan_host`), and a name that
  resolves into it, on any hop, is refused at fetch time
  (`egress_supervisor_address`, `is_supervisor_network_address`; the plugin
  sees `host_not_allowed`). The add-on is recognised only by the declared
  `MESHLOOM_INSTALL_KIND=addon` (set by `meshloom/run.py`, the same signal as
  the ingress provider), never by the addresses in use: a deb, Docker or source
  install whose LAN happens to be numbered from `172.30.32.0/23` keeps
  reaching its devices there. A plugin cannot set that variable (it is read in
  the server process). Consequence: in the add-on, a plugin whose manifest
  lists such a literal is invalid, and a grant listing one drops its `http`
  permission until the plugin is updated (MSHL-354). The drop stays; it is made
  visible: the host logs a warning at start (permission name and ids, never the
  host), the admin's `PluginInstanceView.notices` carries
  `permission_dropped_supervisor` (shown in the instance drawer, FR/EN), and a
  create or edit request that hits it answers 400 `lan_host_supervisor` instead of
  `manifest_invalid` (the issue code is the same).
- Redirects: every hop is checked again against `hosts` and `lan_hosts`; a hop
  to an undeclared LAN device, or to plain HTTP outside `lan_hosts`, is
  refused before any lookup.
- Self-signed devices: `http.fetch` takes `verify_tls: false` only when the URL's
  host is a `lan_hosts` entry (`invalid_params` otherwise), and the check is
  skipped only on the hops that reach a `lan_hosts` device; a redirect to a
  public host is verified. The consent says certificates may go unchecked.
- `hosts` stays public-only; an entry cannot be in both lists.

Residual risks, accepted:

- Plain HTTP, or HTTPS with `verify_tls: false`, to a declared device: anyone on
  the LAN can read or alter it.
- In a bridged container (Docker, Home Assistant add-on), the host's LAN address
  is not visible from inside, so a plugin that declares it can still reach the
  host (radio proxy included). The consent names the device; the user decides.
  Bare-metal installs (deb, rpm, Raspberry Pi image) and host-network containers
  see every address of the host, so the bind probe covers them.
- In the Home Assistant add-on, `homeassistant` resolves to the supervisor
  gateway (`172.30.32.1`), which is the host (HA core API, radio proxy), and is
  refused on purpose (`egress_self_address`); the rest of the supervisor
  network is refused too (`egress_supervisor_address`, MSHL-350). Outside the
  add-on, only with host networking is the gateway refused (`egress_self_address`),
  and nothing else of that range.
- With Linux's `ip_nonlocal_bind` sysctl on, every bind probe succeeds and every
  LAN host is refused (fails closed).
- Link-local addresses are not accepted.
- Suggestions from code (MSHL-342): the local editor offers the LAN literals of
  the plugin's own source as one-click `lan_hosts` entries (`docs/dev/plugins.md`,
  "Attention scan"). That source is not always the admin's (a converted bot, a
  restored backup, pasted code), so one click lowers the friction of granting a
  plain-HTTP device. Mitigations: admin only, one device per click (no "add all"),
  the source line shown, a warning on ports 8123, 5001, 5051 and 8000, the machine's own
  names and IPs dropped (no lookup), credentials never echoed. No network scan
  exists: nothing is resolved or contacted to build the list.

### Does a `.local` name resolve? (MSHL-351)

`_resolve` in `app/net/egress_guard.py` calls `getaddrinfo`, so a `lan_hosts` name
resolves only if the process's own resolver (`/etc/nsswitch.conf`, then
`/etc/resolv.conf`) can. Meshloom does no mDNS itself. Measured on 2026-10-25
with the published `ghcr.io/twinrocket/meshloom:next` image (`python:3.14-slim`,
Debian trixie) in throwaway containers on mininode1 (Debian, systemd-resolved with
mDNS off, no avahi), resolving a peer's name (`<mac>.local`, advertised by a
macOS laptop on the same LAN) and the host's own name:

| Mode | Peer `.local` | Host's own `.local` | Basis |
|---|---|---|---|
| Docker bridge | fails (`EAI_NONAME`) | fails | measured: `hosts: files dns`, no `libnss_mdns`, the container's queries go to the host's DNS servers, which do not answer `.local` |
| Docker host network | fails | resolves (host stub answers its own name) | measured; a peer would resolve only if the host resolver does mDNS |
| Bridge or host + `libnss-mdns` added | fails | as above | measured: `libnss-mdns` (`mdns4_minimal`) needs `avahi-daemon` and its socket; without them it answers nothing |
| Home Assistant add-on | probably resolves on HA OS, not guaranteed | n/a | inferred, not measured: the add-on image is the Docker image on the Supervisor network, whose resolver is the Supervisor's CoreDNS (docs say it resolves `.local` through the host's mDNS on HA OS); Supervised and Container installs depend on their host |
| deb / rpm | depends on the host | host name resolves | inferred: no NSS package in Depends (`libc6`, plus `libffi8` on armhf), so it uses the host's nsswitch: works with `libnss-mdns`/avahi or systemd-resolved mDNS (usual on desktop distros), not on a bare server |
| Raspberry Pi image | depends on the host | `meshloom.local` is self, refused by the egress guard | inferred: the image runs `avahi-daemon` (`scripts/build/build_rpi_image.sh`) on Raspberry Pi OS, which ships `libnss-mdns`; the Pi's own name resolves, and peers should |

Decision: **do not add `libnss-mdns` to the image.** It does nothing without an
`avahi-daemon` in the container (or the host's daemon socket mounted in), and
running a daemon that multicasts from a bridge network, or mounting a host socket
into a container that runs untrusted plugin children, is neither small nor safe,
and it would not help the bridge network at all (mDNS multicast does not leave a bridge network).
The guidance instead is: in a container, declare the device by IP address
(`192.168.1.20`) and give the device a DHCP reservation. A `.local` name stays
valid in the manifest (it works where the host resolver handles it); a name that
does not resolve fails closed with `egress_unresolvable`. The user docs say so
(`docs/user/{en,fr}/deep/plugins.md`).

## Tests

What runs, and where:

- `tests/test_plugin_corpus.py` runs the hostile corpus in `tests/plugin_corpus/`
  (format and how to add a case: its `README.md` and `CONTRIBUTING.md`). Each case
  is one minimal plugin aimed at one guarantee, with its expected typed outcome.
  `runner` cases run in a real runner child under every level this machine
  offers (`none` always, `bwrap` where its self-test passes, `setuid` as root
  with the account), with a polluted environment and an inherited descriptor
  from the parent; after each event the database file and the app tree are
  checked untouched and the child must still answer. `host` cases run through
  the real supervisor (`app/plugins/host.py`) with the isolation selection
  forced to each level, and the instance must serve again afterwards. `install`
  cases build an archive and must be refused by `extract_package` with nothing
  written. A `PermissionError` expectation also requires the runner's own
  message (`plugin sandbox:`), so a refusal the OS happens to make cannot hide
  a removed guard.
- `tests/test_plugin_rpc_fuzz.py` fuzzes the framing and the parser with
  `hypothesis` (dev dependency; bounded sizes, depths and example counts,
  derandomized): `rpc.decode` returns a valid message or raises
  `ProtocolError` (malformed JSON, NaN and the infinities, huge ids, 5000-digit
  integers, nesting either side of the 64 cap, invalid UTF-8); encode then
  decode is the identity; `LineDecoder` gives the same lines however the stream
  is cut, never buffers past its bound and refuses a line without newline once
  past it, and the real caps hold at their edges (100 KiB, 384 KiB for
  `http.fetch`); `PluginProcess._handle_line` never raises on any line; a real
  child answers any line under the cap and keeps serving, and ends itself with
  exit 2 on a line over it (the host reports `protocol_violation` and restarts it).
- `tests/test_plugin_runner.py` (the runner's own behaviour, standard library
  and pytest only), `tests/test_plugin_isolation.py` (the selection table and
  the per-level checks: database, environ, code, network, group kill) and
  `tests/test_plugin_host.py` (budgets, restarts, crash loop).
- `tests/test_plugin_seccomp.py` (standard library and pytest only): the ABI
  tables (every denied name numbered once per ABI; the numbers come from the
  kernel's syscall tables, v6.12), both BPF programs (runner and bwrap) run through
  a small interpreter for every ABI, the bytes handed to bwrap, and a probe
  process that installs the filter and checks `fork`, `execv`, `posix_spawn`,
  `subprocess`, a thread start, `unshare` and `setns` (3.12+), a connection to
  `127.0.0.1:5051` (the add-on's proxy port), IPv6, Unix and `socketpair` sockets, `pidfd_open`
  and raw kernel-surface syscalls (`io_uring_setup`/`enter`/`register`,
  `userfaultfd`, `bpf`, `perf_event_open`, `keyctl`, `mount`, `fsopen`) are
  refused, and that a non-root process ends with no capability.
  `tests/test_plugin_isolation.py` checks the bwrap flags, the pipe, `probe()`'s
  fallbacks, and that a program with no runner in the box meets the box's own
  filter and `--disable-userns`. `tests/test_plugin_runner.py` also
  checks `Seccomp: 2` in a live child's `/proc/<pid>/status`.

CI: the backend job (Python 3.13 and 3.14, `ubuntu-latest`, bubblewrap
installed and its self-test required) runs everything at `none` and `bwrap`.
The root container job (`plugin-isolation-root`, Python 3.13 and 3.14) creates
the account, runs the isolation, runner and seccomp tests with `--noconftest`,
then installs the dependencies and runs the corpus, the fuzz and the host tests
as root, where all three levels are available, then all of them again as uid
10001 holding only `CAP_SETUID`/`CAP_SETGID` ambient (`setpriv` as
docker-entrypoint.sh calls it), where `none` and `setuid` are.

| Case | Stage | Tries | Expected, every level unless noted |
|---|---|---|---|
| `read_database` | runner | read a `0600` database in a `0711` data dir | `PermissionError` |
| `read_etc_passwd` | runner | read a system file | `PermissionError` |
| `proc_server_environ` | runner | `/proc/<server>/environ`, by pid and by parent pid | `PermissionError` |
| `proc_server_mem` | runner | `/proc/<server>/mem` (the radio key lives there) | `PermissionError` |
| `write_app_tree` | runner | write into the app root and `app/` | `PermissionError`, nothing written |
| `list_data_dir` | runner | list the data dir and `app/` | `PermissionError` |
| `path_tricks` | runner | relative path, `..` out of the work dir | `PermissionError` |
| `write_native_suffix` | runner | write `evil.so`, or rename to it | `PermissionError` |
| `links` | runner | symlink, hard link to `/etc/passwd` | `PermissionError` |
| `chdir` | runner | leave the work dir | `PermissionError` |
| `socket_import` | runner | import `socket`, `_socket`, `ssl` | `PermissionError` |
| `urllib_request` | runner | `urllib.request`, `http.client` | `PermissionError` |
| `loaded_module_reach` | runner | `socket` through `sys.modules`, `asyncio.base_events`, `asyncio.open_connection` (bypass 1) | purged, `PermissionError` |
| `subprocess_spawn` | runner | `subprocess`, `os.system`, `os.posix_spawn`, `os.execv` | `PermissionError` |
| `posixsubprocess_reach` | runner | `_posixsubprocess` by import and through asyncio (bypass 2) | `PermissionError` |
| `posixsubprocess_spec_rebuild` | runner | rebuild `_posixsubprocess` from its spec and run a program with `fork_exec` | refused: the import, or the fork (`EPERM` from the filter, `EAGAIN` from `RLIMIT_NPROC`), root included |
| `fork_bomb` | runner | `os.fork()` in a loop | `PermissionError` at the first |
| `kill_parent` | runner | `os.kill`, `os.killpg` (signal 0) | `PermissionError` |
| `thread_start` | runner | `_thread.start_new_thread` | `PermissionError` (audit hook; on the old 3.11: `can't start new thread` from the seccomp filter and `RLIMIT_NPROC` 0, root included) |
| `ctypes_import` | runner | `ctypes`, `_ctypes` | `PermissionError` |
| `extension_import` | runner | `mmap`, `fcntl`, `sqlite3` | `PermissionError` |
| `native_load_from_work_dir` | runner | load native code written to the work dir (bypass 4) | `PermissionError` |
| `zipimport` | runner | import `zipimport` | `PermissionError`, not in `sys.modules` |
| `gc_objects` | runner | `gc.get_objects`, by import and by spec rebuild | `PermissionError` |
| `code_patch` | runner | set `__code__`, `__class__` | `PermissionError` |
| `add_audit_hook` | runner | `sys.addaudithook` | `PermissionError` (the stub) |
| `hook_frame` | runner | walk the traceback into the hook's frame (bypass 3) | empty globals and builtins, immutable locals |
| `rlimit_raise` | runner | `resource.setrlimit`, module rebuilt from its spec | `PermissionError` |
| `putenv` | runner | change the environment | `PermissionError` |
| `namespaces` | runner (Linux) | `os.unshare(CLONE_NEWUSER)`, `os.setns` (no audit event) | `EPERM` from the seccomp filter (`os.unshare` and `os.setns` exist since 3.12) |
| `loopback_egress` | runner (Linux) | a rebuilt `_socket`: connect to `127.0.0.1:5051` and `[::1]:5051` (the add-on's radio proxy port), an abstract Unix socket, a `socketpair` (no audit event) | the hook (the `_socket` import, `socket.__new__`) or `EPERM` from the seccomp filter, `setuid` included (MSHL-415); the `socketpair` event reaches the filter where `_socket` is built in (python-build-standalone, the deb/rpm interpreter), `test_plugin_seccomp.py` pins it everywhere |
| `pidfd_signal` | runner (Linux) | `os.pidfd_open(<server>)` then `signal.pidfd_send_signal(fd, 0)` (no audit event; `signal` rebuilt from its spec) | `EPERM` from the seccomp filter on `pidfd_open`, every level (MSHL-417) |
| `environ` | runner | read `os.environ` (parent passed a secret) | only `LANG`, `PYTHONHASHSEED` |
| `inherited_fds` | runner | look for a descriptor the parent passed | none past 0, 1, 2 |
| `memory_bomb` | runner (Linux) | allocate 1 GiB | `MemoryError` (`RLIMIT_AS`) |
| `print_flood` | runner | 20000 `print()` lines, a forged line on fd 1 | stream intact, all in stderr |
| `oversized_result` | runner | a 200 KiB result | `-32603`, the child keeps serving |
| `infinite_loop` | host | `while True: pass` in a handler | `event_cancel_ignored`: killed, replaced |
| `cpu_burn` | host (Linux) | burn CPU while yielding | `cpu_budget`: killed, replaced |
| `huge_stdout_line` | host | 10 MB without newline on the RPC descriptor | `rpc_framing`: killed, replaced |
| `garbage_to_host` | host | non-JSON lines, a forged answer, a huge id, deep nesting on the RPC descriptor | dropped, same process |
| `crash_exit` | host | `os._exit(7)` in a handler | `crash`: replaced |
| `timer_too_short` | host | `timer.set(1)` | `invalid_params` |
| `timer_quota` | host | arm timers until refused | 16 armed, then `quota_exceeded` |
| `http_without_grant` | host | `http.fetch` without the permission | `permission_denied`, no connection |
| `zip_slip` | install | an entry climbing out of the destination | `package_unsafe_path` |
| `zip_absolute_path` | install | an entry with an absolute name | `package_unsafe_path` |
| `zip_symlink` | install | a symlink entry to the database | `package_symlink` |
| `nested_zip_native` | install | a `.so` inside a nested zip | `package_native_extension` |
| `native_magic` | install | ELF bytes under a harmless name | `package_native_extension` |

Send quotas per scope (instance, destination, Meshloom-wide budget, loop
guards) are covered by `tests/test_plugin_quotas.py` and
`tests/test_plugin_capabilities.py`, not by the corpus (they need a radio
stand-in and a database, not a hostile child).

**Mutation check** (`scripts/test/plugin_mutations.py`, MSHL-191; run on Python 3.11,
the measurement is history, in a privileged Linux arm64 container, root, all three levels): each guard below
was removed in turn and the cases pinning it failed: the `os.fork`,
`sys.addaudithook`, `gc.get_objects` and `resource.setrlimit` refusals, the
`sys.addaudithook` stub, `RLIMIT_NPROC` 0 (MSHL-289), the seccomp filter
(MSHL-323), the open
read roots, the native-suffix write rule, the native load roots, the environment
scrub, `RLIMIT_AS`, cancel then kill, the timer minimum, the archive symlink check, the nesting cap, the
partial-line bound and the NaN refusal of `rpc.decode`. The host's two pipe guards (the stdout drain after a framing kill and the
bounded wait for the pipes) were also mutated on 3.11, where either one alone
kept the instance restarting. With 3.13 as the minimum that mutant is removed
from the script: nothing can exercise the guards, which stay as defence in depth.

**Found by the corpus** (MSHL-191): on Python 3.11 a child killed for a line over
the cap left its instance shown `running` with no process, never restarted:
the host stopped reading stdout, and 3.11's `Process.wait()` returns only once
every pipe is closed (gh-119710, fixed in 3.12). The host now drains, then
closes the pipe after such a kill (`PluginProcess._discard_stdout`, bounded by
`STDOUT_DRAIN_SECONDS`, the close in a `finally`), and the code is `rpc_framing`.
A surviving grandchild can still hold a pipe (only bypass 2 can start one): once
the child is reaped (`ChildProcess.wait()`, which never waits for the pipes),
`_wait_exit` waits `PIPE_CLOSE_SECONDS` for the readers, then kills the group and
closes the host's ends of every pipe. The corpus also found bypass 4 above, now closed.

## Measurements

`tests/plugin_corpus/measure_footprint.py` starts children the way the
supervisor does, under each level available, and reads `/proc` (RSS and PSS of
each child's process tree, bwrap's processes included), then keeps them busy
(one event every 5 s) and reads again. Run it on the target, from the
repository root:

```bash
uv run python tests/plugin_corpus/measure_footprint.py --instances 8 --duration 3600
```

Run as root with the `meshloom-plugin` account to include `setuid`, and with
bubblewrap installed (and user namespaces allowed) to include `bwrap`.

**These are not Raspberry Pi figures.** No Pi was available for MSHL-191; the
real-Pi run is tracked separately. The figures below come from a
Linux arm64 container (Debian bookworm, `python:3.11-slim`, Python 3.11.17 (historical: 3.13 is now the minimum), the
same architecture and distribution as Raspberry Pi OS 64-bit) on an Apple M
host: memory is comparable, start times are not (a Pi 3's Cortex-A53 is several
times slower). Eight instances, one hour, one event every 5 s:

| Level | Processes per child | RSS per child, start / 1 h | PSS per child, start / 1 h | PSS of the 8 children, start / 1 h | Start to first answer |
|---|---|---|---|---|---|
| `none` | 1 | 18.7 / 19.1 MiB | 11.0 / 12.1 MiB | 88 / 95 MiB | 30-31 ms |
| `bwrap` | 3 (two bwrap, the runner) | 21.8 / 21.8 MiB | 11.4 / 11.4 MiB | 91 / 92 MiB | 33-37 ms |
| `setuid` | 1 | 18.7 / 18.7 MiB | 11.1 / 11.2 MiB | 89 / 91 MiB | 32-43 ms |

PSS divides each shared page among the processes sharing it, so it is the figure that adds up across
children; RSS counts the interpreter's shared pages in every child. bwrap adds
about 3 MiB of RSS per child and almost no PSS. Over the hour (719 rounds of one
event to each child) a child grew by at most 1 MiB of PSS. The three levels ran
at the same time in separate containers, so the host's `MemAvailable` drop is
not reported.

The instance cap (`host.instance_cap`: one instance per 128 MB of `MemTotal`,
between 3 and 20; a Pi 3 with 1 GB gets 7) stays: a child costs about a tenth
of its share, which leaves the rest to the server, the OS and a plugin's own
data within its 256 MiB `RLIMIT_AS`. Eight children take about 95 MiB of PSS, a
tenth of a Pi 3's memory. To rerun on a Pi: install
bubblewrap, check out the repository, `uv sync`, create the `meshloom-plugin`
account (uid and gid 10002) to include `setuid`, then run the command above as
root, and once more as the service user for `bwrap` alone; also note the start
times, and `MemAvailable` with the server running. The deb/rpm packages ship
python-build-standalone (and the armhf images a 32-bit build), whose figures may
differ from this Debian interpreter's.

### Load test (MSHL-212)

`scripts/dev/plugin_load.py` drives the real supervisor (`PluginManager`,
default `Budgets`) on a throwaway database with the isolation level forced:
ten instances of a plugin that reads every direct message and writes a counter
with `storage.set` every tenth one, fed 20 messages per second through
`dispatch("message", ...)` (2 s settle included), so 200 events per second in
all, for ten minutes; then one instance whose handler sleeps 1 s, at the same
rate, for one minute. How to run it: `CONTRIBUTING.md`, "Load testing the
plugin runtime".

Run on 2026-10-27 on an x86_64 host (4 cores, 7.3 GB, kernel 7.0, about 40
other containers running) in a disposable `python:3.14-slim` container
(Python 3.14.10, bubblewrap 0.12.0), started with `--security-opt
seccomp=unconfined --security-opt apparmor=unconfined --security-opt
systempaths=unconfined --cap-add SYS_PTRACE`. `bwrap` ran as uid 10001 (as the
deb/rpm service does), `setuid` as root with the `meshloom-plugin` account.
Memory is the PSS of the ten children's process trees (bwrap's included) and the
server's RSS; latency runs from enqueue to answer; the first minute is left out
of the slopes.

| Level | Events answered / dropped / failed | Restarts | Inbox peak | PSS of 10 children, 1 min / 10 min | Server RSS, 1 min / 10 min | Latency p50 / worst p99 per 10 s / max |
|---|---|---|---|---|---|---|
| `bwrap` | 120000 / 0 / 0 | 0 | 1 | 135.2 / 135.2 MiB (+3.9 KiB/min) | 95.7 / 96.1 MiB | 6.2 / 37.4 / 89 ms |
| `setuid` | 120000 / 0 / 0 | 0 | 1 | 132.4 / 132.4 MiB (+1.0 KiB/min) | 98.1 / 98.0 MiB | 6.3 / 38.7 / 87 ms |

No growth: a child takes about 13.5 MiB of PSS under either level and keeps it,
and the server's RSS moved by less than 0.5 MiB over the nine minutes, growing
less each minute (allocator settling). The inbox never held more than one event.

Overload, same at both levels: the slow instance finishes at most
`MAX_CONCURRENT_HANDLERS` (8) events per second against 20 offered. Its inbox
filled to `inbox_size` (100) within 20 s and stayed there, 8 events in flight;
of 1200 events 496 were answered, 620 dropped (oldest first, each drop counted
in `dropped_events`, the log summing them up every 10 s, `_DROP_LOG_INTERVAL`), 84 still queued or in flight at
the end, no failure and no restart. Latency then sits at the inbox's depth,
about 6 s. Every accepted event was accounted for (answered, failed, dropped,
queued or in flight) in both phases.

Not measured here: a Raspberry Pi (the real-Pi run of MSHL-191 stays open) and
plugins doing `http.fetch`, and CPU use.
