# coding: utf-8

# Helper functions available in the 'build.cmds' and 'build.version_cmd' scripts of the
# package definitions. This file is sourced before the definition commands.

#-------------------------------------------------------------------------------------------------------------------
#
#   Print the version of the latest release of a GitHub repository (tag without its leading 'v')
#   Usage: VERSION=$(github_latest_version owner/repository)
#
#-------------------------------------------------------------------------------------------------------------------
github_latest_version() {
    local repository="$1"
    local auth=()
    local tag

    # Authenticated requests have a much higher rate limit (GITHUB_TOKEN is provided by the CI)
    if [ -n "${GITHUB_TOKEN:-}" ]; then
        auth=(-H "Authorization: Bearer ${GITHUB_TOKEN}")
    fi

    tag=$(curl -fsSL --retry 3 "${auth[@]}" "https://api.github.com/repos/${repository}/releases/latest" | jq -r '.tag_name')

    if [ -z "$tag" ] || [ "$tag" == "null" ]; then
        echo "could not determine the latest release of ${repository}" >&2
        return 1
    fi

    echo "${tag#v}"
}

#-------------------------------------------------------------------------------------------------------------------
#
#   Download a file (fails on HTTP errors, retries on transient errors)
#   Usage: download URL [OUTPUT_FILE]   (default output file: last part of the URL)
#
#-------------------------------------------------------------------------------------------------------------------
download() {
    local url="$1"
    local output="${2:-}"

    if [ -z "$output" ]; then
        output=$(basename "${url%%\?*}")
    fi

    curl -fsSL --retry 3 -o "$output" "$url"
}

#-------------------------------------------------------------------------------------------------------------------
#
#   Set the package version (alternative to 'build.version_cmd')
#   Usage: set_version "$VERSION"
#
#-------------------------------------------------------------------------------------------------------------------
set_version() {
    if [ -z "${1:-}" ]; then
        echo "set_version: empty version" >&2
        return 1
    fi

    echo "$1" > "$VERSION_FILE"
}
