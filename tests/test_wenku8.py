import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.config import DownloadSettings  # noqa: E402
from ebookhack.core.cache import CacheStore  # noqa: E402
from ebookhack.core.control import DownloadControl  # noqa: E402
from ebookhack.errors import CatalogError  # noqa: E402
from ebookhack.models import ChapterKind  # noqa: E402
from ebookhack.site.wenku8 import (  # noqa: E402
    ENCODING,
    Wenku8Client,
    extract_body,
    parse_book_info,
    parse_catalog,
)


def complete_html(html):
    """Pad a fixture past the cache completeness threshold."""
    return f'{html}\n<!-- {"x" * 1100} -->'


INDEX_HTML = '''
<html><head><meta charset="gbk"></head><body>
<table>
<tr><td class="vcss" colspan="4" vid="82447">第一卷</td></tr>
<tr>
  <td class="ccss"><a href="82448.htm">登场人物介绍</a></td>
  <td class="ccss"><a href="82449.htm">序章 开始结束</a></td>
  <td class="ccss"><a href="82454.htm">第1章 少年与少女邂逅</a></td>
  <td class="ccss"><a href="82455.htm">第2章 少年与少女一贫如洗</a></td>
</tr>
<tr><td class="vcss" colspan="4" vid="82479">第二卷</td></tr>
<tr>
  <td class="ccss"><a href="82480.htm">序章 在猎龙之前</a></td>
  <td class="ccss"><a href="82481.htm">第1章 少年与少女启程出发</a></td>
  <td class="ccss"><a href="82488.htm">后记</a></td>
</tr>
</table>
</body></html>
'''

BOOK_INFO_HTML = '''
<html><head><title>Dragon Jager ～猎龙人赞歌～ - 井藤きく - 其他文库 - 轻小说文库
</title></head><body>
<span style="font-size:16px"><b>Dragon Jager ～猎龙人赞歌～</b></span>
<td>小说作者：井藤きく</td>
<img src="http://img.wenku8.com/image/2/2253/2253s.jpg" border="0" width="168" />
<a href="/novel/2/2253/index.htm">小说目录</a>
</body></html>
'''

CHAPTER_HTML = '''
<html><head><title>第一卷 序章 开始结束-Dragon Jager ～猎龙人赞歌～-其他文库-轻小说文库
</title></head><body>
<div id="content">
<ul id="contentdp">本文来自 轻小说文库(http://www.wenku8.com)</ul>
&nbsp;&nbsp;&nbsp;&nbsp;巨龙摇晃着巨大的身躯。<br />
<br />
&nbsp;&nbsp;&nbsp;&nbsp;少年静静凝望。<br />
</div>
</body></html>
'''


class WritingFetcher:
    def __init__(self, payloads):
        self.payloads = iter(payloads)
        self.calls = 0

    def fetch(self, url, output, attempts=None):
        self.calls += 1
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(next(self.payloads).encode(ENCODING))
        return '200'


class UrlFetcher:
    """Serve GBK payloads keyed by request URL."""

    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def fetch(self, url, output, attempts=None):
        self.calls.append(url)
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.pages[url].encode(ENCODING))
        return '200'


def make_client(root, fetcher=None, settings=None):
    cache = CacheStore(Path(root))
    client = Wenku8Client(
        settings or DownloadSettings(source='wenku8'),
        cache, fetcher, DownloadControl(),
    )
    return client, cache


class CatalogParseTests(unittest.TestCase):
    def test_parse_catalog_two_volumes_with_chapter_order(self):
        catalog = parse_catalog(INDEX_HTML)

        self.assertEqual(len(catalog.volumes), 2)
        first, second = catalog.volumes
        self.assertEqual(first.title, '第一卷')
        self.assertEqual(second.title, '第二卷')
        self.assertEqual(
            [(c.id, c.title) for c in first.chapters],
            [('82448', '登场人物介绍'), ('82449', '序章 开始结束'),
             ('82454', '第1章 少年与少女邂逅'), ('82455', '第2章 少年与少女一贫如洗')],
        )
        self.assertEqual(
            [(c.id, c.title) for c in second.chapters],
            [('82480', '序章 在猎龙之前'), ('82481', '第1章 少年与少女启程出发'),
             ('82488', '后记')],
        )
        self.assertTrue(
            all(c.kind == ChapterKind.TEXT for c in first.chapters),
        )
        self.assertEqual(catalog.recoveries, {})

    def test_parse_catalog_without_volume_headers_uses_default_volume(self):
        html = '<table><tr><td class="ccss"><a href="11.htm">第一章</a></td></tr></table>'
        catalog = parse_catalog(html)

        self.assertEqual(len(catalog.volumes), 1)
        self.assertEqual(catalog.volumes[0].title, '全书')
        self.assertEqual(catalog.volumes[0].chapters[0].id, '11')

    def test_parse_catalog_prepends_chapters_before_first_volume(self):
        html = (
            '<table><tr><td class="ccss"><a href="10.htm">前言</a></td></tr>'
            '<tr><td class="vcss">第一卷</td></tr>'
            '<tr><td class="ccss"><a href="11.htm">第一章</a></td></tr></table>'
        )
        catalog = parse_catalog(html)

        self.assertEqual(len(catalog.volumes), 1)
        self.assertEqual(
            [c.id for c in catalog.volumes[0].chapters], ['10', '11'],
        )

    def test_parse_catalog_ignores_empty_volume_header(self):
        html = (
            '<table><tr><td class="vcss">&nbsp;</td></tr>'
            '<tr><td class="ccss"><a href="11.htm">第一章</a></td></tr></table>'
        )
        catalog = parse_catalog(html)

        self.assertEqual(len(catalog.volumes), 1)
        self.assertEqual(catalog.volumes[0].title, '全书')


