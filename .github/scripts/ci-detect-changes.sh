#!/usr/bin/env bash
set -euo pipefail

write_output() {
  local value="$1"
  echo "integration=${value}"
  if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
    echo "integration=${value}" >> "$GITHUB_OUTPUT"
  fi
}

is_non_deployed_doc() {
  local path="$1"
  case "$path" in
    # Integration tests read docs/openshell-bootstrap.md directly.
    docs/openshell-bootstrap.md) return 1 ;;
    # .codex/AGENTS.md is deployed (negated in src/chezmoi/.chezmoiignore.tmpl).
    src/chezmoi/*dot_codex/AGENTS.md) return 1 ;;
    # Never skip README.md files inside the chezmoi source tree.
    src/chezmoi/README.md | src/chezmoi/*/README.md) return 1 ;;
    AGENTS.md | */AGENTS.md) return 0 ;;
    README.md | */README.md) return 0 ;;
    docs/*) return 0 ;;
    *) return 1 ;;
  esac
}

event_name="${EVENT_NAME:-}"
if [[ "$event_name" != "pull_request" ]]; then
  echo "Event '${event_name:-unknown}' always runs integration tests."
  write_output true
  exit 0
fi

base_sha="${BASE_SHA:-}"
head_sha="${HEAD_SHA:-}"
if [[ -z "$base_sha" || -z "$head_sha" ]]; then
  echo "Missing BASE_SHA or HEAD_SHA; defaulting to running integration tests."
  write_output true
  exit 0
fi

diff_file="$(mktemp)"
trap 'rm -f "$diff_file"' EXIT

if ! git -c core.quotepath=false diff --name-only -z "${base_sha}...${head_sha}" > "$diff_file"; then
  echo "Failed to compute git diff; defaulting to running integration tests."
  write_output true
  exit 0
fi

changed_files=()
mapfile -d '' -t changed_files < "$diff_file"

if [[ "${#changed_files[@]}" -eq 0 ]]; then
  echo "No changed files detected; defaulting to running integration tests."
  write_output true
  exit 0
fi

for path in "${changed_files[@]}"; do
  if ! is_non_deployed_doc "$path"; then
    echo "Integration required for changed path: ${path}"
    write_output true
    exit 0
  fi
done

echo "All ${#changed_files[@]} changed file(s) are non-deployed docs; skipping integration tests."
write_output false
