#!/usr/bin/env python3
"""T8b: rigorous test of the SIGINT-replay Enter mechanism.

Tests: INT trap interference, cd, $?, exit status, history, and
whether the screen ends up clean.
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from pty_harness import PtyBash, run_experiment


def make_rc(marker_dir):
    return r"""
PS1='$ '
_pend() {
  local line="$READLINE_LINE"
  printf '\e[K' > /dev/tty
  history -s -- "$line"
  printf '%s\n' "$line" > """ + marker_dir + r"""/pend
  kill -INT $$
}
bind -x '"\C-m": _pend'
PROMPT_COMMAND='
if [[ -s """ + marker_dir + r"""/pend ]]; then
  _cmd=$(<""" + marker_dir + r"""/pend)
  rm -f """ + marker_dir + r"""/pend
  eval "$_cmd"
fi'
"""


def t_int_trap():
    """Does a user INT trap fire on every Enter (bad)?"""
    import tempfile
    d = tempfile.mkdtemp()
    rc = make_rc(d) + "\ntrap 'echo INT_TRAP_FIRED' INT\n"
    with PtyBash(rc) as sh:
        sh.wait_for_prompt()
        sh.send("echo one")
        time.sleep(0.2)
        sh.drain(0.3)
        sh.send_key("enter")
        time.sleep(0.5)
        out = sh.drain(0.8)
        text = out.decode("utf-8", "replace")
        print("output:", repr(text))
        print("INT trap fired:", "INT_TRAP_FIRED" in text)


def t_cd_and_status():
    """Does cd work? Does $? propagate?"""
    import tempfile
    d = tempfile.mkdtemp()
    rc = make_rc(d)
    with PtyBash(rc, cwd="/tmp") as sh:
        sh.wait_for_prompt()
        # cd to /
        sh.send("cd /")
        time.sleep(0.2)
        sh.drain(0.3)
        sh.send_key("enter")
        time.sleep(0.4)
        sh.drain(0.5)
        # Check pwd
        sh.send("pwd")
        time.sleep(0.2)
        out = sh.drain(0.5)
        print("pwd output:", out.decode("utf-8", "replace"))
        # Exit status of a failing command
        sh.send("false")
        time.sleep(0.2)
        sh.drain(0.3)
        sh.send_key("enter")
        time.sleep(0.4)
        sh.drain(0.5)
        sh.send("echo status=$?")
        time.sleep(0.2)
        out = sh.drain(0.5)
        print("status output:", out.decode("utf-8", "replace"))


def t_history():
    """Is the command added to history exactly once?"""
    import tempfile
    d = tempfile.mkdtemp()
    rc = make_rc(d)
    with PtyBash(rc) as sh:
        sh.wait_for_prompt()
        sh.send("echo aaa")
        time.sleep(0.2)
        sh.drain(0.3)
        sh.send_key("enter")
        time.sleep(0.5)
        sh.drain(0.5)
        sh.send("history")
        time.sleep(0.3)
        out = sh.drain(0.6)
        text = out.decode("utf-8", "replace")
        print("history output:")
        print(text)
        # Count occurrences of "echo aaa"
        count = text.count("echo aaa")
        print("'echo aaa' count in history:", count)


def t_background_job():
    """Does a background job work?"""
    import tempfile
    d = tempfile.mkdtemp()
    rc = make_rc(d)
    with PtyBash(rc) as sh:
        sh.wait_for_prompt()
        sh.send("sleep 0.1 &")
        time.sleep(0.2)
        sh.drain(0.3)
        sh.send_key("enter")
        time.sleep(0.6)
        out = sh.drain(0.8)
        text = out.decode("utf-8", "replace")
        print("bg job output:", repr(text))
        print("has job notification:", "[1]" in text)


def t_screen_clean():
    """After the mechanism, is there excessive screen churn?"""
    import tempfile
    d = tempfile.mkdtemp()
    rc = make_rc(d)
    with PtyBash(rc) as sh:
        sh.wait_for_prompt()
        sh.drain(0.3)
        sh.send("echo clean")
        time.sleep(0.2)
        before = sh.drain(0.3)
        sh.send_key("enter")
        time.sleep(0.5)
        out = sh.drain(0.8)
        print("bytes around enter:", out)
        # Count escape sequences
        print("EL count:", out.count(b"\x1b[K"))
        print("CR count:", out.count(b"\r"))


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    exps = {
        "int_trap": t_int_trap,
        "cd_status": t_cd_and_status,
        "history": t_history,
        "bg_job": t_background_job,
        "screen": t_screen_clean,
    }
    if which == "all":
        for n, f in exps.items():
            run_experiment(n, f)
    else:
        run_experiment(which, exps[which])