"""Download orchestration independent from CLI and publication formats."""

import re
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..core.control import DownloadCancelled
from ..errors import DownloadError
from ..models import (
    Book,
    BookPlan,
    Chapter,
    ChapterKind,
    DownloadFailure,
    DownloadResult,
    Volume,
)

MISSING_CATALOG_REASON = (
    '站点目录将此章节标记为当前不可下载，正文未包含在输出文件中。'
)


class DownloadService:
    """Turn remote catalog entries into a typed, publication-ready Book."""

    def __init__(self, settings, cache, site, control, assets):
        self.settings = settings
        self.cache = cache
        self.site = site
        self.control = control
        self.assets = assets

    def prepare_book(
        self, novel_id, volume_indices=None, title=None, author=None,
        catalog=None,
    ):
        """Load catalog, select volumes, recover gaps, and resolve metadata."""
        self.cache.ensure_book(novel_id)
        catalog = catalog or self.site.catalog(novel_id)
        all_volumes = catalog.volumes
        if volume_indices is None:
            selected_sources = all_volumes
        else:
            selected_sources = [
                volume for index, volume in enumerate(all_volumes, 1)
                if index in volume_indices
            ]
        selected = list(selected_sources)
        recovered = self.site.recover_catalog_chapters(
            novel_id, catalog, selected,
        )

        book_title = title or (selected[0].title if len(selected) == 1 else '')
        book_author = author or ''
        if not book_title or not book_author:
            first = next(
                (
                    chapter
                    for volume in all_volumes
                    for chapter in volume.chapters
                    if chapter.kind == ChapterKind.TEXT
                ),
                None,
            )
            if first is not None:
                html = self.site.chapter_page(novel_id, first.id, 1)
                if html:
                    detected_title, detected_author = self.site.parse_metadata(
                        html,
                    )
                    book_title = book_title or detected_title
                    book_author = book_author or detected_author
        book_title = book_title or f'novel-{novel_id}'
        self.cache.name_book_dirs(novel_id, book_title)
        return BookPlan(
            id=str(novel_id),
            title=book_title,
            author=book_author or '未知',
            volumes=selected,
            all_volume_count=len(all_volumes),
            recovered=recovered,
        )

    def download_book(self, plan, progress, allow_partial=False):
        """Download all entries concurrently while retaining catalog order."""
        results = {}
        failures = []

        def run(volume_index, chapter_index, volume, chapter, image_executor):
            self.control.checkpoint()
            if chapter.kind == ChapterKind.MISSING:
                downloaded = Chapter.missing(
                    chapter.id, chapter.title, MISSING_CATALOG_REASON,
                )
            elif chapter.kind == ChapterKind.ILLUSTRATION:
                images = self.illustration(
                    plan.id,
                    chapter.id,
                    on_image=lambda done, total: progress.activity(
                        f'插图 {done}/{total}',
                    ),
                    executor=image_executor,
                )
                downloaded = Chapter.illustration(
                    chapter.id, chapter.title, images,
                )
            else:
                text = self.chapter_text(
                    plan.id, chapter.id, image_executor=image_executor,
                )
                downloaded = Chapter.text_chapter(
                    chapter.id, chapter.title, text,
                )
            return (volume_index, chapter_index), downloaded

        try:
            with ThreadPoolExecutor(
                max_workers=self.settings.image_workers,
            ) as image_executor:
                with ThreadPoolExecutor(
                    max_workers=self.settings.workers,
                ) as chapter_executor:
                    futures = {
                        chapter_executor.submit(
                            run,
                            volume_index,
                            chapter_index,
                            volume,
                            chapter,
                            image_executor,
                        ): (volume_index, chapter_index, volume, chapter)
                        for volume_index, volume in enumerate(plan.volumes)
                        for chapter_index, chapter in enumerate(volume.chapters)
                    }
                    try:
                        for future in as_completed(futures):
                            self.control.checkpoint()
                            volume_index, chapter_index, volume, chapter = futures[future]
                            try:
                                key, downloaded = future.result()
                            except DownloadCancelled:
                                raise
                            except Exception as exc:
                                failure = DownloadFailure(
                                    volume.title, chapter.title, str(exc),
                                )
                                failures.append(failure)
                                progress.item_failed()
                                if allow_partial:
                                    results[(volume_index, chapter_index)] = Chapter.missing(
                                        chapter.id,
                                        chapter.title,
                                        '本章节下载失败，未包含正文。'
                                        f'错误信息：{exc}',
                                    )
                            else:
                                results[key] = downloaded
                                progress.item_done()
                    except (KeyboardInterrupt, DownloadCancelled):
                        self.control.cancel()
                        for future in futures:
                            future.cancel()
                        raise
        except (KeyboardInterrupt, DownloadCancelled) as exc:
            self.control.cancel()
            raise DownloadCancelled('页面缓存已保存，重跑同一条命令可续传') from exc

        volumes = []
        for volume_index, planned_volume in enumerate(plan.volumes):
            chapters = [
                results[(volume_index, chapter_index)]
                for chapter_index in range(len(planned_volume.chapters))
                if (volume_index, chapter_index) in results
            ]
            if chapters:
                volumes.append(Volume(planned_volume.title, chapters))
        return DownloadResult(
            Book(plan.id, plan.title, plan.author, volumes), failures,
        )

    def download_chapter(self, novel_id, chapter_id, title, progress):
        self.cache.ensure_book(novel_id)
        try:
            with ThreadPoolExecutor(
                max_workers=self.settings.image_workers,
            ) as image_executor:
                text = self.chapter_text(
                    novel_id,
                    chapter_id,
                    on_page=lambda page: progress.page(chapter_id, page),
                    image_executor=image_executor,
                )
        except KeyboardInterrupt as exc:
            self.control.cancel()
            raise DownloadCancelled('用户中断') from exc
        chapter = Chapter.text_chapter(chapter_id, title, text)
        html = self.site.chapter_page(novel_id, chapter_id, 1)
        if html:
            detected_title, _ = self.site.parse_metadata(html)
            if detected_title:
                self.cache.name_book_dirs(novel_id, detected_title)
        return Book(str(novel_id), title, '未知', [Volume(title, [chapter])])

    def chapter_text(
        self, novel_id, chapter_id, on_page=None, image_executor=None,
    ):
        """Download one chapter, keeping pages and images in order.

        All page HTML is fetched first at full page-channel speed; the
        images are then downloaded concurrently in one batch, so page
        fetching never stalls on image downloads.
        """
        pages = []
        for page, html in self.site.iter_chapter_pages(novel_id, chapter_id):
            if on_page:
                on_page(page)
            if html is None:
                raise DownloadError(
                    f'章节 {chapter_id} 第 {page} 页下载失败',
                )
            text = self.site.parse_body(html, keep_images=True)
            if text is None:
                raise DownloadError(
                    f'章节 {chapter_id} 第 {page} 页无正文容器',
                )
            pages.append(text)

        per_page = []
        all_urls = []
        for text in pages:
            urls = list(dict.fromkeys(
                re.findall(r'\[\[IMG:([^\]]+)\]\]', text),
            ))
            per_page.append(urls)
            all_urls.extend(urls)
        names = self.assets.download_many(
            novel_id, all_urls, executor=image_executor,
        )

        texts = []
        offset = 0
        for text, urls in zip(pages, per_page):
            for url, name in zip(urls, names[offset:offset + len(urls)]):
                if not name:
                    raise DownloadError(
                        f'章节 {chapter_id} 的插图下载失败: {url}',
                    )
                text = text.replace(f'[[IMG:{url}]]', f'[[IMG:{name}]]')
            offset += len(urls)
            texts.append(text)
        return '\n'.join(texts)

    def illustration(self, novel_id, chapter_id, on_image=None, executor=None):
        self.control.checkpoint()
        html = self.site.illustration_page(novel_id, chapter_id)
        if html is None:
            raise DownloadError(f'插图页 {chapter_id} 下载失败')
        urls = self.site.parse_illustration_urls(html)
        if not urls:
            raise DownloadError(f'插图页 {chapter_id} 未发现任何图片')
        results = self.assets.download_many(
            novel_id, urls, executor=executor, on_progress=on_image,
        )
        failed = [
            url for url, result in zip(urls, results) if not result
        ]
        if failed:
            raise DownloadError(
                f'插图页 {chapter_id} 有 {len(failed)} 张图片下载失败',
            )
        return results

    def download_page_text(self, url):
        match = re.search(r'/novel/(\d+)/(\d+)_(\d+)\.html', url)
        if not match:
            raise ValueError(
                'URL 格式不对，应为 .../novel/<ID>/<章节ID>_<页码>.html',
            )
        novel_id, chapter_id, page = match.groups()
        self.cache.ensure_book(novel_id)
        html = self.site.cached_html(
            url,
            self.cache.chapter_page_path(novel_id, chapter_id, page),
        )
        if html is None:
            raise DownloadError('下载失败')
        text = self.site.parse_body(html)
        if text is None:
            raise DownloadError('页面没有可识别的正文，未生成输出')
        return text
