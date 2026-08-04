"""Textual TUI: paste a novel page URL to find and download a book."""

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Footer, Header, Input, Label, Static

from .site import SITES, parse_book_url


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

    def __init__(self):
        super().__init__()
        self.result = None  # (source, book_id) once confirmed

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
        self._hint(
            f'识别为 {source} · 书籍 ID {book_id} —— 再次回车或点「下载」开始',
        )
        parse_button = self.query_one('#parse', Button)
        parse_button.label = '下载'
        parse_button.variant = 'success'
        self.result = parsed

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
