#!/usr/bin/env python3
"""Empirical experiments to answer bash readline design questions."""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from pty_harness import PtyBash, run_experiment


def t1_enter_prompt_command_order():
    """T1: What is the byte order around Enter?

    Questions:
    - Is a newline emitted before PROMPT_COMMAND runs?
    - Where is the cursor (relative to the old input line) when
      PROMPT_COMMAND runs?
    """
    rc = r"""
PS1='$ '
PROMPT_COMMAND='printf "<<<PC>>>"'
"""
    with PtyBash(rc) as sh:
        sh.wait_for_prompt()
        sh.send("echo hi")
        time.sleep(0.2)
        sh.drain(0.3)
        sh.send_key("enter")
        time.sleep(0.3)
        out = sh.drain(0.5)
        print("raw bytes after Enter:", out)
        # Analyze order of: newline(s), <<<PC>>>, command output "hi"
        text = out.decode("utf-8", "replace")
        print("decoded:", repr(text))


def t2_prompt_command_erase_safety():
    """T2: If PROMPT_COMMAND runs with cursor at end of old line,
    can it erase a trailing ghost safely? Simulate: draw 'GHOST' after
    the line via a key handler, press enter, and see what a
    PROMPT_COMMAND \\e[K does to the stream."""
    rc = r"""
PS1='$ '
# When 'g' is typed, insert it and draw a ghost after the line.
_g() {
  READLINE_LINE="${READLINE_LINE}g"
  READLINE_POINT=${#READLINE_LINE}
  printf '\e[38;5;244mGHOST\e[0m\e[5D' > /dev/tty
}
bind -x '"g": _g'
PROMPT_COMMAND='printf "<<<PC>>>\e[K"'
"""
    with PtyBash(rc) as sh:
        sh.wait_for_prompt()
        sh.send("echo")
        time.sleep(0.2)
        sh.drain(0.3)
        sh.send("g")  # draws GHOST ghost
        time.sleep(0.3)
        out1 = sh.drain(0.5)
        print("after 'g':", out1)
        sh.send_key("enter")
        time.sleep(0.3)
        out2 = sh.drain(0.5)
        print("after enter:", out2)


def t3_readline_point_units():
    """T3: Is READLINE_POINT in bytes or characters? Test with UTF-8."""
    rc = r"""
PS1='$ '
_log() {
  printf 'line_len_chars=%s point=%s line=%q\n' "${#READLINE_LINE}" "$READLINE_POINT" "$READLINE_LINE" >> "$BA_LOG"
}
_a() { READLINE_LINE="${READLINE_LINE}a"; READLINE_POINT=$((READLINE_POINT+1)); _log; }
bind -x '"a": _a'
BA_LOG=/tmp/ba-t3.log
rm -f $BA_LOG
"""
    log = "/tmp/ba-t3.log"
    if os.path.exists(log):
        os.remove(log)
    with PtyBash(rc) as sh:
        sh.wait_for_prompt()
        # Type a multibyte char (é = 2 bytes, 1 char) then 'a'
        sh.send("\u00e9")
        time.sleep(0.2)
        sh.drain(0.3)
        sh.send("a")
        time.sleep(0.2)
        sh.drain(0.3)
        sh.send("b")
        time.sleep(0.2)
        sh.drain(0.3)
        content = sh.read_file(log).decode()
        print("log:")
        print(content)
        print("locale check: LC_ALL should be en_US.UTF-8")


def t4_job_notification():
    """T4: Does starting a background job at source time print [1] pid?"""
    rc = r"""
PS1='$ '
( sleep 0.05 ) & disown
echo "STARTUP_DONE"
"""
    with PtyBash(rc) as sh:
        out = sh.wait_for_prompt(timeout=3)
        text = out.decode("utf-8", "replace")
        print("startup output:", repr(text))
        has_job_msg = "[1]" in text
        print("job notification present:", has_job_msg)


def t5_handler_draw_order():
    """T5: bind -x handler writes to /dev/tty BEFORE readline redraws?
    Draw a ghost inside the handler and check stream order vs the
    character echo."""
    rc = r"""
PS1='$ '
_g() {
  READLINE_LINE="${READLINE_LINE}g"
  READLINE_POINT=${#READLINE_LINE}
  printf 'G' > /dev/tty
  printf '\e[38;5;244mGHOST\e[0m\e[5D' > /dev/tty
}
bind -x '"g": _g'
"""
    with PtyBash(rc) as sh:
        sh.wait_for_prompt()
        sh.send("g")
        time.sleep(0.3)
        out = sh.drain(0.5)
        print("raw:", out)
        print("decoded:", out.decode("utf-8", "replace"))


def t6_fractional_read_timeout():
    """T6: Does `read -t 0.05` work (fractional timeout)?"""
    rc = r"""
PS1='$ '
mkfifo /tmp/ba-t6.fifo 2>/dev/null
exec 9<>/tmp/ba-t6.fifo
start=$SECONDS
read -t 0.05 -u 9
status=$?
elapsed=$((SECONDS - start))
printf 'read_status=%s elapsed_sec=%s\n' "$status" "$elapsed" > /tmp/ba-t6.log
rm -f /tmp/ba-t6.fifo
"""
    log = "/tmp/ba-t6.log"
    if os.path.exists(log):
        os.remove(log)
    with PtyBash(rc) as sh:
        sh.wait_for_prompt(timeout=5)
        time.sleep(0.3)
        if os.path.exists(log):
            print(sh.read_file(log).decode())
        else:
            print("NO LOG - read -t may have failed")


