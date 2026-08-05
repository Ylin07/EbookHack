"""Persistent HTTP transport, rate limiting, and retry policy."""

import os
import random
import threading
import time
import uuid

import httpx

from .control import interruptible_wait


DEFAULT_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
        'AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/126.0.0.0 Safari/537.36'
    ),
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.7',
    # The origin has historically returned malformed compressed responses.
    'Accept-Encoding': 'identity',
}

PAGE_BACKOFF_CAP = 30.0
IMAGE_BACKOFF_CAP = 15.0


class RateLimiter:
    """Thread-safe token bucket with a shared server-backoff gate.

    The rate climbs toward ``max_rate`` while windows stay clean and drops
    back to the base rate on throttling: fast when the server tolerates
    it, obedient waiting when it does not.
    """

    def __init__(self, rate, max_rate=None, adjust_interval=30.0):
        if rate <= 0:
            raise ValueError('请求速率必须大于 0')
        self.base_rate = float(rate)
        self.rate = float(rate)
        self.max_rate = max_rate
        self.adjust_interval = adjust_interval
        self._tokens = 1.0
        self._last = time.monotonic()
        self._blocked_until = 0.0
        self._lock = threading.Lock()
        self._window_start = time.monotonic()
        self._window_requests = 0
        self._window_throttles = 0

    def wait(self):
        while True:
            with self._lock:
                now = time.monotonic()
                if now < self._blocked_until:
                    # Do not accumulate a full burst of tokens while the
                    # server-requested cooldown is active.
                    self._last = now
                    delay = self._blocked_until - now
                else:
                    self._tokens = min(
                        self.rate, self._tokens + (now - self._last) * self.rate,
                    )
                    self._last = now
                    if self._tokens >= 1:
                        self._tokens -= 1
                        self._window_requests += 1
                        self._maybe_climb(now)
                        return
                    delay = (1 - self._tokens) / self.rate
            time.sleep(min(delay, 0.05))

    def defer(self, seconds):
        """Pause every request sharing this limiter after server throttling."""
        if seconds <= 0:
            return
        with self._lock:
            self._blocked_until = max(
                self._blocked_until, time.monotonic() + seconds,
            )
            self._window_throttles += 1
            self.rate = self.base_rate

    def _maybe_climb(self, now):
        if now - self._window_start < self.adjust_interval:
            return
        self._window_start = now
        requests = self._window_requests
        throttles = self._window_throttles
        self._window_requests = 0
        self._window_throttles = 0
        if requests == 0 or throttles or self.max_rate is None:
            return
        self.rate = min(self.max_rate, self.rate * 1.5)


class HttpFetcher:
    """Two persistent connection pools for main pages and image CDN traffic."""

    def __init__(
        self,
        page_rate,
        image_rate,
        page_connections=8,
        image_connections=12,
        attempts=3,
        connect_timeout=8.0,
        read_timeout=16.0,
        backoff_base=1.0,
        transport=None,
        checkpoint=None,
        on_status=None,
    ):
        self._lock = threading.Lock()
        self._clients = {}
        self._transport = transport
        self._checkpoint = checkpoint
        self.on_status = on_status
        self.page_rate = float(page_rate)
        self.image_rate = float(image_rate)
        self.page_connections = int(page_connections)
        self.image_connections = int(image_connections)
        self.attempts = int(attempts)
        self.connect_timeout = float(connect_timeout)
        self.read_timeout = float(read_timeout)
        self.backoff_base = float(backoff_base)
        self.page_limiter = RateLimiter(self.page_rate, max_rate=15.0)
        self.image_limiter = RateLimiter(self.image_rate)

    def _make_client(self, image):
        connections = self.image_connections if image else self.page_connections
        if self._transport is not None:
            return httpx.Client(
                headers=DEFAULT_HEADERS,
                follow_redirects=True,
                transport=self._transport,
                trust_env=True,
            )

        limits = httpx.Limits(
            max_connections=connections,
            max_keepalive_connections=connections,
            keepalive_expiry=30.0,
        )
        # Pass pool options to Client instead of constructing HTTPTransport
        # ourselves.  A custom transport bypasses httpx's environment-aware
        # routing; on Linovelib that can select a regional edge which serves
        # review placeholders in place of otherwise readable chapters.
        return httpx.Client(
            headers=DEFAULT_HEADERS,
            follow_redirects=True,
            http2=False,
            limits=limits,
            trust_env=True,
        )

    def _client(self, image):
        key = 'image' if image else 'page'
        client = self._clients.get(key)
        if client is not None:
            return client
        with self._lock:
            client = self._clients.get(key)
            if client is None:
                client = self._make_client(image)
                self._clients[key] = client
        return client

    @staticmethod
    def _retry_after(response, fallback, cap=60.0):
        value = response.headers.get('Retry-After', '').strip()
        if value:
            try:
                return min(float(value), cap)
            except ValueError:
                pass
        return min(fallback, cap)

    def fetch(self, url, out, referer=None, attempts=None):
        """Stream a URL atomically to disk and return its HTTP status string."""
        self._gate()
        image = referer is not None
        channel = '图片' if image else '页面'
        limiter = self.image_limiter if image else self.page_limiter
        client = self._client(image)
        total_attempts = attempts or self.attempts
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)

        for attempt in range(total_attempts):
            self._gate()
            limiter.wait()
            self._gate()
            temp = f'{out}.part-{uuid.uuid4().hex}'
            timeout = httpx.Timeout(
                connect=self.connect_timeout,
                read=self.read_timeout * (1 + attempt * 0.5),
                write=20.0,
                pool=10.0,
            )
            headers = {'Referer': referer} if referer else None
            response = None
            try:
                with client.stream('GET', url, headers=headers, timeout=timeout) as response:
                    code = response.status_code
                    if code == 200:
                        with open(temp, 'wb') as stream:
                            for chunk in response.iter_bytes():
                                stream.write(chunk)
                        os.replace(temp, out)
                        return '200'
                    if code == 404 and image:
                        return '404'  # 图片 404 是真实缺失，立即返回
                    # 页面 404 可能是站点风控伪装，与 5xx 一样走重试
                    if 400 <= code < 500 and code not in (403, 404, 408, 425, 429):
                        return str(code)
            except (httpx.TimeoutException, httpx.TransportError):
                code = None
            finally:
                if os.path.exists(temp):
                    os.remove(temp)

            if attempt + 1 >= total_attempts:
                return str(code) if code is not None else None

            base = self.backoff_base * (2 ** attempt)
            if code in (403, 429):
                cap = IMAGE_BACKOFF_CAP if image else PAGE_BACKOFF_CAP
                delay = self._retry_after(response, max(4.0, base), cap=cap)
                limiter.defer(delay)
                self._report(f'{channel}限流，等待约 {round(delay)} 秒')
            else:
                delay = base + random.uniform(0, min(0.5, self.backoff_base))
                self._report(
                    f'{channel}请求失败，{round(delay, 1)} 秒后'
                    f'第 {attempt + 2} 次重试',
                )
            self._interruptible_wait(delay)
        return None

    def _report(self, message):
        if self.on_status is not None:
            self.on_status(message)

    def _gate(self):
        if self._checkpoint is not None:
            self._checkpoint()

    def _interruptible_wait(self, seconds):
        interruptible_wait(seconds, self._gate)

    def close(self):
        with self._lock:
            clients = list(self._clients.values())
            self._clients = {}
        for client in clients:
            client.close()
