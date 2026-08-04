"""Application configuration without import-time mutable state."""

from dataclasses import dataclass, field, replace

from .site import SITES

DEFAULT_SOURCE = 'linovelib'


@dataclass(frozen=True)
class DownloadSettings:
    """Network and concurrency settings for one command invocation."""

    source: str = DEFAULT_SOURCE
    base_url: str = field(default=None)  # 缺省按 source 从注册表推导
    # 保守默认：低频并行，减少触发站点反爬（403/429）退避。
    workers: int = 4
    image_workers: int = 6
    max_pages: int = 50
    page_rate: float = 5.0    # 页面请求间隔 0.20 秒
    image_rate: float = 15.0  # 图片 CDN 宽容，间隔约 0.07 秒
    attempts: int = 3

    def __post_init__(self):
        if self.source not in SITES:
            raise ValueError(f'不支持的站点来源: {self.source}')
        if self.base_url is None:
            object.__setattr__(self, 'base_url', SITES[self.source]['base_url'])

    def with_cli_overrides(self, *, source=None, workers=None, page_delay=None,
                           image_delay=None):
        changes = {}
        if source is not None:
            changes['source'] = source
            changes['base_url'] = SITES[source]['base_url']
        if workers is not None:
            changes['workers'] = workers
        if page_delay:
            changes['page_rate'] = 1.0 / page_delay
        if image_delay:
            changes['image_rate'] = 1.0 / image_delay
        return replace(self, **changes)
