import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.config import DownloadSettings  # noqa: E402
from ebookhack.errors import DownloadError  # noqa: E402
from ebookhack.runtime import ApplicationRuntime  # noqa: E402


def complete_html(html):
    return f'{html}\n<!-- {"x" * 1100} -->'


def chapter_html(text, next_page=None):
    link = (
        f'<a href="/novel/1/2_{next_page}.html">下一页</a>'
        if next_page else ''
    )
    return complete_html(
        '<div id="TextContent" class="TextContent">'
        f'<p>{text}</p></div></div>{link}',
    )


def offline_runtime(root):
    runtime = ApplicationRuntime.create(
        settings=DownloadSettings(attempts=1), paths=root,
    )
    calls = []

    def fetch(url, path, *args, **kwargs):
        calls.append((url, path))
        return '404'

    runtime.fetcher.fetch = fetch
    return runtime, calls


class CompletenessTests(unittest.TestCase):
    def test_chapter_page_failure_does_not_return_partial_text(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime, calls = offline_runtime(temporary)
            runtime.cache.ensure_book('1')
            runtime.cache.chapter_page_path('1', '2', 1).write_text(
                chapter_html('第一页', next_page=2), encoding='utf-8',
            )
            with runtime:
                with self.assertRaises(DownloadError):
                    runtime.downloads.chapter_text('1', '2')

            self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0][1].endswith('2_2.html'))

    def test_empty_illustration_page_is_not_counted_as_success(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime, calls = offline_runtime(temporary)
            runtime.cache.ensure_book('1')
            runtime.cache.illustration_page_path('1', '2').write_text(
                complete_html('<html><body>暂无插图</body></html>'),
                encoding='utf-8',
            )
            with runtime:
                with self.assertRaisesRegex(DownloadError, '未发现任何图片'):
                    runtime.downloads.illustration('1', '2')

            self.assertEqual(calls, [])

    def test_chapter_text_keeps_all_cached_pages_in_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime, calls = offline_runtime(temporary)
            runtime.cache.ensure_book('1')
            runtime.cache.chapter_page_path('1', '2', 1).write_text(
                chapter_html('第一页', next_page=2), encoding='utf-8',
            )
            runtime.cache.chapter_page_path('1', '2', 2).write_text(
                chapter_html('第二页'), encoding='utf-8',
            )
            with runtime:
                text = runtime.downloads.chapter_text('1', '2')

            self.assertEqual(text, '第一页\n第二页')
            self.assertEqual(calls, [])


if __name__ == '__main__':
    unittest.main()
