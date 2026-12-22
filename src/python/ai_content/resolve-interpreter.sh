#!/bin/sh
# Print an absolute path to a real python3 for the ai_content package.
#
# .chezmoitemplates/python/interpreter calls it with the chezmoi destination directory. To test it:
#
#   src/python/ai_content/resolve-interpreter.sh ~
#
# Never return a bare command name or do a PATH lookup. Both can find the shim of a version manager
# (pyenv, mise), which starts slowly and runs a version that this repository does not declare.
#
# ai_content uses only the standard library of Python 3.8, so each candidate gives the same result.
# The interpreters that this repository installs come first, because they start faster. The system
# interpreter is the fallback on a new machine. If ai_content needs a newer version, remove the
# candidates that are older, so that this script fails.
set -eu

dest="${1:?usage: resolve-interpreter.sh <chezmoi-dest-dir>}"

# Newest first, listed explicitly: an alphabetical sort over all matches would
# put cpython-3.8 above cpython-3.14. Glob expansion within a version is
# already sorted, so which patch release wins is deterministic across machines.
for minor in 3.14 3.13 3.12 3.11; do
    for prefix in \
        "$dest/.local/share/uv/python/cpython-$minor" \
        "$dest/.local/share/mise/installs/python/$minor"; do
        # An unmatched glob stays literal, so the -x test simply fails.
        for dir in "$prefix"*; do
            if [ -x "$dir/bin/python3" ]; then
                printf '%s\n' "$dir/bin/python3"
                exit 0
            fi
        done
    done
done

for fallback in /usr/bin/python3 /usr/local/bin/python3; do
    if [ -x "$fallback" ]; then
        printf '%s\n' "$fallback"
        exit 0
    fi
done

echo "resolve-interpreter: no python3 found (looked for uv- and mise-managed 3.11+, then /usr/bin and /usr/local/bin)" >&2
exit 1
