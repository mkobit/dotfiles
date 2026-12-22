#!/bin/sh
set -eu

case "${1:-}" in
    system)
        missing=""
        for entry in \
            "git:git" \
            "gh:gh" \
            "gpg:gnupg" \
            "unzip:unzip" \
            "zip:zip" \
            "xz:xz-utils" \
            "tar:tar" \
            "gzip:gzip"
        do
            cmd="${entry%%:*}"
            pkg="${entry#*:}"
            if ! command -v "$cmd" >/dev/null 2>&1; then
                missing="$missing $pkg"
            fi
        done
        if [ -n "$missing" ]; then
            export DEBIAN_FRONTEND=noninteractive
            apt-get update
            # shellcheck disable=SC2086
            apt-get install -y --no-install-recommends \
                -o Dpkg::Options::="--force-confdef" \
                -o Dpkg::Options::="--force-confold" \
                ca-certificates $missing
        fi
        ;;
    project)
        : "${WORKSPACE_DIR:?The private guest workspace is required}"
        export PATH="/home/agent/.local/bin:$PATH"
        export MISE_YES=1
        export MISE_MINIMUM_RELEASE_AGE=7d
        export UV_EXCLUDE_NEWER=P7D
        export UV_PYTHON=/home/agent/.local/share/mise/installs/python/3.14.10/bin/python3
        export UV_PYTHON_PREFERENCE=system
        cd "$WORKSPACE_DIR"
        test -d .git
        test -f uv.lock
        mise trust .mise/config.toml
        mise exec -- uv sync --all-packages --frozen
        mise --version
        mise exec -- uv --version
        chezmoi --version
        python3 --version
        git --version
        gh --version
        gpg --version
        ;;
    *)
        printf '%s\n' 'Expected system or project installation phase' >&2
        exit 2
        ;;
esac
