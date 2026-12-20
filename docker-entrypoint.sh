#!/bin/sh
# Meshloom container entrypoint.
#
# Default: run the command unchanged, as root, exactly like images up to 4.17.
# Opt-in: MESHLOOM_RUN_AS_USER=<uid> (the installer uses 10001) drops to that
# uid with setpriv. Before dropping, /app/data is handed to that uid and the
# groups of every mapped serial device are added. If a mapped serial device is
# still not usable by that uid, Meshloom keeps running as root with a warning:
# a radio that works beats a stricter sandbox that cannot reach it.
# CAP_SETUID and CAP_SETGID stay as inheritable and ambient capabilities, and
# nothing else: the server needs them to start each plugin instance under its
# own uid (app/plugins/isolation/setuid.py). No CAP_KILL: a short helper running
# as the instance uid signals its children (a uid may signal its own processes).
# The helper and the plugin runner drop both in the child. An image rebuilt
# without them runs plugins at a reduced level (bwrap or hooks only,
# docs/user/en/deep/plugins.md). Trade-off (accepted): code that takes over the
# server process can use CAP_SETUID to become root again inside the container.
#
# The Home Assistant add-on replaces CMD; with the variable unset this script
# only execs it.
set -eu

R=
if [ "${MESHLOOM_HELPER_TESTING:-}" = 1 ]; then
    R="${MESHLOOM_HELPER_ROOT:-}"
fi

warn() {
    echo "meshloom entrypoint: $*" >&2
}

target="${MESHLOOM_RUN_AS_USER:-}"
if [ -z "$target" ]; then
    exec "$@"
fi
if [ "$(id -u)" != 0 ]; then
    # Already started as non-root (compose user:), nothing to drop.
    exec "$@"
fi
case "$target" in
    '' | *[!0-9]*)
        warn "MESHLOOM_RUN_AS_USER must be a numeric uid; staying root"
        exec "$@"
        ;;
esac
if [ "$target" -eq 0 ] || [ "$target" -gt 4294967294 ]; then
    exec "$@"
fi

data_dir="$R/app/data"
mkdir -p "$data_dir"
# Only what is not already ours; -h never follows a symlink out of the volume.
# Never the update triggers (same list as HELPER_TRIGGER_FILES in
# app/plugins/isolation/permissions.py): the host watches them with PathChanged=,
# which a chown fires too, so an old request would run again at every restart that
# finds it owned by root. The app replaces them, it only needs to own the directory.
find "$data_dir" \( ! -user "$target" -o ! -group "$target" \) \
    ! -path "$data_dir/request-update" \
    ! -path "$data_dir/request-channel-stable" \
    ! -path "$data_dir/request-channel-beta" \
    -exec chown -h "$target:$target" {} + 2>/dev/null || true

devices=
gids=
for dev in "$R"/dev/meshcore-radio "$R"/dev/ttyUSB* "$R"/dev/ttyACM* "$R"/dev/ttyAMA* "$R"/dev/rfcomm*; do
    [ -c "$dev" ] || continue
    devices="$devices $dev"
    gid=$(stat -L -c %g "$dev")
    case ",$gids," in
        *",$gid,"*) ;;
        *) gids="${gids:+$gids,}$gid" ;;
    esac
done

if [ -n "$gids" ]; then
    groups_opt="--groups=$gids"
else
    groups_opt="--clear-groups"
fi

for dev in $devices; do
    if ! setpriv --reuid="$target" --regid="$target" "$groups_opt" -- test -r "$dev" -a -w "$dev"; then
        warn "uid $target cannot open $dev; running as root instead (unset MESHLOOM_RUN_AS_USER to silence this)"
        exec "$@"
    fi
done

home="$R/tmp/meshloom-home"
mkdir -p "$home"
chown -h "$target:$target" "$home" 2>/dev/null || true
export HOME="$home"
# The venv belongs to root and is complete in the image: never re-sync it.
export UV_NO_SYNC=1
export UV_CACHE_DIR="$home/.cache/uv"

exec setpriv --reuid="$target" --regid="$target" "$groups_opt" \
    --inh-caps=-all,+setgid,+setuid --ambient-caps=+setgid,+setuid -- "$@"
