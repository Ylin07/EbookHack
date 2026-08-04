"""Application-level errors shared across layers."""


class EbookHackError(RuntimeError):
    """Base class for expected application failures."""


class DownloadError(EbookHackError):
    """A required publication resource could not be downloaded or parsed."""


class ContentUnavailableError(DownloadError):
    """The site returned an access/review placeholder instead of content."""


class CatalogError(EbookHackError):
    """The remote catalog is unavailable or no longer recognizable."""
