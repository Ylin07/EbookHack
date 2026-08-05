import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.cli import build_parser  # noqa: E402
from ebookhack.commands import (  # noqa: E402
    command_book,
    command_clear,
    command_list,
)
from ebookhack.config import DownloadSettings  # noqa: E402
from ebookhack.core.cache import CacheStore  # noqa: E402
from ebookhack.errors import DownloadError  # noqa: E402
from ebookhack.runtime import ApplicationRuntime  # noqa: E402


def complete_html(html):
    """Pad a fixture past the cache completeness threshold."""
    return f'{html}\n<!-- {"x" * 1100} -->'


def seed_cached_book(
    root, novel_id, title, author='作者', *, missing_chapter=None,
):
    """Create realistic cached site pages without replacing app services."""
    store = CacheStore(root)
    cache_id = f'linovelib_{novel_id}'
    store.ensure_book(cache_id)
    catalog = ''.join((
        f'<h2><a href="/novel/{novel_id}/vol_1.html">卷一</a></h2>',
        f'<li><a href="/novel/{novel_id}/11.html">第一章</a></li>',
        f'<h2><a href="/novel/{novel_id}/vol_2.html">卷二</a></h2>',
        f'<li><a href="/novel/{novel_id}/21.html">第二章</a></li>',
    ))
    store.catalog_path(cache_id).write_text(
        complete_html(catalog), encoding='utf-8',
    )
    chapters = (
        ('11', '第一卷正文'),
        ('21', '第二卷正文'),
    )
    for chapter_id, body in chapters:
        if chapter_id == missing_chapter:
            continue
        page = (
            '<script>var ReadParams={'
            f"articlename:'{title}',author:'{author}'"
            '};</script>'
            '<div id="TextContent" class="TextContent">'
            f'<p>{body}第一段</p><p>{body}第二段</p>'
            '</div></div>'
        )
        store.chapter_page_path(cache_id, chapter_id, 1).write_text(
            complete_html(page), encoding='utf-8',
        )


def seed_invalid_catalog(root, novel_id):
    store = CacheStore(root)
    store.ensure_book(f'linovelib_{novel_id}')
    store.catalog_path(f'linovelib_{novel_id}').write_text(
        complete_html('<html><body>站点结构已变更</body></html>'),
        encoding='utf-8',
    )


def forbid_network(runtime, status=None):
    calls = []

    def fetch(url, path, *args, **kwargs):
        calls.append((url, path))
        if status is None:
            raise AssertionError(f'测试不应访问网络: {url}')
        return status

    runtime.fetcher.fetch = fetch
    return calls


