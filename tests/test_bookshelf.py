import io
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.bookshelf import (  # noqa: E402
    _extract_epub_meta,
    _extract_html_meta,
    _extract_pdf_meta,
    _find_cover_href,
    display_size,
    generate_bookshelf,
    scan_books,
)
from ebookhack.cli import build_parser  # noqa: E402
from ebookhack.commands import command_bookshelf  # noqa: E402
from ebookhack.core.cache import CacheStore  # noqa: E402


def _make_minimal_epub(path, title='测试书', author='作者', cover_name=None):
    """Write a minimal valid EPUB to *path* for metadata extraction tests."""
    container = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" '
        'media-type="application/oebps-package+xml"/></rootfiles></container>'
    )
    cover_item = (
        f'<item id="cover-img" href="{cover_name}" '
        'media-type="image/jpeg" properties="cover-image"/>'
    ) if cover_name else ''
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:title>{title}</dc:title>'
        f'<dc:creator>{author}</dc:creator>'
        '<dc:language>zh-CN</dc:language></metadata>'
        f'<manifest>{cover_item}</manifest>'
        '<spine toc="ncx"/>'
        '</package>'
    )
    with zipfile.ZipFile(path, 'w') as zf:
        zf.writestr('mimetype', 'application/epub+zip')
        zf.writestr('META-INF/container.xml', container)
        zf.writestr('OEBPS/content.opf', opf)
        if cover_name:
            zf.writestr(f'OEBPS/{cover_name}', b'\xff\xd8\xff\xe0\x00\x10JFIF')


def _make_html_book(html_dir, title='HTML测试书', with_image=False):
    """Create an HTML fixture with an optional images/ sibling directory."""
    html_dir = Path(html_dir)
    html_dir.mkdir(parents=True, exist_ok=True)
    html_file = html_dir / f'{title}.html'
    cover_meta = (
        '<meta name="cover" content="images/cover.jpg"/>'
        if with_image else ''
    )
    html_file.write_text(
        f'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"/>'
        f'{cover_meta}<title>{title}</title></head>'
        '<body><p>正文内容</p></body></html>',
        encoding='utf-8',
    )
    if with_image:
        images_dir = html_dir / 'images'
        images_dir.mkdir(parents=True, exist_ok=True)
        (images_dir / 'cover.jpg').write_bytes(
            b'\xff\xd8\xff\xe0\x00\x10JFIF\x00',
        )
    return html_file


def _make_structured_html_book(html_dir, title='结构化书'):
    """Create a chapter-split HTML package fixture."""
    html_dir = Path(html_dir)
    html_dir.mkdir(parents=True, exist_ok=True)
    (html_dir / 'assets').mkdir()
    chapters = html_dir / 'chapters'
    chapters.mkdir()
    (html_dir / 'images').mkdir()
    entry = html_dir / f'{title}.html'
    entry.write_text(
        '<!DOCTYPE html><html><head><meta charset="utf-8"/>'
        '<meta name="ebookhack-role" content="book"/>'
        '<meta name="author" content="作者"/>'
        f'<title>{title}</title></head><body>'
        '<a href="chapters/chapter_001_001.html">第一章</a>'
        '</body></html>',
        encoding='utf-8',
    )
    (chapters / 'chapter_001_001.html').write_text(
        '<!DOCTYPE html><html><head><meta charset="utf-8"/>'
        '<meta name="ebookhack-role" content="chapter"/>'
        f'<title>第一章 - {title}</title></head><body>正文</body></html>',
        encoding='utf-8',
    )
    return entry


class DisplaySizeTests(unittest.TestCase):
    def test_bytes(self):
        self.assertEqual(display_size(0), '0 B')
        self.assertEqual(display_size(500), '500 B')

    def test_kilobytes(self):
        self.assertEqual(display_size(2048), '2.0 KB')

    def test_megabytes(self):
        self.assertEqual(display_size(3 * 1024 * 1024), '3.0 MB')

    def test_gigabytes(self):
        self.assertEqual(display_size(2 * 1024 * 1024 * 1024), '2.0 GB')


