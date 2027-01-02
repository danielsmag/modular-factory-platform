#!/bin/sh
# After Claude edits a Python file, show it what `ruff check` says. Changes nothing.
# Exit 2 is how a hook gives its stderr to Claude. Without jq or .venv it stays silent.
root="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
ruff="$root/.venv/bin/ruff"
command -v jq >/dev/null 2>&1 && [ -x "$ruff" ] || exit 0

file="$(jq -r '.tool_input.file_path // empty')"
case "$file" in
  "$root"/*.py) ;;
  *) exit 0 ;;
esac
[ -f "$file" ] || exit 0

cd "$root" || exit 0
if ! out="$("$ruff" check --force-exclude --output-format concise "$file" 2>&1)"; then
  printf '%s\n' "$out" >&2
  exit 2
fi
