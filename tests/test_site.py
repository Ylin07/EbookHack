import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.config import DownloadSettings  # noqa: E402
from ebookhack.core.cache import CacheStore  # noqa: E402
from ebookhack.core.control import DownloadControl  # noqa: E402
from ebookhack.errors import ContentUnavailableError  # noqa: E402
from ebookhack.models import ChapterKind  # noqa: E402
from ebookhack.site.linovelib import (  # noqa: E402
    LinovelibClient,
    extract_body,
    parse_catalog,
    unreadable_reason,
)


UNREADABLE_HTML = (
    '<div id="TextContent" class="TextContent">'
    '<center class="center-note">沒有可閱讀的章節<br>'
    '內容可能審核未通過或需要足夠的權限</center>'
    '</div></div>'
)


class WritingFetcher:
    def __init__(self, payloads):
        self.payloads = iter(payloads)
        self.calls = 0
        self.urls = []
        self.requested_attempts = []

    def fetch(self, url, output, attempts=None):
        self.calls += 1
        self.urls.append(url)
        self.requested_attempts.append(attempts)
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(next(self.payloads), encoding='utf-8')
        return '200'


class CatalogTests(unittest.TestCase):
    def make_client(self):
        return LinovelibClient(
            DownloadSettings(), None, None, DownloadControl(),
        )

    def test_catalog_keeps_unavailable_chapters(self):
        html = '''
        <a href="/novel/7/vol_10.html" class="volume-cover"><img alt="卷一"/></a>
        <h2><a href="/novel/7/vol_10.html">卷一</a></h2>
        <li><a href="/novel/7/11.html">第一章</a></li>
        <li><a href="javascript:cid(0)">第二章</a></li>
        '''
        catalog = parse_catalog(html)

        self.assertEqual(len(catalog.volumes), 1)
        self.assertEqual(catalog.volumes[0].title, '卷一')
        self.assertEqual(
            [(chapter.id, chapter.title) for chapter in catalog.volumes[0].chapters],
            [('11', '第一章'), ('missing_1', '第二章')],
        )
        self.assertEqual(
            catalog.volumes[0].chapters[1].kind, ChapterKind.MISSING,
        )
        self.assertEqual(catalog.unavailable, [('卷一', '第二章')])
        hint = catalog.recoveries['missing_1']
        self.assertEqual((hint.previous_id, hint.previous_is_illustration), ('11', False))

    def test_parse_page_url_returns_source_prefixed_id(self):
        client = self.make_client()
        self.assertEqual(
            client.parse_page_url(
                'https://www.linovelib.com/novel/204/22520_3.html',
            ),
            ('linovelib_204', '22520', 3),
        )
        with self.assertRaisesRegex(ValueError, 'URL 格式'):
            client.parse_page_url('https://example.com/novel/204.html')

    def test_discovers_hidden_id_from_previous_chapter_last_page(self):
        pages = [
            '<script>nextpage="/novel/7/11_2.html"</script>',
            '<script>nextpage="/novel/7/12.html"</script>',
        ]
        client = self.make_client()
        with patch.object(client, 'chapter_page', side_effect=pages):
            chapter_id = client.discover_next_chapter_id('7', '11')
        self.assertEqual(chapter_id, '12')

    def test_discovers_hidden_id_with_source_prefixed_book_id(self):
        pages = [
            '<script>nextpage="/novel/7/11_2.html"</script>',
            '<script>nextpage="/novel/7/12.html"</script>',
        ]
        client = self.make_client()
        with patch.object(client, 'chapter_page', side_effect=pages):
            chapter_id = client.discover_next_chapter_id('linovelib_7', '11')
        self.assertEqual(chapter_id, '12')

    def test_recovers_hidden_catalog_entry_from_navigation(self):
        html = '''
        <h2><a href="/novel/7/vol_1.html">卷一</a></h2>
        <li><a href="/novel/7/11.html">第一章</a></li>
        <li><a href="javascript:cid(0)">第二章</a></li>
        <li><a href="/novel/7/13.html">第三章</a></li>
        '''
        catalog = parse_catalog(html)
        client = self.make_client()
        with patch.object(
            client, 'discover_next_chapter_id', return_value='12',
        ):
            recovered = client.recover_catalog_chapters(
                '7', catalog, catalog.volumes,
            )

        self.assertEqual(recovered, [('卷一', '第二章', '12')])
        self.assertEqual(
            [(chapter.id, chapter.title) for chapter in catalog.volumes[0].chapters],
            [('11', '第一章'), ('12', '第二章'), ('13', '第三章')],
        )
        self.assertEqual(catalog.unavailable, [])

    def test_catalog_fetch_uses_numeric_remote_id_and_prefixed_cache_id(self):
        html = (
            '<h2><a href="/novel/7/vol_1.html">volume</a></h2>'
            '<li><a href="/novel/7/11.html">chapter</a></li>'
            + ' ' * 1200
        )
        with tempfile.TemporaryDirectory() as temporary:
            fetcher = WritingFetcher([html])
            client = LinovelibClient(
                DownloadSettings(),
                CacheStore(Path(temporary)),
                fetcher,
                DownloadControl(),
            )

            catalog = client.catalog('linovelib_7')

            self.assertEqual(len(catalog.volumes), 1)
            self.assertEqual(
                fetcher.urls,
                ['https://www.linovelib.com/novel/7/catalog'],
            )
            self.assertTrue(
                Path(
                    temporary,
                    'cache',
                    'pages',
                    'linovelib_7',
                    'catalog.html',
                ).exists(),
            )


