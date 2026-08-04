"""Typed domain models passed between download and publication layers."""

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Tuple


class ChapterKind(str, Enum):
    TEXT = 'text'
    ILLUSTRATION = 'illu'
    MISSING = 'missing'


@dataclass
class Chapter:
    id: str
    title: str
    kind: ChapterKind = ChapterKind.TEXT
    text: str = ''
    images: List[str] = field(default_factory=list)
    missing_reason: Optional[str] = None

    @classmethod
    def text_chapter(cls, chapter_id, title, text):
        return cls(str(chapter_id), title, ChapterKind.TEXT, text=text)

    @classmethod
    def illustration(cls, chapter_id, title, images):
        return cls(
            str(chapter_id), title, ChapterKind.ILLUSTRATION,
            images=list(images),
        )

    @classmethod
    def missing(cls, chapter_id, title, reason):
        return cls(
            str(chapter_id), title, ChapterKind.MISSING,
            missing_reason=reason,
        )

    def referenced_images(self):
        if self.kind == ChapterKind.ILLUSTRATION:
            return list(self.images)
        if self.kind == ChapterKind.TEXT:
            return re.findall(r'\[\[IMG:([^\]]+)\]\]', self.text)
        return []


@dataclass
class Volume:
    title: str
    chapters: List[Chapter] = field(default_factory=list)


@dataclass(frozen=True)
class RecoveryHint:
    previous_id: str
    previous_is_illustration: bool = False


def unavailable_entries(volumes):
    """(volume title, chapter title) pairs for entries the site cannot serve."""
    return [
        (volume.title, chapter.title)
        for volume in volumes
        for chapter in volume.chapters
        if chapter.kind == ChapterKind.MISSING
    ]


@dataclass
class Catalog:
    volumes: List[Volume]
    recoveries: Dict[str, RecoveryHint] = field(default_factory=dict)

    @property
    def unavailable(self):
        return unavailable_entries(self.volumes)


@dataclass
class Book:
    id: str
    title: str
    author: str
    volumes: List[Volume]

    def statistics(self):
        text_count = missing_count = 0
        images = set()
        for volume in self.volumes:
            for chapter in volume.chapters:
                if chapter.kind == ChapterKind.TEXT:
                    text_count += 1
                elif chapter.kind == ChapterKind.MISSING:
                    missing_count += 1
                images.update(chapter.referenced_images())
        return text_count, missing_count, len(images)

    def image_names(self):
        seen = set()
        ordered = []
        for volume in self.volumes:
            for chapter in volume.chapters:
                for name in chapter.referenced_images():
                    if name not in seen:
                        seen.add(name)
                        ordered.append(name)
        return ordered


@dataclass
class BookPlan:
    id: str
    title: str
    author: str
    volumes: List[Volume]
    all_volume_count: int
    recovered: List[Tuple[str, str, str]] = field(default_factory=list)

    @property
    def total(self):
        return sum(len(volume.chapters) for volume in self.volumes)

    @property
    def unavailable(self):
        return unavailable_entries(self.volumes)


@dataclass(frozen=True)
class DownloadFailure:
    volume: str
    chapter: str
    error: str


@dataclass
class DownloadResult:
    book: Book
    failures: List[DownloadFailure] = field(default_factory=list)
