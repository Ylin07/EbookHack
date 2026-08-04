"""Local web interface for browsing, downloading, and managing the library."""

import threading
import webbrowser

from .server import EbookHackServer


def serve(port=8000, open_browser=True):
    """Start the local web GUI and block until interrupted."""
    server = EbookHackServer(('127.0.0.1', port))
    url = f'http://127.0.0.1:{port}'
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    print(f'EbookHack 网页界面已启动: {url}（Ctrl+C 退出）')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
