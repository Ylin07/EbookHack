"""Interactive TUI wizard for the optional ``config.json`` file."""

import json
import os
import sys
from pathlib import Path

from rich.console import Console
from rich.prompt import Confirm, IntPrompt

from .config import (
    CONFIG_NAME,
    DEFAULT_SOURCE,
    FORMAT_CHOICES,
    PACES,
    DownloadSettings,
    sanitize_config,
)
from .core.ui import THEME
from .site import SITES

# 向导管理的全部键，顺序即向导提问顺序。
WIZARD_KEYS = ('source', 'format', 'pace', 'workers', 'image_workers')

_UP_KEYS = {'up', 'w', 'W'}
_DOWN_KEYS = {'down', 's', 'S'}
_CANCEL_KEYS = {'esc', 'q', 'Q'}


def _read_config_file(config_path):
    """Read a config file path; return {} when absent or malformed."""
    try:
        data = json.loads(Path(config_path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _read_key():
    """Read one keypress; returns a logical name ('up'/'down'/'enter'/...)."""
    if os.name == 'nt':
        import msvcrt

        ch = msvcrt.getwch()
        if ch in ('\x00', '\xe0'):  # 功能键前缀（方向键等）
            ch = msvcrt.getwch()
            return {'H': 'up', 'P': 'down'}.get(ch, ch)
        return {'\r': 'enter', '\x1b': 'esc', '\x03': 'ctrl-c'}.get(ch, ch)
    import select
    import termios
    import tty

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)
        if ch == '\x1b':
            if select.select([sys.stdin], [], [], 0.1)[0]:
                seq = sys.stdin.read(2)
                return {'[A': 'up', '[B': 'down'}.get(seq, 'esc')
            return 'esc'
        return {'\r': 'enter', '\x03': 'ctrl-c'}.get(ch, ch)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _wait_key(timeout=5.0):
    """Wait up to *timeout* seconds for a keypress; None when silent.

    伪终端（如 CI/远程执行）里 isatty 为真但无人按键，不能无限阻塞。
    """
    if os.name == 'nt':
        import msvcrt
        import time as _time

        deadline = _time.monotonic() + timeout
        while _time.monotonic() < deadline:
            if msvcrt.kbhit():
                return _read_key()
            _time.sleep(0.05)
        return None
    import select

    readable, _, _ = select.select([sys.stdin], [], [], timeout)
    return _read_key() if readable else None


def _render_selector(title, options, index, console):
    console.print(f'{title}', style='ui.cache')
    for position, option in enumerate(options):
        marker = '▸ ' if position == index else '  '
        style = 'bold cyan' if position == index else 'default'
        console.print(f'{marker}{option}', style=style)


def select_option(title, options, current=None, console=None):
    """Direction-key picker; returns the chosen option or None on cancel."""
    console = console or Console(theme=THEME)
    index = max(0, options.index(current)) if current in options else 0
    height = len(options) + 1  # 标题 + 选项行
    first = True
    while True:
        if first:
            _render_selector(title, options, index, console)
            first = False
        else:
            console.print(f'\x1b[{height}A\x1b[J', end='')
            _render_selector(title, options, index, console)
        key = _wait_key()
        if key is None:
            console.print('未检测到交互输入，已取消。', style='yellow')
            return None
        if key in _UP_KEYS and index > 0:
            index -= 1
        elif key in _DOWN_KEYS and index < len(options) - 1:
            index += 1
        elif key in ('enter', '\r'):
            console.print()
            return options[index]
        elif key in _CANCEL_KEYS or key == 'ctrl-c':
            console.print()
            return None


def ask_int(title, current, console=None, minimum=1):
    """Numeric input; returns the chosen value or None on cancel."""
    console = console or Console(theme=THEME)
    try:
        return IntPrompt.ask(
            title, default=str(current), console=console, show_default=True,
        )
    except KeyboardInterrupt:
        console.print()
        return None


def _candidate_values(key):
    if key == 'source':
        return list(SITES)
    if key == 'format':
        return list(FORMAT_CHOICES)
    if key == 'pace':
        return list(PACES)
    return None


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


def _display_title(key, hint):
    return f'[{key}] 当前：{hint}  （回车保持，↑/↓ 选择，q 取消）'


def _default_value(key):
    """内置默认值；pace/format 不是 DownloadSettings 字段，单独映射。"""
    if key == 'format':
        return 'epub'
    if key == 'pace':
        return 'normal'
    return getattr(DownloadSettings(), key)


def run_wizard(config_path, console=None):
    """Interactively edit the five config keys and write them back.

    Returns True when the file was written, False on cancel.
    """
    console = console or Console(theme=THEME)
    current = sanitize_config(_read_config_file(config_path))
    defaults = DownloadSettings()

    console.print('配置文件', style='ui.cache', end='')
    console.print(f'  {config_path}（{CONFIG_NAME}）')

    values = dict(current)
    for key in WIZARD_KEYS:
        value = values.get(key, _default_value(key))
        if key in ('workers', 'image_workers'):
            chosen = ask_int(_display_title(key, value), value, console)
        else:
            options = _candidate_values(key)
            display_options = [
                _display_value(key, option) for option in options
            ]
            display_current = _display_value(key, value)
            chosen = select_option(
                _display_title(key, display_current),
                display_options, display_current, console,
            )
            if chosen is not None:
                chosen = chosen.split('（', 1)[0]  # 去掉 label 后缀还原原值
        if chosen is None:
            console.print('已取消，未修改任何配置。', style='yellow')
            return False
        values[key] = chosen

    write = {
        key: values[key] for key in WIZARD_KEYS
        if values[key] != _default_value(key)
    }
    if not write:
        console.print('全部保持默认值，无需写入配置文件。', style='yellow')
        return False
    console.print()
    console.print('将写入以下配置：', style='ui.cache')
    console.print_json(json.dumps(write, ensure_ascii=False, indent=2))
    if not Confirm.ask('确认写入？', console=console, default=True):
        console.print('已取消，未修改任何配置。', style='yellow')
        return False
    config_path.write_text(
        json.dumps(write, ensure_ascii=False, indent=2) + '\n',
        encoding='utf-8',
    )
    console.print(f'已写入 {config_path}', style='green')
    return True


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
    for key in WIZARD_KEYS:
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
    console.print('交互式修改：运行 linovel config（需要真实终端）')


def reset_config(config_path, console=None):
    """Delete the config file; returns True when something was removed."""
    console = console or Console(theme=THEME)
    if not Path(config_path).is_file():
        console.print('配置文件不存在，无需重置。', style='yellow')
        return False
    Path(config_path).unlink()
    console.print(f'已删除 {config_path}，全部恢复内置默认。', style='green')
    return True
