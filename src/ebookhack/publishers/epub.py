"""EPUB 3 publication writer."""

import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from ..models import ChapterKind
from .common import atomic_output, cover_image_name, validate_images


MEDIA_TYPES = {
    'jpg': 'image/jpeg',
    'jpeg': 'image/jpeg',
    'png': 'image/png',
    'gif': 'image/gif',
    'webp': 'image/webp',
}

STYLESHEET = (
    'body{font-family:"Microsoft YaHei","PingFang SC","Noto Sans CJK SC",'
    'sans-serif;line-height:1.8;margin:5%}\n'
    'h1{text-align:center;font-size:1.6em;margin:2em 0}\n'
    'h2{text-align:center;font-size:1.3em;margin-bottom:1.5em}\n'
    'p{text-indent:2em;margin:.4em 0}'
    'p.scene{text-indent:0;text-align:center;letter-spacing:1em}\n'
    '.titlepage{text-align:center;margin-top:20%}'
    '.titlepage .cover img{max-width:100%;margin:0 auto 1em;display:block}\n'
    '.titlepage .author{margin-top:1.5em;text-indent:0}\n'
    '.titlepage .note{font-size:.8em;color:#888;text-indent:0}\n'
    '.illustration{text-align:center;margin:1.5em 0}'
    '.illustration img{max-width:100%}\n'
    '.missing{margin:3em auto;padding:1.5em;max-width:32em;'
    'border:1px solid #c78b3b;background:#fff8e8;color:#684817}\n'
    '.missing p{text-indent:0;text-align:center}\n'
)


def xhtml(title, body):
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head>'
        f'<title>{escape(title)}</title>'
        '<link rel="stylesheet" href="style.css"/></head>'
        f'<body>{body}</body></html>\n'
    )


def chapter_href(chapter):
    prefix = 'illu_' if chapter.kind == ChapterKind.ILLUSTRATION else 'chap_'
    return f'{prefix}{chapter.id}.xhtml'


def paragraph_html(block):
    if block.startswith('[[IMG:') and block.endswith(']]'):
        return (
            '<div class="illustration">'
            f'<img src="images/{escape(block[6:-2])}" alt=""/></div>'
        )
    css_class = ' class="scene"' if block == '◆' else ''
    return f'<p{css_class}>{escape(block)}</p>'


