import io
import sys
import threading
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.core.control import (  # noqa: E402
    DownloadCancelled,
    DownloadControl,
    KeyboardController,
)


class DownloadControlTests(unittest.TestCase):
    def test_pause_blocks_checkpoint_until_resumed(self):
        control = DownloadControl()
        self.assertTrue(control.toggle_pause())
        passed = threading.Event()

        worker = threading.Thread(
            target=lambda: (control.checkpoint(), passed.set()), daemon=True,
        )
        worker.start()
        time.sleep(0.05)
        self.assertFalse(passed.is_set())

        self.assertFalse(control.toggle_pause())
        self.assertTrue(passed.wait(0.5))
        worker.join(0.5)

    def test_cancel_releases_paused_worker_with_cancelled_error(self):
        control = DownloadControl()
        control.toggle_pause()
        errors = []

        def wait():
            try:
                control.checkpoint()
            except Exception as exc:  # test captures the worker exception
                errors.append(exc)

        worker = threading.Thread(target=wait, daemon=True)
        worker.start()
        control.cancel()
        worker.join(0.5)

        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], DownloadCancelled)

    def test_hotkeys_toggle_pause_and_request_exit(self):
        control = DownloadControl()
        actions = []
        keyboard = KeyboardController(
            control, on_action=actions.append, stream=io.StringIO(),
        )

        self.assertTrue(keyboard.handle_key('p'))
        self.assertTrue(control.paused)
        self.assertTrue(keyboard.handle_key('P'))
        self.assertFalse(control.paused)
        self.assertTrue(keyboard.handle_key('q'))
        self.assertTrue(control.cancelled)
        self.assertEqual(actions, ['paused', 'resumed', 'cancelled'])


if __name__ == '__main__':
    unittest.main()
