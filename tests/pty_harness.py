#!/usr/bin/env python3
"""Pty test harness for driving interactive bash sessions.

Used for empirical experiments and the project's integration tests.
Launches bash inside a pseudoterminal, sends keystrokes, and captures
the raw output stream for assertions.
"""

import os
import pty
import select
import signal
import subprocess
import tempfile
import time
import fcntl
import termios
import struct

DEFAULT_BASH = os.environ.get("TEST_BASH", "/opt/homebrew/bin/bash")


class PtyBash:
    """Drives an interactive bash session inside a pseudoterminal."""

    def __init__(self, rc, bash=DEFAULT_BASH, cols=80, rows=24, env=None,
                 cwd=None, extra_args=None):
        self.tmpdir = tempfile.mkdtemp(prefix="ba-pty-")
        self.rc_path = os.path.join(self.tmpdir, "rc.bash")
        with open(self.rc_path, "w") as f:
            f.write(rc)

        self.env = {
            "TERM": "xterm-256color",
            "PS1": "$ ",
            "LC_ALL": "en_US.UTF-8",
            "LANG": "en_US.UTF-8",
            "HOME": os.environ.get("HOME", "/tmp"),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HISTFILE": os.path.join(self.tmpdir, "history"),
            "HISTSIZE": "1000",
            "HISTFILESIZE": "2000",
        }
        if env:
            self.env.update(env)

        args = [bash, "--noprofile", "--rcfile", self.rc_path, "-i"]
        if extra_args:
            args = [bash, "--noprofile"] + extra_args + ["--rcfile", self.rc_path, "-i"]

        self.master, slave = pty.openpty()
        # Set window size so COLUMNS/LINES are sane.
        winsize = struct.pack("HHHH", rows, cols, 0, 0)
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, winsize)

        def _preexec():
            # Become a session leader and make the pty the controlling
            # terminal so that /dev/tty works inside bash.
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        self.proc = subprocess.Popen(
            args,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env=self.env,
            cwd=cwd or self.tmpdir,
            close_fds=True,
            preexec_fn=_preexec,
        )
        os.close(slave)
        self.buffer = b""
        self.closed = False

    # -- I/O -----------------------------------------------------------

    def _read_once(self, timeout):
        """Read whatever is available; returns new bytes (may be b'')."""
        try:
            r, _, _ = select.select([self.master], [], [], timeout)
        except OSError:
            # master fd already closed
            self.closed = True
            return b""
        if not r:
            return b""
        try:
            data = os.read(self.master, 65536)
        except OSError:
            self.closed = True
            return b""
        self.buffer += data
        return data

    def drain(self, timeout=0.3):
        """Read until quiet for `timeout` seconds; returns all new bytes."""
        out = b""
        deadline = time.time() + timeout
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            data = self._read_once(min(remaining, 0.05))
            if data:
                out += data
                # Reset quiet deadline when data arrives.
                deadline = time.time() + timeout
        return out

    def send(self, data):
        """Send raw bytes (str is utf-8 encoded) to the pty."""
        if isinstance(data, str):
            data = data.encode("utf-8")
        os.write(self.master, data)

    def send_key(self, key):
        """Send a named key."""
        keys = {
            "enter": b"\r",
            "ctrl-c": b"\x03",
            "ctrl-d": b"\x04",
            "ctrl-u": b"\x15",
            "ctrl-w": b"\x17",
            "ctrl-a": b"\x01",
            "ctrl-e": b"\x05",
            "ctrl-h": b"\x08",
            "backspace": b"\x7f",
            "up": b"\x1b[A",
            "down": b"\x1b[B",
            "right": b"\x1b[C",
            "left": b"\x1b[D",
            "end": b"\x1b[F",
            "alt-f": b"\x1bf",   # M-f = ESC f
            "alt-right": b"\x1b\x1b[C",
            "tab": b"\t",
            "escape": b"\x1b",
        }
        if key not in keys:
            raise KeyError(f"unknown key: {key}")
        self.send(keys[key])

    def wait_exit(self, timeout=3.0):
        """Wait for the shell to exit; returns its exit code (or None).

        Drains the pty while polling. This matters on macOS: a child
        that exits while holding the pty slave can stall in the kernel
        exit path (ps shows '<exiting>') until the master is read, so a
        bare proc.wait() can time out even though the child exited. A
        real terminal emulator always reads the master, so this is a
        harness-only concern.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.drain(0.05)
            rc = self.proc.poll()
            if rc is not None:
                return rc
        return None

    def wait_for_prompt(self, timeout=5.0):
        """Wait until the shell is idle at a prompt (quiet period)."""
        deadline = time.time() + timeout
        last = b""
        while time.time() < deadline:
            data = self._read_once(0.1)
            if data:
                last += data
            elif last:
                # Quiet for one cycle after having seen data: likely idle.
                break
        return last

    def read_file(self, path):
        with open(path, "rb") as f:
            return f.read()

    def write_file(self, path, content):
        with open(path, "w") as f:
            f.write(content)

    # -- Lifecycle -----------------------------------------------------

    def close(self):
        if not self.closed:
            try:
                self.proc.send_signal(signal.SIGKILL)
            except Exception:
                pass
            try:
                os.close(self.master)
            except Exception:
                pass
            # Reap the child. Closing the master also releases a child
            # stalled in the kernel exit path (see wait_exit), so a
            # short bounded wait is enough; never let it raise.
            try:
                self.proc.wait(timeout=2)
            except Exception:
                pass
            self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def run_experiment(name, fn):
    print(f"=== {name} ===")
    try:
        fn()
    except Exception as e:
        print(f"ERROR: {e!r}")
    print()