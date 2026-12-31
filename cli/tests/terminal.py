"""A real terminal for tests: a pseudo-terminal on Mac and Linux, a real Windows console on Windows."""

import os
import queue
import re
import subprocess
import threading
import time


class Terminal:
    def __init__(self, command, env, *, cwd=None, columns=100, rows=30):
        self.screen = ""
        self._start([str(c) for c in command], env, cwd, columns, rows)

    if os.name == "nt":
        def _start(self, command, env, cwd, columns, rows):
            import shutil

            from winpty import PtyProcess
            env = {k.upper(): v for k, v in env.items()}  # Windows does not mind, winpty does
            command[0] = shutil.which(command[0], path=env["PATH"]) or command[0]
            self.process = PtyProcess.spawn(command, cwd=cwd and str(cwd), env=env, dimensions=(rows, columns))
            self.pid, self._said = self.process.pid, queue.Queue()

            def listen():
                try:
                    while True:
                        self._said.put(self.process.read(65536))
                except (EOFError, OSError):
                    self._said.put(None)
            threading.Thread(target=listen, daemon=True).start()

        def read(self, seconds):
            try:
                got = self._said.get(timeout=seconds)
            except queue.Empty:
                return False
            self.screen += got or ""
            return bool(got)

        def keys(self, text):
            self.process.write(text.replace("\n", "\r"))
            return self

        def interrupt(self):
            return self.keys("\x03")

        def kill(self):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.pid)], capture_output=True)

        def _code(self):
            return None if self.process.isalive() else self.process.exitstatus
    else:
        def _start(self, command, env, cwd, columns, rows):
            import fcntl
            import pty
            import struct
            import termios
            self.pid, self.fd = pty.fork()
            if not self.pid:
                if cwd:
                    os.chdir(cwd)
                os.execvpe(command[0], command, env)
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))

        def read(self, seconds):
            import select
            if not select.select([self.fd], [], [], seconds)[0]:
                return False
            try:
                got = os.read(self.fd, 65536)  # at the end, Linux raises and macOS returns nothing
            except OSError:
                return False
            self.screen += got.decode("utf-8", "replace")
            return bool(got)

        def keys(self, text):
            os.write(self.fd, text.encode())
            return self

        def interrupt(self):
            return self.keys("\x03")

        def kill(self):
            import signal
            os.kill(self.pid, signal.SIGKILL)

        def _code(self):
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            return os.waitstatus_to_exitcode(status) if pid else None

    def expect(self, words, seconds=15):
        """Waits for the words, and forgets everything up to them."""
        end = time.time() + seconds
        while time.time() < end:
            seen = plain(self.screen)
            if words in seen:
                self.screen = seen[seen.index(words) + len(words):]
                return self
            self.read(0.1)
        raise AssertionError(f"{words!r} did not appear. The screen:\n{plain(self.screen)}")

    def type(self, text=""):
        return self.keys(text + "\n")

    def end(self, seconds=15):
        """The exit code."""
        deadline = time.time() + seconds
        while time.time() < deadline:
            self.read(0.05)
            if (code := self._code()) is not None:
                while self.read(0.2):
                    pass
                return code
        self.kill()
        raise AssertionError(f"It did not end. The screen:\n{plain(self.screen)}")


def plain(text):
    """What a person reads. A Windows console moves the cursor where others print spaces and new lines."""
    text = re.sub(r"\x1b\].*?(?:\x07|\x1b\\)", "", text, flags=re.S)
    text = re.sub(r"\x1b\[(\d*)C", lambda m: " " * int(m[1] or 1), text)
    text = re.sub(r"\x1b\[\d*(?:;\d*)?H", "\n", text)
    return re.sub(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|[=>78])", "", text).replace("\r", "")
