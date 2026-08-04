"""Project paths, cache operations, and safe output names."""

import hashlib
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

PAGE_MIN_SIZE = 1000
IMAGE_MIN_SIZE = 5000

# 输出文件按格式分目录存放，避免 output/ 混成一片。
OUTPUT_FORMAT_DIRS = {
    'txt': 'txt',
    'epub': 'epub',
    'pdf': 'pdf',
    'html': 'web',
}

_INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED = {
    'CON', 'PRN', 'AUX', 'NUL',
    *(f'COM{i}' for i in range(1, 10)),
    *(f'LPT{i}' for i in range(1, 10)),
}


@dataclass(frozen=True)
class ClearSummary:
    groups: int = 0
    files: int = 0
    bytes: int = 0


def safe_filename(name, fallback='untitled'):
    """Return a cross-platform-safe file name without changing its extension."""
    value = _INVALID_FILENAME.sub('_', str(name)).strip().rstrip('. ')
    if not value:
        value = fallback
    stem = value.split('.', 1)[0].upper()
    if stem in _WINDOWS_RESERVED:
        value = f'_{value}'
    return value


def valid_novel_id(value):
    """Accept plain digit ids (linovelib) or ``<source>_<digits>`` (wenku8)."""
    value = str(value)
    if value.isdigit():
        return True
    source, sep, book_id = value.partition('_')
    return bool(sep and source and book_id.isdigit())


def image_cache_name(url):
    """Generate a stable collision-resistant name for an image URL."""
    path = urlsplit(url).path
    base = safe_filename(os.path.basename(path), 'image')
    base = re.sub(r'[^A-Za-z0-9._-]', '_', base)
    digest = hashlib.sha256(url.encode('utf-8')).hexdigest()[:16]
    return f'{digest}-{base}'


