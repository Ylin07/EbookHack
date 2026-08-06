"""Wenku8 URL rules, GBK HTML parsing, and single-page chapter handling.

Wenku8 differs from Linovelib in a few structural ways:

- 每个源用内部小说 ID ``wenku8_<book_id>`` 命名缓存，避免与 linovelib
  的数字 ID 冲突；实际书号是 ``<book_id>``。
- 书籍信息页 ``/book/<book_id>.htm`` 提供书名、作者和目录路径前缀
  ``/novel/<novel_id1>/<book_id>/``；``novel_id1`` 是站点的路由前缀，
  与卷数无关，必须从该页解析。
- 目录页 ``/novel/<novel_id1>/<book_id>/index.htm`` 单页包含全部卷；
  卷标为 ``<td class="vcss">`` 行，章节为 ``<td class="ccss">`` 内的相对链接。
- 章节每章一页、无分页、无独立插图页、无隐藏章节，正文在
  ``<div id="content">`` 内以 ``<br>`` 分段，页面为 GBK 编码。
"""

import re
from html import unescape
from urllib.parse import urlsplit

from ..errors import CatalogError
from ..models import Catalog, Chapter, ChapterKind, Volume
from .protocols import SitePlugin

ENCODING = 'gb18030'

# 站点正文遗留的已死图床外链（宿主机已无法连接，网页中同样显示为裂图）。
# 跳过它们而不是反复重试，避免拖垮整本下载。
_DEAD_IMAGE_HOSTS = frozenset({'www.sky-fire.com', 'sky-fire.com'})


def _dead_image(url):
    try:
        return urlsplit(url).netloc.lower() in _DEAD_IMAGE_HOSTS
    except ValueError:
        return True


def parse_catalog(html):
    """Parse the single index page into volumes with their chapters."""
    volumes = []
    current = None
    chapters_without_volume = []

    rows = re.finditer(
        r'<td class="(vcss|ccss)"[^>]*>(.*?)</td>', html, re.S | re.I,
    )
    for match in rows:
        kind, inner = match.group(1).lower(), match.group(2)
        if kind == 'vcss':
            title = unescape(re.sub(r'<[^>]+>', '', inner)).strip()
            if title:
                current = Volume(title)
                volumes.append(current)
        elif kind == 'ccss':
            link = re.search(
                r'<a\b[^>]*href="(\d+)\.htm"[^>]*>(.*?)</a>', inner, re.S | re.I,
            )
            if not link:
                continue
            chapter = Chapter(
                link.group(1),
                unescape(re.sub(r'<[^>]+>', '', link.group(2))).strip(),
                ChapterKind.TEXT,
            )
            if current is not None:
                current.chapters.append(chapter)
            else:
                chapters_without_volume.append(chapter)

    if not volumes and chapters_without_volume:
        volumes = [Volume('全书', chapters_without_volume)]
    elif volumes and chapters_without_volume:
        volumes[0].chapters[:0] = chapters_without_volume
    return Catalog(volumes)


def extract_body(html, keep_images=False):
    """Extract the ``#content`` div, stripping ads and converting <br>."""
    match = re.search(
        r'<div id="content">(.*?)</div>', html, re.S | re.I,
    )
    if not match:
        return None
    body = match.group(1)
    body = re.sub(r'<ul id="contentdp"[^>]*>.*?</ul>', '', body, flags=re.S | re.I)
    body = re.sub(r'<script[^>]*>.*?</script>', '', body, flags=re.S | re.I)
    body = re.sub(r'<br\s*/?>', '\n', body, flags=re.I)
    if keep_images:
        for image in re.finditer(r'<img\b[^>]*>', body, re.I):
            tag = image.group(0)
            url = (
                re.search(r'data-src="([^"]+)"', tag)
                or re.search(r'src="(https?://[^"]+)"', tag)
            )
            if url and not _dead_image(url.group(1)):
                body = body.replace(tag, f'\n[[IMG:{url.group(1)}]]\n')
    text = unescape(re.sub(r'<[^>]+>', '', body))
    lines = [line.strip() for line in text.split('\n')]
    output = []
    blank = 0
    for line in lines:
        if line:
            output.append(line)
            blank = 0
        elif output and blank == 0:
            output.append('')
            blank = 1
    return '\n'.join(output).strip() or None


def parse_book_info(html):
    """Extract ``(title, author, novel_id1, cover_url)`` from the book page."""
    match = re.search(r'<title>([^<]+)</title>', html, re.S)
    title = author = ''
    if match:
        parts = [part.strip() for part in match.group(1).split('-')]
        if parts:
            title = parts[0]
        if len(parts) >= 2:
            author = parts[1]
    path = re.search(
        r'/novel/(\d+/\d+)/index\.htm', html,
    )
    cover = re.search(
        r'<img\b[^>]*src="(https?://[^"]+/\d+s\.jpg)"', html,
    )
    return (
        title,
        author,
        (path.group(1).split('/', 1)[0] if path else ''),
        (cover.group(1) if cover else ''),
    )


def illustration_urls(html):
    return [
        url for url in re.findall(
            r'(?:data-src|src)="(https?://[^"]+\.(?:jpe?g|png|gif|webp))"',
            html,
        )
        if not _dead_image(url)
    ]