class ScanBooksTests(unittest.TestCase):
    def test_empty_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            books = scan_books(tmp)
            self.assertEqual(books, [])

    def test_nonexistent_directory(self):
        books = scan_books('/nonexistent/path/12345')
        self.assertEqual(books, [])

    def test_finds_epub_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            epub = Path(tmp) / 'test.epub'
            _make_minimal_epub(epub, '测试书', '作者')
            pdf = Path(tmp) / 'test.pdf'
            pdf.write_text('fake pdf', encoding='utf-8')

            books = scan_books(tmp)
            self.assertEqual(len(books), 2)
            formats = {b['format'] for b in books}
            self.assertIn('EPUB', formats)
            self.assertIn('PDF', formats)

    def test_skips_non_book_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'readme.txt').write_text('hello', encoding='utf-8')
            (Path(tmp) / 'image.png').write_bytes(b'\x89PNG')

            books = scan_books(tmp)
            self.assertEqual(books, [])

    def test_recursive_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            sub = Path(tmp) / 'subdir'
            sub.mkdir()
            epub = sub / 'book.epub'
            _make_minimal_epub(epub, '嵌套书', '作者')

            books = scan_books(tmp)
            self.assertEqual(len(books), 1)

    def test_chapter_split_html_package_counts_as_one_book(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = _make_structured_html_book(Path(tmp) / 'book')

            books = scan_books(tmp)

            self.assertEqual(len(books), 1)
            self.assertEqual(books[0]['title'], '结构化书')
            self.assertEqual(Path(books[0]['path']), entry)


class EpubMetaTests(unittest.TestCase):
    def test_extracts_title_and_author(self):
        with tempfile.TemporaryDirectory() as tmp:
            epub = Path(tmp) / 'book.epub'
            _make_minimal_epub(epub, '轻小说标题', '作者名')

            meta = _extract_epub_meta(epub)
            self.assertEqual(meta['title'], '轻小说标题')
            self.assertEqual(meta['author'], '作者名')
            self.assertEqual(meta['format'], 'EPUB')

    def test_falls_back_to_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            epub = Path(tmp) / 'fallen.epub'
            # Create a zip without a proper OPF
            with zipfile.ZipFile(epub, 'w') as zf:
                zf.writestr('mimetype', 'application/epub+zip')

            meta = _extract_epub_meta(epub)
            self.assertEqual(meta['title'], 'fallen')

    def test_extracts_cover_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            epub = Path(tmp) / 'with_cover.epub'
            _make_minimal_epub(epub, '有封面', '作者', cover_name='cover.jpg')

            meta = _extract_epub_meta(epub)
            self.assertIn('cover_source', meta)
            self.assertEqual(meta['cover_source'][0], 'epub')
            self.assertEqual(meta['cover_source'][2], 'cover.jpg')

    def test_no_cover_when_no_cover_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            epub = Path(tmp) / 'no_cover.epub'
            _make_minimal_epub(epub, '无封面', '作者')

            meta = _extract_epub_meta(epub)
            self.assertNotIn('cover_source', meta)


class FindCoverHrefTests(unittest.TestCase):
    def test_finds_cover_image_properties_first(self):
        opf = (
            '<item id="cover" properties="cover-image" href="images/cover.jpg"'
            ' media-type="image/jpeg"/>'
        )
        self.assertEqual(_find_cover_href(opf), 'images/cover.jpg')

    def test_finds_cover_image_href_first(self):
        opf = (
            '<item id="cover" href="images/cover.png"'
            ' properties="cover-image" media-type="image/png"/>'
        )
        self.assertEqual(_find_cover_href(opf), 'images/cover.png')

    def test_no_cover_returns_none(self):
        opf = '<item id="x" href="x.jpg" media-type="image/jpeg"/>'
        self.assertIsNone(_find_cover_href(opf))


class HtmlMetaTests(unittest.TestCase):
    def test_extracts_title_from_title_tag(self):
        with tempfile.TemporaryDirectory() as tmp:
            html = Path(tmp) / 'book.html'
            html.write_text(
                '<!DOCTYPE html><html><head>'
                '<title>一本书的标题</title></head><body></body></html>',
                encoding='utf-8',
            )

            meta = _extract_html_meta(html)
            self.assertEqual(meta['title'], '一本书的标题')
            self.assertEqual(meta['format'], 'HTML')

    def test_falls_back_to_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            html = Path(tmp) / 'untitled.html'
            html.write_text('<html></html>', encoding='utf-8')

            meta = _extract_html_meta(html)
            self.assertEqual(meta['title'], 'untitled')

    def test_finds_declared_cover(self):
        with tempfile.TemporaryDirectory() as tmp:
            html_dir = Path(tmp) / 'mybook'
            html_dir.mkdir()
            html_file = _make_html_book(html_dir, '有图的书', with_image=True)

            meta = _extract_html_meta(html_file)
            self.assertIn('cover_source', meta)
            self.assertEqual(meta['cover_source'][0], 'file')

    def test_uses_declared_cover_and_author_instead_of_first_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            book_dir = Path(tmp)
            images_dir = book_dir / 'images'
            images_dir.mkdir()
            wrong = images_dir / '000-first.jpg'
            right = images_dir / 'real-cover.jpg'
            wrong.write_bytes(b'wrong')
            right.write_bytes(b'right')
            html = book_dir / 'book.html'
            html.write_text(
                '<html><head><title>正确标题</title>'
                '<meta name="author" content="正确作者"/>'
                '<meta name="cover" content="images/real-cover.jpg"/>'
                '</head><body></body></html>',
                encoding='utf-8',
            )

            meta = _extract_html_meta(html)

            self.assertEqual(meta['author'], '正确作者')
            self.assertEqual(Path(meta['cover_source'][1]), right)

    def test_does_not_guess_a_random_illustration_as_cover(self):
        with tempfile.TemporaryDirectory() as tmp:
            book_dir = Path(tmp)
            images_dir = book_dir / 'images'
            images_dir.mkdir()
            (images_dir / '001-illustration.jpg').write_bytes(b'image')
            html = book_dir / 'book.html'
            html.write_text('<html><title>无封面书</title></html>', encoding='utf-8')

            self.assertNotIn('cover_source', _extract_html_meta(html))

    def test_does_not_use_legacy_reader_image_without_cover_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            book_dir = Path(tmp)
            images_dir = book_dir / 'images'
            images_dir.mkdir()
            (images_dir / 'hashed-image-name.jpg').write_bytes(b'cover')
            html = book_dir / 'book.html'
            html.write_text(
                '<html><title>旧版书籍</title><body>'
                '<div class="titlepage"><h1>旧版书籍</h1></div>'
                '<img src="images/hashed-image-name.jpg"/>'
                '</body></html>',
                encoding='utf-8',
            )

            self.assertNotIn('cover_source', _extract_html_meta(html))

    def test_ignores_declared_chapter_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            chapter = Path(tmp) / 'chapter.html'
            chapter.write_text(
                '<html><head><meta name="ebookhack-role" content="chapter"/>'
                '<title>第一章</title></head></html>',
                encoding='utf-8',
            )

            self.assertIsNone(_extract_html_meta(chapter))


class PdfMetaTests(unittest.TestCase):
    def test_uses_filename_as_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / 'mybook.pdf'
            pdf.write_text('fake pdf content', encoding='utf-8')

            meta = _extract_pdf_meta(pdf)
            self.assertEqual(meta['title'], 'mybook')
            self.assertEqual(meta['format'], 'PDF')
            self.assertNotIn('cover_source', meta)


class GenerateBookshelfTests(unittest.TestCase):
    def test_generates_html_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # Create a fake EPUB
            epub = tmp / 'book.epub'
            _make_minimal_epub(epub, '测试书', '作者名')

            books = scan_books(str(tmp))
            output = tmp / 'bookshelf.html'
            result = generate_bookshelf(books, output)

            self.assertTrue(result.is_file())
            content = result.read_text(encoding='utf-8')
            self.assertIn('测试书', content)
            self.assertIn('作者名', content)
            self.assertIn('EPUB', content)
            self.assertIn('EbookHack', content)

    def test_book_links_are_relative_to_shelf(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp) / 'output'
            book = _make_html_book(output_dir / '测试书', '测试书')
            shelf = output_dir / 'bookshelf.html'

            content = generate_bookshelf(
                scan_books(output_dir), shelf,
            ).read_text(encoding='utf-8')

            href = re.search(r'<a class="card" href="([^"]+)"', content).group(1)
            self.assertFalse(href.startswith('file:'))
            self.assertEqual(
                (shelf.parent / unquote(href)).resolve(), book.resolve(),
            )

    def test_empty_books_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'empty.html'
            result = generate_bookshelf([], output)

            self.assertTrue(result.is_file())
            content = result.read_text(encoding='utf-8')
            self.assertIn('共 0 本书', content)

    def test_creates_covers_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            epub = tmp / 'book.epub'
            _make_minimal_epub(epub, '有封面', '作者', cover_name='cover.jpg')

            books = scan_books(str(tmp))
            output = tmp / 'shelf.html'
            result = generate_bookshelf(books, output)

            covers_dir = output.parent / 'bookshelf_files'
            self.assertTrue(covers_dir.is_dir())

    def test_renders_multiple_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            epub = tmp / 'a.epub'
            _make_minimal_epub(epub, '书A', '作者A')
            pdf = tmp / 'b.pdf'
            pdf.write_text('pdf', encoding='utf-8')

            books = scan_books(str(tmp))
            output = tmp / 'multi.html'
            content = generate_bookshelf(books, output).read_text('utf-8')

            self.assertIn('书A', content)
            self.assertIn('EPUB', content)
            self.assertIn('PDF', content)

    def test_cover_cache_is_stable_and_refreshed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            html = tmp / 'book.html'
            html.write_text('<title>测试书</title>', encoding='utf-8')
            cover = tmp / 'cover.jpg'
            cover.write_bytes(b'old-cover')
            book = {
                'title': '测试书', 'author': '作者', 'format': 'HTML',
                'path': str(html), 'size': html.stat().st_size,
                'cover_source': ('file', str(cover)),
            }
            output = tmp / 'bookshelf.html'

            first = generate_bookshelf([book], output).read_text('utf-8')
            cached = list((tmp / 'bookshelf_files').glob('cover-*.jpg'))
            self.assertEqual(len(cached), 1)
            self.assertIn(cached[0].name, first)

            cover.write_bytes(b'new-cover')
            second = generate_bookshelf([book], output).read_text('utf-8')
            self.assertIn(cached[0].name, second)
            self.assertEqual(cached[0].read_bytes(), b'new-cover')

    def test_bookshelf_uses_quiet_reader_styling(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'bookshelf.html'
            content = generate_bookshelf([], output).read_text('utf-8')

            self.assertIn('object-fit:contain', content)
            self.assertIn('--font-reading:', content)
            self.assertIn(
                'grid-template-columns:repeat(2,minmax(0,1fr))',
                content,
            )
            self.assertIn('@media (min-width:480px)', content)
            self.assertIn('@media (min-width:601px)', content)
            self.assertIn('@media (max-width:300px)', content)
            self.assertNotIn('📚', content)
            self.assertNotIn('🌙', content)


class CliParserTests(unittest.TestCase):
    def test_bookshelf_subcommand_exists(self):
        parser = build_parser()
        args = parser.parse_args(['bookshelf'])
        self.assertEqual(args.cmd, 'bookshelf')
        self.assertEqual(args.dir, 'output')
        self.assertEqual(args.output, 'web/bookshelf.html')

    def test_bookshelf_custom_dir_and_output(self):
        parser = build_parser()
        args = parser.parse_args(
            ['bookshelf', '--dir', '/my/books', '-o', '/out/shelf.html'],
        )
        self.assertEqual(args.dir, '/my/books')
        self.assertEqual(args.output, '/out/shelf.html')
        with self.assertRaises(SystemExit):
            parser.parse_args(['bookshelf', '-d', '/my/books'])


class CommandBookshelfTests(unittest.TestCase):
    def make_runtime(self, root):
        return SimpleNamespace(cache=CacheStore(root))

    def test_reports_empty_on_missing_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = self.make_runtime(tmp)
            args = SimpleNamespace(
                dir='/nonexistent/path/xyz',
                output='out.html',
            )
            with patch('ebookhack.commands.stage') as stage_mock:
                command_bookshelf(runtime, args)
            # Check that stage was called with the directory-not-found message
            found = any(
                call_args[0][0] == '书架'
                and '不存在' in call_args[0][1]
                for call_args in stage_mock.call_args_list
            )
            self.assertTrue(found, 'Expected stage call reporting missing directory')

    def test_generates_bookshelf_from_default_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # Create output/ with an HTML book
            output_dir = tmp / 'output'
            output_dir.mkdir()
            _make_html_book(output_dir / '测试书', '测试书')

            runtime = self.make_runtime(tmp)
            args = SimpleNamespace(dir='output', output='web/bookshelf.html')

            with patch('ebookhack.commands.stage') as stage_mock:
                command_bookshelf(runtime, args)

            # Check that the bookshelf HTML was created inside output/
            shelf = tmp / 'output' / 'web' / 'bookshelf.html'
            self.assertTrue(shelf.is_file())
            content = shelf.read_text(encoding='utf-8')
            self.assertIn('测试书', content)

    def test_reports_no_books_when_none_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            output_dir = tmp / 'output'
            output_dir.mkdir()

            runtime = self.make_runtime(tmp)
            args = SimpleNamespace(dir='output', output='bs.html')

            with patch('ebookhack.commands.stage') as stage_mock:
                command_bookshelf(runtime, args)

            stage_mock.assert_any_call('书架', '未找到任何 HTML 书籍文件')

    def test_shows_only_html_books(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            output_dir = tmp / 'output'
            output_dir.mkdir()
            _make_minimal_epub(output_dir / 'book.epub', 'EPUB书', '作者')
            (output_dir / 'book.pdf').write_text('fake pdf', encoding='utf-8')
            _make_html_book(output_dir / 'HTML书', 'HTML书')

            runtime = self.make_runtime(tmp)
            args = SimpleNamespace(dir='output', output='web/bookshelf.html')

            with patch('ebookhack.commands.stage') as stage_mock:
                command_bookshelf(runtime, args)

            content = (tmp / 'output' / 'web' / 'bookshelf.html').read_text('utf-8')
            self.assertIn('HTML书', content)
            self.assertNotIn('EPUB书', content)

    def test_excludes_shelf_page_itself(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            output_dir = tmp / 'output'
            output_dir.mkdir()
            stale = output_dir / 'bookshelf.html'
            stale.write_text('<!DOCTYPE html><title>旧书架</title>', encoding='utf-8')
            _make_html_book(output_dir / '新书', '新书')

            runtime = self.make_runtime(tmp)
            args = SimpleNamespace(dir='output', output='web/bookshelf.html')

            with patch('ebookhack.commands.stage') as stage_mock:
                command_bookshelf(runtime, args)

            content = (tmp / 'output' / 'web' / 'bookshelf.html').read_text('utf-8')
            self.assertIn('新书', content)
            self.assertNotIn('旧书架', content)


if __name__ == '__main__':
    unittest.main()
