#!/bin/bash
# coding: utf-8

# Install the packaging tool requirements in a disposable container (Debian, Ubuntu,
# AlmaLinux/Rocky/RHEL, Fedora), then run packaging.py with the given arguments.
#
# Never run this script on a workstation: it installs packages system-wide and the
# build commands of the package definitions are executed as root.
#
# Usage example (from the repository root):
#   docker run --rm -v "$PWD:/github-repo:ro" -v "$PWD/dist:/dist" debian:bookworm \
#       bash /github-repo/scripts/run-in-container.sh build --package restic --output /dist
#
# With 'systemd' as only argument, systemd is also installed then started as the container init
# (installation tests: the test command is then run with docker exec, see the workflow)

set -eo pipefail

REPO_DIR=$(cd "$(dirname "$0")/.." && pwd)

# Debian releases that reached their end of life: their packages are only available on
# archive.debian.org (add a codename here when a release is moved to the archive)
DEBIAN_ARCHIVED_RELEASES="bullseye"

# Force UTF-8 output (minimal images have no locale configured)
export LANG=C.UTF-8
export PYTHONIOENCODING=utf-8

# Tools available to every package definition build commands
# (additional tools can be declared in the 'build.dependencies' section of a definition)
if command -v apt-get >/dev/null 2>&1; then
    export DEBIAN_FRONTEND=noninteractive
    DISTRIBUTION=$(. /etc/os-release && echo "${ID}:${VERSION_CODENAME}")

    for RELEASE in $DEBIAN_ARCHIVED_RELEASES; do
        if [ "$DISTRIBUTION" == "debian:${RELEASE}" ]; then
            rm -f /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources
            echo "deb http://archive.debian.org/debian ${RELEASE} main" > /etc/apt/sources.list
            echo "deb http://archive.debian.org/debian-security ${RELEASE}-security main" >> /etc/apt/sources.list
            # Archived releases metadata is not refreshed anymore
            echo 'Acquire::Check-Valid-Until "false";' > /etc/apt/apt.conf.d/99archived-release
        fi
    done

    apt-get update -q
    apt-get install -q -y --no-install-recommends \
        python3 python3-yaml ca-certificates curl wget jq tar gzip bzip2 xz-utils unzip

elif command -v dnf >/dev/null 2>&1; then
    PACKAGES="python3 python3-pyyaml rpm-build ca-certificates wget jq tar gzip bzip2 xz unzip"

    # Do not replace curl-minimal (installed by default on recent releases) by curl
    if ! command -v curl >/dev/null 2>&1; then
        PACKAGES="$PACKAGES curl"
    fi

    dnf install -q -y --setopt=install_weak_deps=False $PACKAGES

else
    echo "Unsupported distribution: apt-get or dnf is required" >&2
    exit 1
fi

# Start systemd as the container init (the container must be run with --privileged)
if [ "$1" == "systemd" ]; then
    if command -v apt-get >/dev/null 2>&1; then
        apt-get install -q -y --no-install-recommends systemd
    else
        dnf install -q -y --setopt=install_weak_deps=False systemd
    fi

    # Never refresh the package lists in the background (lock conflicts with the tests)
    for UNIT in apt-daily.timer apt-daily-upgrade.timer dnf-makecache.timer; do
        ln -sf /dev/null "/etc/systemd/system/${UNIT}"
    done

    for INIT in /usr/lib/systemd/systemd /lib/systemd/systemd; do
        if [ -x "$INIT" ]; then
            exec "$INIT"
        fi
    done

    echo "systemd not found after its installation" >&2
    exit 1
fi

exec python3 -u "$REPO_DIR/python/packaging.py" "$@"
