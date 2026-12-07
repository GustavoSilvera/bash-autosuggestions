#!/usr/bin/env python3
"""Functional integration tests for bash-autosuggest.

Drives a real interactive bash in a pty, sources the script, types
prefixes, and checks that ghost text appears and is accepted.
"""

import os
import sys
import time
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from pty_harness import PtyBash, run_experiment

SCRIPT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bash-autosuggest.bash"))


def make_env(tmpdir):
    histfile = os.path.join(tmpdir, "history")
    with open(histfile, "w") as f:
        f.write("git status\n")
        f.write("git commit -m hello\n")
        f.write("ls -la\n")
        f.write("echo world\n")
    return histfile


def base_rc(tmpdir, histfile):
    return f"""
PS1='$ '
HISTFILE='{histfile}'
HISTSIZE=1000
HISTFILESIZE=2000
source '{SCRIPT}'
"""


def t_ghost_appears():
    """Type 'git ' slowly and expect a ghost suggestion to be drawn."""
    with tempfile.TemporaryDirectory() as d:
        hf = make_env(d)
        with PtyBash(base_rc(d, hf)) as sh:
            sh.wait_for_prompt()
            # Type slowly (one char at a time with pauses) so the worker
            # keeps up — this is the normal-usage case.
            for ch in "git ":
                sh.send(ch)
                time.sleep(0.12)
            time.sleep(0.3)  # allow worker to compute + draw
            out = sh.drain(0.6)
            text = out.decode("utf-8", "replace")
            print("output after 'git ':", repr(text))
            # Newest history match for 'git ' is 'git commit -m hello'
            has_ghost = "commit -m hello" in text
            print("ghost present:", has_ghost)


def t_ghost_fast_typing():
    """Type 'git ' all at once; observe lag/artifacts (known issue)."""
    with tempfile.TemporaryDirectory() as d:
        hf = make_env(d)
        with PtyBash(base_rc(d, hf)) as sh:
            sh.wait_for_prompt()
            sh.send("git ")  # all at once
            time.sleep(0.5)
            out = sh.drain(0.6)
            text = out.decode("utf-8", "replace")
            # Count how many ghost draws happened (should be 1 after drain)
            n_ghosts = text.count("38;5;244m")
            print("fast typing: ghost draw count =", n_ghosts, "(want 1)")


def t_accept_with_right():
    """Type 'git ', press Right, expect the line to become 'git status'."""
    with tempfile.TemporaryDirectory() as d:
        hf = make_env(d)
        with PtyBash(base_rc(d, hf)) as sh:
            sh.wait_for_prompt()
            sh.send("git ")
            time.sleep(0.4)
            sh.drain(0.4)
            sh.send_key("right")  # accept
            time.sleep(0.3)
            out = sh.drain(0.5)
            text = out.decode("utf-8", "replace")
            print("output after Right:", repr(text))
            # After accepting, the line should read 'git commit -m hello'
            # (the newest history match for the 'git ' prefix)
            print("line contains accepted suggestion:",
                  "git commit -m hello" in text)


def t_backspace_clears():
    """Type 'git ', backspace to 'git', expect suggestion updates."""
    with tempfile.TemporaryDirectory() as d:
        hf = make_env(d)
        with PtyBash(base_rc(d, hf)) as sh:
            sh.wait_for_prompt()
            sh.send("git ")
            time.sleep(0.4)
            sh.drain(0.4)
            # Send BS (0x08), which our \C-h handler binds. (DEL/0x7f cannot
            # be rebound in readline — see README "Limitations".) This
            # removes the trailing space, leaving 'git'.
            sh.send(b"\x08")
            time.sleep(0.4)
            out = sh.drain(0.6)
            text = out.decode("utf-8", "replace")
            print("output after backspace:", repr(text))
            # History (newest-first): echo, ls, 'git commit -m hello',
            # 'git status'. For 'git' the newest match is 'git commit -m
            # hello', so the ghost should be ' commit...'.
            print("ghost refreshed for 'git':", "commit" in text)


def t_no_suggestion_for_unknown():
    """Type something with no history match; expect no ghost."""
    with tempfile.TemporaryDirectory() as d:
        hf = make_env(d)
        with PtyBash(base_rc(d, hf)) as sh:
            sh.wait_for_prompt()
            sh.send("zzzqqq")
            time.sleep(0.4)
            out = sh.drain(0.6)
            text = out.decode("utf-8", "replace")
            print("output for 'zzzqqq':", repr(text))
            print("no ghost (expected):", "status" not in text and "commit" not in text)


def t_min_length():
    """With MIN_LENGTH=3, a 1-2 char prefix should not suggest."""
    with tempfile.TemporaryDirectory() as d:
        hf = make_env(d)
        rc = base_rc(d, hf) + "\nBASH_AUTOSUGGEST_MIN_LENGTH=3\n"
        # set config before source
        rc = f"""
PS1='$ '
HISTFILE='{hf}'
BASH_AUTOSUGGEST_MIN_LENGTH=3
source '{SCRIPT}'
"""
        with PtyBash(rc) as sh:
            sh.wait_for_prompt()
            sh.send("gi")  # only 2 chars
            time.sleep(0.4)
            out = sh.drain(0.6)
            text = out.decode("utf-8", "replace")
            print("output for 'gi' (min=3):", repr(text))
            print("no ghost for 2-char prefix:", "status" not in text)


