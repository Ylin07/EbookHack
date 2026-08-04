"""Dependency composition for one CLI invocation."""

from dataclasses import dataclass
from pathlib import Path

from .config import DownloadSettings
from .core.cache import CacheStore
from .core.control import DownloadControl
from .core.network import HttpFetcher
from .publishers.epub import EpubPublisher
from .publishers.html import HtmlPublisher
from .publishers.pdf import PdfPublisher
from .publishers.txt import TxtPublisher
from .services.assets import AssetDownloader
from .services.downloader import DownloadService
from .site import SITES
from .site.protocols import SiteClient


@dataclass
class ApplicationRuntime:
    """Explicit ownership boundary for stateful application components."""

    settings: DownloadSettings
    cache: CacheStore
    control: DownloadControl
    fetcher: HttpFetcher
    site: SiteClient
    assets: AssetDownloader
    downloads: DownloadService
    epub_publisher: EpubPublisher
    html_publisher: HtmlPublisher
    txt_publisher: TxtPublisher

    @classmethod
    def create(cls, settings=None, paths=None):
        settings = settings or DownloadSettings()
        cache = CacheStore(paths or Path.cwd().resolve())
        control = DownloadControl()
        fetcher = HttpFetcher(
            settings.page_rate,
            settings.image_rate,
            settings.workers,
            settings.image_workers,
            attempts=settings.attempts,
            checkpoint=control.checkpoint,
        )
        site = SITES[settings.source]['client'](
            settings, cache, fetcher, control,
        )
        assets = AssetDownloader(settings, cache, fetcher, control)
        downloads = DownloadService(
            settings, cache, site, control, assets,
        )
        epub_publisher = EpubPublisher(control)
        html_publisher = HtmlPublisher(control)
        txt_publisher = TxtPublisher(control)
        return cls(
            settings,
            cache,
            control,
            fetcher,
            site,
            assets,
            downloads,
            epub_publisher,
            html_publisher,
            txt_publisher,
        )

    def publisher_for(self, format_name, pdf_font=None):
        if format_name == 'epub':
            return self.epub_publisher
        if format_name == 'html':
            return self.html_publisher
        if format_name == 'txt':
            return self.txt_publisher
        if format_name == 'pdf':
            return PdfPublisher(self.control, font_path=pdf_font)
        raise ValueError(f'不支持的输出格式: {format_name}')

    def close(self):
        self.fetcher.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
