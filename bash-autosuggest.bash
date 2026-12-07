# bash-autosuggest.bash — Fish/Zsh-style autosuggestions for Bash
#
# Provides unobtrusive "ghost text" suggestions as you type, based on
# your command history, and lets you accept them with <Right> or <End>.
#
# Usage:
#   source /path/to/bash-autosuggest.bash
#
# Configuration (set BEFORE sourcing):
#   BASH_AUTOSUGGEST_HIGHLIGHT        ANSI SGR style for the ghost text.
#                                    Default: "38;5;244" (gray). Use a
#                                    number 0-7 for 8-color terminals.
#   BASH_AUTOSUGGEST_MIN_LENGTH       Minimum characters typed before a
#                                    suggestion is offered. Default: 1.
#   BASH_AUTOSUGGEST_HISTORY_IGNORE   Glob pattern; matching history
#                                    entries are never suggested. e.g. "cd *"
#   BASH_AUTOSUGGEST_BUFFER_MAX_SIZE  Disable suggestions when the current
#                                    line exceeds this many characters.
#                                    Default: unset (always suggest).
#
# Requirements: Bash 4.0+, an interactive shell, and a writable $HISTFILE
# (or at least a working /dev/tty).
#
# NOTE ON THE ENTER KEY:
#   Bash's readline (unlike zsh's ZLE) has no hook that fires on Enter
#   without also consuming the key. To stay 100% faithful to normal
#   command execution (cd, $?, traps, jobs, history all behave exactly
#   as usual), this script deliberately does NOT intercept Enter. As a
#   result, if you press Enter while a ghost is visible, the ghost text
#   remains on that (now-committed) prompt line until it scrolls out of
#   view. This is a known limitation of bash's line editor, not a bug.

# ---------------------------------------------------------------------------
# Guards
# ---------------------------------------------------------------------------

# Only activate in interactive shells.
case $- in
  *i*) ;;
  *) return 0 2>/dev/null || exit 0 ;;
esac

# bash-autosuggest needs `bind -x` and READLINE_LINE/POINT (bash 4.0+).
if (( BASH_VERSINFO[0] < 4 )); then
  printf 'bash-autosuggest: bash 4.0 or newer is required (found %s)\n' \
    "$BASH_VERSION" >&2
  return 1
fi

# Prevent being sourced twice.
if [[ -n ${_BASH_AUTOSUGGEST_LOADED:-} ]]; then
  return 0
fi
_BASH_AUTOSUGGEST_LOADED=1

# ---------------------------------------------------------------------------
# Configuration (defaults; user may override before sourcing)
# ---------------------------------------------------------------------------
: "${BASH_AUTOSUGGEST_HIGHLIGHT:=38;5;244}"
: "${BASH_AUTOSUGGEST_MIN_LENGTH:=1}"
: "${BASH_AUTOSUGGEST_HISTORY_IGNORE:=}"
: "${BASH_AUTOSUGGEST_BUFFER_MAX_SIZE:=}"

# Key that accepts the suggestion one word at a time. The default is M-f
# (readline's forward-word), matching how zsh-autosuggestions hooks the
# forward-word widget. Set this BEFORE sourcing to use a different key;
# the value is a readline key spec, e.g. '\ef' for M-f. Note that Tab is
# deliberately not used here: in bash Tab is completion, and a bind -x
# handler cannot cleanly fall through to completion when no suggestion is
# present, so binding Tab would break completion.
if [[ -z ${BASH_AUTOSUGGEST_WORD_ACCEPT+x} ]]; then
  BASH_AUTOSUGGEST_WORD_ACCEPT='\ef'
fi

# ---------------------------------------------------------------------------
# Internal state
# ---------------------------------------------------------------------------
_BA_ENABLED=1
_BA_GEN=0
_BA_WPID=""

_BA_DIR="$(mktemp -d "${TMPDIR:-/tmp}/bash-autosuggest.XXXXXX")" || {
  printf 'bash-autosuggest: cannot create runtime dir\n' >&2
  return 1
}
_BA_REQ="$_BA_DIR/req"
_BA_STATE="$_BA_DIR/state"
_BA_SESS="$_BA_DIR/session"

