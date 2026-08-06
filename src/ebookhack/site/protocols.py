"""Site adapter contract consumed by DownloadService and commands."""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Generator, List, Optional, Protocol, Tuple, Type

from ..models import Catalog, Volume


class SiteClient(Protocol):
    """Contract every site adapter must satisfy.

    ``novel_id`` here is the source-scoped cache identifier
    ``<source>_<digits>`` (e.g. ``"linovelib_204"``, ``"wenku8_204"``).
    Chapter ids are always digit strings.
    """

    def catalog(self, novel_id: str) -> Catalog: ...

    def recover_catalog_chapters(
        self, novel_id: str, catalog: Catalog,
        selected_volumes: List[Volume],
    ) -> List[Tuple[str, str, str]]: ...

    def chapter_page(
        self, novel_id: str, chapter_id: str, page: int,
    ) -> Optional[str]: ...

    def illustration_page(
        self, novel_id: str, chapter_id: str,
    ) -> Optional[str]: ...

    def parse_body(
        self, html: str, keep_images: bool = False,
    ) -> Optional[str]: ...

    def parse_metadata(self, html: str) -> Tuple[str, str]: ...

    def parse_illustration_urls(self, html: str) -> List[str]: ...

    def iter_chapter_pages(
        self, novel_id: str, chapter_id: str,
    ) -> Generator[Tuple[int, Optional[str]], None, None]: ...

    def cached_html(
        self, url: str, path: Path, reject_unreadable: bool = False,
    ) -> Optional[str]: ...

    def parse_page_url(self, url: str) -> Tuple[str, str, int]:
        """Return ``(novel_id, chapter_id, page)`` from a raw page URL."""
        ...


@dataclass(frozen=True)
class SitePlugin:
    """Registration metadata for one remote novel source."""

    name: str
    client: Type[SiteClient]
    base_url: str
    domains: Tuple[str, ...]
    parse_book_url: Callable[[str], Optional[str]]

    def matches(self, url: str) -> bool:
        return any(domain in url for domain in self.domains)
