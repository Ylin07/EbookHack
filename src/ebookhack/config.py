"""Application configuration without import-time mutable state."""

import json
from dataclasses import dataclass, field, replace
from pathlib import Path

from .site import SITES

DEFAULT_SOURCE = 'linovelib'
FORMAT_CHOICES = ('txt', 'epub', 'pdf', 'html')
CONFIG_NAME = 'config.json'

# config.json 支持的全部键，顺序即 TUI 表单顺序。
CONFIG_KEYS = ('source', 'format', 'pace', 'workers', 'image_workers')

# 速率档位：一个档位同时决定页面与图片两个通道的速率。
PACES = {
    'fast': {'page_rate': 20.0, 'image_rate': 50.0},
    'normal': {'page_rate': 5.0, 'image_rate': 15.0},
    'conservative': {'page_rate': 2.0, 'image_rate': 5.0},
}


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

    def with_cli_overrides(self, *, source=None, workers=None,
                           image_workers=None, pace=None, page_delay=None,
                           image_delay=None):
        """Return a copy with CLI/config overrides applied.

        ``pace`` 提供页面/图片两个通道的速率预设；显式的
        ``page_delay``/``image_delay`` 按通道覆盖预设。
        """
        changes = {}
        if source is not None:
            changes['source'] = source
            changes['base_url'] = SITES[source]['base_url']
        if workers is not None:
            changes['workers'] = workers
        if image_workers is not None:
            changes['image_workers'] = image_workers
        if pace is not None:
            if pace not in PACES:
                raise ValueError(f'不支持的速率档位: {pace}')
            if page_delay is None:
                changes['page_rate'] = PACES[pace]['page_rate']
            if image_delay is None:
                changes['image_rate'] = PACES[pace]['image_rate']
        if page_delay:
            changes['page_rate'] = 1.0 / page_delay
        if image_delay:
            changes['image_rate'] = 1.0 / image_delay
        return replace(self, **changes)


def load_config(root):
    """Read the optional ``config.json``; return {} when absent or malformed."""
    path = Path(root) / CONFIG_NAME
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def default_value(key):
    """内置默认值；pace/format 不是 DownloadSettings 字段，单独映射。"""
    if key == 'format':
        return 'epub'
    if key == 'pace':
        return 'normal'
    return getattr(DownloadSettings(), key)


def _positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def sanitize_config(config):
    """Keep only recognized keys with valid values; drop the rest."""
    checks = {
        'source': lambda value: value in SITES,
        'pace': lambda value: value in PACES,
        'format': lambda value: value in FORMAT_CHOICES,
        'workers': _positive_int,
        'image_workers': _positive_int,
    }
    return {
        key: value for key, value in config.items()
        if key in checks and checks[key](value)
    }
