#!/usr/bin/env bash
set -Eeuo pipefail

: "${GITHUB_EVENT_NAME:?}" "${GITHUB_OUTPUT:?}"

docs_only=false
base=
case "$GITHUB_EVENT_NAME" in
  pull_request)
    # The checkout is GitHub's test merge. Its first parent is the base.
    base=$(git rev-parse --verify HEAD^1 2>/dev/null) || base=
    ;;
  push)
    base=${PUSH_BEFORE:-}
    if [[ "$base" =~ ^[0-9a-f]{40}$ && "$base" != 0000000000000000000000000000000000000000 ]]; then
      if ! git cat-file -e "$base^{commit}" 2>/dev/null; then
        git fetch --no-tags --depth=1 origin "$base" || base=
      fi
    else
      base=
    fi
    ;;
esac

# Disable rename detection so that both paths must qualify. The empty record
# confirms that Git listed the entire diff without an error.
if [[ -n "$base" ]]; then
  saw_docs=false
  while IFS= read -r -d '' path; do
    case "$path" in
      '') docs_only=$saw_docs; break ;;
      */AGENTS.md|*/SKILL.md|*/CLAUDE.md|*/GEMINI.md) break ;;
      docs/*.md|README.md) saw_docs=true ;;
      *) break ;;
    esac
  done < <(git diff --name-only -z --no-renames "$base" HEAD -- && printf '\0')
fi

printf 'docs-only=%s\n' "$docs_only" >> "$GITHUB_OUTPUT"
