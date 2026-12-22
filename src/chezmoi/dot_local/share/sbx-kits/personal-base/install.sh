#!/bin/sh
set -eu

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
    rm -rf /var/lib/apt/lists/*
fi