class CacheStore:
    """Own every runtime path and cache operation for one application root.

    Cache directories are ``<novel id>`` at first, and become
    ``<novel id>-<book title>`` once the title is known; existing named
    directories are discovered and reused on later runs.
    """

    def __init__(self, root):
        self.root = Path(root).resolve()
        self._named = {}
        self._migrate_legacy_dirs()
        self._migrate_legacy_output()
        self._scan_named_dirs()

    def _migrate_legacy_output(self):
        """Move pre-organization output files into per-format directories.

        Best-effort per item: 被占用（如浏览器正打开 HTML 书）的项目跳过，
        不中断其余迁移，下次运行再试。
        """
        if not self.output.is_dir():
            return
        for child in self.output.iterdir():
            if child.is_symlink():
                continue
            if child.is_dir():
                if child.name in OUTPUT_FORMAT_DIRS.values():
                    continue
                target = self.output / 'web' / child.name
            else:
                extension = child.suffix.lower().lstrip('.')
                if extension not in OUTPUT_FORMAT_DIRS:
                    continue
                target = self.output / OUTPUT_FORMAT_DIRS[extension] / child.name
            if target.exists():
                continue
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                continue
            self._rename_with_retry(child, target)

    @staticmethod
    def _rename_with_retry(source, target, attempts=8, wait=0.25):
        """Rename, tolerating transient file locks (AV/indexer scans).

        Returns False when the target stays locked after all attempts.
        """
        for attempt in range(attempts):
            try:
                source.rename(target)
                return True
            except OSError:
                if attempt + 1 == attempts:
                    return False
                time.sleep(wait)
        return False

    def _migrate_legacy_dirs(self):
        """Rename pre-prefix cache dirs (``204-书名``) to ``linovelib_204-书名``."""
        for base in (self.pages, self.images):
            if not base.is_dir():
                continue
            for child in base.iterdir():
                if not child.is_dir() or child.is_symlink():
                    continue
                novel_id, sep, _ = child.name.partition('-')
                if not novel_id.isdigit():
                    continue
                target = base / f'linovelib_{child.name}'
                if not target.exists():
                    self._rename_with_retry(child, target)

    @classmethod
    def from_cwd(cls):
        return cls(Path.cwd().resolve())

    @property
    def cache(self):
        return self.root / 'cache'

    @property
    def pages(self):
        return self.cache / 'pages'

    @property
    def images(self):
        return self.cache / 'images'

    @property
    def output(self):
        return self.root / 'output'

    def page_dir(self, novel_id):
        """Cache page directory for a novel, preferring a named one."""
        return self._resolve(self.pages, novel_id)

    def image_dir(self, novel_id):
        """Cache image directory for a novel, preferring a named one."""
        return self._resolve(self.images, novel_id)

    def _scan_named_dirs(self):
        """Map novel ids to existing ``<id>-<title>`` cache directories."""
        for base in (self.pages, self.images):
            if not base.is_dir():
                continue
            for child in base.iterdir():
                if not child.is_dir():
                    continue
                novel_id, sep, title = child.name.partition('-')
                if sep and valid_novel_id(novel_id) and title:
                    self._named.setdefault(novel_id, {})[base.name] = child.name

    def _resolve(self, base, novel_id):
        """Return the cache directory for a novel, preferring a named one."""
        named = self._named.get(str(novel_id), {}).get(base.name)
        return base / named if named else base / str(novel_id)

    @staticmethod
    def complete(path, min_size=PAGE_MIN_SIZE):
        path = Path(path)
        return path.is_file() and path.stat().st_size > min_size

    @staticmethod
    def read_text(path, encoding='utf-8'):
        return Path(path).read_text(encoding=encoding)

    @staticmethod
    def invalidate(path):
        path = Path(path)
        if path.is_file():
            path.unlink()

    def ensure_book(self, novel_id):
        self.page_dir(novel_id).mkdir(parents=True, exist_ok=True)
        self.image_dir(novel_id).mkdir(parents=True, exist_ok=True)

    def name_book_dirs(self, novel_id, title):
        """Rename bare id dirs to ``<id>-<safe title>`` once the title is known."""
        safe = safe_filename(title)
        for base in (self.pages, self.images):
            current = base / str(novel_id)
            target = base / f'{novel_id}-{safe}'
            if target.exists() or not current.is_dir():
                continue
            current.rename(target)
            self._named.setdefault(str(novel_id), {})[base.name] = target.name

    def catalog_path(self, novel_id):
        return self.page_dir(novel_id) / 'catalog.html'

    def chapter_page_path(self, novel_id, chapter_id, page):
        return self.page_dir(novel_id) / f'{chapter_id}_{page}.html'

    def illustration_page_path(self, novel_id, chapter_id):
        return self.page_dir(novel_id) / f'illu_{chapter_id}.html'

    def image_path(self, novel_id, name):
        return self.image_dir(novel_id) / name

    def output_path(self, name, format_name=None):
        """Output file path, grouped under ``output/<format>/`` when known."""
        target = self.output
        if format_name is not None:
            target = target / OUTPUT_FORMAT_DIRS[format_name]
        target.mkdir(parents=True, exist_ok=True)
        return target / name

    def statistics(self, novel_id):
        page_dir = self.page_dir(novel_id)
        image_dir = self.image_dir(novel_id)
        pages = sum(
            1 for path in page_dir.glob('*.html') if self.complete(path)
        ) if page_dir.exists() else 0
        images = sum(
            1 for path in image_dir.iterdir()
            if path.is_file() and '.part-' not in path.name
            and self.complete(path, IMAGE_MIN_SIZE)
        ) if image_dir.exists() else 0
        return pages, images

    def clear(self, names, dry_run=False):
        cleared = {}
        for name in names:
            directory = self._clear_directory(name)
            if not directory.is_dir():
                cleared[name] = ClearSummary()
                continue
            children = list(directory.iterdir())
            cleared[name] = self._summarize(children)
            if not dry_run:
                for child in children:
                    self._remove(child)
        if not dry_run:
            self._named.clear()
            self._scan_named_dirs()
        return cleared

    def _clear_directory(self, name):
        directories = {'pages': self.pages, 'images': self.images}
        if name not in directories:
            raise ValueError(f'不允许清理 cache/{name}')
        if self.cache.is_symlink() or directories[name].is_symlink():
            raise ValueError('不允许通过符号链接清理缓存')
        cache = self.cache.resolve()
        directory = directories[name].resolve()
        if directory.parent != cache:
            raise ValueError(f'缓存路径越界: {directory}')
        return directory

    @staticmethod
    def _summarize(paths):
        paths = list(paths)
        files = size = 0
        for path in paths:
            if path.is_symlink():
                files += 1
                size += path.lstat().st_size
                continue
            if path.is_file():
                files += 1
                size += path.stat().st_size
                continue
            for child in path.rglob('*'):
                if child.is_file() or child.is_symlink():
                    files += 1
                    size += child.lstat().st_size
        return ClearSummary(len(paths), files, size)

    @staticmethod
    def _remove(path):
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)

    def list_books(self):
        """Return sorted ``(novel id, display name, pages, images)`` tuples."""
        books = {}
        for base, kind in ((self.pages, 'pages'), (self.images, 'images')):
            if not base.is_dir():
                continue
            for child in base.iterdir():
                if not child.is_dir():
                    continue
                novel_id, sep, title = child.name.partition('-')
                if not valid_novel_id(novel_id):
                    continue
                entry = books.setdefault(
                    novel_id, [title if sep else novel_id, 0, 0],
                )
                if kind == 'pages':
                    entry[1] = sum(
                        1 for path in child.glob('*.html')
                        if self.complete(path)
                    )
                else:
                    entry[2] = sum(
                        1 for path in child.iterdir()
                        if path.is_file() and '.part-' not in path.name
                        and self.complete(path, IMAGE_MIN_SIZE)
                    )
        return sorted(
            (novel_id, name, pages, images)
            for novel_id, (name, pages, images) in books.items()
        )

    def clear_book(self, novel_id, dry_run=False):
        """Remove all cache directories (bare id or named) for one novel."""
        novel_id = str(novel_id)
        if not valid_novel_id(novel_id) or int(novel_id.split('_', 1)[-1]) <= 0:
            raise ValueError(f'无效的小说 ID: {novel_id}')
        targets = []
        prefix = f'{novel_id}-'
        for name in ('pages', 'images'):
            base = self._clear_directory(name)
            if not base.is_dir():
                continue
            for child in base.iterdir():
                if not child.is_dir() and not child.is_symlink():
                    continue
                if child.name == str(novel_id) or child.name.startswith(prefix):
                    targets.append(child)
        summary = self._summarize(targets)
        if not dry_run:
            for target in targets:
                self._remove(target)
            self._named.pop(str(novel_id), None)
        return summary
