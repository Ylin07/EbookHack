"""Local web server: JSON API, SSE progress push, and background downloads."""

import json
import queue
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..commands import run_book
from ..config import DownloadSettings
from ..runtime import ApplicationRuntime

STATIC_DIR = Path(__file__).parent / 'static'


class GuiProgress:
    """Progress adapter pushing events to the browser client."""

    def __init__(self, emit, total=None):
        self._emit = emit
        self.total = total
        self.succeeded = 0
        self.failed = 0

    def _progress(self):
        self._emit('progress', {
            'done': self.succeeded + self.failed,
            'total': self.total,
            'failed': self.failed,
        })

    def item_done(self):
        self.succeeded += 1
        self._progress()

    def item_failed(self):
        self.failed += 1
        self._progress()

    def mark_failed(self):
        self.failed += 1
        self._progress()

    def activity(self, message):
        self._emit('status', message)

    def page(self, cid, page):
        pass

    def done(self):
        pass


class EbookHackServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr):
        super().__init__(addr, Handler)
        self.listeners = []
        self._running = False
        self._lock = threading.Lock()

    def emit(self, event, data=None):
        payload = f'event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n'
        for listener in list(self.listeners):
            listener.put(payload)

    def library(self):
        with ApplicationRuntime.create() as runtime:
            return runtime.cache.list_books()

    def clear_book(self, novel_id):
        with ApplicationRuntime.create() as runtime:
            return runtime.cache.clear_book(novel_id)

    def start_download(self, payload):
        with self._lock:
            if self._running:
                return False
            self._running = True
        threading.Thread(
            target=self._work, args=(payload,), daemon=True,
        ).start()
        return True

    def _work(self, payload):
        runtime = None
        try:
            settings = DownloadSettings().with_cli_overrides(
                workers=payload.get('workers'),
                page_delay=payload.get('page_delay'),
                image_delay=payload.get('image_delay'),
            )
            runtime = ApplicationRuntime.create(settings)
            progress = GuiProgress(self.emit)

            def on_plan(plan):
                progress.total = plan.total
                self.emit('plan', {
                    'title': plan.title,
                    'author': plan.author,
                    'total': plan.total,
                    'volumes': len(plan.volumes),
                })

            output, result = run_book(
                runtime,
                str(payload['nid']),
                volumes=payload.get('volumes'),
                title=payload.get('title'),
                author=payload.get('author'),
                file_format=payload.get('format', 'epub'),
                allow_partial=bool(payload.get('allow_partial')),
                progress=progress,
                on_plan=on_plan,
            )
            self.emit('done', {'output': str(output)})
            if result.failures:
                self.emit(
                    'status',
                    f'{len(result.failures)} 个条目下载失败（已部分输出）',
                )
        except Exception as exc:
            self.emit('error', str(exc))
        finally:
            if runtime is not None:
                runtime.close()
            self._running = False


class Handler(BaseHTTPRequestHandler):
    server: EbookHackServer

    def log_message(self, format, *args):
        pass

    def _json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == '/':
            html = (STATIC_DIR / 'index.html').read_text(encoding='utf-8')
            body = html.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == '/api/library':
            self._json(200, {'books': self.server.library()})
        elif self.path == '/api/events':
            self._sse()
        else:
            self._json(404, {'error': 'not found'})

    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        try:
            payload = json.loads(self.rfile.read(length) or b'{}')
        except json.JSONDecodeError:
            payload = {}
        if self.path == '/api/download':
            ok = self.server.start_download(payload)
            self._json(200, {'ok': ok})
        elif self.path.startswith('/api/library/'):
            novel_id = self.path.rsplit('/', 1)[-1]
            self._json(200, {'removed': self.server.clear_book(novel_id)})
        elif self.path == '/api/open':
            webbrowser.open(payload.get('path', ''))
            self._json(200, {'ok': True})
        else:
            self._json(404, {'error': 'not found'})

    def _sse(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Connection', 'keep-alive')
        self.end_headers()
        listener = queue.Queue()
        self.server.listeners.append(listener)
        try:
            while True:
                try:
                    payload = listener.get(timeout=15)
                    self.wfile.write(payload.encode('utf-8'))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b': keepalive\n\n')
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            self.server.listeners.remove(listener)
