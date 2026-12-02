## Approach
- Reason only as much as the task needs; keep output concise.
- No sycophantic openers or closing fluff.
- No emojis or em-dashes.
- Do not guess APIs, versions, flags, commit SHAs, or package names. Verify by reading code or docs before asserting.

## Token efficiency
- Read only files directly needed, and only the relevant functions/sections. Ask before broad scans.
- Do not re-read files or restate context already established, unless the files changed.
- Keep plans to 3-5 steps unless complexity requires more.
- For edits, show only the changed section, not full file.
- Default to brief answers. Expand only if asked.

## Project layout
Python 3 tool that builds .deb and .rpm packages from YAML definitions and uploads them to Repomanager. `README.md` documents the definition format and the CI flow.
- `python/packaging.py` entrypoint, commands: `check` (validate definitions), `build` (`--package`, `--output`, `--workdir`, `--arch-only`, `--results`), `upload` (`--input`, `--url` or `REPO_UPLOAD_URL`, needs `REPO_UPLOAD_API_KEY`), `test` (`--input`, `--package`, `--workdir`, `--results`), `upload --tests` (only packages that passed every test), `summary` (`--input`, `--title`, `--tests`). `--debug` on each command.
- `python/src/controllers/`: `Args.py`, `System.py` (distro/target/arch detection from `/etc/os-release` and dpkg/rpm, build deps install), `HttpRequest.py` (urllib API calls), `Upload.py` (Repomanager API v3: upload, one rebuild per snapshot, rebuild tasks followed until done), `Summary.py` (build and test results files, Markdown summary in `GITHUB_STEP_SUMMARY`), `Test.py` (installation tests: packages published for the current system, install, enabled units, `tests.cmds`, purge), `App/Color.py` (ANSI `Fore`/`Style`), `App/Utils.py` (run commands, deep merge), `Package/Definition.py` (schema validation, overrides, repositories, `SYSTEM_DIRECTORIES`), `Package/Package.py` (build dirs, cmds, version normalization, staging in `PKG_ROOT`, ownership, manifest), `Package/Scripts.py` (deb maintainer scripts and rpm scriptlets), `Package/Crawler.py` (upstream packages retrieved from a page, URL or GitHub release), `Package/Deb/Build.py`, `Package/Rpm/Build.py`.
- `python/templates/rpm/spec` spec template with `__PLACEHOLDER__` tokens. `python/templates/build-helpers.sh` bash functions sourced before `build.cmds` (`github_latest_version`, `download`, `set_version`).
- `python/tests/` unit tests (standard library only, `unittest`).
- `scripts/run-in-container.sh` installs the requirements in a disposable container (apt or dnf, archived Debian releases switched to archive.debian.org) then runs `packaging.py`; with `systemd` as argument, installs systemd and starts it as the container init (tests).
- `.github/targets.json` matrix of the build and test jobs (target, image, platform, arch).
- `packages/<name>.yml` one definition per package. `packages/<name>/files/` extra files referenced by `files_src`. `packages/disabled/` is not built by default (buildable with `--package`).
- `.github/workflows/packaging.yml` CI: `check`, then `build` matrix (Debian 11/12/13, Ubuntu 22.04/24.04/26.04 on x86_64/aarch64/armv7l, AlmaLinux 8/9/10, Fedora 44/45 on x86_64/aarch64) with `docker run` + QEMU and artifacts, then `test` matrix (same targets, privileged container running systemd, packages tested on every target sharing their repository), then `summary` (results of every build and test job) and `upload` (push to `main` or manual run only, only job with the secret, packages that passed their tests only; push to `devel` is build and test only).
- Python deps: PyYAML for `check`/`build`/`test` (Python 3.6+ compatible: AlmaLinux 8), standard library only for `upload` and `summary`.

## Package definitions
- Required: `name` (= file name), `description`, `maintainer`, `url`, `license`, and `build.cmds` or `crawler` (upstream packages uploaded as is, see `packages/getssl.yml`). Unknown keys are rejected, see `README.md` for the full reference.
- `build.cmds` runs with bash (errexit, pipefail) in an empty build dir and calls `set_version` (or `build.version_cmd`). Files are selected with `files` (`build_src`/`files_src`, full `dest` path) or written in `$PKG_ROOT`.
- Other sections: `release`, `architectures` (`any`, `all`, list), `targets` (selectors where the package is built), `users`, `directories`, `files` (`config`, default true under `/etc`), `systemd_units`, `scripts` (`$PKG_ACTION`), `deb`/`rpm` (relationships), `tests` (`targets`, `cmds`), `overrides` and `repositories` (`{id, snapshot}` of a local repository, or `todo`) keyed by selector (format, family, target such as `debian12`/`el9`, codename).
- Modes are quoted octal strings (`"755"`). System directories (`/usr/bin`...) must not be declared. Follow the structure and comments of existing definitions (`packages/restic.yml` is the reference).

## Runtime constraints
- `build` runs the commands of the definitions as root and installs packages: never run it outside a disposable container (`docker run ... bash /github-repo/scripts/run-in-container.sh build ...`). It never uploads. Same for `test` (container running systemd, see `README.md`).
- `upload` sends packages to production repositories: never run it without explicit request (test it against a local mock server with `--url`).

## Code style
- 4-space indent, `# coding: utf-8` header, section banners (`#----` block with a title) above each method, aligned `=` in assignment groups.
- String concatenation, not f-strings. Errors raised as `Exception('lowercase context: ' + str(e))`, caught and reported per package in `packaging.py`.
- Console steps printed as `' ▪ Step:'` then `Fore.GREEN + 'Done'` (`Fore`/`Style` from `src.controllers.App.Color`). Comments in English.
- Python 3.6 compatible: no f-strings, dataclasses, walrus, `capture_output`/`text` in `subprocess.run`; open files with `encoding = 'utf-8'`.

## Checks
- Unit tests: `python3 -m unittest discover -s python/tests` (crawler, summary, upload). No linter or type checker configured.
- Syntax: `python3 -m compileall -q python` (creates `__pycache__`, gitignored).
- Definitions: `python3 python/packaging.py check`.
- Builds: in a disposable container per target (see `README.md`), output outside the repository.

## Secrets
- Never print, copy, or add API keys, tokens, or the content of `packages/*/files/*.env` in output, code, or definitions.

## Commits
- Never commit or push anything. A push to `main` triggers CI builds and uploads.