if ! mkfifo "$_BA_REQ"; then
  printf 'bash-autosuggest: cannot create request fifo\n' >&2
  rm -rf "$_BA_DIR"
  return 1
fi

# Open the fifo read-write on fd 9. Holding the read end open ourselves
# means our own writes to fd 9 never block, even if the worker is dead.
if ! { exec 9<> "$_BA_REQ"; } 2>/dev/null; then
  printf 'bash-autosuggest: cannot open request fifo\n' >&2
  rm -rf "$_BA_DIR"
  return 1
fi

: > "$_BA_SESS"

# ---------------------------------------------------------------------------
# Worker: loads history, computes suggestions, draws/erases the ghost.
# Runs as a background child; exits when the parent shell goes away.
# ---------------------------------------------------------------------------

# Change-detection token for a file: "<size>:<mtime>".
#
# Two portability/reliability concerns handled here:
#  1. GNU (Linux) vs BSD (macOS) stat differ. We must NOT write
#     `stat -f %m || stat -c %Y`: on Linux, GNU `stat -f` is *valid*
#     (it means "filesystem mode"), so it succeeds with garbage and the
#     fallback never runs. Detect the flavor once instead.
#  2. mtime alone has ~1s granularity, so an append within the same
#     second as the previous check would be missed. Including the size
#     (which changes on every append) makes detection reliable.
if stat -c %Y / >/dev/null 2>&1; then
  _BA_STAT_FLAVOR=gnu    # Linux / GNU coreutils
else
  _BA_STAT_FLAVOR=bsd    # macOS / BSD
fi

_ba_fingerprint() {
  local f="$1" sz mt
  [[ -e "$f" ]] || { printf '0:0'; return; }
  if [[ "$_BA_STAT_FLAVOR" == gnu ]]; then
    sz=$(stat -c %s "$f" 2>/dev/null)
    mt=$(stat -c %Y "$f" 2>/dev/null)
  else
    sz=$(stat -f %z "$f" 2>/dev/null)
    mt=$(stat -f %m "$f" 2>/dev/null)
  fi
  printf '%s:%s' "$sz" "$mt"
}

# Load HISTFILE (older first) + session history (newer) into _BA_HIST.
_ba_load_history() {
  local -a h=()
  local line
  if [[ -n ${HISTFILE:-} && -r ${HISTFILE:-} ]]; then
    while IFS= read -r line; do
      h+=("$line")
    done < "${HISTFILE}"
  fi
  if [[ -r "$_BA_SESS" ]]; then
    while IFS= read -r line; do
      h+=("$line")
    done < "$_BA_SESS"
  fi
  _BA_HIST=("${h[@]}")
}

