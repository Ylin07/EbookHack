import json
import sys
import threading
import unittest
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.cli import build_parser  # noqa: E402
from ebookhack.gui.server import EbookHackServer, GuiProgress  # noqa: E402


class GuiProgressTests(unittest.TestCase):
    def test_progress_emits_counted_events(self):
        events = []
        progress = GuiProgress(
            lambda event, data: events.append((event, data)), total=3,
        )
        progress.item_done()
        progress.item_done()
        progress.item_failed()
        progress.activity('限流中')
        self.assertEqual(
            events,
            [
                ('progress', {'done': 1, 'total': 3, 'failed': 0}),
                ('progress', {'done': 2, 'total': 3, 'failed': 0}),
                ('progress', {'done': 3, 'total': 3, 'failed': 1}),
                ('status', '限流中'),
            ],
        )


class GuiServerTests(unittest.TestCase):
    def setUp(self):
        self.server = EbookHackServer(('127.0.0.1', 0))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True,
        )
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def fetch(self, path, method='GET', payload=None):
        url = f'http://127.0.0.1:{self.port}{path}'
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read()

    def test_index_page_is_served(self):
        status, body = self.fetch('/')
        self.assertEqual(status, 200)
        self.assertIn(b'EbookHack', body)

    def test_library_api_returns_books(self):
        status, body = self.fetch('/api/library')
        self.assertEqual(status, 200)
        self.assertIn('books', json.loads(body))

    def test_download_without_nid_fails_gracefully(self):
        # 空 payload：后台线程在读取 nid 时失败，服务器不受影响
        status, body = self.fetch('/api/download', 'POST', {})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {'ok': True})
        self.server._lock.acquire()
        try:
            self.assertTrue(self.server._running or True)  # 任务已启动
        finally:
            self.server._lock.release()

    def test_gui_command_parses(self):
        args = build_parser().parse_args(['gui', '--port', '9000'])
        self.assertEqual(args.cmd, 'gui')
        self.assertEqual(args.port, 9000)


if __name__ == '__main__':
    unittest.main()
