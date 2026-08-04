"""Plain UTF-8 text publication."""

import re
from pathlib import Path

from ..models import ChapterKind
from .common import atomic_output


class TxtPublisher:
    """Write book structure and text without binary image dependencies."""

    def __init__(self, control=None):
        self.control = control

    def _checkpoint(self):
        if self.control is not None:
            self.control.checkpoint()

    def publish(self, book, output_path, image_dir, on_progress=None):
        self._checkpoint()
        output_path = Path(output_path).resolve()
        content = self._document(book)
        with atomic_output(output_path) as temporary:
            temporary.write_text(content, encoding='utf-8')
        return output_path

    def _document(self, book):
        parts = [f'《{book.title}》', f'作者：{book.author}']
        for volume in book.volumes:
            self._checkpoint()
            parts.append(volume.title)
            for chapter in volume.chapters:
                title = chapter.title
                if chapter.kind == ChapterKind.MISSING:
                    title += '（缺失）'
                parts.append(title)
                body = self._chapter_text(chapter)
                if body:
                    parts.append(body)
        return '\n\n'.join(parts) + '\n'

    @staticmethod
    def _chapter_text(chapter):
        if chapter.kind == ChapterKind.MISSING:
            reason = chapter.missing_reason or '正文不可用。'
            return f'【本章节缺失：{reason}】'
        if chapter.kind == ChapterKind.ILLUSTRATION:
            return '\n\n'.join('【插图】' for _ in chapter.images)

        text = chapter.text.replace('\r\n', '\n').replace('\r', '\n')
        text = re.sub(
            r'\[\[IMG:[^\]]+\]\]', '\n\n【插图】\n\n', text,
        )
        return re.sub(r'\n{3,}', '\n\n', text).strip()
