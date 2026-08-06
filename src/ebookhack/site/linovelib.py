"""Linovelib URL rules, HTML parsing, and catalog recovery."""

import re
from html import unescape

from ..core.control import interruptible_wait
from ..errors import CatalogError, ContentUnavailableError, DownloadError
from ..models import Catalog, Chapter, ChapterKind, RecoveryHint, Volume
from .protocols import SitePlugin


_UNREADABLE_MARKERS = (
    '沒有可閱讀的章節',
    '没有可阅读的章节',
    '內容可能審核未通過或需要足夠的權限',
    '内容可能审核未通过或需要足够的权限',
    '章節內容審核未通過',
    '章节内容审核未通过',
)


def unreadable_reason(html):
    """Return a reason when HTML is a site placeholder rather than content."""
    for marker in _UNREADABLE_MARKERS:
        if marker in html:
            return marker
    return None


def extract_body(html, keep_images=False):
    """Extract TextContent while retaining inline image positions when asked."""
    if unreadable_reason(html):
        return None
    match = re.search(
        r'<div id="TextContent" class="TextContent">(.*?)</div>\s*</div>',
        html,
        re.S,
    )
    if not match:
        return None
    body = re.sub(r'<div class="dag">.*?</div>', '', match.group(1), flags=re.S)
    output = []
    tokens = re.split(
        r'(<p\b[^>]*>|</p>|<br\s*/?>|<center\b[^>]*>.*?</center>)',
        body,
        flags=re.I | re.S,
    )
    for token in tokens:
        if not token or re.fullmatch(r'<p\b[^>]*>', token, re.I):
            continue
        if token.lower() == '</p>' or re.match(r'<br\s*/?>', token, re.I):
            output.append('\n')
        elif re.match(r'<center\b', token, re.I):
            output.append('\n◆\n')
        else:
            if keep_images:
                for image in re.finditer(r'<img[^>]*>', token):
                    tag = image.group(0)
                    url = (
                        re.search(r'data-src="([^"]+)"', tag)
                        or re.search(r'src="(https?://[^"]+)"', tag)
                    )
                    if url:
                        token = token.replace(
                            tag, f'\n[[IMG:{url.group(1)}]]\n',
                        )
            output.append(unescape(re.sub(r'<[^>]+>', '', token)).strip())
    return re.sub(r'\n{3,}', '\n\n', ''.join(output)).strip()


def parse_catalog(html):
    """Parse catalog order and retain inaccessible entries in their positions."""
    volumes = []
    recoveries = {}
    current = None
    previous = None
    missing_count = 0
    anchor = re.compile(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S | re.I)
    for match in anchor.finditer(html):
        href = match.group(1)
        title = unescape(re.sub(r'<[^>]+>', '', match.group(2))).strip()
        volume_match = re.fullmatch(r'/novel/\d+/vol_(\d+)\.html', href)
        chapter_match = re.fullmatch(r'/novel/\d+/(\d+)\.html', href)
        if volume_match and title:
            current = Volume(title)
            volumes.append(current)
        elif chapter_match and current is not None and title:
            chapter_id = chapter_match.group(1)
            kind = (
                ChapterKind.ILLUSTRATION
                if title == '插图' else ChapterKind.TEXT
            )
            current.chapters.append(Chapter(chapter_id, title, kind))
            previous = RecoveryHint(
                chapter_id, kind == ChapterKind.ILLUSTRATION,
            )
        elif href.startswith('javascript:cid(') and current is not None and title:
            missing_count += 1
            missing_id = f'missing_{missing_count}'
            current.chapters.append(Chapter.missing(missing_id, title, ''))
            if previous is not None:
                recoveries[missing_id] = previous
    return Catalog(volumes, recoveries)


def nextpage_href(html):
    """Read either the PC script variable or the visible next-page link."""
    scripted = re.search(r'\bnextpage\s*=\s*["\']([^"\']+)', html, re.I)
    if scripted:
        return scripted.group(1)
    linked = re.search(
        r'<a\b[^>]*href="([^"]+)"[^>]*>\s*下一页\s*</a>', html, re.I,
    )
    return linked.group(1) if linked else None


def extract_metadata(html):
    """Extract ``(book title, author)`` from a chapter page."""
    match = re.search(r"articlename:'([^']+)'[^}]*author:'([^']*)'", html)
    if match:
        return match.group(1), match.group(2) or '未知'
    match = re.search(r'<title>([^<_]+)', html)
    return (match.group(1).strip() if match else ''), '未知'


def illustration_urls(html):
    return re.findall(
        r'(?:data-src|src)="(https://[^"]+\.(?:jpe?g|png|gif|webp))"',
        html,
    )


def parse_book_url(url):
    match = re.search(r'/novel/(\d+)(?:/|\.|$)', url)
    return match.group(1) if match else None


