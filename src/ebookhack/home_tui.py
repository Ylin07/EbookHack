"""Unified Textual home screen: URL import + default-parameter editor.

单页面流程：粘贴小说 URL → 自动填充来源/书籍 ID 并确认书名 →
在同一个页面上修改默认参数（格式/速率/并发）→ 下载。
默认参数修改会持久化到 config.json，后续下载沿用。
"""

import asyncio
import json
from pathlib import Path

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import (
    Button,
    Footer,
    Header,
    Input,
    Label,
    Select,
    Static,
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

PARAM_KEYS = ('format', 'pace', 'workers', 'image_workers')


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


class HomeApp(App):
    """URL 导入下载 + 默认参数编辑，单页面。"""

    TITLE = 'EbookHack'
    CSS = """
    #panel { width: 88; margin: 1 2; }
    #target, #params {
        height: auto;
        border: round $primary;
        padding: 0 1 1 1;
        margin: 0 0 1 0;
    }
    .label { margin-top: 1; text-style: bold; }
    .row { height: 4; margin-bottom: 1; }
    .inline-label { width: auto; padding: 0 1 0 0; }
    .row Select, .row Input { width: 1fr; }
    #url { margin-bottom: 1; }
    #book-hint, #status { height: 3; padding: 0 1; }
    .actions { height: 3; }
    Button { margin-right: 1; }
    """

    def __init__(self, config_path=None, lookup=None):
        super().__init__()
        self.config_path = Path(config_path) if config_path else (
            Path.cwd() / CONFIG_NAME
        )
        self._lookup = lookup or fetch_book_title
        self.current = sanitize_config(self._read_config())
        self.result = None
        # ('search', source, book_id, params) 确认下载；None 取消
        self.book_info = None  # 书名确认时的 (source, book_id)

    def _read_config(self):
        try:
            data = json.loads(self.config_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with VerticalScroll(id='panel'):
            with Vertical(id='target') as target:
                target.border_title = '要下载的书'
                yield Label('小说页面 URL（书籍页 / 目录页 / 章节页均可）', classes='label')
                yield Input(
                    placeholder='https://www.wenku8.net/book/13.htm', id='url',
                )
                with Horizontal(classes='row'):
                    yield Label('来源', classes='inline-label')
                    yield Select(
                        _options('source'),
                        value=self.current.get(
                            'source', default_value('source'),
                        ),
                        id='source',
                    )
                    yield Label('书籍 ID', classes='inline-label')
                    yield Input(value='', type='integer', id='book-id')
                yield Static('', id='book-hint')
                with Horizontal(classes='actions'):
                    yield Button('下载', id='download', variant='primary')
            with Vertical(id='params') as params:
                params.border_title = '默认参数（保存后用于后续下载）'
                with Horizontal(classes='row'):
                    yield Label('格式', classes='inline-label')
                    yield Select(
                        _options('format'),
                        value=self.current.get(
                            'format', default_value('format'),
                        ),
                        id='format',
                    )
                    yield Label('速率', classes='inline-label')
                    yield Select(
                        _options('pace'),
                        value=self.current.get('pace', default_value('pace')),
                        id='pace',
                    )
                with Horizontal(classes='row'):
                    yield Label('章节并发', classes='inline-label')
                    yield Input(
                        value=str(self.current.get(
                            'workers', default_value('workers'),
                        )),
                        type='integer', id='workers',
                    )
                    yield Label('图片并发', classes='inline-label')
                    yield Input(
                        value=str(self.current.get(
                            'image_workers', default_value('image_workers'),
                        )),
                        type='integer', id='image-workers',
                    )
                yield Static('', id='status')
                with Horizontal(classes='actions'):
                    yield Button('保存默认参数', id='save')
                    yield Button('退出', id='quit')
        yield Footer()

    # ---- 提示 ----

    def _hint(self, message, error=False):
        hint = self.query_one('#status', Static)
        hint.update(message)
        hint.styles.color = 'red' if error else 'green'

    def _hint_book(self, message, error=False):
        hint = self.query_one('#book-hint', Static)
        hint.update(message)
        hint.styles.color = 'red' if error else 'green'

    # ---- URL 解析与书名确认 ----

    def _parse_url(self) -> None:
        url = self.query_one('#url', Input).value.strip()
        parsed = parse_book_url(url)
        if parsed is None:
            self._hint_book(
                f'无法识别该 URL（支持：{"、".join(SITES)} 的小说页面）',
                error=True,
            )
            return
        source, book_id = parsed
        self.query_one('#source', Select).value = source
        self.query_one('#book-id', Input).value = book_id
        self._hint_book('正在获取书籍信息…')
        self.run_worker(
            self._load_book_info(source, book_id), name='book-info',
        )

    async def _load_book_info(self, source, book_id):
        title, author = await asyncio.to_thread(
            self._lookup, source, book_id,
        )
        self.book_info = (source, book_id)
        if title:
            self._hint_book(f'《{title}》{author} —— 可点击「下载」')
        else:
            self._hint_book('书籍信息获取失败，仍可下载')

    # ---- 参数收集与保存 ----

    def _collect_params(self):
        values = {}
        for key in ('format', 'pace'):
            values[key] = self.query_one(f'#{key}', Select).value
        for key, widget_id in (('workers', 'workers'),
                               ('image_workers', 'image-workers')):
            raw = self.query_one(f'#{widget_id}', Input).value
            values[key] = int(raw) if raw.strip() else None
        return values

    def _validate_params(self):
        values = self._collect_params()
        if values['workers'] is None or values['image_workers'] is None \
                or values['workers'] < 1 or values['image_workers'] < 1:
            self._hint('章节并发与图片并发必须为正整数', error=True)
            return None
        return values

    def _save_defaults(self, values, announce=True) -> bool:
        write = {
            key: values[key] for key in PARAM_KEYS
            if values[key] != default_value(key)
        }
        if not write:
            if announce:
                self._hint('参数均为默认值，无需写入 config.json')
            return True
        self.config_path.write_text(
            json.dumps(write, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
        )
        if announce:
            self._hint(f'已写入 {self.config_path.name}')
        return True

    # ---- 动作 ----

    def _download(self) -> None:
        source = self.query_one('#source', Select).value
        book_id = self.query_one('#book-id', Input).value.strip()
        if not book_id.isdigit():
            self._hint('请先粘贴小说 URL 或填写书籍 ID', error=True)
            return
        params = self._validate_params()
        if params is None:
            return
        self._save_defaults(params, announce=False)
        self.result = ('search', source, book_id, params)
        self.exit()

    def _save(self) -> None:
        params = self._validate_params()
        if params is not None:
            self._save_defaults(params)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == 'download':
            self._download()
        elif event.button.id == 'save':
            self._save()
        elif event.button.id == 'quit':
            self.exit()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == 'url':
            self._parse_url()


def run_home(config_path=None):
    """Run the unified home TUI; returns the result or None on cancel."""
    app = HomeApp(config_path=config_path)
    app.run()
    return app.result
