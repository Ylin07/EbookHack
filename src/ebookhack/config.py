"""Application configuration without import-time mutable state."""

from dataclasses import dataclass, replace


DEFAULT_BASE_URL = 'https://www.linovelib.com'


@dataclass(frozen=True)
class DownloadSettings:
    """Network and concurrency settings for one command invocation."""

    base_url: str = DEFAULT_BASE_URL
    # 保守默认：低频并行，减少触发站点反爬（403/429）退避。
    workers: int = 4
    image_workers: int = 6
    max_pages: int = 50
    page_rate: float = 5.0    # 页面请求间隔 0.20 秒
    image_rate: float = 15.0  # 图片 CDN 宽容，间隔约 0.07 秒
    attempts: int = 3

    def with_cli_overrides(self, *, workers=None, page_delay=None, image_delay=None):
        return replace(
            self,
            workers=workers if workers is not None else self.workers,
            page_rate=1.0 / page_delay if page_delay else self.page_rate,
            image_rate=1.0 / image_delay if image_delay else self.image_rate,
        )