class BodyExtractTests(unittest.TestCase):
    def test_extract_body_strips_ads_and_keeps_paragraphs(self):
        text = extract_body(CHAPTER_HTML)

        self.assertIsNotNone(text)
        self.assertNotIn('轻小说文库', text)
        self.assertIn('巨龙摇晃着巨大的身躯。', text)
        self.assertIn('少年静静凝望。', text)
        self.assertNotIn('<br', text)

    def test_extract_body_returns_none_without_content_div(self):
        self.assertIsNone(extract_body('<html><body>无正文容器</body></html>'))

    def test_extract_body_keeps_inline_image_position(self):
        html = (
            '<div id="content">'
            '第一段<br /><img src="https://img.example/pic.jpg"><br />第二段'
            '</div>'
        )
        text = extract_body(html, keep_images=True)

        self.assertEqual(
            [line for line in text.splitlines() if line],
            ['第一段', '[[IMG:https://img.example/pic.jpg]]', '第二段'],
        )

    def test_extract_body_skips_dead_image_host(self):
        html = (
            '<div id="content">'
            '正文<br /><img src="http://www.sky-fire.com/book/a.jpg">'
            '<img src="https://pic.live.cdn/b.jpg">'
            '</div>'
        )
        text = extract_body(html, keep_images=True)

        self.assertNotIn('sky-fire', text)
        self.assertIn('[[IMG:https://pic.live.cdn/b.jpg]]', text)

    def test_extract_body_decodes_gb18030_content(self):
        gbk_text = '巨龙摇晃着巨大的身躯。'.encode(ENCODING)
        html = ('<div id="content">' + gbk_text.decode('latin-1') + '</div>')
        encoded = html.encode('latin-1')

        self.assertIn('巨龙', encoded.decode(ENCODING))


class BookInfoParseTests(unittest.TestCase):
    def test_parse_book_info_extracts_title_author_path_and_cover(self):
        self.assertEqual(
            parse_book_info(BOOK_INFO_HTML),
            ('Dragon Jager ～猎龙人赞歌～', '井藤きく', '2',
             'http://img.wenku8.com/image/2/2253/2253s.jpg'),
        )

    def test_parse_book_info_missing_path_returns_empty(self):
        html = '<html><head><title>书名 - 作者 - 分类 - 轻小说文库</title></head></html>'
        self.assertEqual(parse_book_info(html), ('书名', '作者', '', ''))