def parse_book_url(url):
    match = re.search(r'/book/(\d+)\.htm', url)
    if match:
        return match.group(1)
    match = re.search(r'/novel/\d+/(\d+)(?:/|\.)', url)
    return match.group(1) if match else None


class Wenku8Client:
    """Fetch and interpret Wenku8 resources through injected infrastructure."""

    def __init__(self, settings, cache, fetcher, control):
        self.settings = settings
        self.cache = cache
        self.fetcher = fetcher
        self.control = control
        self._info = {}
        self._current_id = None

    def _book_id(self, novel_id):
        return novel_id.split('_', 1)[1]

    def cached_html(self, url, path, reject_unreadable=False):
        """Read valid cache or fetch; wenku8 has no access-placeholder pages."""
        if self.cache.complete(path):
            return self.cache.read_text(path, encoding=ENCODING)
        self.control.checkpoint()
        if self.fetcher.fetch(url, str(path)) != '200':
            return None
        return self.cache.read_text(path, encoding=ENCODING)

    def _book_info(self, novel_id):
        """Resolve and memoize book title/author and the novel routing prefix."""
        if novel_id in self._info:
            return self._info[novel_id]
        self._current_id = novel_id
        book_id = self._book_id(novel_id)
        path = self.cache.page_dir(novel_id) / 'book.html'
        url = f'{self.settings.base_url}/book/{book_id}.htm'
        html = self.cached_html(url, path)
        if html is None:
            raise CatalogError(f'书籍信息页下载失败: {url}')
        title, author, novel_id1, cover_url = parse_book_info(html)
        if not novel_id1:
            raise CatalogError('书籍信息页无法解析出小说目录路径，站点结构可能已经变化')
        info = {
            'title': title, 'author': author,
            'novel_id1': novel_id1, 'cover_url': cover_url,
        }
        self._info[novel_id] = info
        return info

    def _url(self, novel_id, resource):
        novel_id1 = self._book_info(novel_id)['novel_id1']
        return (
            f'{self.settings.base_url}/novel/{novel_id1}/'
            f'{self._book_id(novel_id)}/{resource}'
        )

    def catalog(self, novel_id):
        path = self.cache.catalog_path(novel_id)
        if self.cache.complete(path):
            html = self.cache.read_text(path, encoding=ENCODING)
        else:
            html = self.cached_html(self._url(novel_id, 'index.htm'), path)
        if html is None:
            raise CatalogError('目录页下载失败')
        catalog = parse_catalog(html)
        if not catalog.volumes:
            raise CatalogError('目录解析结果为空，站点结构可能已经变化')
        self._prepend_cover(novel_id, catalog)
        return catalog

    def _prepend_cover(self, novel_id, catalog):
        """Put the book cover at the head of the first volume.

        wenku8 没有插图章，封面 URL 位于书籍信息页；注入一个插图章节后，
        EPUB/PDF/HTML 会自动把它用作封面，bookshelf 也能提取到封面图。
        """
        try:
            cover_url = self._book_info(novel_id).get('cover_url', '')
        except CatalogError:
            cover_url = ''
        if cover_url:
            catalog.volumes[0].chapters.insert(
                0, Chapter.illustration('cover', '封面', [cover_url]),
            )

    def chapter_page(self, novel_id, chapter_id, page):
        self._current_id = novel_id
        path = self.cache.chapter_page_path(novel_id, chapter_id, page)
        if self.cache.complete(path):
            return self.cache.read_text(path, encoding=ENCODING)
        return self.cached_html(
            self._url(novel_id, f'{chapter_id}.htm'), path,
        )

    def illustration_page(self, novel_id, chapter_id):
        """Only the injected cover entry has a (synthetic) illustration page."""
        if chapter_id == 'cover':
            try:
                url = self._book_info(novel_id).get('cover_url', '')
            except CatalogError:
                url = ''
            if url:
                return f'<html><body><img src="{url}"></body></html>'
        return None

    def parse_body(self, html, keep_images=False):
        return extract_body(html, keep_images)

    def parse_metadata(self, html):
        info = self._info.get(self._current_id)
        if info is None and self._current_id is not None:
            try:
                info = self._book_info(self._current_id)
            except CatalogError:
                info = None
        if info is None:
            return '', '未知'
        return info.get('title', ''), info.get('author') or '未知'

    def parse_illustration_urls(self, html):
        return illustration_urls(html)

    def parse_page_url(self, url):
        match = re.search(r'/novel/(\d+)/(\d+)/(\d+)\.htm', url)
        if not match:
            raise ValueError(
                'URL 格式不对，应为 .../novel/<ID1>/<book_id>/<章节ID>.htm',
            )
        return f"wenku8_{match.group(2)}", match.group(3), 1

    def iter_chapter_pages(self, novel_id, chapter_id):
        """Yield ``(1, html)`` — wenku8 chapters never paginate."""
        self.control.checkpoint()
        html = self.chapter_page(novel_id, chapter_id, 1)
        yield 1, html

    def recover_catalog_chapters(
        self, novel_id, catalog, selected_volumes,
    ):
        return []


PLUGIN = SitePlugin(
    name='wenku8',
    client=Wenku8Client,
    base_url='https://www.wenku8.net',
    domains=('wenku8.net', 'wenku8.com'),
    parse_book_url=parse_book_url,
)
