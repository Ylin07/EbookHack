import io
import sys
import tempfile
import unittest
from pathlib import Path

from rich.console import Console


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.cli import (  # noqa: E402
    book_target,
    build_parser,
    positive_float,
    positive_int,
    run,
    settings_from_args,
)
from ebookhack.commands import (  # noqa: E402
    book_output_name,
    display_duration,
    display_size,
    html_package_path,
)
from ebookhack.config import (  # noqa: E402
    DownloadSettings,
    load_config,
    sanitize_config,
)
from ebookhack.core import ui  # noqa: E402
from ebookhack.core.cache import (  # noqa: E402
    CacheStore,
    image_cache_name,
    safe_filename,
)
from ebookhack.core.ui import ProgressUI  # noqa: E402
from ebookhack.models import Book, Chapter, Volume  # noqa: E402


class StorageTests(unittest.TestCase):
    def test_cache_is_isolated_by_novel(self):
        store = CacheStore(Path('root'))
        root = Path('root').resolve()
        self.assertEqual(store.pages, root / 'cache/pages')
        self.assertEqual(store.images, root / 'cache/images')
        self.assertNotEqual(store.page_dir('1'), store.page_dir('2'))
        self.assertNotEqual(store.image_dir('1'), store.image_dir('2'))

    def test_image_names_do_not_collide(self):
        first = image_cache_name('https://a.example/1/cover.jpg')
        second = image_cache_name('https://b.example/2/cover.jpg')
        self.assertNotEqual(first, second)
        self.assertTrue(first.endswith('-cover.jpg'))

    def test_windows_unsafe_title_is_sanitized(self):
        self.assertEqual(safe_filename('标题:副标题?.epub'), '标题_副标题_.epub')

    def test_cache_statistics_ignore_partial_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = CacheStore(Path(temporary))
            store.ensure_book('7')
            page = store.page_dir('7') / '1_1.html'
            page.write_bytes(b'x' * 1001)
            image = store.image_dir('7') / 'image.jpg'
            image.write_bytes(b'x' * 5001)
            partial = store.image_dir('7') / 'image.jpg.part-abc'
            partial.write_bytes(b'x' * 5001)
            self.assertEqual(store.statistics('7'), (1, 1))

    def test_cache_dirs_are_renamed_with_book_title(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = CacheStore(Path(temporary))
            store.ensure_book('7')
            page = store.page_dir('7') / 'catalog.html'
            page.write_bytes(b'x' * 1001)

            store.name_book_dirs('7', '测试:书')

            named = store.pages / '7-测试_书'
            self.assertTrue(named.is_dir())
            self.assertFalse((store.pages / '7').exists())
            self.assertTrue((named / 'catalog.html').exists())
            self.assertTrue((store.images / '7-测试_书').is_dir())
            self.assertEqual(store.catalog_path('7').parent, named)

    def test_list_books_reports_pages_and_images(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = CacheStore(Path(temporary))
            store.ensure_book('7')
            store.name_book_dirs('7', '测试书')
            (store.pages / '7-测试书' / '1_1.html').write_bytes(b'x' * 1001)
            (store.images / '7-测试书' / 'a.jpg').write_bytes(b'x' * 5001)
            store.ensure_book('9')

            books = store.list_books()

            self.assertEqual(
                books, [('7', '测试书', 1, 1), ('9', '9', 0, 0)],
            )

    def test_clear_book_removes_only_that_novel(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = CacheStore(Path(temporary))
            store.ensure_book('7')
            store.name_book_dirs('7', '测试书')
            store.ensure_book('9')

            self.assertEqual(store.clear_book('7').groups, 2)
            self.assertFalse((store.pages / '7-测试书').exists())
            self.assertFalse((store.images / '7-测试书').exists())
            self.assertTrue((store.pages / '9').exists())

    def test_existing_named_cache_dir_is_reused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'cache/pages/linovelib_7-已命名').mkdir(parents=True)
            (root / 'cache/images/linovelib_7-已命名').mkdir(parents=True)

            store = CacheStore(root)
            store.ensure_book('linovelib_7')

            self.assertFalse((root / 'cache/pages/linovelib_7').exists())
            self.assertEqual(
                store.catalog_path('linovelib_7').parent,
                store.pages / 'linovelib_7-已命名',
            )
            self.assertEqual(
                store.image_dir('linovelib_7'),
                store.images / 'linovelib_7-已命名',
            )

    def test_legacy_cache_dirs_are_migrated_to_source_prefix(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'cache/pages/7-旧书').mkdir(parents=True)
            (root / 'cache/pages/9').mkdir(parents=True)
            (root / 'cache/images/7-旧书').mkdir(parents=True)
            (root / 'cache/images/9').mkdir(parents=True)

            store = CacheStore(root)

            self.assertTrue(
                (root / 'cache/pages/linovelib_7-旧书').is_dir(),
            )
            self.assertTrue((root / 'cache/pages/linovelib_9').is_dir())
            self.assertEqual(
                store.page_dir('linovelib_7').name, 'linovelib_7-旧书',
            )
            # 已迁移目录幂等：再次构造不会重复加前缀
            CacheStore(root)
            self.assertFalse(
                (root / 'cache/pages/linovelib_linovelib_7').exists(),
            )


class ModelTests(unittest.TestCase):
    def test_statistics_count_unique_images_and_missing(self):
        book = Book('7', '书', '作者', [Volume('卷一', [
            Chapter.text_chapter(
                '1', '正文', '正文\n[[IMG:a.jpg]]\n[[IMG:a.jpg]]',
            ),
            Chapter.illustration('2', '插图', ['a.jpg', 'b.jpg']),
            Chapter.missing('missing_1', '缺章', '说明'),
        ])])
        self.assertEqual(book.statistics(), (1, 1, 2))
        self.assertEqual(book.image_names(), ['a.jpg', 'b.jpg'])


class CliTests(unittest.TestCase):
    def test_book_accepts_all_as_batch_target(self):
        args = build_parser().parse_args(['book', 'all', '-f', 'html'])
        self.assertEqual(args.nid, 'all')
        self.assertEqual(args.format, 'html')
        self.assertEqual(book_target('ALL'), 'all')

    def test_clear_accepts_only_cache_targets_and_book_ids(self):
        parser = build_parser()
        args = parser.parse_args(['clear', '204', '--dry-run'])
        self.assertEqual(args.what, ['linovelib_204'])
        prefixed = parser.parse_args(['clear', 'wenku8_204', '--dry-run'])
        self.assertEqual(prefixed.what, ['wenku8_204'])
        self.assertTrue(args.dry_run)
        with self.assertRaises(SystemExit):
            parser.parse_args(['clear', 'root', '--yes'])

    def test_whole_book_default_name_has_no_none_volume(self):
        self.assertEqual(book_output_name('测试书'), '测试书.epub')
        self.assertNotIn('None', book_output_name('测试书'))
        self.assertEqual(
            book_output_name('测试书', file_format='pdf'), '测试书.pdf',
        )
        self.assertEqual(
            book_output_name('测试书', file_format='txt'), '测试书.txt',
        )

    def test_html_output_is_packaged_in_its_own_folder(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = CacheStore(root)
            self.assertEqual(
                html_package_path(store, '书名.html'),
                root / 'output/web/书名/书名.html',
            )

    def test_output_path_groups_by_format(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = CacheStore(root)
            self.assertEqual(
                store.output_path('书.txt', 'txt'),
                root / 'output/txt/书.txt',
            )
            self.assertEqual(
                store.output_path('书.epub', 'epub'),
                root / 'output/epub/书.epub',
            )
            self.assertEqual(
                store.output_path('书.pdf', 'pdf'),
                root / 'output/pdf/书.pdf',
            )
            self.assertEqual(
                store.output_path('书.html', 'html'),
                root / 'output/web/书.html',
            )
            # 未知格式回退到 output/ 根目录
            self.assertEqual(
                store.output_path('out.txt'), root / 'output/out.txt',
            )

    def test_legacy_output_files_are_migrated_to_format_dirs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            out = root / 'output'
            out.mkdir()
            (out / '书.epub').write_bytes(b'e')
            (out / '书.txt').write_bytes(b't')
            (out / '书.pdf').write_bytes(b'p')
            (out / '散页.html').write_bytes(b'h')
            (out / '书' / 'images').mkdir(parents=True)
            (out / '书' / '书.html').write_bytes(b'h2')
            (out / 'bookshelf_files').mkdir()

            CacheStore(root)

            self.assertTrue((out / 'epub/书.epub').is_file())
            self.assertTrue((out / 'txt/书.txt').is_file())
            self.assertTrue((out / 'pdf/书.pdf').is_file())
            self.assertTrue((out / 'web/散页.html').is_file())
            self.assertTrue((out / 'web/书/书.html').is_file())
            self.assertTrue((out / 'web/bookshelf_files').is_dir())

    def test_pdf_is_available_for_book_and_chapter(self):
        parser = build_parser()
        book = parser.parse_args(['book', '7', '--format', 'pdf'])
        chapter = parser.parse_args(['chapter', '7', '11', '-f', 'pdf'])
        self.assertEqual(book.format, 'pdf')
        self.assertEqual(chapter.format, 'pdf')

    def test_html_is_available_for_book_and_chapter(self):
        parser = build_parser()
        book = parser.parse_args(['book', '7', '-f', 'html'])
        chapter = parser.parse_args(['chapter', '7', '11', '-f', 'html'])
        self.assertEqual(book.format, 'html')
        self.assertEqual(chapter.format, 'html')

    def test_txt_is_available_for_book_and_chapter(self):
        parser = build_parser()
        book = parser.parse_args(['book', '7', '-f', 'txt'])
        chapter = parser.parse_args(['chapter', '7', '11', '-f', 'txt'])
        self.assertEqual(book.format, 'txt')
        self.assertEqual(chapter.format, 'txt')

    def test_pdf_font_is_rejected_for_epub(self):
        args = build_parser().parse_args([
            'book', '7', '--pdf-font', 'font.ttf',
        ])
        with self.assertRaisesRegex(ValueError, '--format pdf'):
            run(args, runtime=None)

    def test_non_positive_cli_values_are_rejected(self):
        with self.assertRaises(Exception):
            positive_int('0')
        with self.assertRaises(Exception):
            positive_float('-0.1')

    def test_log_display_helpers_are_compact(self):
        self.assertEqual(display_size(1024 * 1024), '1.0 MB')
        self.assertEqual(display_duration(125), '02:05')

    def test_cli_overrides_return_new_immutable_settings(self):
        defaults = DownloadSettings()
        args = type('Args', (), {
            'workers': 4, 'delay': 0.5, 'image_delay': 0.25,
        })()
        configured = settings_from_args(args, defaults)
        self.assertEqual(configured.workers, 4)
        self.assertEqual(configured.page_rate, 2.0)
        self.assertEqual(configured.image_rate, 4.0)
        self.assertEqual(defaults.workers, 4)

    def test_pace_presets_map_to_channel_rates(self):
        settings = DownloadSettings()
        fast = settings.with_cli_overrides(pace='fast')
        self.assertEqual((fast.page_rate, fast.image_rate), (20.0, 50.0))
        conservative = settings.with_cli_overrides(pace='conservative')
        self.assertEqual(
            (conservative.page_rate, conservative.image_rate), (2.0, 5.0),
        )
        # 显式 delay 按通道覆盖 pace 预设
        mixed = settings.with_cli_overrides(pace='fast', page_delay=0.5)
        self.assertEqual((mixed.page_rate, mixed.image_rate), (2.0, 50.0))
        with self.assertRaises(ValueError):
            settings.with_cli_overrides(pace='turbo')

    def test_image_delay_alias_is_accepted(self):
        parser = build_parser()
        old = parser.parse_args(['book', '7', '--img-delay', '0.5'])
        new = parser.parse_args(['book', '7', '--image-delay', '0.25'])
        self.assertEqual(old.image_delay, 0.5)
        self.assertEqual(new.image_delay, 0.25)

    def test_config_file_is_loaded_and_sanitized(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'config.json').write_text(
                '{"pace": "fast", "format": "pdf", "source": "wenku8", '
                '"workers": 8, "bogus": 1}',
                encoding='utf-8',
            )
            config = sanitize_config(load_config(root))
            self.assertEqual(config, {'pace': 'fast', 'format': 'pdf',
                                      'source': 'wenku8', 'workers': 8})

    def test_missing_and_malformed_config_yield_empty(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertEqual(load_config(root), {})
            (root / 'config.json').write_text('not json', encoding='utf-8')
            self.assertEqual(load_config(root), {})
            (root / 'config.json').write_text('[1, 2]', encoding='utf-8')
            self.assertEqual(load_config(root), {})

    def test_sanitize_config_drops_invalid_values(self):
        config = sanitize_config({
            'pace': 'turbo', 'source': 'bogus', 'format': 'mobi',
            'workers': -1, 'image_workers': 'six',
        })
        self.assertEqual(config, {})


class ProgressUITests(unittest.TestCase):
    def console(self, stream, force_terminal=False):
        return Console(
            file=stream,
            force_terminal=force_terminal,
            color_system='standard' if force_terminal else None,
            theme=ui.THEME,
            highlight=False,
        )

    def test_non_tty_progress_is_compact_and_has_no_ansi_codes(self):
        stream = io.StringIO()
        progress = ProgressUI(total=2, console=self.console(stream))
        progress.item_done()
        progress.item_failed()
        progress.done()
        output = stream.getvalue()
        self.assertIn('下载', output)
        self.assertIn('2/2 个条目', output)
        self.assertNotIn('\x1b[', output)
        self.assertNotIn('第一章', output)

    def test_failure_uses_red_terminal_outcome(self):
        stream = io.StringIO()
        progress = ProgressUI(
            total=1, console=self.console(stream, force_terminal=True),
        )
        progress.item_failed()
        self.assertEqual(progress.bar_column.finished_style, 'bright_red')
        self.assertIn('bright_red', progress.spinner_column.finished_text)
        progress.done()

    def test_packaging_progress_uses_its_own_label(self):
        stream = io.StringIO()
        progress = ProgressUI(
            total=4, console=self.console(stream), label='打包', unit='步',
        )
        progress.set_progress(4)
        progress.done()
        self.assertIn('打包', stream.getvalue())
        self.assertIn('4/4 步', stream.getvalue())

    def test_quiet_progress_writes_nothing(self):
        stream = io.StringIO()
        progress = ProgressUI(
            total=1, console=self.console(stream), quiet=True,
        )
        progress.item_done()
        progress.page('1', 1)
        progress.done()
        self.assertEqual(stream.getvalue(), '')


if __name__ == '__main__':
    unittest.main()
