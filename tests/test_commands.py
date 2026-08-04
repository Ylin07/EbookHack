import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.cli import build_parser  # noqa: E402
from ebookhack.commands import command_book, command_list, run_book  # noqa: E402
from ebookhack.config import DownloadSettings  # noqa: E402
from ebookhack.errors import DownloadError  # noqa: E402
from ebookhack.models import (  # noqa: E402
    Book,
    BookPlan,
    Catalog,
    Chapter,
    DownloadFailure,
    DownloadResult,
    Volume,
)


class FakeDownloads:
    def prepare_book(
        self, novel_id, volume_indices=None, title=None, author=None,
        catalog=None,
    ):
        book_title = title or (
            '测试书' if str(novel_id) == '5027' else f'测试书{novel_id}'
        )
        return BookPlan(
            novel_id, book_title, author or '作者',
            [Volume('卷一', [Chapter.text_chapter('1', '第一章', '正文')])],
            all_volume_count=2,
        )

    def download_book(self, plan, progress, allow_partial=False):
        progress.item_done()
        return DownloadResult(
            Book(plan.id, plan.title, plan.author, plan.volumes), [],
        )


class FakeSite:
    def catalog(self, novel_id):
        return Catalog(
            [Volume('卷一', [Chapter.text_chapter('1', '第一章', '正文')])],
        )


class FakeCache:
    def __init__(self, root):
        self.root = Path(root)
        self.books = []

    def statistics(self, novel_id):
        return (1, 1)

    def output_path(self, name):
        path = self.root / 'output' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def image_dir(self, novel_id):
        return self.root / 'images'

    def list_books(self):
        return self.books

    def clear_book(self, novel_id):
        return 0


class FakePublisher:
    def publish(self, book, output_path, image_dir, on_progress=None):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text('fake', encoding='utf-8')
        return output_path


class CommandBookTests(unittest.TestCase):
    def make_runtime(self, root):
        return SimpleNamespace(
            settings=DownloadSettings(),
            cache=FakeCache(root),
            site=FakeSite(),
            downloads=FakeDownloads(),
            fetcher=SimpleNamespace(on_status=None),
            publisher_for=lambda fmt, font: FakePublisher(),
        )

    def test_command_book_publishes_html_into_its_folder(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = build_parser().parse_args(['book', '5027', '-f', 'html'])
            command_book(self.make_runtime(Path(temporary)), args)

            output = (
                Path(temporary) / 'output' / '测试书' / '测试书.html'
            )
            self.assertTrue(output.is_file())
            self.assertEqual(output.read_text(encoding='utf-8'), 'fake')

    def test_command_book_publishes_epub_flat(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = build_parser().parse_args(['book', '5027'])
            command_book(self.make_runtime(Path(temporary)), args)

            output = Path(temporary) / 'output' / '测试书.epub'
            self.assertTrue(output.is_file())

    def test_command_list_accepts_empty_library(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = build_parser().parse_args(['list'])
            command_list(self.make_runtime(Path(temporary)), args)

    def test_command_book_with_custom_output_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            target = temporary / 'custom' / 'book.html'
            args = build_parser().parse_args(
                ['book', '5027', '-f', 'html', '-o', str(target)],
            )
            command_book(self.make_runtime(temporary), args)

            self.assertTrue(target.is_file())

    def test_command_book_all_publishes_every_cached_book_as_html(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = self.make_runtime(Path(temporary))
            runtime.cache.books = [
                ('7', '缓存书七', 3, 2),
                ('9', '缓存书九', 5, 4),
            ]
            args = build_parser().parse_args(['book', 'all', '-f', 'html'])

            command_book(runtime, args)

            self.assertTrue(
                (Path(temporary) / 'output/测试书7/测试书7.html').is_file(),
            )
            self.assertTrue(
                (Path(temporary) / 'output/测试书9/测试书9.html').is_file(),
            )

    def test_command_book_all_publishes_every_cached_book_as_txt(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = self.make_runtime(Path(temporary))
            runtime.cache.books = [
                ('7', '缓存书七', 3, 2),
                ('9', '缓存书九', 5, 4),
            ]
            args = build_parser().parse_args(['book', 'all', '-f', 'txt'])

            command_book(runtime, args)

            self.assertTrue(
                (Path(temporary) / 'output/测试书7.txt').is_file(),
            )
            self.assertTrue(
                (Path(temporary) / 'output/测试书9.txt').is_file(),
            )

    def test_command_book_all_rejects_single_book_options(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = self.make_runtime(Path(temporary))
            args = build_parser().parse_args([
                'book', 'all', '-f', 'html', '-o', 'combined.html',
            ])

            with self.assertRaisesRegex(ValueError, 'book all'):
                command_book(runtime, args)

    def test_command_book_all_continues_after_one_book_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = self.make_runtime(Path(temporary))
            runtime.cache.books = [
                ('7', '失败书', 1, 0),
                ('9', '成功书', 1, 0),
            ]
            prepare_book = runtime.downloads.prepare_book

            def prepare(novel_id, *args, **kwargs):
                if novel_id == '7':
                    raise DownloadError('模拟失败')
                return prepare_book(novel_id, *args, **kwargs)

            runtime.downloads.prepare_book = prepare
            args = build_parser().parse_args(['book', 'all', '-f', 'html'])

            with self.assertRaisesRegex(DownloadError, '成功 1 本，失败 1 本'):
                command_book(runtime, args)

            self.assertTrue(
                (Path(temporary) / 'output/测试书9/测试书9.html').is_file(),
            )

    def test_download_failure_does_not_publish_without_allow_partial(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = self.make_runtime(Path(temporary))
            runtime.downloads.download_book = lambda plan, progress, **kwargs: (
                DownloadResult(
                    Book(plan.id, plan.title, plan.author, plan.volumes),
                    [DownloadFailure('卷一', '第一章', '模拟失败')],
                )
            )
            publisher = Mock()
            runtime.publisher_for = lambda fmt, font: publisher

            with self.assertRaises(DownloadError):
                run_book(runtime, '5027', quiet=True)

            publisher.publish.assert_not_called()

    def test_quiet_is_passed_to_book_progress(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = build_parser().parse_args(['book', '5027', '--quiet'])
            with patch('ebookhack.commands.ProgressUI') as progress:
                command_book(self.make_runtime(Path(temporary)), args)

            progress.assert_called_once_with(1, quiet=True)


if __name__ == '__main__':
    unittest.main()