class EpubPublisher:
    """Write a fully downloaded :class:`Book` as an atomic EPUB file."""

    def __init__(self, control=None):
        self.control = control

    def _checkpoint(self):
        if self.control is not None:
            self.control.checkpoint()

    def publish(self, book, output_path, image_dir, on_progress=None):
        self._checkpoint()
        output_path = Path(output_path).resolve()
        image_dir = Path(image_dir)
        image_names = book.image_names()
        validate_images(book, image_dir, 'EPUB')

        files = self._publication_files(book, image_names)
        with atomic_output(output_path) as temporary:
            with zipfile.ZipFile(str(temporary), 'w') as archive:
                self._add_text(archive, 'mimetype', 'application/epub+zip')
                self._add_text(
                    archive, 'META-INF/container.xml', self._container(),
                )
                for name, data in files.items():
                    self._checkpoint()
                    self._add_text(archive, name, data, compressed=True)
                for name in image_names:
                    self._checkpoint()
                    info = zipfile.ZipInfo(f'OEBPS/images/{name}')
                    info.compress_type = zipfile.ZIP_STORED
                    info.external_attr = 0o644 << 16
                    archive.writestr(info, (image_dir / name).read_bytes())
        return output_path

    def _publication_files(self, book, image_names):
        uid = f'urn:uuid:{uuid.uuid4()}'
        modified = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        files = {}
        spine = []

        for volume_index, volume in enumerate(book.volumes, 1):
            for chapter_index, chapter in enumerate(volume.chapters):
                self._checkpoint()
                if chapter.kind == ChapterKind.ILLUSTRATION:
                    body = ''.join(
                        '<div class="illustration">'
                        f'<img src="images/{escape(name)}" alt=""/></div>'
                        for name in chapter.images
                    )
                elif chapter.kind == ChapterKind.MISSING:
                    body = (
                        '<div class="missing"><p>本章节缺失</p>'
                        f'<p>{escape(chapter.missing_reason or "正文不可用。")}</p></div>'
                    )
                else:
                    body = '\n'.join(
                        paragraph_html(block)
                        for block in chapter.text.split('\n') if block.strip()
                    )
                display_title = chapter.title
                if chapter.kind == ChapterKind.MISSING:
                    display_title += '（缺失）'
                name = chapter_href(chapter)
                files[f'OEBPS/{name}'] = xhtml(
                    display_title,
                    f'<h2>{escape(display_title)}</h2>\n{body}',
                )
                spine.append((f'c{volume_index}_{chapter_index}', name))

        chapter_count, missing_count, image_count = book.statistics()
        missing_note = f' · {missing_count} 章缺失已标注' if missing_count else ''
        cover_name = cover_image_name(book)
        cover_html = (
            f'<div class="cover"><img src="images/{escape(cover_name)}" '
            'alt=""/></div>'
        ) if cover_name else ''
        files['OEBPS/titlepage.xhtml'] = xhtml(
            book.title,
            f'<div class="titlepage">{cover_html}'
            f'<h1>{escape(book.title)}</h1>'
            f'<p class="author">{escape(book.author)}</p>'
            f'<p class="note">共 {chapter_count} 章 · {len(book.volumes)} 卷 · '
            f'{image_count} 张插图{missing_note}<br/>'
            '本 EPUB 由网页公开内容提取生成，仅供个人阅读</p></div>',
        )
        files['OEBPS/nav.xhtml'] = self._nav(book)
        files['OEBPS/toc.ncx'] = self._ncx(book, uid)
        files['OEBPS/content.opf'] = self._opf(
            book, uid, modified, spine, image_names, cover_name,
        )
        files['OEBPS/style.css'] = STYLESHEET
        return files

    @staticmethod
    def _nav(book):
        volumes = []
        for volume in book.volumes:
            entries = []
            for chapter in volume.chapters:
                title = chapter.title
                if chapter.kind == ChapterKind.MISSING:
                    title += '（缺失）'
                entries.append(
                    f'<li><a href="{chapter_href(chapter)}">'
                    f'{escape(title)}</a></li>',
                )
            volumes.append(
                f'<li><span>{escape(volume.title)}</span><ol>'
                f'{"".join(entries)}</ol></li>',
            )
        return (
            '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:epub="http://www.idpf.org/2007/ops"><head>'
            '<title>目录</title></head><body><nav epub:type="toc">'
            f'<h1>目录</h1><ol>{"".join(volumes)}</ol></nav></body></html>\n'
        )

    @staticmethod
    def _ncx(book, uid):
        points = []
        order = 0
        for volume in book.volumes:
            for chapter in volume.chapters:
                order += 1
                title = chapter.title
                if chapter.kind == ChapterKind.MISSING:
                    title += '（缺失）'
                points.append(
                    f'<navPoint id="n{order}" playOrder="{order}">'
                    f'<navLabel><text>{escape(title)}</text></navLabel>'
                    f'<content src="{chapter_href(chapter)}"/></navPoint>',
                )
        return (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
            f'<head><meta name="dtb:uid" content="{uid}"/></head>'
            f'<docTitle><text>{escape(book.title)}</text></docTitle>'
            f'<navMap>{"".join(points)}</navMap></ncx>\n'
        )

    @staticmethod
    def _opf(book, uid, modified, spine, image_names, cover_name=None):
        chapters = '\n'.join(
            f'<item id="{item_id}" href="{name}" '
            'media-type="application/xhtml+xml"/>'
            for item_id, name in spine
        )
        images = '\n'.join(
            f'<item id="img_{index}" href="images/{escape(name)}" '
            f'media-type="{MEDIA_TYPES.get(name.rsplit(".", 1)[-1].lower(), "image/jpeg")}"'
            f'{" properties=\"cover-image\"" if name == cover_name else ""}/>'
            for index, name in enumerate(image_names, 1)
        )
        items = (
            '<item id="titlepage" href="titlepage.xhtml" '
            'media-type="application/xhtml+xml"/>'
            '<item id="nav" href="nav.xhtml" '
            'media-type="application/xhtml+xml" properties="nav"/>\n'
            '<item id="ncx" href="toc.ncx" '
            'media-type="application/x-dtbncx+xml"/>\n'
            '<item id="css" href="style.css" media-type="text/css"/>\n'
            f'{images}'
        )
        itemrefs = ''.join(
            f'<itemref idref="{item_id}"/>' for item_id, _ in spine
        )
        return (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
            'unique-identifier="bookid">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:identifier id="bookid">{uid}</dc:identifier>'
            f'<dc:title>{escape(book.title)}</dc:title>'
            f'<dc:creator>{escape(book.author)}</dc:creator>'
            '<dc:language>zh-CN</dc:language>'
            f'<meta property="dcterms:modified">{modified}</meta></metadata>'
            f'<manifest>{items}\n{chapters}</manifest>'
            '<spine toc="ncx"><itemref idref="titlepage"/>'
            f'{itemrefs}</spine></package>\n'
        )

    @staticmethod
    def _container():
        return (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/>'
            '</rootfiles></container>\n'
        )

    @staticmethod
    def _add_text(archive, name, data, compressed=False):
        info = zipfile.ZipInfo(name)
        info.compress_type = (
            zipfile.ZIP_DEFLATED if compressed else zipfile.ZIP_STORED
        )
        info.external_attr = 0o644 << 16
        archive.writestr(info, data.encode('utf-8'))
