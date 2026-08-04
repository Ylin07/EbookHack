"""Cooperative pause/cancel control and terminal hotkeys."""

import os
import sys
import threading
import time


class DownloadCancelled(RuntimeError):
    """Raised at a safe checkpoint after the user requests exit."""


def interruptible_wait(seconds, checkpoint):
    """Sleep in small steps, checking the cooperative gate while waiting."""
    deadline = time.monotonic() + seconds
    while True:
        checkpoint()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 0.1))


class DownloadControl:
    """Thread-safe cooperative gate shared by page and image workers."""

    def __init__(self):
        self._condition = threading.Condition()
        self._paused = False
        self._cancelled = False

    @property
    def paused(self):
        with self._condition:
            return self._paused

    @property
    def cancelled(self):
        with self._condition:
            return self._cancelled

    def toggle_pause(self):
        with self._condition:
            if self._cancelled:
                return False
            self._paused = not self._paused
            self._condition.notify_all()
            return self._paused

    def cancel(self):
        with self._condition:
            self._cancelled = True
            self._paused = False
            self._condition.notify_all()

    def checkpoint(self):
        """Wait while paused, or raise when a safe exit was requested."""
        with self._condition:
            while self._paused and not self._cancelled:
                self._condition.wait(timeout=0.25)
            if self._cancelled:
                raise DownloadCancelled('用户请求退出')


class KeyboardController:
    """Listen for P/Q without requiring Enter when stdin is interactive."""

    def __init__(self, control, on_action=None, stream=None):
        self.control = control
        self.on_action = on_action
        self.stream = stream or sys.stdin
        self._stop = threading.Event()
        self._thread = None
        self._restore_terminal = None
        self.enabled = bool(
            getattr(self.stream, 'isatty', lambda: False)()
        )

    def start(self):
        if not self.enabled or self._thread is not None:
            return False
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._listen, name='linovel-hotkeys', daemon=True,
        )
        self._thread.start()
        return True

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=0.5)
            self._thread = None
        if self._restore_terminal is not None:
            self._restore_terminal()
            self._restore_terminal = None

    def handle_key(self, key):
        key = key.lower()
        if key == 'p':
            if self.control.cancelled:
                return True
            paused = self.control.toggle_pause()
            if self.on_action:
                self.on_action('paused' if paused else 'resumed')
            return True
        if key == 'q':
            if self.control.cancelled:
                return True
            self.control.cancel()
            if self.on_action:
                self.on_action('cancelled')
            return True
        return False

    def _listen(self):
        if os.name == 'nt':
            self._listen_windows()
        else:
            self._listen_posix()

    def _listen_windows(self):
        import msvcrt

        last_key, last_time = '', 0.0
        while not self._stop.wait(0.05):
            if not msvcrt.kbhit():
                continue
            key = msvcrt.getwch()
            if key in ('\x00', '\xe0'):
                if msvcrt.kbhit():
                    msvcrt.getwch()
                continue
            now = time.monotonic()
            if key.lower() == last_key and now - last_time < 0.25:
                continue
            last_key, last_time = key.lower(), now
            self.handle_key(key)

    def _listen_posix(self):
        try:
            import select
            import termios
            import tty

            fd = self.stream.fileno()
            original = termios.tcgetattr(fd)
            tty.setcbreak(fd)

            def restore():
                termios.tcsetattr(fd, termios.TCSADRAIN, original)

            self._restore_terminal = restore
            while not self._stop.is_set():
                ready, _, _ = select.select([self.stream], [], [], 0.1)
                if ready:
                    self.handle_key(self.stream.read(1))
        finally:
            if self._restore_terminal is not None:
                self._restore_terminal()
                self._restore_terminal = None