class CommandClearTests(unittest.TestCase):
    @staticmethod
    def make_runtime(root):
        return SimpleNamespace(cache=CacheStore(root))

    @staticmethod
    def seed(store):
        store.ensure_book('7')
        store.name_book_dirs('7', '测试书')
        (store.page_dir('7') / '1.html').write_bytes(b'x' * 1200)
        (store.image_dir('7') / '1.jpg').write_bytes(b'x' * 5200)

    def test_clear_without_target_does_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = self.make_runtime(Path(temporary))
            self.seed(runtime.cache)
            args = build_parser().parse_args(['clear'])

            command_clear(runtime, args)

            self.assertTrue(runtime.cache.page_dir('7').exists())
            self.assertTrue(runtime.cache.image_dir('7').exists())

    def test_bulk_clear_requires_yes_after_preview(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = self.make_runtime(Path(temporary))
            self.seed(runtime.cache)
            args = build_parser().parse_args(['clear', 'pages'])

            with self.assertRaisesRegex(ValueError, '--yes'):
                command_clear(runtime, args)

            self.assertTrue(runtime.cache.page_dir('7').exists())

    def test_dry_run_and_confirmed_clear_stay_inside_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime = self.make_runtime(root)
            self.seed(runtime.cache)
            sentinel = root / 'source.txt'
            sentinel.write_text('keep', encoding='utf-8')
            output = root / 'output' / 'book.txt'
            output.parent.mkdir()
            output.write_text('keep', encoding='utf-8')

            preview = build_parser().parse_args(['clear', 'all', '--dry-run'])
            command_clear(runtime, preview)
            self.assertTrue(runtime.cache.page_dir('7').exists())

            confirmed = build_parser().parse_args(['clear', 'all', '--yes'])
            command_clear(runtime, confirmed)

            self.assertFalse(runtime.cache.page_dir('7').exists())
            self.assertFalse(runtime.cache.image_dir('7').exists())
            self.assertTrue(sentinel.is_file())
            self.assertTrue(output.is_file())

    def test_cache_layer_rejects_arbitrary_clear_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = CacheStore(root)
            sentinel = root / 'source.txt'
            sentinel.write_text('keep', encoding='utf-8')

            with self.assertRaisesRegex(ValueError, '不允许清理'):
                store.clear(['root'])
            with self.assertRaisesRegex(ValueError, '无效的小说 ID'):
                store.clear_book('../output')

            self.assertTrue(sentinel.is_file())


class CommandBookTests(unittest.TestCase):
    def test_command_book_exports_real_txt_html_and_epub(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            seed_cached_book(root, '5027', '测试书')
            with ApplicationRuntime.create(paths=root) as runtime:
                calls = forbid_network(runtime)
                for file_format in ('txt', 'html', 'epub'):
                    args = build_parser().parse_args([
                        'book', '5027', '-f', file_format, '--quiet',
                    ])
                    command_book(runtime, args)

            text = (root / 'output' / 'txt' / '测试书.txt').read_text(
                encoding='utf-8',
            )
            self.assertIn('《测试书》', text)
            self.assertIn('作者：作者', text)
            self.assertIn('第二卷正文第二段', text)

            html = (
                root / 'output' / 'web' / '测试书' / '测试书.html'
            ).read_text(encoding='utf-8')
            first_chapter = (
                root / 'output' / 'web' / '测试书' / 'chapters' / 'chapter_001_001.html'
            ).read_text(encoding='utf-8')
            second_chapter = (
                root / 'output' / 'web' / '测试书' / 'chapters' / 'chapter_002_001.html'
            ).read_text(encoding='utf-8')
            self.assertTrue(html.startswith('<!DOCTYPE html>'))
            self.assertIn('<h1>测试书</h1>', html)
            self.assertIn('href="chapters/chapter_001_001.html"', html)
            self.assertIn('href="assets/reader.css"', html)
            self.assertTrue(
                (root / 'output' / 'web' / '测试书' / 'assets' / 'reader.js').exists(),
            )
            self.assertIn('<p>第一卷正文第一段</p>', first_chapter)
            self.assertIn('<p>第二卷正文第二段</p>', second_chapter)

            epub_path = root / 'output' / 'epub' / '测试书.epub'
            with zipfile.ZipFile(epub_path) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(
                    archive.read('mimetype'), b'application/epub+zip',
                )
                chapter = archive.read('OEBPS/chap_21.xhtml').decode('utf-8')
                self.assertIn('第二卷正文第二段', chapter)
            self.assertEqual(calls, [])

    def test_command_list_accepts_empty_library(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = build_parser().parse_args(['list'])
            runtime = SimpleNamespace(cache=CacheStore(temporary))

            command_list(runtime, args)

    def test_command_book_honors_custom_output_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            seed_cached_book(root, '5027', '测试书')
            target = root / 'custom' / 'book.html'
            args = build_parser().parse_args(
                ['book', '5027', '-f', 'html', '-o', str(target)],
            )
            with ApplicationRuntime.create(paths=root) as runtime:
                forbid_network(runtime)
                command_book(runtime, args)

            self.assertTrue(target.is_file())
            self.assertIn(
                'href="chapters/chapter_001_001.html"',
                target.read_text(encoding='utf-8'),
            )
            self.assertIn(
                '第一卷正文',
                (root / 'custom' / 'chapters' / 'chapter_001_001.html').read_text(
                    encoding='utf-8',
                ),
            )

    def test_command_book_all_exports_every_cached_book_as_txt(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            seed_cached_book(root, '7', '测试书七')
            seed_cached_book(root, '9', '测试书九')
            args = build_parser().parse_args([
                'book', 'all', '-f', 'txt', '--quiet',
            ])
            with ApplicationRuntime.create(paths=root) as runtime:
                calls = forbid_network(runtime)
                command_book(runtime, args)

            for title in ('测试书七', '测试书九'):
                output = root / 'output' / 'txt' / f'{title}.txt'
                self.assertIn(f'《{title}》', output.read_text(encoding='utf-8'))
            self.assertEqual(calls, [])

    def test_command_book_all_rejects_single_book_options(self):
        args = build_parser().parse_args([
            'book', 'all', '-f', 'html', '-o', 'combined.html',
        ])

        with self.assertRaisesRegex(ValueError, 'book all'):
            command_book(None, args)

    def test_command_book_all_continues_after_one_book_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            seed_invalid_catalog(root, '7')
            seed_cached_book(root, '9', '成功书')
            args = build_parser().parse_args([
                'book', 'all', '-f', 'txt', '--quiet',
            ])
            with ApplicationRuntime.create(paths=root) as runtime:
                calls = forbid_network(runtime)
                with self.assertRaisesRegex(
                    DownloadError, '成功 1 本，失败 1 本',
                ):
                    command_book(runtime, args)

            self.assertIn(
                '第二卷正文',
                (root / 'output' / 'txt' / '成功书.txt').read_text(encoding='utf-8'),
            )
            self.assertEqual(calls, [])

    def test_download_failure_does_not_publish_without_allow_partial(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            seed_cached_book(
                root, '5027', '测试书', missing_chapter='21',
            )
            args = build_parser().parse_args([
                'book', '5027', '-f', 'txt', '--quiet',
            ])
            settings = DownloadSettings(attempts=1)
            with ApplicationRuntime.create(
                settings=settings, paths=root,
            ) as runtime:
                calls = forbid_network(runtime, status='404')
                with self.assertRaises(DownloadError):
                    command_book(runtime, args)

            self.assertEqual(len(calls), 1)
            self.assertFalse((root / 'output' / 'txt' / '测试书.txt').exists())


if __name__ == '__main__':
    unittest.main()
