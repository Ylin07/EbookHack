import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.core.control import DownloadControl  # noqa: E402
from ebookhack.core.network import HttpFetcher, RateLimiter  # noqa: E402


class HttpFetcherTests(unittest.TestCase):
    def make_fetcher(self, handler, attempts=2, checkpoint=None, on_status=None):
        return HttpFetcher(
            page_rate=10000,
            image_rate=10000,
            attempts=attempts,
            backoff_base=0,
            transport=httpx.MockTransport(handler),
            checkpoint=checkpoint,
            on_status=on_status,
        )

    def test_pause_gate_blocks_request_until_resumed(self):
        control = DownloadControl()
        requested = threading.Event()

        def handler(request):
            requested.set()
            return httpx.Response(200, content=b'x' * 2048)

        fetcher = self.make_fetcher(handler, checkpoint=control.checkpoint)
        control.toggle_pause()
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, 'page.html')
            worker = threading.Thread(
                target=lambda: fetcher.fetch('https://example.test/page', out),
                daemon=True,
            )
            worker.start()
            time.sleep(0.05)
            self.assertFalse(requested.is_set())

            control.toggle_pause()
            self.assertTrue(requested.wait(0.5))
            worker.join(0.5)
            self.assertFalse(worker.is_alive())
            self.assertTrue(os.path.exists(out))
        fetcher.close()

    def test_streams_success_atomically_with_identity_encoding(self):
        seen = {}

        def handler(request):
            seen['encoding'] = request.headers['accept-encoding']
            return httpx.Response(200, content=b'x' * 2048)

        fetcher = self.make_fetcher(handler)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, 'page.html')
            self.assertEqual(fetcher.fetch('https://example.test/page', out), '200')
            self.assertEqual(os.path.getsize(out), 2048)
            self.assertFalse(any('.part-' in name for name in os.listdir(tmp)))
        fetcher.close()
        self.assertEqual(seen['encoding'], 'identity')

    @patch('ebookhack.core.network.httpx.Client')
    def test_default_pool_keeps_environment_aware_routing(self, client):
        fetcher = HttpFetcher(page_rate=10, image_rate=30)

        fetcher._make_client(image=False)

        kwargs = client.call_args.kwargs
        self.assertTrue(kwargs['trust_env'])
        self.assertFalse(kwargs['http2'])
        self.assertIn('limits', kwargs)
        self.assertNotIn('transport', kwargs)
        fetcher.close()

    def test_retries_transient_server_error(self):
        calls = []

        def handler(request):
            calls.append(request.url)
            status = 500 if len(calls) == 1 else 200
            return httpx.Response(status, content=b'ok')

        fetcher = self.make_fetcher(handler)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, 'page.html')
            self.assertEqual(fetcher.fetch('https://example.test/page', out), '200')
        fetcher.close()
        self.assertEqual(len(calls), 2)

    def test_image_404_is_not_retried(self):
        calls = []

        def handler(request):
            calls.append(request.url)
            return httpx.Response(404)

        fetcher = self.make_fetcher(handler)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, 'missing.jpg')
            self.assertEqual(
                fetcher.fetch(
                    'https://example.test/missing.jpg', out,
                    referer='https://example.test/',
                ),
                '404',
            )
            self.assertFalse(os.path.exists(out))
        fetcher.close()
        self.assertEqual(len(calls), 1)

    def test_page_404_is_retried_as_possible_anti_bot(self):
        calls = []

        def handler(request):
            calls.append(request.url)
            return httpx.Response(404 if len(calls) == 1 else 200, content=b'ok')

        fetcher = self.make_fetcher(handler)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, 'catalog.html')
            self.assertEqual(fetcher.fetch('https://example.test/catalog', out), '200')
            self.assertTrue(os.path.exists(out))
        fetcher.close()
        self.assertEqual(len(calls), 2)

    def test_failure_does_not_overwrite_existing_cache(self):
        fetcher = self.make_fetcher(
            lambda request: httpx.Response(500), attempts=1,
        )
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, 'cached.html')
            with open(out, 'wb') as stream:
                stream.write(b'known-good')
            self.assertEqual(
                fetcher.fetch('https://example.test/failure', out), '500',
            )
            with open(out, 'rb') as stream:
                self.assertEqual(stream.read(), b'known-good')
        fetcher.close()

    def test_status_callback_reports_retry(self):
        reports = []
        fetcher = self.make_fetcher(
            lambda request: httpx.Response(500), attempts=2,
            on_status=reports.append,
        )
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, 'page.html')
            fetcher.fetch('https://example.test/page', out)
        fetcher.close()
        self.assertTrue(reports)
        self.assertIn('重试', reports[0])

    def _climb_window(self, limiter):
        limiter._tokens = 1.0
        limiter._window_start -= 1.0
        limiter.wait()

    def test_rate_limiter_climbs_after_clean_windows(self):
        limiter = RateLimiter(5.0, max_rate=15.0, adjust_interval=0.01)
        self.assertEqual(limiter.rate, 5.0)
        self._climb_window(limiter)  # 一个干净窗口：爬升
        self.assertEqual(limiter.rate, 7.5)
        self._climb_window(limiter)
        self.assertEqual(limiter.rate, 11.25)

    def test_rate_limiter_returns_to_base_after_throttle(self):
        limiter = RateLimiter(5.0, max_rate=15.0, adjust_interval=0.01)
        self._climb_window(limiter)
        self.assertEqual(limiter.rate, 7.5)
        limiter.defer(0.05)  # 触发限流：等待 + 回基线
        self.assertEqual(limiter.rate, 5.0)
        self._climb_window(limiter)  # 窗口内有限流：不再爬升
        self.assertEqual(limiter.rate, 5.0)

    def test_rate_limiter_climb_caps_at_max(self):
        limiter = RateLimiter(5.0, max_rate=10.0, adjust_interval=0.01)
        for _ in range(8):
            self._climb_window(limiter)
        self.assertEqual(limiter.rate, 10.0)

    def test_rate_limiter_without_max_rate_never_climbs(self):
        limiter = RateLimiter(5.0, max_rate=None, adjust_interval=0.01)
        for _ in range(3):
            self._climb_window(limiter)
        self.assertEqual(limiter.rate, 5.0)

    def test_image_backoff_cap_limits_retry_after(self):
        response = httpx.Response(429, headers={'Retry-After': '60'})
        self.assertEqual(
            HttpFetcher._retry_after(response, 4.0, cap=15.0), 15.0,
        )
        self.assertEqual(
            HttpFetcher._retry_after(response, 4.0, cap=60.0), 60.0,
        )

    def test_image_requests_include_referer(self):
        seen = {}

        def handler(request):
            seen['referer'] = request.headers.get('referer')
            return httpx.Response(200, content=b'image')

        fetcher = self.make_fetcher(handler)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, 'image.jpg')
            self.assertEqual(
                fetcher.fetch(
                    'https://img.example.test/image.jpg', out,
                    referer='https://www.linovelib.com',
                ),
                '200',
            )
        fetcher.close()
        self.assertEqual(seen['referer'], 'https://www.linovelib.com')


if __name__ == '__main__':
    unittest.main()