def t_history_ignore():
    """HISTORY_IGNORE='git *' should suppress git suggestions."""
    with tempfile.TemporaryDirectory() as d:
        hf = make_env(d)
        rc = f"""
PS1='$ '
HISTFILE='{hf}'
BASH_AUTOSUGGEST_HISTORY_IGNORE='git *'
source '{SCRIPT}'
"""
        with PtyBash(rc) as sh:
            sh.wait_for_prompt()
            sh.send("git ")
            time.sleep(0.4)
            out = sh.drain(0.6)
            text = out.decode("utf-8", "replace")
            print("output for 'git ' with ignore:", repr(text))
            print("ghost suppressed:", "status" not in text and "commit" not in text)


def t_toggle():
    """disable suppresses ghosts; enable brings them back; editing still
    works while disabled. The ghost is detected by its color escape."""
    GHOST = "38;5;244"  # the default highlight SGR

    def type_slowly(sh, s):
        for ch in s:
            sh.send(ch)
            time.sleep(0.1)

    with tempfile.TemporaryDirectory() as d:
        hf = make_env(d)
        with PtyBash(base_rc(d, hf)) as sh:
            sh.wait_for_prompt()
            # Enabled: typing 'git ' shows a ghost
            type_slowly(sh, "git ")
            time.sleep(0.3)
            on_has = GHOST in sh.drain(0.4).decode("utf-8", "replace")
            # Clear the line so the next command starts fresh
            sh.send_key("ctrl-u")
            time.sleep(0.2)
            sh.drain(0.3)
            # Disable
            sh.send("bash_autosuggest_disable\n")
            time.sleep(0.3)
            sh.drain(0.3)
            # Type 'ls' while disabled: editing happens, no ghost
            sh.send("ls")
            time.sleep(0.3)
            off_text = sh.drain(0.4).decode("utf-8", "replace")
            off_has_ghost = GHOST in off_text
            editing_ok = "ls" in off_text
            # Clear the line
            sh.send_key("ctrl-u")
            time.sleep(0.2)
            sh.drain(0.3)
            # Re-enable
            sh.send("bash_autosuggest_enable\n")
            time.sleep(0.3)
            sh.drain(0.3)
            # Type 'git ' again: ghost returns
            type_slowly(sh, "git ")
            time.sleep(0.4)
            re_has = GHOST in sh.drain(0.5).decode("utf-8", "replace")
            print("toggle: ghost when enabled:      ", on_has)
            print("toggle: no ghost when disabled:  ", not off_has_ghost)
            print("toggle: editing works disabled:  ", editing_ok)
            print("toggle: ghost after re-enable:   ", re_has)


def t_session_history():
    """A command run this session becomes suggestible right away (via the
    PROMPT_COMMAND session-history hook), even with an empty HISTFILE.
    This also exercises the stat-based history-reload path."""
    with tempfile.TemporaryDirectory() as d:
        hf = os.path.join(d, "history")
        open(hf, "w").close()  # start with an EMPTY history file
        with PtyBash(base_rc(d, hf)) as sh:
            sh.wait_for_prompt()
            # Run a unique command so it lands in session history
            sh.send("echo uniquetoken123\n")
            time.sleep(0.5)
            sh.drain(0.4)
            sh.send_key("ctrl-u")   # clear the line
            time.sleep(0.2)
            sh.drain(0.2)
            # Type its prefix; it should be suggested from session history
            sh.send("echo uni")
            time.sleep(0.5)
            text = sh.drain(0.5).decode("utf-8", "replace")
            # The ghost is the SUFFIX beyond what was typed:
            # 'echo uniquetoken123' minus 'echo uni' == 'uetoken123'
            print("session history: suggests command run this session:",
                  "uetoken123" in text)


def _word_accept_case(hf, n_words):
    """Type 'echo', press M-f n_words times, Enter; return the output."""
    with PtyBash(base_rc(os.path.dirname(hf), hf)) as sh:
        sh.wait_for_prompt()
        for ch in "echo":
            sh.send(ch)
            time.sleep(0.1)
        time.sleep(0.3)
        sh.drain(0.4)
        for _ in range(n_words):
            sh.send_key("alt-f")
            time.sleep(0.4)
            sh.drain(0.4)
        sh.send_key("enter")
        time.sleep(0.4)
        return sh.drain(0.5).decode("utf-8", "replace")


def t_word_accept():
    """M-f accepts the suggestion one word at a time."""
    with tempfile.TemporaryDirectory() as d:
        hf = os.path.join(d, "history")
        with open(hf, "w") as f:
            f.write("echo hello world\n")
        # One M-f accepts exactly one word -> runs 'echo hello'
        out1 = _word_accept_case(hf, 1)
        one_word = ("hello" in out1) and ("hello world" not in out1)
        # Two M-f's build the whole command -> runs 'echo hello world'
        out2 = _word_accept_case(hf, 2)
        two_words = "hello world" in out2
        print("word accept: one M-f accepts one word: ", one_word)
        print("word accept: two M-f's build full cmd:  ", two_words)


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    exps = {
        "ghost": t_ghost_appears,
        "ghost_fast_typing": t_ghost_fast_typing,
        "accept": t_accept_with_right,
        "backspace": t_backspace_clears,
        "unknown": t_no_suggestion_for_unknown,
        "minlen": t_min_length,
        "ignore": t_history_ignore,
        "toggle": t_toggle,
        "session": t_session_history,
        "word_accept": t_word_accept,
    }
    if which == "all":
        fails = 0
        for n, f in exps.items():
            run_experiment(n, f)
    else:
        run_experiment(which, exps[which])