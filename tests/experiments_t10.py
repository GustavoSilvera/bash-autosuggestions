#!/usr/bin/env python3
"""T10: Full lifecycle — type prefix (ghost appears), Enter, then type
next command. Observes whether the stale ghost is reachable/cleared and
how the worker should manage state across command boundaries."""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from pty_harness import PtyBash, run_experiment


RC = r"""
PS1='$ '
# Pretend a ghost was drawn after "echo"
_g() {
  READLINE_LINE="${READLINE_LINE}g"
  READLINE_POINT=${#READLINE_LINE}
  printf '\e[38;5;244mGHOST\e[0m\e[5D' > /dev/tty
}
bind -x '"g": _g'
# PROMPT_COMMAND: record that a cycle happened, with byte position info
PROMPT_COMMAND='printf "PC\n" '
"""


def t_stale_ghost_across_enter():
    with PtyBash(RC) as sh:
        sh.wait_for_prompt()
        sh.send("echo")
        time.sleep(0.2)
        sh.drain(0.3)
        sh.send("g")  # draws GHOST
        time.sleep(0.3)
        sh.drain(0.4)
        print("--- after typing 'g' (ghost drawn) ---")
        sh.send_key("enter")
        time.sleep(0.4)
        out = sh.drain(0.6)
        print("--- after Enter ---")
        print(out.decode("utf-8", "replace"))
        # Now type a new command on the new prompt
        sh.send("ls")
        time.sleep(0.3)
        out2 = sh.drain(0.5)
        print("--- after typing 'ls' on new prompt ---")
        print(out2.decode("utf-8", "replace"))


def t_readline_vars_persist():
    """Do READLINE_LINE/POINT survive between bind -x calls? Check that
    a second keystroke sees the first keystroke's changes."""
    rc = r"""
PS1='$ '
BA_LOG=/tmp/ba-t10b.log
rm -f $BA_LOG
_k() {
  printf 'seen_line=[%s] seen_point=[%s]\n' "$READLINE_LINE" "$READLINE_POINT" >> $BA_LOG
  READLINE_LINE="${READLINE_LINE}x"
  READLINE_POINT=$((READLINE_POINT+1))
}
bind -x '"a": _k'
bind -x '"b": _k'
"""
    log = "/tmp/ba-t10b.log"
    if os.path.exists(log):
        os.remove(log)
    with PtyBash(rc) as sh:
        sh.wait_for_prompt()
        sh.send("a")
        time.sleep(0.15)
        sh.drain(0.2)
        sh.send("b")
        time.sleep(0.15)
        sh.drain(0.2)
        sh.send("b")
        time.sleep(0.15)
        sh.drain(0.2)
        print("log (should show accumulating line):")
        print(sh.read_file(log).decode())


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    exps = {
        "stale": t_stale_ghost_across_enter,
        "persist": t_readline_vars_persist,
    }
    if which == "all":
        for n, f in exps.items():
            run_experiment(n, f)
    else:
        run_experiment(which, exps[which])