class LinovelibClient:
    """Fetch and interpret Linovelib resources through injected infrastructure."""

    def __init__(self, settings, cache, fetcher, control):
        self.settings = settings
        self.cache = cache
        self.fetcher = fetcher
        self.control = control

    @staticmethod
    def _book_id(novel_id):
        return str(novel_id).split('_', 1)[-1]

    def _url(self, novel_id, resource):
        return f'{self.settings.base_url}/novel/{self._book_id(novel_id)}/{resource}'

    def cached_html(self, url, path, reject_unreadable=False):
        """Read valid cache or fetch, rejecting access placeholders."""
        if self.cache.complete(path):
            html = self.cache.read_text(path)
            reason = unreadable_reason(html) if reject_unreadable else None
            if reason is None:
                return html
            self.cache.invalidate(path)

        attempts = self.settings.attempts if reject_unreadable else 1
        last_reason = None
        for attempt in range(attempts):
            self.control.checkpoint()
            # Keep transport retries enabled here. They coordinate shared
            # backoff for 403/429 responses; this outer loop is specifically
            # for HTTP-200 access placeholders and serves a different role.
            if self.fetcher.fetch(url, str(path)) != '200':
                if reject_unreadable and attempt + 1 < attempts:
                    interruptible_wait(
                        1.0 * (2 ** attempt), self.control.checkpoint,
                    )
                    continue
                return None
            html = self.cache.read_text(path)
            last_reason = unreadable_reason(html) if reject_unreadable else None
            if last_reason is None:
                return html
            self.cache.invalidate(path)
            if attempt + 1 < attempts:
                interruptible_wait(
                    1.0 * (2 ** attempt), self.control.checkpoint,
                )
        raise ContentUnavailableError(
            f'站点返回不可阅读提示页（{last_reason}）: {url}',
        )

    def catalog(self, novel_id):
        path = self.cache.catalog_path(novel_id)
        html = self.cached_html(self._url(novel_id, 'catalog'), path)
        if html is None:
            raise CatalogError('目录页下载失败')
        catalog = parse_catalog(html)
        if not catalog.volumes:
            raise CatalogError('目录解析结果为空，站点结构可能已经变化')
        return catalog

    def chapter_page(self, novel_id, chapter_id, page):
        return self.cached_html(
            self._url(novel_id, f'{chapter_id}_{page}.html'),
            self.cache.chapter_page_path(novel_id, chapter_id, page),
            reject_unreadable=True,
        )

    def illustration_page(self, novel_id, chapter_id):
        return self.cached_html(
            self._url(novel_id, f'{chapter_id}.html'),
            self.cache.illustration_page_path(novel_id, chapter_id),
            reject_unreadable=True,
        )

    def parse_body(self, html, keep_images=False):
        return extract_body(html, keep_images)

    def parse_metadata(self, html):
        return extract_metadata(html)

    def parse_illustration_urls(self, html):
        return illustration_urls(html)

    def parse_page_url(self, url):
        match = re.search(r'/novel/(\d+)/(\d+)_(\d+)\.html', url)
        if not match:
            raise ValueError(
                'URL 格式不对，应为 .../novel/<ID>/<章节ID>_<页码>.html',
            )
        return f'linovelib_{match.group(1)}', match.group(2), int(match.group(3))

    def iter_chapter_pages(self, novel_id, chapter_id):
        """Yield ``(page_number, html)`` for each page of one chapter in order."""
        page = 1
        while page <= self.settings.max_pages:
            self.control.checkpoint()
            html = self.chapter_page(novel_id, chapter_id, page)
            yield page, html
            if html is None:
                return
            book_id = self._book_id(novel_id)
            href = nextpage_href(html)
            same = href and re.fullmatch(
                rf'/novel/{re.escape(book_id)}/'
                rf'{re.escape(str(chapter_id))}_(\d+)\.html',
                href,
            )
            if not same or int(same.group(1)) <= page:
                return
            page = int(same.group(1))
        raise DownloadError(
            f'章节 {chapter_id} 超过分页上限 {self.settings.max_pages}',
        )

    def discover_next_chapter_id(
        self, novel_id, previous_id, previous_is_illustration=False,
    ):
        """Follow previous-entry navigation to a hidden chapter ID."""
        self.control.checkpoint()
        if previous_is_illustration:
            pages = [(1, self.illustration_page(novel_id, previous_id))]
        else:
            pages = []
            try:
                for page, html in self.iter_chapter_pages(
                    novel_id, previous_id,
                ):
                    pages.append((page, html))
            except DownloadError:
                pass  # 分页超限：已收集的页面足以尝试恢复

        html = pages[-1][1] if pages else None
        if html is None:
            return None
        href = nextpage_href(html)
        book_id = self._book_id(novel_id)
        match = href and re.fullmatch(
            rf'/novel/{re.escape(book_id)}/(\d+)(?:_1)?\.html', href,
        )
        if not match or match.group(1) == str(previous_id):
            return None
        return match.group(1)

    def recover_catalog_chapters(self, novel_id, catalog, selected_volumes):
        """Recover selected missing entries while preserving catalog order.

        The candidate id comes from the previous chapter's own next-page
        navigation, which the site itself maintains, so no extra title
        validation is performed.
        """
        recovered = []
        for volume in selected_volumes:
            for chapter in volume.chapters:
                self.control.checkpoint()
                hint = catalog.recoveries.get(chapter.id)
                if hint is None or chapter.kind != ChapterKind.MISSING:
                    continue
                try:
                    candidate = self.discover_next_chapter_id(
                        novel_id,
                        hint.previous_id,
                        hint.previous_is_illustration,
                    )
                except ContentUnavailableError:
                    candidate = None
                if candidate:
                    chapter.id = candidate
                    chapter.kind = (
                        ChapterKind.ILLUSTRATION
                        if chapter.title == '插图' else ChapterKind.TEXT
                    )
                    chapter.missing_reason = None
                    recovered.append((volume.title, chapter.title, candidate))
        return recovered


PLUGIN = SitePlugin(
    name='linovelib',
    client=LinovelibClient,
    base_url='https://www.linovelib.com',
    domains=('linovelib.com',),
    parse_book_url=parse_book_url,
)