def t6b_millisecond_read():
    """T6b: read -t with sub-100ms values via SECONDS is coarse; test
    with time builtin instead."""
    rc = r"""
PS1='$ '
mkfifo /tmp/ba-t6b.fifo 2>/dev/null
exec 9<>/tmp/ba-t6b.fifo
{ time read -t 0.05 -u 9 ; } 2> /tmp/ba-t6b.log
rm -f /tmp/ba-t6b.fifo
"""
    log = "/tmp/ba-t6b.log"
    if os.path.exists(log):
        os.remove(log)
    with PtyBash(rc) as sh:
        sh.wait_for_prompt(timeout=5)
        time.sleep(0.3)
        if os.path.exists(log):
            print(sh.read_file(log).decode())
        else:
            print("NO LOG")


def t7_forward_char_emulation():
    """T7: Emulate forward-char (right arrow) by swapping characters."""
    rc = r"""
PS1='$ '
_fwd() {
  local line="$READLINE_LINE" p="$READLINE_POINT"
  if (( p < ${#line} )); then
    local c1="${line:p:1}" c2="${line:p+1:1}"
    READLINE_LINE="${line:0:p}${c2}${c1}${line:p+2}"
    READLINE_POINT=$((p+1))
  fi
  printf 'fwd point=%s line=%q\n' "$READLINE_POINT" "$READLINE_LINE" >> /tmp/ba-t7.log
}
bind -x '"\e[C": _fwd'
rm -f /tmp/ba-t7.log
"""
    log = "/tmp/ba-t7.log"
    if os.path.exists(log):
        os.remove(log)
    with PtyBash(rc) as sh:
        sh.wait_for_prompt()
        sh.send("abc")
        time.sleep(0.2)
        sh.drain(0.3)
        sh.send_key("left")   # move cursor left (default binding)
        time.sleep(0.1)
        sh.send_key("right")  # our emulated forward-char
        time.sleep(0.2)
        out = sh.drain(0.4)
        print("screen after:", out)
        if os.path.exists(log):
            print("log:", sh.read_file(log).decode())


def t8_sigint_replay():
    """T8: Can an Enter handler clean up, stash the line, and use
    kill -INT $$ to abort readline, with PROMPT_COMMAND then running
    the stashed command?"""
    rc = r"""
PS1='$ '
_pend() {
  local line="$READLINE_LINE"
  printf '\e[K' > /dev/tty          # erase ghost region (cursor at EOL)
  history -s -- "$line"              # add to history like accept-line
  printf '%s\n' "$line" > /tmp/ba-t8.pend
  kill -INT $$                       # abort readline
}
bind -x '"\C-m": _pend'
PROMPT_COMMAND='
if [[ -s /tmp/ba-t8.pend ]]; then
  local_cmd=$(</tmp/ba-t8.pend)
  rm -f /tmp/ba-t8.pend
  eval "$local_cmd"
fi'
"""
    pend = "/tmp/ba-t8.pend"
    if os.path.exists(pend):
        os.remove(pend)
    with PtyBash(rc) as sh:
        sh.wait_for_prompt()
        sh.send("echo hello")
        time.sleep(0.2)
        sh.drain(0.3)
        sh.send_key("enter")
        time.sleep(0.5)
        out = sh.drain(0.8)
        print("raw:", out)
        print("decoded:", out.decode("utf-8", "replace"))
        # Did the command actually run? Check history too.
        sh.send("history 3")
        time.sleep(0.2)
        out2 = sh.drain(0.5)
        print("history:", out2.decode("utf-8", "replace"))


def t9_bind_x_timing():
    """T9: How long does a bind -x handler block the keystroke?
    (Determines whether sync history lookup is viable.)"""
    rc = r"""
PS1='$ '
_slow() {
  READLINE_LINE="${READLINE_LINE}x"
  READLINE_POINT=${#READLINE_LINE}
  local i
  for i in $(seq 1 100); do :; done   # ~trivial loop
}
bind -x '"x": _slow'
"""
    with PtyBash(rc) as sh:
        sh.wait_for_prompt()
        t0 = time.time()
        sh.send("x")
        # Measure time until the char is echoed back (rough proxy).
        deadline = time.time() + 2
        first = b""
        while time.time() < deadline:
            import select
            r, _, _ = select.select([sh.master], [], [], 0.05)
            if r:
                first = os.read(sh.master, 4096)
                break
        print("time to first echo after key:", round((time.time() - t0) * 1000, 1), "ms")


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    experiments = {
        "t1": t1_enter_prompt_command_order,
        "t2": t2_prompt_command_erase_safety,
        "t3": t3_readline_point_units,
        "t4": t4_job_notification,
        "t5": t5_handler_draw_order,
        "t6": t6_fractional_read_timeout,
        "t6b": t6b_millisecond_read,
        "t7": t7_forward_char_emulation,
        "t8": t8_sigint_replay,
        "t9": t9_bind_x_timing,
    }
    if which == "all":
        for name, fn in experiments.items():
            run_experiment(name, fn)
    else:
        run_experiment(which, experiments[which])