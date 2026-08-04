"""Unified Textual home screen: search (paste URL to download) + settings."""

import asyncio
import json
from pathlib import Path

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import (
    Button,
    Footer,
    Header,
    Input,
    Label,
    Select,
    Static,
    TabbedContent,
    TabPane,
)

from .config import (
    CONFIG_KEYS,
    CONFIG_NAME,
    FORMAT_CHOICES,
    PACES,
    default_value,
    sanitize_config,
)
from .site import SITES, parse_book_url

FIELD_TITLES = {
    'source': '来源',
    'format': '格式',
    'pace': '速率',
    'workers': '章节并发',
    'image_workers': '图片并发',
}


def _options(key):
    if key == 'source':
        return [
            (f'{source}（{SITES[source]["base_url"]}）', source)
            for source in SITES
        ]
    if key == 'format':
        return [(choice, choice) for choice in FORMAT_CHOICES]
    if key == 'pace':
        return [
            (
                f'{pace}（页面{PACES[pace]["page_rate"]:.0f}/s · '
                f'图片{PACES[pace]["image_rate"]:.0f}/s）',
                pace,
            )
            for pace in PACES
        ]
    return []


def fetch_book_title(source, book_id):
    """Resolve ``(title, author)`` via a throwaway runtime for confirmation.

    失败时返回空串，不阻断下载流程。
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


class SearchPane(Vertical):
    """搜索页签：粘贴 URL → 识别站点/ID → 书名确认 → 下载。"""

    def compose(self) -> ComposeResult:
        yield Label('粘贴小说页面 URL（书籍页 / 目录页 / 章节页均可）', classes='label')
        yield Input(
            placeholder='https://www.wenku8.net/book/13.htm', id='url',
        )
        yield Static('', id='search-hint')
        with Horizontal():
            yield Button('解析', id='parse', variant='primary')
            yield Button('取消', id='cancel')


class ConfigPane(Vertical):
    """设置页签：config.json 的五个键。"""

    def __init__(self, current):
        super().__init__()
        self.current = current

    def compose(self) -> ComposeResult:
        for key in ('source', 'format', 'pace'):
            yield Label(FIELD_TITLES[key], classes='label')
            yield Select(
                _options(key),
                value=self.current.get(key, default_value(key)),
                id=key,
            )
        for key in ('workers', 'image_workers'):
            yield Label(FIELD_TITLES[key], classes='label')
            yield Input(
                value=str(self.current.get(key, default_value(key))),
                type='integer',
                id=key,
            )
        yield Static('', id='config-hint')
        with Horizontal():
            yield Button('保存并退出', id='save', variant='primary')
            yield Button('退出', id='quit')


class HomeApp(App):
    """统一主界面：搜索与设置两个页签。"""

    TITLE = 'EbookHack'
    CSS = """
    Vertical { width: 76; margin: 1 2; }
    .label { margin-top: 1; text-style: bold; }
    Input, Select { margin-bottom: 1; }
    #search-hint, #config-hint { height: 3; padding: 0 1; }
    Horizontal { margin-top: 1; height: 3; }
    Button { margin-right: 1; }
    """

    def __init__(self, initial='search', config_path=None, lookup=None):
        super().__init__()
        self.initial = initial
        self.config_path = Path(config_path) if config_path else (
            Path.cwd() / CONFIG_NAME
        )
        self._lookup = lookup or fetch_book_title
        self.current = sanitize_config(self._read_config())
        self.result = None
        # ('search', source, book_id) 确认下载；('config-saved',) 保存完成
        self.search_selection = None

    def _read_config(self):
        try:
            data = json.loads(self.config_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with TabbedContent():
            with TabPane('搜索', id='pane-search'):
                yield SearchPane()
            with TabPane('设置', id='pane-config'):
                yield ConfigPane(self.current)
        yield Footer()

    def on_mount(self) -> None:
        tabbed = self.query_one(TabbedContent)
        tabbed.active = 'pane-config' if self.initial == 'config' else 'pane-search'

    # ---- 搜索页签 ----

    def _hint_search(self, message, error=False):
        hint = self.query_one('#search-hint', Static)
        hint.update(message)
        hint.styles.color = 'red' if error else 'green'

    def _parse_url(self) -> None:
        url = self.query_one('#url', Input).value.strip()
        parsed = parse_book_url(url)
        if parsed is None:
            self._hint_search(
                f'无法识别该 URL（支持：{"、".join(SITES)} 的小说页面）',
                error=True,
            )
            return
        source, book_id = parsed
        self.search_selection = (source, book_id)
        self.query_one('#parse', Button).label = '下载'
        self.query_one('#parse', Button).variant = 'success'
        self._hint_search(f'正在获取《{source} · {book_id}》的书籍信息…')
        self.run_worker(
            self._load_book_info(source, book_id), name='book-info',
        )

    async def _load_book_info(self, source, book_id):
        title, author = await asyncio.to_thread(
            self._lookup, source, book_id,
        )
        detail = f'{source} · 书籍 ID {book_id}'
        if title:
            detail += f' ·《{title}》{author}'
        self._hint_search(f'识别为 {detail} —— 再次回车或点「下载」开始')

    # ---- 设置页签 ----

    def _hint_config(self, message, error=False):
        hint = self.query_one('#config-hint', Static)
        hint.update(message)
        hint.styles.color = 'red' if error else 'green'

    def _save_config(self) -> None:
        values = {}
        for key in ('source', 'format', 'pace'):
            values[key] = self.query_one(f'#{key}', Select).value
        for key in ('workers', 'image_workers'):
            raw = self.query_one(f'#{key}', Input).value
            values[key] = int(raw) if raw.strip() else None
        if values['workers'] is None or values['image_workers'] is None \
                or values['workers'] < 1 or values['image_workers'] < 1:
            self._hint_config('章节并发与图片并发必须为正整数', error=True)
            return
        write = {
            key: values[key] for key in CONFIG_KEYS
            if values[key] != default_value(key)
        }
        if not write:
            self._hint_config('全部保持默认值，无需写入配置文件。')
            self.result = ('config-saved',)
            self.exit()
            return
        self.config_path.write_text(
            json.dumps(write, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
        )
        self._hint_config(f'已写入 {self.config_path.name}')
        self.result = ('config-saved',)
        self.exit()

    # ---- 事件 ----

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == 'parse':
            if self.search_selection is not None:
                self.result = ('search', *self.search_selection)
                self.exit()
            else:
                self._parse_url()
        elif event.button.id == 'cancel':
            self.exit()
        elif event.button.id == 'save':
            self._save_config()
        elif event.button.id == 'quit':
            self.exit()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != 'url':
            return
        if self.search_selection is not None:
            self.result = ('search', *self.search_selection)
            self.exit()
        else:
            self._parse_url()


def run_home(initial='search', config_path=None):
    """Run the unified home TUI; returns the app result or None on cancel."""
    app = HomeApp(initial=initial, config_path=config_path)
    app.run()
    return app.result
