"""Full-screen Textual TUI for the optional ``config.json`` file."""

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
)

from .config import FORMAT_CHOICES, PACES, sanitize_config
from .config_ui import _default_value
from .site import SITES

WIZARD_KEYS = ('source', 'format', 'pace', 'workers', 'image_workers')

_FIELD_TITLES = {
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


class ConfigApp(App):
    """Form-style editor for the five config keys."""

    TITLE = 'EbookHack 配置'
    CSS = """
    #form { width: 64; margin: 1 2; }
    .field-label { margin-top: 1; text-style: bold; }
    Select, Input { margin-bottom: 1; }
    #buttons { margin-top: 2; height: 3; }
    #buttons Button { margin-right: 1; }
    #status { height: 3; padding: 0 1; }
    """

    def __init__(self, config_path):
        super().__init__()
        self.config_path = Path(config_path)
        self.current = sanitize_config(self._read_config())
        self.saved = False

    def _read_config(self):
        try:
            data = json.loads(self.config_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with Vertical(id='form'):
            for key in ('source', 'format', 'pace'):
                yield Label(_FIELD_TITLES[key], classes='field-label')
                yield Select(
                    _options(key),
                    value=self.current.get(key, _default_value(key)),
                    id=key,
                )
            for key in ('workers', 'image_workers'):
                yield Label(_FIELD_TITLES[key], classes='field-label')
                yield Input(
                    value=str(self.current.get(key, _default_value(key))),
                    type='integer',
                    id=key,
                )
            with Horizontal(id='buttons'):
                yield Button('保存并退出', id='save', variant='primary')
                yield Button('取消', id='cancel')
        yield Static('', id='status')
        yield Footer()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == 'save':
            self._save()
        elif event.button.id == 'cancel':
            self.exit()

    def _collect(self):
        values = {}
        for key in ('source', 'format', 'pace'):
            values[key] = self.query_one(f'#{key}', Select).value
        for key in ('workers', 'image_workers'):
            raw = self.query_one(f'#{key}', Input).value
            values[key] = int(raw) if raw.strip() else None
        return values

    def _save(self) -> None:
        values = self._collect()
        if values['workers'] is None or values['image_workers'] is None \
                or values['workers'] < 1 or values['image_workers'] < 1:
            self._set_status('章节并发与图片并发必须为正整数', error=True)
            return
        write = {
            key: values[key] for key in WIZARD_KEYS
            if values[key] != _default_value(key)
        }
        if not write:
            self._set_status('全部保持默认值，无需写入配置文件。')
            self.saved = True
            self.exit()
            return
        self.config_path.write_text(
            json.dumps(write, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
        )
        self.saved = True
        self._set_status(f'已写入 {self.config_path.name}')
        self.exit()

    def _set_status(self, message, error=False):
        status = self.query_one('#status', Static)
        status.update(message)
        status.styles.color = 'red' if error else 'green'


def run_config_tui(config_path):
    """Run the full-screen editor; requires the ``tui`` extra (textual)."""
    ConfigApp(config_path).run()
