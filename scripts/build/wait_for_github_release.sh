#!/usr/bin/env bash
# Wait until the GitHub release of a tag is public. docker.yml runs it before it names an
# image: release.yml publishes only once everything is built, so a release that stops
# before that no longer leaves a public image, `latest` included, behind it.
#
# Usage: wait_for_github_release.sh X.Y.Z|X.Y.Z-rc.N   (GH_TOKEN, GITHUB_REPOSITORY)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=scripts/build/release_common.sh
source "$SCRIPT_DIR/release_common.sh"

VERSION="${1:-}"
release_validate_version "$VERSION"
POLL_SECONDS="${MESHLOOM_RELEASE_POLL_SECONDS:-30}"
DEADLINE=$((SECONDS + ${MESHLOOM_RELEASE_WAIT_SECONDS:-6000}))

# A draft has no tag address yet: only a public release answers here.
is_public() {
    [ "$(gh api "repos/$GITHUB_REPOSITORY/releases/tags/$VERSION" --jq '.draft' 2>/dev/null)" = "false" ]
}

# Every Release run of this tag has ended. No run, or no answer, is not an end.
has_ended() {
    [ "$(gh run list --repo "$GITHUB_REPOSITORY" --workflow release.yml --branch "$VERSION" \
        --json status --jq 'length > 0 and all(.[]; .status == "completed")' 2>/dev/null)" = "true" ]
}

while ! is_public; do
    # Asked again: it may have been published between the two questions.
    if has_ended && ! is_public; then
        release_die "The Release workflow of $VERSION ended without publishing. Re-run its failed jobs and, as soon as they have started, those of this run."
    fi
    [ "$SECONDS" -lt "$DEADLINE" ] || release_die "Release $VERSION is still not public; giving up."
    echo "Waiting for the GitHub release $VERSION..."
    sleep "$POLL_SECONDS"
done
echo "Release $VERSION is public."