class Wenku8ClientTests(unittest.TestCase):
    def test_catalog_resolves_novel_path_and_parses_index(self):
        fetcher = UrlFetcher({
            'https://www.wenku8.net/book/2253.htm': BOOK_INFO_HTML,
            'https://www.wenku8.net/novel/2/2253/index.htm': INDEX_HTML,
        })
        with tempfile.TemporaryDirectory() as temporary:
            client, _ = make_client(temporary, fetcher)
            catalog = client.catalog('wenku8_2253')

            self.assertEqual(len(catalog.volumes), 2)
            self.assertEqual(fetcher.calls, [
                'https://www.wenku8.net/book/2253.htm',
                'https://www.wenku8.net/novel/2/2253/index.htm',
            ])

    def test_catalog_error_when_book_page_unresolvable(self):
        fetcher = UrlFetcher({
            'https://www.wenku8.net/book/2253.htm':
                '<html><head><title>书名</title></head><body>无链接</body></html>',
        })
        with tempfile.TemporaryDirectory() as temporary:
            client, _ = make_client(temporary, fetcher)
            with self.assertRaisesRegex(CatalogError, '无法解析'):
                client.catalog('wenku8_2253')

    def test_chapter_page_reads_cached_gbk(self):
        with tempfile.TemporaryDirectory() as temporary:
            client, cache = make_client(temporary, WritingFetcher([]))
            path = cache.chapter_page_path('wenku8_2253', '82449', 1)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(complete_html(CHAPTER_HTML).encode(ENCODING))

            html = client.chapter_page('wenku8_2253', '82449', 1)

            self.assertIn('第一卷 序章', html)
            self.assertIn('巨龙', html)

    def test_iter_chapter_pages_yields_single_page(self):
        with tempfile.TemporaryDirectory() as temporary:
            client, cache = make_client(temporary, WritingFetcher([]))
            path = cache.chapter_page_path('wenku8_2253', '82449', 1)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(complete_html(CHAPTER_HTML).encode(ENCODING))

            pages = list(client.iter_chapter_pages('wenku8_2253', '82449'))

            self.assertEqual([page for page, _ in pages], [1])
            self.assertIn('巨龙', pages[0][1])

    def test_parse_page_url_valid(self):
        client, _ = make_client('unused')
        self.assertEqual(
            client.parse_page_url(
                'https://www.wenku8.net/novel/2/2253/82449.htm',
            ),
            ('wenku8_2253', '82449', 1),
        )

    def test_parse_page_url_rejects_unknown_format(self):
        client, _ = make_client('unused')
        with self.assertRaisesRegex(ValueError, 'URL 格式'):
            client.parse_page_url('https://www.wenku8.net/novel/2253.htm')

    def test_parse_metadata_uses_cached_book_info(self):
        fetcher = UrlFetcher({
            'https://www.wenku8.net/book/2253.htm': BOOK_INFO_HTML,
            'https://www.wenku8.net/novel/2/2253/82449.htm': CHAPTER_HTML,
        })
        with tempfile.TemporaryDirectory() as temporary:
            client, _ = make_client(temporary, fetcher)
            client.chapter_page('wenku8_2253', '82449', 1)

            title, author = client.parse_metadata(CHAPTER_HTML)

            self.assertEqual(title, 'Dragon Jager ～猎龙人赞歌～')
            self.assertEqual(author, '井藤きく')

    def test_illustration_page_is_absent_except_cover(self):
        client, _ = make_client('unused')
        self.assertIsNone(client.illustration_page('wenku8_2253', '82449'))
        self.assertEqual(client.parse_illustration_urls('<html></html>'), [])
        self.assertEqual(
            client.recover_catalog_chapters(
                'wenku8_2253', parse_catalog(INDEX_HTML), [],
            ),
            [],
        )

    def test_catalog_prepends_cover_illustration_chapter(self):
        fetcher = UrlFetcher({
            'https://www.wenku8.net/book/2253.htm': BOOK_INFO_HTML,
            'https://www.wenku8.net/novel/2/2253/index.htm': INDEX_HTML,
        })
        with tempfile.TemporaryDirectory() as temporary:
            client, _ = make_client(temporary, fetcher)
            catalog = client.catalog('wenku8_2253')

            cover = catalog.volumes[0].chapters[0]
            self.assertEqual(cover.kind, ChapterKind.ILLUSTRATION)
            self.assertEqual(cover.title, '封面')
            self.assertEqual(
                cover.images,
                ['http://img.wenku8.com/image/2/2253/2253s.jpg'],
            )

    def test_illustration_page_returns_synthetic_cover_html(self):
        fetcher = UrlFetcher({
            'https://www.wenku8.net/book/2253.htm': BOOK_INFO_HTML,
        })
        with tempfile.TemporaryDirectory() as temporary:
            client, _ = make_client(temporary, fetcher)
            html = client.illustration_page('wenku8_2253', 'cover')

            self.assertEqual(
                client.parse_illustration_urls(html),
                ['http://img.wenku8.com/image/2/2253/2253s.jpg'],
            )

    def test_catalog_without_cover_skips_cover_chapter(self):
        book_info = BOOK_INFO_HTML.replace(
            '<img src="http://img.wenku8.com/image/2/2253/2253s.jpg" '
            'border="0" width="168" />', '',
        )
        fetcher = UrlFetcher({
            'https://www.wenku8.net/book/2253.htm': book_info,
            'https://www.wenku8.net/novel/2/2253/index.htm': INDEX_HTML,
        })
        with tempfile.TemporaryDirectory() as temporary:
            client, _ = make_client(temporary, fetcher)
            catalog = client.catalog('wenku8_2253')

            first = catalog.volumes[0].chapters[0]
            self.assertEqual(first.kind, ChapterKind.TEXT)
            self.assertEqual(first.id, '82448')


class CacheIsolationTests(unittest.TestCase):
    def test_same_numeric_id_uses_distinct_cache_dirs_per_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = CacheStore(Path(temporary))
            store.ensure_book('204')
            store.ensure_book('wenku8_204')

            self.assertEqual(store.page_dir('204').name, '204')
            self.assertEqual(store.page_dir('wenku8_204').name, 'wenku8_204')
            self.assertNotEqual(
                store.page_dir('204'), store.page_dir('wenku8_204'),
            )

    def test_named_dirs_for_prefixed_ids_are_discovered(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pages = root / 'cache' / 'pages'
            (pages / 'wenku8_2253-猎龙人').mkdir(parents=True)
            store = CacheStore(root)

            self.assertEqual(
                store.page_dir('wenku8_2253').name, 'wenku8_2253-猎龙人',
            )
            books = store.list_books()
            self.assertEqual([book[0] for book in books], ['wenku8_2253'])

    def test_clear_book_accepts_prefixed_id(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = CacheStore(root)
            store.ensure_book('wenku8_204')
            store.ensure_book('204')

            store.clear_book('wenku8_204')

            self.assertFalse(store.page_dir('wenku8_204').exists())
            self.assertTrue(store.page_dir('204').exists())


if __name__ == '__main__':
    unittest.main()
