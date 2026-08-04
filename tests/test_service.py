import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.config import DownloadSettings  # noqa: E402
from ebookhack.core.control import DownloadControl  # noqa: E402
from ebookhack.errors import DownloadError  # noqa: E402
from ebookhack.services.downloader import DownloadService  # noqa: E402


class FakeSite:
    def __init__(self, pages):
        self.pages = iter(pages)

    def iter_chapter_pages(self, novel_id, chapter_id):
        page = 1
        while True:
            html = next(self.pages, None)
            yield page, html
            if html is None:
                return
            if '下一页' not in html:
                return
            page += 1

    def parse_body(self, html, keep_images=False):
        if html is None or 'TextContent' not in html:
            return None
        return '正文'

    def parse_illustration_urls(self, html):
        return []

    def illustration_page(self, novel_id, chapter_id):
        return '<div id="TextContent" class="TextContent"></div></div>'


class FakeAssets:
    def download_many(self, novel_id, urls, executor=None, on_progress=None):
        return []


class CountingSite(FakeSite):
    """Track how many pages have been fetched by iter_chapter_pages."""

    def __init__(self, pages):
        super().__init__(pages)
        self.fetched = 0

    def iter_chapter_pages(self, novel_id, chapter_id):
        for item in super().iter_chapter_pages(novel_id, chapter_id):
            if item[1] is not None:
                self.fetched += 1
            yield item


class RecordingAssets(FakeAssets):
    """Record how many pages were fetched when download_many is called."""

    def __init__(self, site):
        self.site = site
        self.image_calls = []

    def download_many(self, novel_id, urls, executor=None, on_progress=None):
        self.image_calls.append(self.site.fetched)
        return []


class CompletenessTests(unittest.TestCase):
    def make_service(self, site):
        return DownloadService(
            DownloadSettings(),
            cache=None,
            site=site,
            control=DownloadControl(),
            assets=FakeAssets(),
        )

    def test_chapter_page_failure_does_not_return_partial_text(self):
        first_page = (
            '<div id="TextContent" class="TextContent"><p>第一页</p></div></div>'
            '<a href="/novel/1/2_2.html">下一页</a>'
        )
        service = self.make_service(FakeSite([first_page, None]))
        with self.assertRaises(DownloadError):
            service.chapter_text('1', '2')

    def test_empty_illustration_page_is_not_counted_as_success(self):
        service = self.make_service(FakeSite([]))
        with self.assertRaisesRegex(DownloadError, '未发现任何图片'):
            service.illustration('1', '2')

    def test_chapter_text_fetches_all_pages_before_images(self):
        first_page = (
            '<div id="TextContent" class="TextContent"><p>第一页</p></div></div>'
            '<a href="/novel/1/2_2.html">下一页</a>'
        )
        second_page = (
            '<div id="TextContent" class="TextContent"><p>第二页</p></div></div>'
        )
        site = CountingSite([first_page, second_page])
        assets = RecordingAssets(site)
        service = DownloadService(
            DownloadSettings(),
            cache=None,
            site=site,
            control=DownloadControl(),
            assets=assets,
        )

        text = service.chapter_text('1', '2')

        self.assertEqual(text, '正文\n正文')
        self.assertEqual(assets.image_calls, [2])


if __name__ == '__main__':
    unittest.main()
