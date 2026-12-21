#!/usr/bin/env bash
# Build the root side of the .deb and .rpm (updater/crates/linux), a static program, for
# any architecture from any x86_64 or arm64 Linux: rustup's own linker, no emulation and
# no C toolchain.
#
# It runs third-party code (build scripts, macros): never in a job that holds the signing
# key (tests/test_updater_workspace.py). docs/dev/linux-packages.md.
#
# Usage:
#   scripts/build/build_linux_updater.sh [--arch amd64|arm64|armhf] --output FILE
#
# Without --arch: for this machine.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

ARCH=""
OUTPUT=""
while [ $# -gt 0 ]; do
    case "$1" in
        --arch) ARCH="${2:-}"; shift 2 ;;
        --output) OUTPUT="${2:-}"; shift 2 ;;
        *) echo "Usage: $0 [--arch amd64|arm64|armhf] --output FILE" >&2; exit 1 ;;
    esac
done
[ -n "$OUTPUT" ] || { echo "--output is required" >&2; exit 1; }
case "${ARCH:-$(uname -m)}" in
    amd64 | x86_64) TARGET=x86_64-unknown-linux-musl ;;
    arm64 | aarch64) TARGET=aarch64-unknown-linux-musl ;;
    # Like the Python of the armhf package: ARMv7, hard-float.
    armhf) TARGET=armv7-unknown-linux-musleabihf ;;
    *) echo "--arch must be amd64, arm64 or armhf" >&2; exit 1 ;;
esac
command -v rustup >/dev/null 2>&1 || {
    echo "rustup is required: https://rustup.rs (the version is in updater/rust-toolchain.toml)" >&2
    exit 1
}

mkdir -p "$(dirname "$OUTPUT")"
OUTPUT="$(cd "$(dirname "$OUTPUT")" && pwd)/$(basename "$OUTPUT")"
cd "$REPO_ROOT/updater"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$PWD/target}"
rustup toolchain install --no-self-update
rustup target add "$TARGET"
cargo build --locked --release -p meshloom-linux --target "$TARGET"
install -m 0755 "$CARGO_TARGET_DIR/$TARGET/release/meshloom-package-updater" "$OUTPUT"
echo "[updater] $OUTPUT ($TARGET, $(wc -c <"$OUTPUT") bytes)"
