"""A5 PDF publisher with Chinese typography, TOC, bookmarks, and images."""

import hashlib
import os
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image as PillowImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A5
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    Image,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
)
from reportlab.platypus.tableofcontents import TableOfContents

from ..core.control import DownloadCancelled
from ..errors import DownloadError
from ..models import ChapterKind
from .common import atomic_output, cover_image_name, validate_images


PAGE_WIDTH, PAGE_HEIGHT = A5
PAGE_MARGIN = 16 * mm
CONTENT_WIDTH = PAGE_WIDTH - PAGE_MARGIN * 2
CONTENT_HEIGHT = PAGE_HEIGHT - PAGE_MARGIN * 2

# A5 内容区约 157mm 宽；150dpi 下约 930px，2 倍安全余量内无损。
MAX_IMAGE_SIZE_PX = 900
JPEG_QUALITY = 85
PDF_IMAGE_WORKERS = min(8, os.cpu_count() or 1)


FONT_CANDIDATES = (
    Path('C:/Windows/Fonts/Deng.ttf'),
    Path('C:/Windows/Fonts/NotoSerifSC-VF.ttf'),
    Path('C:/Windows/Fonts/msyh.ttc'),
    Path('C:/Windows/Fonts/simsun.ttc'),
    Path('C:/Windows/Fonts/simhei.ttf'),
    Path('/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc'),
    Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'),
    Path('/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc'),
    Path('/System/Library/Fonts/PingFang.ttc'),
)


def prepare_pdf_image(
    source, target, max_px=MAX_IMAGE_SIZE_PX, quality=JPEG_QUALITY,
):
    """Resize oversized images and re-encode JPEGs for smaller PDFs."""
    with PillowImage.open(source) as image:
        if image.width > max_px or image.height > max_px:
            image.thumbnail((max_px, max_px), PillowImage.LANCZOS)
            image.save(
                target, image.format or 'JPEG', quality=quality, optimize=True,
            )
        elif image.format == 'JPEG':
            image.save(target, 'JPEG', quality=quality, optimize=True)
        else:
            shutil.copyfile(source, target)


def resolve_pdf_font(font_path=None):
    """Register an embedded CJK font, falling back to ReportLab's CJK font."""
    if font_path:
        requested = Path(font_path).expanduser().resolve()
        if not requested.is_file():
            raise DownloadError(f'PDF 字体文件不存在: {requested}')
        candidates = (requested,)
    else:
        candidates = FONT_CANDIDATES

    failures = []
    for path in candidates:
        if not path.is_file():
            continue
        digest = hashlib.sha1(str(path).encode('utf-8')).hexdigest()[:10]
        name = f'EbookHackCJK-{digest}'
        if name in pdfmetrics.getRegisteredFontNames():
            return name, path
        try:
            pdfmetrics.registerFont(TTFont(name, str(path)))
        except Exception as exc:
            failures.append(f'{path.name}: {exc}')
            continue
        return name, path

    if font_path:
        reason = failures[0] if failures else '字体格式不受支持'
        raise DownloadError(f'无法加载 PDF 字体: {reason}')
    if 'STSong-Light' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
    return 'STSong-Light', None


class _ReadingDocument(BaseDocTemplate):
    def __init__(self, filename, book, font_name, control=None):
        super().__init__(
            filename,
            pagesize=A5,
            leftMargin=PAGE_MARGIN,
            rightMargin=PAGE_MARGIN,
            topMargin=PAGE_MARGIN,
            bottomMargin=PAGE_MARGIN,
            title=book.title,
            author=book.author,
        )
        self.book = book
        self.font_name = font_name
        self.control = control
        self._heading_number = 0
        frame = Frame(
            self.leftMargin,
            self.bottomMargin,
            self.width,
            self.height,
            id='reading-frame',
        )
        self.addPageTemplates(PageTemplate(
            id='reading-page', frames=[frame], onPage=self._draw_page,
        ))

    def beforeDocument(self):
        self._heading_number = 0

    def _draw_page(self, canvas, document):
        canvas.saveState()
        canvas.setTitle(self.book.title)
        canvas.setAuthor(self.book.author)
        if document.page > 1:
            canvas.setFont(self.font_name, 7.5)
            canvas.setFillColor(colors.HexColor('#777777'))
            title = self.book.title
            if len(title) > 28:
                title = title[:27] + '…'
            canvas.drawString(PAGE_MARGIN, 8 * mm, title)
            canvas.drawRightString(
                PAGE_WIDTH - PAGE_MARGIN, 8 * mm, str(document.page),
            )
        canvas.restoreState()

    def afterFlowable(self, flowable):
        if self.control is not None:
            self.control.checkpoint()
        if not isinstance(flowable, Paragraph):
            return
        style_name = flowable.style.name
        if style_name not in {'PDFVolume', 'PDFChapter'}:
            return
        level = 0 if style_name == 'PDFVolume' else 1
        title = flowable.getPlainText()
        self._heading_number += 1
        key = f'heading-{self._heading_number}'
        self.canv.bookmarkPage(key)
        self.canv.addOutlineEntry(title, key, level=level, closed=False)
        self.notify('TOCEntry', (level, title, self.page, key))


