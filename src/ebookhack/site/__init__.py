"""Remote-site adapters and the source plugin registry.

新增小说源时：实现 :class:`SiteClient` 适配器，导出一个
``SitePlugin``，并通过 ``ebookhack.sites`` entry point 或启动时
``register_site()`` 注册即可。CLI、配置、运行时和缓存命名都从注册表读取。
"""

from .linovelib import LinovelibClient, PLUGIN as LINOVELIB_PLUGIN
from .protocols import SiteClient, SitePlugin
from .registry import (
    SITES,
    get_site,
    load_entry_point_plugins,
    parse_book_url,
    register_site,
    register_sites,
    site_names,
)
from .wenku8 import Wenku8Client, PLUGIN as WENKU8_PLUGIN

register_sites((LINOVELIB_PLUGIN, WENKU8_PLUGIN))
load_entry_point_plugins()

__all__ = [
    'SiteClient', 'SitePlugin', 'SITES', 'get_site',
    'parse_book_url', 'register_site', 'register_sites', 'site_names',
    'LinovelibClient', 'Wenku8Client',
]
