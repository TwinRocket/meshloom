#!/bin/sh
set -e
# Debian prerm: $1 is remove | upgrade | deconfigure
# RPM %preun: $1 is 0 on erase, 1+ when another instance remains (upgrade)
case "$1" in
    upgrade | 1 | deconfigure)
        exit 0
        ;;
esac
if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then
    systemctl disable --now meshloom-update.path 2>/dev/null || true
    # One call each: a unit the operator masked must not keep the others running.
    for channel in stable beta; do
        systemctl disable --now "meshloom-channel-$channel.path" 2>/dev/null || true
        systemctl stop "meshloom-channel-$channel.service" 2>/dev/null || true
        # A refused request leaves it failed, and the name listed after the removal.
        systemctl reset-failed "meshloom-channel-$channel.service" 2>/dev/null || true
    done
    systemctl disable --now meshloom 2>/dev/null || true
fi
