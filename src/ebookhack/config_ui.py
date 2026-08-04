"""View and reset helpers for the optional ``config.json`` file.

交互式修改由 ``home_tui.py``（Textual 统一主界面）的设置页签负责；
本模块只提供 ``config --show`` 与 ``config --reset`` 的非交互功能。
"""

import json
from pathlib import Path

from rich.console import Console

from .config import (
    CONFIG_NAME,
    FORMAT_CHOICES,
    PACES,
    DownloadSettings,
    sanitize_config,
)
from .core.ui import THEME
from .site import SITES

CONFIG_KEYS = ('source', 'format', 'pace', 'workers', 'image_workers')


def _read_config_file(config_path):
    """Read a config file path; return {} when absent or malformed."""
    try:
        data = json.loads(Path(config_path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _pace_label(pace):
    return (
        f'{pace}（页面{PACES[pace]["page_rate"]:.0f}/s · '
        f'图片{PACES[pace]["image_rate"]:.0f}/s）'
    )


def _display_value(key, value):
    if key == 'pace':
        return _pace_label(value)
    if key == 'source':
        return f'{value}（{SITES[value]["base_url"]}）'
    return str(value)


def show_config(config_path, console=None):
    """Print the config file, candidates, and the effective settings."""
    console = console or Console(theme=THEME)
    raw = _read_config_file(config_path)
    config = sanitize_config(raw)

    if raw:
        console.print(f'配置文件：{config_path}', style='ui.cache')
        console.print_json(json.dumps(raw, ensure_ascii=False, indent=2))
        dropped = sorted(set(raw) - set(config))
        if dropped:
            console.print(
                f'无效键已忽略：{", ".join(dropped)}', style='yellow',
            )
    else:
        console.print(
            f'配置文件不存在：{config_path}（全部使用内置默认）',
            style='ui.cache',
        )

    console.print()
    console.print('可选值：', style='ui.cache')
    console.print(f'  source: {" | ".join(SITES)}')
    console.print(f'  format: {" | ".join(FORMAT_CHOICES)}')
    console.print(
        '  pace: ' + ' | '.join(
            f'{name}(页面{PACES[name]["page_rate"]:.0f}/s·'
            f'图片{PACES[name]["image_rate"]:.0f}/s)'
            for name in PACES
        ),
    )
    console.print('  workers / image_workers: 正整数')

    settings_config = {
        key: value for key, value in config.items() if key != 'format'
    }
    effective = DownloadSettings().with_cli_overrides(**settings_config)
    console.print()
    console.print('生效配置：', style='ui.cache')
    for key in CONFIG_KEYS:
        if key in config:
            source_note = '（来自 config.json）'
        else:
            source_note = '（内置默认）'
        if key == 'format':
            value = config.get('format', 'epub')
        elif key == 'pace':
            value = _pace_label(config.get('pace', 'normal'))
        elif key == 'source':
            value = _display_value('source', effective.source)
        else:
            value = getattr(effective, key)
        console.print(f'  {key} = {value} {source_note}')
    console.print()
    console.print('交互式修改：运行 linovel config（需要 Textual，见 README）')


def reset_config(config_path, console=None):
    """Delete the config file; returns True when something was removed."""
    console = console or Console(theme=THEME)
    if not Path(config_path).is_file():
        console.print('配置文件不存在，无需重置。', style='yellow')
        return False
    Path(config_path).unlink()
    console.print(f'已删除 {config_path}，全部恢复内置默认。', style='green')
    return True
