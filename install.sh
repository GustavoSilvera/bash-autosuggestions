#!/usr/bin/env bash
#
# install.sh — add bash-autosuggest to your ~/.bashrc (idempotently).
#
# Usage:
#   ./install.sh [/path/to/bash-autosuggest.bash]
#
# If no path is given, it assumes bash-autosuggest.bash sits next to this
# script.

set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
script="${1:-$here/bash-autosuggest.bash}"

if [[ ! -f "$script" ]]; then
  printf 'install.sh: cannot find %s\n' "$script" >&2
  exit 1
fi

# Absolute-ize the path so .bashrc works from any directory.
if [[ "$script" != /* ]]; then
  script="$here/$script"
fi

# Warn (but don't block) if the current bash is too old. The user may still
# intend to use this from a newer bash.
if (( BASH_VERSINFO[0] < 4 )); then
  printf 'warning: bash-autosuggest needs bash >= 4.0, but you are running %s.\n' \
    "$BASH_VERSION" >&2
  printf 'warning: on macOS, "brew install bash" and then use the new shell.\n' >&2
fi

rc="$HOME/.bashrc"
line="source \"$script\""

touch "$rc"
if grep -Fqs "$line" "$rc"; then
  printf 'bash-autosuggest: already installed in %s\n' "$rc"
  exit 0
fi

{
  printf '\n# bash-autosuggest (fish-style history autosuggestions)\n'
  printf '%s\n' "$line"
} >> "$rc"

printf 'bash-autosuggest: added to %s\n' "$rc"
printf 'Restart your shell (or `source %s`) to activate.\n' "$rc"