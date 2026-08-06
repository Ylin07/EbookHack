"""Plugin registry for remote-site adapters."""

from importlib import metadata
from typing import Dict, Iterable, Optional, Tuple

from .protocols import SitePlugin

ENTRY_POINT_GROUP = 'ebookhack.sites'

_SITES: Dict[str, SitePlugin] = {}


def register_site(plugin: SitePlugin) -> SitePlugin:
    """Register one site plugin and return it for decorator-style use."""
    if not isinstance(plugin, SitePlugin):
        raise TypeError('site plugin must be a SitePlugin')
    if not plugin.name:
        raise ValueError('site plugin name is required')
    if plugin.name in _SITES:
        if _SITES[plugin.name] == plugin:
            return plugin
        raise ValueError(f'duplicate site plugin: {plugin.name}')
    _SITES[plugin.name] = plugin
    return plugin


def register_sites(plugins: Iterable[SitePlugin]) -> None:
    for plugin in plugins:
        register_site(plugin)


def site_names() -> Tuple[str, ...]:
    return tuple(_SITES)


def get_site(name: str) -> SitePlugin:
    return _SITES[name]


def parse_book_url(url: str) -> Optional[Tuple[str, str]]:
    """Return ``(source, book_id)`` for any registered source URL."""
    for source, plugin in _SITES.items():
        if not plugin.matches(url):
            continue
        book_id = plugin.parse_book_url(url)
        return (source, book_id) if book_id else None
    return None


def load_entry_point_plugins(group: str = ENTRY_POINT_GROUP) -> None:
    """Load third-party site plugins exposed as package entry points."""
    try:
        entry_points = metadata.entry_points()
        selected = (
            entry_points.select(group=group)
            if hasattr(entry_points, 'select')
            else entry_points.get(group, ())
        )
    except Exception:
        return

    for entry_point in selected:
        loaded = entry_point.load()
        plugin = (
            loaded()
            if callable(loaded) and not isinstance(loaded, SitePlugin)
            else loaded
        )
        register_site(plugin)


SITES = _SITES
