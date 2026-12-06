#!/usr/bin/env python3
"""Verify the script degrades gracefully on bash 3.2 (user's default)."""
import os, sys, time, tempfile
sys.path.insert(0, os.path.dirname(__file__))
import pty_harness
from pty_harness import PtyBash

SCRIPT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bash-autosuggest.bash"))

def t():
    d = tempfile.mkdtemp()
    rc = "PS1='$ '\nsource '" + SCRIPT + "'\necho AFTER_SOURCE\n"
    # Force bash 3.2
    with PtyBash(rc, bash="/bin/bash") as sh:
        out = sh.wait_for_prompt()
        text = out.decode("utf-8", "replace")
        print("bash 3.2 startup output:")
        print(text)
        print("---")
        if "AFTER_SOURCE" in text:
            print("RESULT: script returned gracefully; shell continued")
        if "4.0 or newer" in text or "required" in text:
            print("RESULT: friendly version error shown")

t()