# Return the most recent history entry that starts with $1 and is longer
# than $1, honoring the ignore pattern. Prints nothing if no match.
_ba_find() {
  local input="$1"
  local i line
  local ignore="$BASH_AUTOSUGGEST_HISTORY_IGNORE"
  # Walk newest -> oldest.
  for (( i=${#_BA_HIST[@]}-1; i>=0; i-- )); do
    line="${_BA_HIST[i]}"
    [[ -n "$line" ]] || continue
    if [[ -n "$ignore" ]]; then
      # Unquoted pattern => glob match.
      # shellcheck disable=SC2053
      [[ "$line" == $ignore ]] && continue
    fi
    # shellcheck disable=SC2053
    if [[ "$line" == "$input"* && "$line" != "$input" ]]; then
      printf '%s' "$line"
      return 0
    fi
  done
  return 1
}

_ba_worker() {
  local gen=0
  local last_hfp="" last_sfp=""

  _ba_load_history
  last_hfp="$(_ba_fingerprint "${HISTFILE:-/nonexistent}")"
  last_sfp="$(_ba_fingerprint "$_BA_SESS")"

  while :; do
    # Exit when the parent shell is gone.
    kill -0 "$PPID" 2>/dev/null || break

    # Block for a request; the 1s timeout lets us re-check liveness.
    local req
    if ! IFS= read -t 1 -u 9 req; then
      continue
    fi

    # If several keystrokes arrived while we were busy, skip ahead to the
    # most recent one so we never paint a stale ghost at a wrong cursor
    # position. We drain with a very short timeout: any request that lands
    # within this window is newer, so we keep the last one seen. (A 0
    # timeout is NOT a reliable non-blocking poll in bash — it can stall —
    # so we use a small positive timeout instead.)
    local extra
    while IFS= read -t 0.002 -u 9 extra; do
      req="$extra"
    done

    # Request format: <gen>\t<point>\t<line>
    # (line last so embedded tabs in the line survive parsing)
    local r_gen r_point r_line
    IFS=$'\t' read -r r_gen r_point r_line <<< "$req"
    [[ "$r_gen" =~ ^[0-9]+$ ]] || continue
    (( r_gen <= gen )) && continue
    gen="$r_gen"

    # Reload history if either source changed.
    local hfp sfp
    hfp="$(_ba_fingerprint "${HISTFILE:-/nonexistent}")"
    sfp="$(_ba_fingerprint "$_BA_SESS")"
    if [[ "$hfp" != "$last_hfp" || "$sfp" != "$last_sfp" ]]; then
      _ba_load_history
      last_hfp="$hfp"
      last_sfp="$sfp"
    fi

    # Only act when the cursor is at end of line.
    [[ "$r_point" =~ ^[0-9]+$ ]] || continue
    (( r_point == ${#r_line} )) || continue

    # Compute the suggestion (unless suppressed by config).
    local suggestion=""
    if (( ${#r_line} >= BASH_AUTOSUGGEST_MIN_LENGTH )); then
      if [[ -z "$BASH_AUTOSUGGEST_BUFFER_MAX_SIZE" ]] || \
         (( ${#r_line} <= BASH_AUTOSUGGEST_BUFFER_MAX_SIZE )); then
        suggestion="$(_ba_find "$r_line")"
      fi
    fi

    # Small pause so readline finishes its redisplay before we touch the
    # screen; otherwise the ghost can be partially overwritten.
    sleep 0.002

    if [[ -n "$suggestion" ]]; then
      printf '%s' "$suggestion" > "$_BA_STATE"
      local suffix="${suggestion:${#r_line}}"
      # Erase any previous ghost, draw the new one, then restore the
      # cursor to end-of-line so readline's next edit lands correctly.
      printf '\e[K\e[%sm%s\e[0m\e[%dD' \
        "$BASH_AUTOSUGGEST_HIGHLIGHT" "$suffix" "${#suffix}" > /dev/tty 2>/dev/null
    else
      rm -f "$_BA_STATE"
      printf '\e[K' > /dev/tty 2>/dev/null
    fi
  done

  rm -rf "$_BA_DIR"
}

# ---------------------------------------------------------------------------
# Start / restart the worker
# ---------------------------------------------------------------------------
_ba_start_worker() {
  _ba_worker &
  _BA_WPID=$!
  disown "$_BA_WPID" 2>/dev/null || true
}

# ---------------------------------------------------------------------------
# Shell-side helpers
# ---------------------------------------------------------------------------

# Send the current line + cursor to the worker.
_ba_request() {
  (( _BA_ENABLED )) || return 0
  local line="$READLINE_LINE" point="$READLINE_POINT"

  # Skip very large buffers if configured.
  if [[ -n "$BASH_AUTOSUGGEST_BUFFER_MAX_SIZE" ]] && \
     (( ${#line} > BASH_AUTOSUGGEST_BUFFER_MAX_SIZE )); then
    return 0
  fi

  # If the worker died, restart it and drop this request.
  if ! kill -0 "$_BA_WPID" 2>/dev/null; then
    _ba_start_worker
    return 0
  fi

  (( _BA_GEN++ ))
  printf '%s\t%s\t%s\n' "$_BA_GEN" "$point" "$line" >&9
}

# Insert a character at the cursor, then request a suggestion.
_ba_insert() {
  local char="$1"
  local line="$READLINE_LINE" point="$READLINE_POINT"
  READLINE_LINE="${line:0:point}${char}${line:point}"
  READLINE_POINT=$(( point + 1 ))
  _ba_request
}

# Delete the character before the cursor.
_ba_backward_delete() {
  local line="$READLINE_LINE" point="$READLINE_POINT"
  (( point > 0 )) || return 0
  READLINE_LINE="${line:0:point-1}${line:point}"
  READLINE_POINT=$(( point - 1 ))
  _ba_request
}

# Delete the word before the cursor (Ctrl+W).
_ba_backward_kill_word() {
  local line="$READLINE_LINE" point="$READLINE_POINT"
  (( point > 0 )) || return 0
  local before="${line:0:point}"
  before="${before%"${before##*[![:space:]]}"}"
  before="${before%"${before##*[! ]}"}"
  READLINE_LINE="$before${line:point}"
  READLINE_POINT=${#before}
  _ba_request
}

# Delete from the start of the line up to the cursor (Ctrl+U).
_ba_backward_kill_line() {
  local line="$READLINE_LINE" point="$READLINE_POINT"
  READLINE_LINE="${line:point}"
  READLINE_POINT=0
  _ba_request
}

# Accept the current suggestion (Right arrow / End), else fall back to
# the key's default behavior (forward-char / end-of-line).
_ba_accept() {
  local mode="$1"
  local line="$READLINE_LINE" point="$READLINE_POINT"
  local suggestion=""

  if (( _BA_ENABLED )) && (( point == ${#line} )) && [[ -r "$_BA_STATE" ]]; then
    suggestion="$(< "$_BA_STATE")"
  fi

  if [[ -n "$suggestion" && "$suggestion" == "$line"* && \
        ${#suggestion} -gt ${#line} ]]; then
    printf '\e[K' > /dev/tty 2>/dev/null
    READLINE_LINE="$suggestion"
    READLINE_POINT=${#suggestion}
    rm -f "$_BA_STATE"
    return 0
  fi

  # No suggestion: emulate the underlying readline action.
  if [[ "$mode" == end ]]; then
    READLINE_POINT=${#line}
  elif (( point < ${#line} )); then
    local c1="${line:point:1}" c2="${line:point+1:1}"
    READLINE_LINE="${line:0:point}${c2}${c1}${line:point+2}"
    READLINE_POINT=$(( point + 1 ))
  fi
}

_ba_accept_forward() { _ba_accept forward; }
_ba_accept_end()     { _ba_accept end; }

# Accept the suggestion one word at a time (default key: M-f). When there
# is no suggestion this falls back to emulating forward-word, so the key
# keeps its usual meaning.
_ba_accept_word() {
  local line="$READLINE_LINE" point="$READLINE_POINT"
  local suggestion=""

  # Partial-accept only when enabled, at end of line, and a suggestion exists.
  if (( _BA_ENABLED )) && (( point == ${#line} )) && [[ -r "$_BA_STATE" ]]; then
    suggestion="$(< "$_BA_STATE")"
  fi

  if [[ -n "$suggestion" && "$suggestion" == "$line"* && \
        ${#suggestion} -gt ${#line} ]]; then
    local suffix="${suggestion:${#line}}"
    local word=""
    # Leading whitespace + the next non-whitespace run (one "word").
    if [[ "$suffix" =~ ^([[:space:]]*[^[:space:]]+) ]]; then
      word="${BASH_REMATCH[1]}"
    else
      word="$suffix"   # only whitespace remains: consume it
    fi
    READLINE_LINE="$line$word"
    READLINE_POINT=${#READLINE_LINE}
    _ba_request        # worker redraws the (now shorter) ghost
    return 0
  fi

  # No suggestion: emulate forward-word (skip whitespace, then the word).
  local len=${#line} p="$point" ch
  while (( p < len )); do
    ch="${line:p:1}"
    [[ "$ch" == [[:space:]] ]] || break
    p=$(( p + 1 ))
  done
  while (( p < len )); do
    ch="${line:p:1}"
    [[ "$ch" == [[:space:]] ]] && break
    p=$(( p + 1 ))
  done
  READLINE_POINT="$p"
}

# ---------------------------------------------------------------------------
# Key bindings
# ---------------------------------------------------------------------------
_ba_bind_keys() {
  local code char funcname

  # Printable ASCII 32..126 -> self-insert + suggest.
  for (( code=32; code<=126; code++ )); do
    char="$(printf "\\$(printf '%03o' "$code")")"
    funcname="_ba_k${code}"
    eval "${funcname}() { _ba_insert $(printf '%q' "$char"); }"
    case "$code" in
      34) bind -x '"\\"": _ba_k34' ;;   # "
      39) bind -x "\"'\": _ba_k39" ;;   # '
      92) bind -x '"\\\\": _ba_k92' ;;  # backslash
      *)  bind -x "\"${char}\": ${funcname}" ;;
    esac
  done

  # Backspace (both common encodings).
  bind -x '"\C-?": _ba_backward_delete'
  bind -x '"\C-h": _ba_backward_delete'
  # Kill word / kill line.
  bind -x '"\C-w": _ba_backward_kill_word'
  bind -x '"\C-u": _ba_backward_kill_line'
  # Accept: Right arrow (normal + application mode) and End.
  bind -x '"\e[C":   _ba_accept_forward'
  bind -x '"\eOC":   _ba_accept_forward'
  bind -x '"\e[F":   _ba_accept_end'
  bind -x '"\eOF":   _ba_accept_end'
  bind -x '"\e[4~":  _ba_accept_end'
  # Accept one word at a time (default M-f; configurable).
  bind -x "\"${BASH_AUTOSUGGEST_WORD_ACCEPT}\": _ba_accept_word"
}

# ---------------------------------------------------------------------------
# PROMPT_COMMAND: record each executed command for in-session suggestions
# ---------------------------------------------------------------------------
# Append the command that was just executed to the session history so the
# worker can suggest it within this session (bash only flushes HISTFILE on
# exit, which would be too late).
_ba_prompt_hook() {
  local num rest
  if { read -r num rest; } < <(HISTTIMEFORMAT='' history 1 2>/dev/null); then
    if [[ -n "$num" && "$num" =~ ^[0-9]+$ && -n "$rest" ]]; then
      printf '%s\n' "$rest" >> "$_BA_SESS"
    fi
  fi
}

# Chain onto any pre-existing PROMPT_COMMAND by prepending our hook, so the
# user's prompt logic still runs.
_BA_ORIG_PROMPT_COMMAND="${PROMPT_COMMAND:-}"
if [[ -z "$_BA_ORIG_PROMPT_COMMAND" ]]; then
  PROMPT_COMMAND="_ba_prompt_hook"
else
  PROMPT_COMMAND="_ba_prompt_hook;${_BA_ORIG_PROMPT_COMMAND}"
fi

# ---------------------------------------------------------------------------
# Enable / disable
#
# These are lightweight toggles: they stop/start offering suggestions but
# leave the key bindings and worker in place. The editing handlers keep
# working while disabled (they just skip the suggestion request), so your
# line editing never changes behavior — only the ghost text comes and go.
# ---------------------------------------------------------------------------
bash_autosuggest_disable() {
  _BA_ENABLED=0
  printf '\e[K' > /dev/tty 2>/dev/null
  rm -f "$_BA_STATE" 2>/dev/null || true
  printf 'bash-autosuggest: disabled\n'
}

bash_autosuggest_enable() {
  if (( _BA_ENABLED )); then
    printf 'bash-autosuggest: already enabled\n'
    return 0
  fi
  _BA_ENABLED=1
  printf 'bash-autosuggest: enabled\n'
}

# ---------------------------------------------------------------------------
# Boot
# ---------------------------------------------------------------------------
_ba_bind_keys
_ba_start_worker