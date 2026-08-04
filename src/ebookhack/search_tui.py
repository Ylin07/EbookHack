"""Textual TUI: paste a novel page URL to find and download a book."""

import asyncio

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Footer, Header, Input, Label, Static

from .site import SITES, parse_book_url


def fetch_book_title(source, book_id):
    """Resolve ``(title, author)`` for a book via a throwaway runtime.

    搜索确认阶段提前抓取书名，让用户确认没有找错书；失败时返回空串，
    不阻断下载流程。
    """
    from .config import DownloadSettings
    from .models import ChapterKind
    from .runtime import ApplicationRuntime

    internal = f'{source}_{book_id}'
    try:
        with ApplicationRuntime.create(
            settings=DownloadSettings(source=source),
        ) as runtime:
            catalog = runtime.site.catalog(internal)
            if source == 'wenku8':
                return runtime.site.parse_metadata('')
            first = next(
                (
                    chapter
                    for volume in catalog.volumes
                    for chapter in volume.chapters
                    if chapter.kind == ChapterKind.TEXT
                ),
                None,
            )
            if first is not None:
                html = runtime.site.chapter_page(internal, first.id, 1)
                if html:
                    title, author = runtime.site.parse_metadata(html)
                    if title:
                        return title, author
            return catalog.volumes[0].title, ''
    except Exception:
        return '', ''


class SearchApp(App):
    """Two-step flow: paste URL -> confirm the recognized book -> download."""

    TITLE = 'EbookHack 搜索'
    CSS = """
    #panel { width: 76; margin: 1 2; }
    .label { margin-top: 1; text-style: bold; }
    Input { margin-bottom: 1; }
    #hint { height: 3; padding: 0 1; }
    #buttons { margin-top: 1; height: 3; }
    #buttons Button { margin-right: 1; }
    """

    def __init__(self, lookup=None):
        super().__init__()
        self.result = None  # (source, book_id) once confirmed
        self._lookup = lookup or fetch_book_title

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with Vertical(id='panel'):
            yield Label('粘贴小说页面 URL（书籍页 / 目录页 / 章节页均可）', classes='label')
            yield Input(
                placeholder='https://www.wenku8.net/book/13.htm',
                id='url',
            )
            yield Static('', id='hint')
            with Horizontal(id='buttons'):
                yield Button('解析', id='parse', variant='primary')
                yield Button('取消', id='cancel')
        yield Footer()

    def _hint(self, message, error=False):
        hint = self.query_one('#hint', Static)
        hint.update(message)
        hint.styles.color = 'red' if error else 'green'

    def _parse(self) -> None:
        url = self.query_one('#url', Input).value.strip()
        parsed = parse_book_url(url)
        if parsed is None:
            self._hint(
                f'无法识别该 URL（支持：{"、".join(SITES)} 的小说页面）',
                error=True,
            )
            return
        source, book_id = parsed
        self.result = (source, book_id)
        parse_button = self.query_one('#parse', Button)
        parse_button.label = '下载'
        parse_button.variant = 'success'
        self._hint(f'正在获取《{source} · {book_id}》的书籍信息…')
        self.run_worker(self._load_info(source, book_id), name='book-info')

    async def _load_info(self, source, book_id):
        title, author = await asyncio.to_thread(
            self._lookup, source, book_id,
        )
        detail = f'{source} · 书籍 ID {book_id}'
        if title:
            detail += f' ·《{title}》{author}'
        self._hint(f'识别为 {detail} —— 再次回车或点「下载」开始')

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == 'cancel':
            self.exit()
        elif event.button.id == 'parse':
            if self.result is not None:
                self.exit()
            else:
                self._parse()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if self.result is None:
            self._parse()
        else:
            self.exit()


def prompt_book_url():
    """Run the search TUI; returns ``(source, book_id)`` or None on cancel."""
    app = SearchApp()
    app.run()
    return app.result
