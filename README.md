# bash-autosuggest

Fish/Zsh-style **autosuggestions for GNU Bash**. As you type, a muted
"ghost" suggestion appears after your cursor, based on your command
history. Accept it with <kbd>→</kbd> or <kbd>End</kbd>.

```text
$ git sta┊tus                 # ← "tus" is the ghost (your history has "git status")
```

It is a from-scratch re-imagining of [zsh-autosuggestions][zsh-autosugg]
and [fish][fish]'s autosuggestion feature for bash's readline.

[zsh-autosugg]: https://github.com/zsh-users/zsh-autosuggestions
[fish]: https://fishshell.com

## Requirements

- **GNU Bash 4.0 or newer.**
  - **Linux:** nearly every distribution already ships bash 4/5 as the
    default shell, so there is nothing extra to do — check with
    `bash --version`.
  - **macOS:** Apple ships bash 3.2, which lacks the `bind -x` /
    `READLINE_LINE` hooks this relies on and **will not work with it**.
    Install a modern bash first:

    ```sh
    brew install bash
    ```

    Then run the newer shell (e.g. `/opt/homebrew/bin/bash`, or add it to
    `/etc/shells` and `chsh -s /opt/homebrew/bin/bash`).
- An **interactive** shell.
- A readable `$HISTFILE` (suggestions come from your history).

The script is portable across Linux and macOS (it detects GNU vs. BSD
`stat`, and uses only POSIX/bash-4+ facilities otherwise).

## Installation

1. Copy `bash-autosuggest.bash` somewhere permanent, e.g.
   `~/.local/share/bash-autosuggest/bash-autosuggest.bash`.
2. Add this to your `~/.bashrc` (after any prompt/theme setup):

   ```sh
   source ~/.local/share/bash-autosuggest/bash-autosuggest.bash
   ```

3. Restart your shell (or `source ~/.bashrc`).

Or run the bundled helper, which does step 2 for you (idempotently):

```sh
./install.sh
```

## Usage

Just type. The ghost suggestion updates as you type and is drawn in a
muted gray after the cursor.

| Key | Action |
|-----|--------|
| <kbd>→</kbd> (Right) | Accept the whole suggestion (when at end of line) |
| <kbd>End</kbd> | Accept the whole suggestion (when at end of line) |
| <kbd>M-f</kbd> | Accept the suggestion **one word at a time** |
| <kbd>Backspace</kbd>, <kbd>Ctrl</kbd>+<kbd>W</kbd>, <kbd>Ctrl</kbd>+<kbd>U</kbd> | Edit; suggestion refreshes |
| <kbd>Enter</kbd> | Runs your line as-is (see [Limitations](#limitations)) |

If there is no suggestion, <kbd>→</kbd> and <kbd>End</kbd> behave exactly
like plain readline (`forward-char` / `end-of-line`).

You can also toggle it from inside a session:

```sh
bash_autosuggest_disable
bash_autosuggest_enable
```

## Configuration

Set these **before** sourcing the script:

| Variable | Default | Meaning |
|----------|---------|---------|
| `BASH_AUTOSUGGEST_HIGHLIGHT` | `38;5;244` | ANSI SGR style for the ghost. Use `8` for 8-color terminals, or any [SGR][sgr] sequence. |
| `BASH_AUTOSUGGEST_MIN_LENGTH` | `1` | Minimum characters typed before a suggestion is offered. |
| `BASH_AUTOSUGGEST_HISTORY_IGNORE` | *(empty)* | Glob pattern; matching history entries are never suggested (e.g. `"cd *"`). |
| `BASH_AUTOSUGGEST_BUFFER_MAX_SIZE` | *(unset)* | If set, disable suggestions once the line exceeds this many characters. |
| `BASH_AUTOSUGGEST_WORD_ACCEPT` | `\ef` (M-f) | Readline key spec that accepts the suggestion one word at a time. |

> **Why not Tab for word-accept?** In bash, <kbd>Tab</kbd> is completion,
> and a `bind -x` handler can't cleanly fall through to completion when
> there's no suggestion — so binding Tab would break completion. This
> project hooks the word-accept action to <kbd>M-f</kbd> instead, which is
> exactly how zsh-autosuggestions does it (it wraps the `forward-word`
> widget). With no suggestion present, <kbd>M-f</kbd> keeps its normal
> forward-word behavior.

[sgr]: https://en.wikipedia.org/wiki/ANSI_escape_code#SGR_(Select_Graphic_Rendition)_parameters

Example:

```sh
BASH_AUTOSUGGEST_HIGHLIGHT=8
BASH_AUTOSUGGEST_HISTORY_IGNORE='cd *'
source ~/.local/share/bash-autosuggest/bash-autosuggest.bash
```

## How it works

Bash's readline (unlike zsh's ZLE) has no widget system, so this tool
combines a few readline primitives:

- Every editing key is bound with `bind -x` to a small handler that
  updates `READLINE_LINE` / `READLINE_POINT` and forwards the current
  line to a background **worker** over a FIFO.
- The worker keeps an in-memory index of your history, finds the most
  recent entry that extends what you've typed, and paints the ghost
  text directly to `/dev/tty` with ANSI colors — then parks the cursor
  back at end-of-line so readline's next edit lands correctly.
- The worker is asynchronous, so keystrokes never wait on history
  lookup; if several keys arrive at once it skips to the newest.

## Limitations

These are inherent to bash's line editor, not bugs to be papered over:

- **Enter is deliberately not intercepted.** Bash provides no hook that
  fires on Enter *without* consuming the key. The only way to clean the
  ghost on Enter is to hijack the key and re-run the command via a
  signal — which my testing showed breaks `cd`, `$?`, traps, background
  jobs, and history. So instead: **if you press Enter while a ghost is
  visible, the ghost stays on that (now-committed) prompt line** until
  it scrolls out of view. Your command always runs exactly as it would
  without this script.
- **Backspace on some terminals.** Readline's `bind -p` *prints* the
  DEL key (0x7f) using the notation `\C-?`, but feeding that notation
  back to `bind -x` does not produce a working binding for 0x7f, so the
  common macOS Backspace byte can't be intercepted. Backspace therefore
  refreshes the ghost when your terminal sends 0x08; on terminals that
  send 0x7f the ghost may lag one keystroke behind a Backspace (it
  refreshes on your next keypress). Acceptance is unaffected.
- **Requires bash ≥ 4.0** (see Requirements).

## Testing

The `tests/` directory drives a real interactive bash inside a pseudoterminal:

```sh
cd tests
python3 test_functional.py        # end-to-end: ghost appears, accept works
python3 test_bash32.py            # graceful degradation on bash 3.2
python3 experiments.py            # the readline behaviors this design relies on
```

`TEST_BASH=/path/to/bash python3 test_functional.py` runs the suite
against a specific bash.

## License

MIT — see [LICENSE](LICENSE).