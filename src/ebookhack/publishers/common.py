"""Shared publication validation and atomic output helpers."""

import os
import uuid
from contextlib import contextmanager
from pathlib import Path

from ..core.cache import IMAGE_MIN_SIZE
from ..errors import DownloadError
from ..models import ChapterKind


def cover_image_name(book):
    """Return the first illustration chapter image, if any."""
    return next(
        (
            img
            for volume in book.volumes
            for chapter in volume.chapters
            if chapter.kind == ChapterKind.ILLUSTRATION
            for img in chapter.images
        ),
        None,
    )


def validate_images(book, image_dir, format_name):
    image_dir = Path(image_dir)
    missing = [
        name for name in book.image_names()
        if not _complete_image(image_dir / name)
    ]
    if missing:
        raise DownloadError(
            f'{format_name} 所需图片缺失: {", ".join(missing[:3])}',
        )


def _complete_image(path):
    return path.is_file() and path.stat().st_size > IMAGE_MIN_SIZE


@contextmanager
def atomic_output(output_path):
    """Yield a temporary path and replace the destination only on success."""
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_name(
        f'{output_path.name}.part-{uuid.uuid4().hex}',
    )
    try:
        yield temporary
        os.replace(str(temporary), str(output_path))
    finally:
        if temporary.exists():
            temporary.unlink()
