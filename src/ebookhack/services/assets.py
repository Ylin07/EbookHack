"""Concurrent image downloads shared by chapter and illustration workflows."""

from concurrent.futures import as_completed

from ..core.cache import IMAGE_MIN_SIZE, image_cache_name
from ..core.control import DownloadCancelled


class AssetDownloader:
    def __init__(self, settings, cache, fetcher, control):
        self.settings = settings
        self.cache = cache
        self.fetcher = fetcher
        self.control = control

    def download(self, novel_id, url):
        self.control.checkpoint()
        name = image_cache_name(url)
        path = self.cache.image_path(novel_id, name)
        if not self.cache.complete(path, IMAGE_MIN_SIZE):
            status = self.fetcher.fetch(
                url,
                str(path),
                referer=self.settings.base_url,
            )
            if status != '200':
                return None
        return name

    def download_many(self, novel_id, urls, executor, on_progress=None):
        self.control.checkpoint()
        if not urls:
            return []
        results = {}
        futures = {
            executor.submit(self.download, novel_id, url): (index, url)
            for index, url in enumerate(urls)
        }
        try:
            done = 0
            for future in as_completed(futures):
                index, _ = futures[future]
                results[index] = future.result()
                done += 1
                if on_progress:
                    on_progress(done, len(urls))
        except (KeyboardInterrupt, DownloadCancelled):
            self.control.cancel()
            for future in futures:
                future.cancel()
            raise
        return [results[index] for index in range(len(urls))]
