# Package Factory

[![Build packages](https://github.com/lbr38/test/actions/workflows/packaging.yml/badge.svg)](https://github.com/lbr38/test/actions/workflows/packaging.yml)

Builds `.deb` and `.rpm` packages of software that is not packaged by its authors (Go binaries released as is,
`.tar.gz` archives, installers...) from YAML definitions, for several distributions and architectures, and
uploads them to Repomanager. Packages published by their authors can also be
retrieved and uploaded as is (see [Upstream packages](#upstream-packages)).

## How it works

The GitHub Actions workflow (`.github/workflows/packaging.yml`) runs on push to `main` and `devel`, on pull
requests and manually:

1. **check**: validates every package definition (nothing is executed) and runs the unit tests.
2. **build**: one job per distribution and architecture. Each job runs `scripts/run-in-container.sh` in a
   disposable container of the target distribution (emulated with QEMU for ARM), which builds every package and
   stores them, with a JSON manifest, in the workflow artifacts. No secret is available in these jobs.
3. **test**: one job per distribution and architecture. Each job starts a disposable container of the target
   distribution running systemd (privileged, no secret), then installs every package that will be published for
   this system, checks its enabled systemd units, runs its test commands and purges it (see [Tests](#tests)).
4. **summary**: gathers the results of every build and test job (failed ones included) in two tables on the
   workflow run summary page (one row per target and architecture, one column per package), followed by the errors.
5. **upload** (push to `main`, or manual run with `upload` checked): uploads the packages that passed every test
   to their Repomanager local repository snapshot (API v3), then rebuilds the metadata of each snapshot once and waits
   for the rebuild tasks (packages that already exist are ignored, no rebuild without new package). Packages that failed a
   test or were not tested are not uploaded, and a test job that failed before testing blocks the upload. This job
   does not run any build command.

Pushes to `devel`, pull requests and manual runs without upload only build and test the packages (dry run): they can be downloaded from the workflow
run artifacts.

Supported targets:

| Target | Image | Architectures | Format |
|---|---|---|---|
| `debian11`, `debian12`, `debian13` | `debian:bullseye`, `debian:bookworm`, `debian:trixie` | x86_64, aarch64, armv7l | deb |
| `ubuntu22.04`, `ubuntu24.04`, `ubuntu26.04` | `ubuntu:22.04`, `ubuntu:24.04`, `ubuntu:26.04` | x86_64, aarch64, armv7l | deb |
| `el8`, `el9`, `el10` | `almalinux:8`, `almalinux:9`, `almalinux:10` | x86_64, aarch64 | rpm |
| `fedora44`, `fedora45` | `fedora:44`, `fedora:45` | x86_64, aarch64 | rpm |

To add a target, add its entries to `.github/targets.json` (matrix of the build and test jobs) and its
repositories to the definitions. When a Debian
release is moved to `archive.debian.org`, add its codename to `DEBIAN_ARCHIVED_RELEASES` in
`scripts/run-in-container.sh`.

## Package definitions

One file per package: `packages/<name>.yml`. Extra files (systemd units, configuration templates...) are stored
in `packages/<name>/files/`. Definitions moved to `packages/disabled/` are not built (they can still be built
explicitly with `--package`). `packages/restic.yml` is the simplest example, `packages/checkmate-capture.yml`
uses users, configuration files and systemd units.

### Build

`build.cmds` is run with bash (`errexit` and `pipefail` enabled), as root, in an empty build directory. It must
download or build the software, and give its version with `set_version`. Everything written in `$PKG_ROOT` is
packaged as is (useful for `make install DESTDIR="$PKG_ROOT"` or installers); other files are selected with the
`files` section.

Environment variables:

| Variable | Example | Description |
|---|---|---|
| `ARCH` | `x86_64`, `aarch64`, `armv7l` | Architecture (`uname -m` names) |
| `DEB_ARCH`, `RPM_ARCH`, `GO_ARCH` | `amd64`, `x86_64`, `amd64` | Architecture names used by deb, rpm and Go |
| `TARGET` | `debian12`, `el9` | Target name |
| `DISTRO_ID`, `DISTRO_FAMILY`, `DISTRO_VERSION`, `DISTRO_CODENAME` | `almalinux`, `el`, `9.6`, `` | Distribution |
| `PKG_FORMAT` | `deb`, `rpm` | Package format |
| `PKG_NAME`, `PKG_ROOT`, `BUILD_DIR`, `FILES_DIR` | | Package name and directories |
| `GITHUB_TOKEN` | | Read-only token of the workflow run (CI only) |

Functions:

- `github_latest_version owner/repository`: prints the version of the latest release (tag without its leading
  `v`), authenticated with `GITHUB_TOKEN` when available.
- `download URL [OUTPUT]`: downloads a file (fails on HTTP errors, retries on transient errors).
- `set_version VERSION`: sets the package version. Alternatively, `build.version_cmd` can print it.

Tools available in every build: `curl`, `wget`, `jq`, `tar`, `gzip`, `bzip2`, `xz`, `unzip`. Other tools are
declared in `build.dependencies`.

Versions are normalized to be valid for both formats: `v1.2.3` becomes `1.2.3`, `1.2.3-rc1` becomes `1.2.3~rc1`
(sorted before `1.2.3`), `2024-01-15` becomes `2024.01.15`. The package version is `<version>-<release>` (deb)
and `<version>-<release>.<dist>` (rpm): increment `release` when the packaging changes for the same software
version, otherwise the new package is not uploaded (it already exists in the repository).

### Reference

```yaml
---
# Required
name: my-tool                      # must match the file name (lowercase letters, digits, . + -)
description: One line summary
maintainer: John Doe <john@example.org>
url: https://example.org
license: MIT                       # SPDX identifier
build:
  cmds: |
    VERSION=$(github_latest_version owner/my-tool)
    download "https://github.com/owner/my-tool/releases/download/v${VERSION}/my-tool_linux_${GO_ARCH}.tar.gz" my-tool.tar.gz
    tar xzf my-tool.tar.gz
    set_version "$VERSION"

  # Optional
  version_cmd: ./my-tool --version | awk '{print $2}'   # instead of set_version
  dependencies:                    # packages required by the build commands
    deb: [git, make]
    rpm: [git, make]

# Optional
long_description: |
  Several lines.
release: 1                         # default: 1
architectures: any                 # any (default), all (architecture independent, built on x86_64 only)
                                   # or a list: [x86_64, aarch64]
targets: [debian12, rpm]           # selectors of the systems where the package is built (default: all)

users:                             # system users created before the installation of the files
  - name: my-tool
    group: my-tool                 # default: the user name
    home: /var/lib/my-tool         # default: /nonexistent (not created, see directories)
    shell: /usr/sbin/nologin       # default
    comment: My tool user

directories:                       # directories to create (missing parents are created with mode 755)
  - path: /var/lib/my-tool
    mode: "750"                    # quoted octal string
    owner: my-tool                 # default: root
    group: my-tool                 # default: root

files:
  - build_src: my-tool             # relative to the build directory, glob patterns allowed (one match)
    dest: /usr/bin/my-tool         # full destination path
    mode: "755"                    # default: source mode, without write permission for group and others
  - files_src: my-tool.service     # relative to packages/<name>/files
    dest: /usr/lib/systemd/system/my-tool.service
  - files_src: config.yml
    dest: /etc/my-tool/config.yml
    config: true                   # configuration file, default: true under /etc, false elsewhere
    owner: my-tool                 # applied to the whole tree when the source is a directory
    group: my-tool

systemd_units:                     # reloaded on install/upgrade, restarted on upgrade (if running),
  - my-tool.service                # stopped and disabled on removal
  - name: my-tool-cleanup.timer
    enable: true                   # enabled and started on first installation (default: false)

scripts:                           # preinst, postinst, prerm, postrm (deb), mapped to %pre, %post, %preun,
  postinst: |                      # %postun (rpm). Users are created and owners set before postinst.
    if [ "$PKG_ACTION" == "install" ]; then   # install, upgrade, remove, purge (deb) or abort (deb)
        echo "Edit /etc/my-tool/config.yml, then run: systemctl enable --now my-tool"
    fi

deb:                               # deb control fields
  dependencies: [libc6]
  recommends: []
  suggests: []
  conflicts: []
  provides: []
  replaces: []
  section: utils                   # default: misc
  priority: optional               # default: optional

rpm:                               # rpm spec tags
  dependencies: [glibc]
  recommends: []
  suggests: []
  conflicts: []
  provides: []
  obsoletes: []
  autoreqprov: false               # automatic dependencies detection (default: false)

overrides:                         # settings merged over the definition (lists are replaced), from the least
  debian11:                        # to the most specific selector: format (deb, rpm), family (debian, ubuntu,
    deb:                           # el, fedora), target (debian12, ubuntu24.04, el9...), codename (bookworm...)
      dependencies: [libssl1.1]

tests:                             # installation tests (see Tests)
  targets: [deb, el9]              # selectors of the systems where the package is tested (default: see Tests,
                                   # cannot be overridden)
  cmds: |                          # run with bash after the installation (overridable per selector)
    my-tool --version

repositories:                      # Repomanager local repository snapshot for each selector ('todo': not uploaded)
  debian12:
    id: 12                         # local repository id
    snapshot: 396                  # snapshot id, the packages are uploaded to it
  el9: todo
```

### Upstream packages

A `crawler` section, instead of `build`, retrieves the deb or rpm packages published by the authors of a software
and uploads them as is (nothing is built, the version is read from the package metadata). The `build`, `release`,
`users`, `directories`, `files`, `systemd_units`, `scripts`, `deb` and `rpm` sections are not available.

```yaml
crawler:
  # Either: packages attached to the latest release of a GitHub repository
  github_release: owner/my-tool
  # Or: every package link of an HTML page (not recursive), or a direct package URL
  # url: https://downloads.example.org/packages/

  filters:                         # optional regular expressions, matched against the package URLs
    include: [linux]               # at least one must match (string or list)
    exclude: ['-debug']            # none must match, takes precedence over include
```

Only the packages of the current format (`.deb` or `.rpm`) and architecture are kept. Architecture independent
packages (`all`, `noarch`) are kept by the x86_64 jobs only (set `architectures: all` to skip the other jobs).
Source packages (`.src.rpm`) are ignored. Use `targets` to exclude the systems that cannot read the upstream
packages (for example, the dpkg of Debian 11 cannot read zstd compressed packages), and `tests.targets` when they are
uploaded to a common repository (tested on every target sharing it, see Tests).

Configuration files (`config: true`) are installed on first installation only: modifications made on the
target system are kept on upgrade (deb conffiles, rpm `%config(noreplace)`), including on the first upgrade from
a package version that did not declare them as configuration files.

Files are owned by root in the packages: the owners set in the definition are applied by the installation
scripts (deb) or with `%attr` (rpm), after the creation of the users.

The rpm packages are built with `AutoReqProv: no` and without binary post-processing (no stripping, no debug
package, no shebang/rpath checks): dependencies must be declared, as for deb packages.

### Tests

Every built package is tested by the CI on each system where it will be published: by default, the target
where it was built and every target resolving to the same repository snapshot. A package built on `debian12` only and
uploaded to a common repository (a single `deb` selector) is therefore tested on every deb target (Debian 11 to 13, Ubuntu
22.04 to 26.04); a package uploaded to a repository per target is only tested on its build target.
`tests.targets` replaces this list. Architecture independent packages (built on x86_64) are tested on every
architecture.

On each system, in a container running systemd, each package is:

1. installed with its dependencies from the distribution repositories (`apt-get install` / `dnf install`,
   without recommended or weak dependencies);
2. checked: the systemd units declared with `enable: true` must be enabled;
3. tested with `tests.cmds` (bash, `errexit` and `pipefail`, in an empty directory), with the system variables
   of the build (`TARGET`, `ARCH`...) and `PKG_NAME`, `PKG_VERSION`, `PKG_FILE`, `BUILD_TARGET`;
4. purged with the dependencies installed with it (`apt-get purge --autoremove` / `dnf remove`), and must not
   be installed anymore.

## Commands

The build runs the commands of the definitions as root and installs packages: only run it in a disposable
container.

```bash
# Validate the definitions
python3 python/packaging.py check

# Build packages for Debian 12 x86_64 in dist/
docker run --rm -v "$PWD:/github-repo:ro" -v "$PWD/dist:/dist" debian:bookworm \
    bash /github-repo/scripts/run-in-container.sh build --package restic --output /dist

# Build for Debian 12 ARM 64 (requires QEMU binfmt support on the host)
docker run --rm --platform linux/arm64 -v "$PWD:/github-repo:ro" -v "$PWD/dist:/dist" debian:bookworm \
    bash /github-repo/scripts/run-in-container.sh build --package restic --output /dist

# Test the packages of dist/ (every build) on Debian 13, in a container running systemd
docker run --detach --name test-container --privileged --cgroupns=host --env container=docker \
    --tmpfs /run --tmpfs /run/lock --volume /sys/fs/cgroup:/sys/fs/cgroup:rw \
    -v "$PWD:/github-repo:ro" -v "$PWD/dist:/dist:ro" debian:trixie \
    bash /github-repo/scripts/run-in-container.sh systemd
until docker exec test-container systemctl is-system-running 2>/dev/null | grep -qE '^(running|degraded)$'; do sleep 2; done
docker exec test-container bash /github-repo/scripts/run-in-container.sh test --input /dist
docker rm --force test-container

# Upload the packages of dist/ that passed the tests of tests/ (done by the CI)
REPO_UPLOAD_URL=... REPO_UPLOAD_API_KEY=... python3 python/packaging.py upload --input dist --tests tests

# Summarize the build and test results files of results/ and tests/ (done by the CI, printed in Markdown
# outside of GitHub Actions)
python3 python/packaging.py summary --input results --tests tests

# Run the unit tests (standard library only)
python3 -m unittest discover -s python/tests
```

`build` options: `--package NAME` (repeatable or comma separated, default: all enabled packages), `--output DIR`
(default: `dist`), `--workdir DIR`, `--arch-only` (skip architecture independent packages), `--results FILE` (JSON result of each package, read by
`summary`), `--debug` (print the
build commands output and stack traces).

`test` options: `--input DIR` (packages and manifests of every build, default: `dist`), `--package NAME`,
`--workdir DIR`, `--results FILE` (JSON result of each tested package, read by `summary` and `upload`), `--debug`
(print the test commands output). Only run it in a disposable container running systemd.

Python requirements: Python 3.6+ and PyYAML for `check`, `build` and `test`, the standard library only for `upload` and `summary`.
