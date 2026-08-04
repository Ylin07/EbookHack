"""Remote-site adapters and the source registry.

新增小说源时：在 ``site/`` 下实现 :class:`SiteClient` 适配器，然后在
``SITES`` 注册一条记录（客户端类、base_url、URL 域名识别列表）即可；
CLI、配置、运行时和缓存命名全部从该注册表取用，两个源在程序中完全对等。
"""

from .linovelib import LinovelibClient
from .protocols import SiteClient
from .wenku8 import Wenku8Client

SITES = {
    'linovelib': {
        'client': LinovelibClient,
        'base_url': 'https://www.linovelib.com',
        'domains': ('linovelib.com',),
    },
    'wenku8': {
        'client': Wenku8Client,
        'base_url': 'https://www.wenku8.net',
        'domains': ('wenku8.net', 'wenku8.com'),
    },
}

__all__ = ['SiteClient', 'SITES', 'LinovelibClient', 'Wenku8Client']