class ContentPositionTests(unittest.TestCase):
    def test_access_placeholder_is_not_treated_as_body(self):
        self.assertIsNotNone(unreadable_reason(UNREADABLE_HTML))
        self.assertIsNone(extract_body(UNREADABLE_HTML, keep_images=True))

    def test_extract_body_keeps_source_image_position_after_twentieth_paragraph(self):
        original = [f'段落 {index}' for index in range(25)]
        nodes = [f'<p>{text}</p>' for text in original]
        image = 'https://img.example/illustration.jpg'
        nodes.insert(24, f'<br><img src="{image}"><br>')
        html = (
            "<script>var ReadParams={chapterid:'22513'}</script>"
            '<div id="TextContent" class="TextContent">'
            + ''.join(nodes)
            + '</div></div>'
        )

        text = extract_body(html, keep_images=True)
        blocks = [block for block in text.splitlines() if block.strip()]

        self.assertEqual(
            blocks,
            original[:24] + [f'[[IMG:{image}]]'] + original[24:],
        )


class ContentCacheTests(unittest.TestCase):
    def make_client(self, root, fetcher, attempts=2):
        cache = CacheStore(Path(root))
        control = DownloadControl()
        client = LinovelibClient(
            DownloadSettings(attempts=attempts), cache, fetcher, control,
        )
        return client, cache

    def test_bad_cached_page_is_invalidated_and_refetched(self):
        valid = (
            '<div id="TextContent" class="TextContent">'
            '<p>有效正文</p></div></div>'
        )
        with tempfile.TemporaryDirectory() as temporary:
            fetcher = WritingFetcher([valid])
            client, cache = self.make_client(temporary, fetcher)
            path = cache.chapter_page_path('7', '11', 1)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(UNREADABLE_HTML + ' ' * 1200, encoding='utf-8')

            html = client.chapter_page('7', '11', 1)

            self.assertEqual(fetcher.calls, 1)
            self.assertEqual(fetcher.requested_attempts, [None])
            self.assertIn('有效正文', html)
            self.assertNotIn('沒有可閱讀', path.read_text(encoding='utf-8'))

    def test_repeated_placeholder_is_removed_and_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            fetcher = WritingFetcher([UNREADABLE_HTML, UNREADABLE_HTML])
            client, cache = self.make_client(temporary, fetcher)
            with patch(
                'ebookhack.site.linovelib.interruptible_wait',
            ):
                with self.assertRaises(ContentUnavailableError):
                    client.chapter_page('7', '11', 1)

            self.assertEqual(fetcher.calls, 2)
            self.assertFalse(cache.chapter_page_path('7', '11', 1).exists())


if __name__ == '__main__':
    unittest.main()