class PdfPublisher:
    """Render the shared Book model as a searchable, image-complete PDF."""

    def __init__(self, control=None, font_path=None):
        self.control = control
        self.font_path = font_path

    def _checkpoint(self):
        if self.control is not None:
            self.control.checkpoint()

    def publish(self, book, output_path, image_dir, on_progress=None):
        self._checkpoint()
        output_path = Path(output_path).resolve()
        image_dir = Path(image_dir)
        validate_images(book, image_dir, 'PDF')
        font_name, _ = resolve_pdf_font(self.font_path)
        image_count = len(book.image_names())
        image_progress = None
        if on_progress:
            image_progress = lambda done, _: on_progress(
                done, image_count + 1,
            )
        with tempfile.TemporaryDirectory() as temporary_images:
            prepared = self._prepare_images(
                book, image_dir, Path(temporary_images), image_progress,
            )
            styles = self._styles(font_name)
            story = self._story(book, styles, prepared)
            try:
                with atomic_output(output_path) as temporary:
                    document = _ReadingDocument(
                        str(temporary), book, font_name, self.control,
                    )
                    document.multiBuild(story)
            except (DownloadCancelled, DownloadError):
                raise
            except Exception as exc:
                raise DownloadError(f'PDF 生成失败: {exc}') from exc
        if on_progress:
            on_progress(image_count + 1, image_count + 1)
        return output_path

    def _prepare_images(self, book, image_dir, temp_dir, on_progress=None):
        names = book.image_names()
        if not names:
            return {}

        def prepare(name):
            self._checkpoint()
            target = temp_dir / name
            try:
                prepare_pdf_image(image_dir / name, target)
            except Exception as exc:
                raise DownloadError(
                    f'PDF 无法处理图片 {name}: {exc}',
                ) from exc
            return name, target

        prepared = {}
        workers = min(PDF_IMAGE_WORKERS, len(names))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for index, (name, target) in enumerate(executor.map(prepare, names), 1):
                prepared[name] = target
                if on_progress:
                    on_progress(index, len(names))
        return prepared

    def _story(self, book, styles, prepared):
        chapter_count, missing_count, image_count = book.statistics()
        missing_note = f' · {missing_count} 章缺失已标注' if missing_count else ''
        story = []
        cover = self._cover_image(book, prepared)
        if cover is not None:
            story.append(Spacer(1, 16 * mm))
            story.append(cover)
            story.append(Spacer(1, 14 * mm))
        else:
            story.append(Spacer(1, 42 * mm))
        story.append(Paragraph(escape(book.title), styles['title']))
        story.append(Spacer(1, 8 * mm))
        story.append(Paragraph(escape(book.author), styles['author']))
        story.append(Spacer(1, 18 * mm))
        story.append(Paragraph(
            f'共 {chapter_count} 章 · {len(book.volumes)} 卷 · '
            f'{image_count} 张插图{missing_note}',
            styles['note'],
        ))
        story.append(PageBreak())
        story.append(Paragraph('目录', styles['toc_title']))
        toc = TableOfContents()
        toc.levelStyles = [styles['toc_volume'], styles['toc_chapter']]
        story.extend([toc, PageBreak()])

        for volume_index, volume in enumerate(book.volumes):
            self._checkpoint()
            if volume_index:
                story.append(PageBreak())
            story.append(Paragraph(escape(volume.title), styles['volume']))
            for chapter_index, chapter in enumerate(volume.chapters):
                self._checkpoint()
                if chapter_index:
                    story.append(PageBreak())
                display_title = chapter.title
                if chapter.kind == ChapterKind.MISSING:
                    display_title += '（缺失）'
                story.append(Paragraph(
                    escape(display_title), styles['chapter'],
                ))
                self._append_chapter(story, chapter, styles, prepared)
        return story

    def _cover_image(self, book, prepared):
        """Use the first illustration chapter image as a cover, if present."""
        name = cover_image_name(book)
        if name is None:
            return None
        image = self._image(prepared[name])
        max_height = 130 * mm
        if image.drawHeight > max_height:
            scale = max_height / image.drawHeight
            image.drawWidth *= scale
            image.drawHeight = max_height
        return image

    def _append_chapter(self, story, chapter, styles, prepared):
        if chapter.kind == ChapterKind.MISSING:
            story.append(Paragraph(
                '本章节缺失<br/>'
                + escape(chapter.missing_reason or '正文不可用。'),
                styles['missing'],
            ))
            return
        if chapter.kind == ChapterKind.ILLUSTRATION:
            for index, name in enumerate(chapter.images):
                if index:
                    story.append(PageBreak())
                story.append(self._image(prepared[name]))
            return
        for block in chapter.text.split('\n'):
            self._checkpoint()
            block = block.strip()
            if not block:
                continue
            if block.startswith('[[IMG:') and block.endswith(']]'):
                story.append(self._image(prepared[block[6:-2]]))
            else:
                style = styles['scene'] if block == '◆' else styles['body']
                story.append(Paragraph(escape(block), style))

    @staticmethod
    def _image(path):
        try:
            image = Image(str(path))
            max_width = CONTENT_WIDTH
            max_height = CONTENT_HEIGHT - 35 * mm
            scale = min(
                max_width / image.imageWidth,
                max_height / image.imageHeight,
                1.0,
            )
            image.drawWidth = image.imageWidth * scale
            image.drawHeight = image.imageHeight * scale
            image.hAlign = 'CENTER'
            image.spaceBefore = 4 * mm
            image.spaceAfter = 4 * mm
            return image
        except Exception as exc:
            raise DownloadError(f'PDF 无法读取图片 {path.name}: {exc}') from exc

    @staticmethod
    def _styles(font_name):
        ink = colors.HexColor('#25282d')
        muted = colors.HexColor('#6f7580')
        accent = colors.HexColor('#4468a8')
        return {
            'title': ParagraphStyle(
                'PDFTitle', fontName=font_name, fontSize=23, leading=32,
                alignment=TA_CENTER, textColor=ink,
            ),
            'author': ParagraphStyle(
                'PDFAuthor', fontName=font_name, fontSize=12, leading=18,
                alignment=TA_CENTER, textColor=muted,
            ),
            'note': ParagraphStyle(
                'PDFNote', fontName=font_name, fontSize=8.5, leading=14,
                alignment=TA_CENTER, textColor=muted,
            ),
            'toc_title': ParagraphStyle(
                'PDFTocTitle', fontName=font_name, fontSize=20, leading=28,
                alignment=TA_CENTER, textColor=ink, spaceAfter=10 * mm,
            ),
            'toc_volume': ParagraphStyle(
                'PDFTocVolume', fontName=font_name, fontSize=10.5, leading=17,
                textColor=ink, leftIndent=0, firstLineIndent=0,
            ),
            'toc_chapter': ParagraphStyle(
                'PDFTocChapter', fontName=font_name, fontSize=9, leading=15,
                textColor=muted, leftIndent=7 * mm, firstLineIndent=0,
            ),
            'volume': ParagraphStyle(
                'PDFVolume', fontName=font_name, fontSize=18, leading=27,
                alignment=TA_CENTER, textColor=accent,
                spaceAfter=9 * mm,
            ),
            'chapter': ParagraphStyle(
                'PDFChapter', fontName=font_name, fontSize=14, leading=22,
                alignment=TA_CENTER, textColor=ink,
                spaceAfter=8 * mm, keepWithNext=True,
            ),
            'body': ParagraphStyle(
                'PDFBody', fontName=font_name, fontSize=10.5, leading=18,
                textColor=ink, firstLineIndent=21, spaceAfter=2.5 * mm,
                wordWrap='CJK', widows=2, orphans=2,
            ),
            'scene': ParagraphStyle(
                'PDFScene', fontName=font_name, fontSize=10.5, leading=20,
                alignment=TA_CENTER, textColor=muted,
                spaceBefore=3 * mm, spaceAfter=3 * mm,
            ),
            'missing': ParagraphStyle(
                'PDFMissing', fontName=font_name, fontSize=10, leading=17,
                textColor=colors.HexColor('#684817'),
                backColor=colors.HexColor('#fff8e8'),
                borderColor=colors.HexColor('#c78b3b'), borderWidth=0.8,
                borderPadding=8, spaceBefore=8 * mm,
            ),
        }
