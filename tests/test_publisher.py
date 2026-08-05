import sys
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image as PillowImage


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.errors import DownloadError  # noqa: E402
from ebookhack.models import Book, Chapter, Volume  # noqa: E402
from ebookhack.publishers.epub import EpubPublisher  # noqa: E402
from ebookhack.publishers.html import HtmlPublisher  # noqa: E402
from ebookhack.publishers.pdf import (  # noqa: E402
    CONTENT_HEIGHT,
    CONTENT_WIDTH,
    PdfPublisher,
    prepare_pdf_image,
)
from ebookhack.publishers.txt import TxtPublisher  # noqa: E402


class TxtTests(unittest.TestCase):
    def test_txt_keeps_structure_inline_images_and_missing_chapters(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            output = temporary / 'book.txt'
            book = Book(
                '7', '测试书', '作者',
                [Volume('卷一', [
                    Chapter.illustration('0', '插图', ['cover.jpg']),
                    Chapter.text_chapter(
                        '1', '第一章',
                        '第一段[[IMG:inline.jpg]]第二段',
                    ),
                    Chapter.missing('2', '第二章', '站点当前不可下载。'),
                ])],
            )

            result = TxtPublisher().publish(
                book, output, temporary / 'missing-images',
            )

            self.assertEqual(result, output.resolve())
            self.assertEqual(
                output.read_text(encoding='utf-8'),
                '《测试书》\n\n作者：作者\n\n卷一\n\n插图\n\n【插图】\n\n'
                '第一章\n\n第一段\n\n【插图】\n\n第二段\n\n'
                '第二章（缺失）\n\n【本章节缺失：站点当前不可下载。】\n',
            )
            self.assertFalse(list(temporary.glob('*.part-*')))


class EpubTests(unittest.TestCase):
    @staticmethod
    def make_image(path):
        image = PillowImage.effect_noise((640, 480), 100).convert('L')
        image.save(path, format='JPEG', quality=88)

    def test_epub_has_titlepage_manifest_spine_and_modified_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / 'book.epub'
            book = Book(
                '7', '测试书', '作者',
                [Volume('卷一', [Chapter.text_chapter('1', '第一章', '正文')])],
            )
            EpubPublisher().publish(book, output, temporary)

            with zipfile.ZipFile(output) as archive:
                self.assertIsNone(archive.testzip())
                first = archive.infolist()[0]
                self.assertEqual(first.filename, 'mimetype')
                self.assertEqual(first.compress_type, zipfile.ZIP_STORED)
                opf = archive.read('OEBPS/content.opf').decode('utf-8')
                stylesheet = archive.read('OEBPS/style.css').decode('utf-8')

            self.assertIn('id="titlepage" href="titlepage.xhtml"', opf)
            self.assertIn('<itemref idref="titlepage"/>', opf)
            self.assertIn('property="dcterms:modified"', opf)
            ET.fromstring(opf)
            self.assertIn('Microsoft YaHei', stylesheet)

    def test_epub_cover_uses_first_illustration_image(self):
        with tempfile.TemporaryDirectory() as temporary:
            image_path = Path(temporary) / 'cover.jpg'
            self.make_image(image_path)
            output = Path(temporary) / 'book.epub'
            book = Book(
                '7', '测试书', '作者',
                [Volume('卷一', [
                    Chapter.illustration('0', '插图', ['cover.jpg']),
                    Chapter.text_chapter('1', '第一章', '正文'),
                ])],
            )

            EpubPublisher().publish(book, output, temporary)

            with zipfile.ZipFile(output) as archive:
                titlepage = archive.read(
                    'OEBPS/titlepage.xhtml',
                ).decode('utf-8')
                opf = archive.read('OEBPS/content.opf').decode('utf-8')

            self.assertIn('class="cover"', titlepage)
            self.assertIn('src="images/cover.jpg"', titlepage)
            self.assertIn(
                'href="images/cover.jpg"', opf,
            )
            self.assertIn('properties="cover-image"', opf)

    def test_missing_required_image_prevents_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / 'book.epub'
            book = Book(
                '7', '测试书', '作者',
                [Volume('卷一', [
                    Chapter.text_chapter('1', '第一章', '[[IMG:missing.jpg]]'),
                ])],
            )
            with self.assertRaises(DownloadError):
                EpubPublisher().publish(book, output, temporary)
            self.assertFalse(output.exists())

    def test_missing_chapter_has_toc_marker_and_explanation_page(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / 'book.epub'
            book = Book(
                '7', '测试书', '作者',
                [Volume('卷一', [
                    Chapter.text_chapter('1', '第一章', '正文'),
                    Chapter.missing('missing_1', '第二章', '站点当前不可下载。'),
                ])],
            )
            EpubPublisher().publish(book, output, temporary)

            with zipfile.ZipFile(output) as archive:
                nav = archive.read('OEBPS/nav.xhtml').decode('utf-8')
                page = archive.read('OEBPS/chap_missing_1.xhtml').decode('utf-8')
                titlepage = archive.read('OEBPS/titlepage.xhtml').decode('utf-8')

            self.assertIn('第二章（缺失）', nav)
            self.assertIn('本章节缺失', page)
            self.assertIn('站点当前不可下载。', page)
            self.assertIn('1 章缺失已标注', titlepage)


class PdfTests(unittest.TestCase):
    @staticmethod
    def make_image(path):
        image = PillowImage.effect_noise((640, 480), 100).convert('L')
        image.save(path, format='JPEG', quality=88)

    def test_pdf_has_pages_outline_text_and_inline_image(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            image_path = temporary / 'inline.jpg'
            self.make_image(image_path)
            output = temporary / 'book.pdf'
            book = Book(
                '7', '测试书', '作者',
                [Volume('卷一', [
                    Chapter.illustration('0', '插图', ['inline.jpg']),
                    Chapter.text_chapter(
                        '1', '第一章', '第一段\n[[IMG:inline.jpg]]\n第二段',
                    ),
                    Chapter.missing('missing_1', '第二章', '站点当前不可下载。'),
                ])],
            )

            PdfPublisher().publish(book, output, temporary)
            content = output.read_bytes()

            self.assertTrue(content.startswith(b'%PDF-'))
            self.assertIn(b'/Outlines', content)
            self.assertGreater(output.stat().st_size, 10_000)
            self.assertFalse(list(temporary.glob('*.part-*')))

    def test_missing_required_image_prevents_pdf_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / 'book.pdf'
            book = Book(
                '7', '测试书', '作者',
                [Volume('卷一', [
                    Chapter.text_chapter('1', '第一章', '[[IMG:missing.jpg]]'),
                ])],
            )
            with self.assertRaises(DownloadError):
                PdfPublisher().publish(book, output, temporary)
            self.assertFalse(output.exists())

    def test_pdf_images_are_resized_and_recompressed(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            source = temporary / 'big.jpg'
            PillowImage.new('RGB', (2400, 1200), 'white').save(
                source, 'JPEG', quality=95,
            )
            target = temporary / 'prepared.jpg'

            prepare_pdf_image(source, target)

            with PillowImage.open(target) as prepared:
                self.assertLessEqual(prepared.width, 900)
            self.assertLess(target.stat().st_size, source.stat().st_size)

    def test_pdf_cover_fills_its_own_page(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            source = temporary / 'cover.jpg'
            PillowImage.new('RGB', (240, 360), 'white').save(source, 'JPEG')
            book = Book(
                '7', '测试书', '作者',
                [Volume('卷一', [
                    Chapter.illustration('0', '插图', ['cover.jpg']),
                ])],
            )

            cover = PdfPublisher()._cover_image(book, {'cover.jpg': source})

            self.assertGreater(cover.drawWidth, cover.imageWidth)
            self.assertLessEqual(cover.drawWidth, CONTENT_WIDTH)
            self.assertLessEqual(cover.drawHeight, CONTENT_HEIGHT)
            self.assertEqual((cover.spaceBefore, cover.spaceAfter), (0, 0))

    def test_pdf_reports_image_prepare_progress(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            images = ['cover-1.jpg', 'cover-2.jpg', 'cover-3.jpg']
            for name in images:
                self.make_image(temporary / name)
            output = temporary / 'book.pdf'
            book = Book(
                '7', '测试书', '作者',
                [Volume('卷一', [
                    Chapter.illustration('0', '插图', images),
                ])],
            )
            progress = []
            PdfPublisher().publish(
                book, output, temporary,
                on_progress=lambda done, total: progress.append((done, total)),
            )
            self.assertEqual(
                progress,
                [(1, 4), (2, 4), (3, 4), (4, 4)],
            )

    def test_explicit_missing_font_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / 'book.pdf'
            book = Book(
                '7', '测试书', '作者',
                [Volume('卷一', [Chapter.text_chapter('1', '第一章', '正文')])],
            )
            with self.assertRaisesRegex(DownloadError, '字体文件不存在'):
                PdfPublisher(font_path=Path(temporary) / 'missing.ttf').publish(
                    book, output, temporary,
                )
            self.assertFalse(output.exists())

class HtmlTests(unittest.TestCase):
    @staticmethod
    def make_image(path):
        image = PillowImage.effect_noise((640, 480), 100).convert('L')
        image.save(path, format='JPEG', quality=88)

    def test_html_has_sidebar_toc_content_and_copied_images(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            image_path = temporary / 'inline.jpg'
            self.make_image(image_path)
            output = temporary / 'book.html'
            book = Book(
                '7', '测试书', '作者',
                [Volume('卷一', [
                    Chapter.text_chapter(
                        '1', '第一章', '第一段[[IMG:inline.jpg]]第二段',
                    ),
                    Chapter.missing('missing_1', '第二章', '站点当前不可下载。'),
                ])],
            )

            HtmlPublisher().publish(book, output, temporary)
            content = output.read_text(encoding='utf-8')
            chapter = (
                temporary / 'chapters' / 'chapter_001_001.html'
            ).read_text(encoding='utf-8')
            missing = (
                temporary / 'chapters' / 'chapter_001_002.html'
            ).read_text(encoding='utf-8')

            self.assertIn('测试书', content)
            self.assertIn('href="chapters/chapter_001_001.html"', content)
            self.assertIn('href="chapters/chapter_001_001.html#c0_0"', content)
            self.assertNotIn('<h3 id="c0_0">', content)
            self.assertTrue((temporary / 'chapters' / 'chapter_001_001.html').exists())
            self.assertTrue((temporary / 'assets' / 'reader.css').exists())
            self.assertTrue((temporary / 'assets' / 'reader.js').exists())
            self.assertIn('第一章', chapter)
            self.assertIn('<h3 id="c0_0">第一章</h3>', chapter)
            self.assertIn('第二章（缺失）', missing)
            self.assertIn('本章节缺失', missing)
            self.assertIn('站点当前不可下载。', missing)
            self.assertIn('<img src="../images/inline.jpg"', chapter)
            self.assertIn(
                '<p>第一段</p><img src="../images/inline.jpg"', chapter,
            )
            self.assertIn('loading="lazy"/><p>第二段</p>', chapter)
            self.assertNotIn('[[IMG:', chapter)
            self.assertTrue((temporary / 'images' / 'inline.jpg').exists())
            self.assertIn('href="assets/reader.css"', content)
            self.assertIn('src="assets/reader.js"', content)
            self.assertNotIn('<style>', content)
            # 侧边栏目录：可折叠卷 + 固定面板 + 移动端开关
            self.assertIn('class="toc"', content)
            self.assertIn('class="volume-toggle"', content)
            self.assertIn('id="toc-fold-all"', content)
            self.assertIn('>收起全部</button>', content)
            script = (temporary / 'assets' / 'reader.js').read_text(encoding='utf-8')
            stylesheet = (temporary / 'assets' / 'reader.css').read_text(encoding='utf-8')
            self.assertIn('function updateFoldAll()', script)
            self.assertIn('aria-expanded="true"', content)
            self.assertIn('id="toc-toggle"', content)
            self.assertIn('id="toc-resizer"', content)
            self.assertIn('role="separator"', content)
            self.assertIn('scrollbar-width:none', stylesheet)
            self.assertIn('aside.toc::-webkit-scrollbar', stylesheet)
            # 正文容器居中 + 阅读字体
            self.assertIn('<div class="content">', content)
            self.assertIn('Noto Serif CJK SC', stylesheet)
            # 字号调节 + 夜晚模式：CSS 变量、控制栏、localStorage 持久化
            self.assertIn('var(--bg)', stylesheet)
            self.assertIn('html.dark', stylesheet)
            self.assertIn('data-font="smaller"', content)
            self.assertIn('id="theme-toggle"', content)
            self.assertIn('localStorage', script)
            self.assertIn('class="controls"', content)
            self.assertIn('env(safe-area-inset-bottom)', stylesheet)
            self.assertIn('(orientation:landscape)', stylesheet)
            self.assertIn('.controls{top:.75em;bottom:auto}', stylesheet)
            self.assertIn('max-width:min(20rem,100%)', stylesheet)
            self.assertIn('--toc-width', stylesheet)
            self.assertIn('eb-toc-width', script)
            self.assertIn('setPointerCapture', script)
            self.assertIn('requestAnimationFrame', script)
            self.assertIn('content-visibility:auto', stylesheet)
            self.assertIn('<section class="chapter">', chapter)
            self.assertIn('class="chapter-nav"', chapter)
            self.assertNotIn('root.style.fontSize', script)

    def test_html_declares_and_displays_the_real_cover(self):
        with tempfile.TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            cover = temporary / 'real-cover.jpg'
            self.make_image(cover)
            output = temporary / 'book.html'
            book = Book(
                '7', '带封面的书', '作者名',
                [Volume('卷一', [
                    Chapter.illustration('0', '插图', ['real-cover.jpg']),
                    Chapter.text_chapter('1', '第一章', '正文'),
                ])],
            )

            HtmlPublisher().publish(book, output, temporary)
            content = output.read_text(encoding='utf-8')

            self.assertIn('<meta name="author" content="作者名"/>', content)
            self.assertIn(
                '<meta name="cover" content="images/real-cover.jpg"/>',
                content,
            )
            self.assertIn('class="book-cover"', content)
            self.assertIn('alt="《带封面的书》封面"', content)

    def test_missing_required_image_prevents_html_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / 'book.html'
            book = Book(
                '7', '测试书', '作者',
                [Volume('卷一', [
                    Chapter.text_chapter('1', '第一章', '[[IMG:missing.jpg]]'),
                ])],
            )
            with self.assertRaises(DownloadError):
                HtmlPublisher().publish(book, output, temporary)
            self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
