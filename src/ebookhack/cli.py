"""Argument parsing and lifecycle for the ``linovel`` command."""

import argparse
import re
import sys
from pathlib import Path

from .commands import COMMANDS
from .config import (
    DEFAULT_SOURCE,
    FORMAT_CHOICES,
    PACES,
    DownloadSettings,
    load_config,
    sanitize_config,
)
from .core.control import DownloadCancelled, KeyboardController
from .core.ui import stage
from .errors import EbookHackError
from .runtime import ApplicationRuntime
from .site import SITES


def positive_int(value):
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError('必须大于 0')
    return parsed


def positive_float(value):
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError('必须大于 0')
    return parsed


def book_target(value):
    """Accept one positive novel ID or the batch target ``all``."""
    return 'all' if value.lower() == 'all' else positive_int(value)


def clear_target(value):
    """Accept one cache kind, ``all``, or a novel ID.

    Bare digits map to the default source (``204`` -> ``linovelib_204``);
    source-prefixed IDs (``wenku8_204``) pass through unchanged.
    """
    target = value.lower()
    if target in {'pages', 'images', 'all'}:
        return target
    if re.fullmatch(r'[a-z0-9]+_[1-9]\d*', target):
        return target
    try:
        return f'{DEFAULT_SOURCE}_{positive_int(value)}'
    except (TypeError, ValueError, argparse.ArgumentTypeError):
        pass
    raise argparse.ArgumentTypeError(
        '只能是小说 ID、pages、images 或 all',
    )


SOURCE_CHOICES = tuple(SITES)


def detect_source_from_url(url):
    """Return the source a raw page URL belongs to, or None if unknown."""
    for source, entry in SITES.items():
        if any(domain in url for domain in entry['domains']):
            return source
    return None


def add_source_argument(parser):
    group = parser.add_argument_group('来源')
    group.add_argument(
        '-s', '--source', choices=SOURCE_CHOICES, default=None,
        help='小说来源站点：' + ' | '.join(SOURCE_CHOICES) +
             f'（默认 {DEFAULT_SOURCE}；page 命令按 URL 域名自动识别）',
    )


def add_output_group(parser, *, author=False):
    group = parser.add_argument_group('输出')
    group.add_argument(
        '-f', '--format', choices=FORMAT_CHOICES, default=None,
        help='输出格式（默认 epub，可用 config.json 覆盖）',
    )
    group.add_argument(
        '--pdf-font', help='PDF 使用的中文 TTF/TTC 字体文件',
    )
    group.add_argument(
        '-o', '--output', help='输出文件路径（缺省 output/ 下按书名命名）',
    )
    group.add_argument(
        '-t', '--title', help='书名/章节名覆盖',
    )
    if author:
        group.add_argument('-a', '--author', help='作者覆盖')


def add_pacing_group(parser, *, allow_partial=False):
    group = parser.add_argument_group('下载控制')
    settings = DownloadSettings()
    group.add_argument(
        '-w', '--workers', type=positive_int, default=None,
        help=f'章节并发数（默认 {settings.workers}）',
    )
    group.add_argument(
        '--image-workers', type=positive_int, default=None,
        help=f'图片并发数（默认 {settings.image_workers}）',
    )
    group.add_argument(
        '--pace', choices=tuple(PACES), default=None,
        help='下载速率档位：' + ' | '.join(
            f'{name}(页面{PACES[name]["page_rate"]:.0f}/s·'
            f'图片{PACES[name]["image_rate"]:.0f}/s)'
            for name in PACES
        ) + '（默认 normal）',
    )
    group.add_argument(
        '-d', '--delay', type=positive_float, default=None,
        help='页面请求间隔秒（精确覆盖 --pace，高级选项）',
    )
    group.add_argument(
        '--image-delay', '--img-delay', type=positive_float, default=None,
        help='图片请求间隔秒（精确覆盖 --pace，高级选项）',
    )
    if allow_partial:
        group.add_argument(
            '--allow-partial', action='store_true',
            help='接受下载失败，并在原目录位置标注',
        )


def add_logging_group(parser, *, debug=False):
    group = parser.add_argument_group('日志')
    if debug:
        mode = group.add_mutually_exclusive_group()
        mode.add_argument(
            '--debug', action='store_true',
            help='显示隐藏章节恢复详情等调试日志',
        )
        mode.add_argument(
            '--quiet', action='store_true',
            help='仅显示警告、错误和最终输出',
        )
    else:
        group.add_argument(
            '--quiet', action='store_true',
            help='仅显示警告、错误和最终输出',
        )


def build_parser(defaults=None):
    defaults = defaults or DownloadSettings()
    parser = argparse.ArgumentParser(
        prog='linovel',
        description='轻小说下载工具（支持 ' + '、'.join(SOURCE_CHOICES) + '）',
    )
    commands = parser.add_subparsers(dest='cmd', required=True)

    clear = commands.add_parser(
        'clear', help='安全清理指定书籍或缓存类型',
    )
    clear.add_argument(
        'what', nargs='*', type=clear_target,
        help='小说 ID、pages、images 或 all；缺省不删除',
    )
    clear.add_argument(
        '--yes', action='store_true',
        help='确认执行 pages、images 或 all 全量清理',
    )
    clear.add_argument(
        '--dry-run', action='store_true',
        help='只显示将删除的内容，不执行删除',
    )

    commands.add_parser('list', help='列出已缓存的书')

    commands.add_parser(
        'search',
        help='粘贴小说页面 URL，识别站点后下载（TUI 输入框）',
    )

    config = commands.add_parser(
        'config', help='查看或交互式修改 config.json（TUI 向导）',
    )
    mode = config.add_mutually_exclusive_group()
    mode.add_argument(
        '--show', action='store_true',
        help='只显示配置文件与生效配置，不进入向导',
    )
    mode.add_argument(
        '--reset', action='store_true',
        help='删除 config.json，全部恢复内置默认',
    )

    page = commands.add_parser('page', help='单页 → TXT')
    page.add_argument('url')
    page.add_argument(
        '-o', '--output', help='输出文件（缺省 output/out.txt）',
    )
    add_source_argument(page)

    chapter = commands.add_parser(
        'chapter', help='单章 → TXT/EPUB/PDF/HTML',
    )
    chapter.add_argument('nid', type=positive_int)
    chapter.add_argument('cid', type=positive_int)
    add_output_group(chapter)
    add_pacing_group(chapter)
    add_source_argument(chapter)
    add_logging_group(chapter, debug=True)

    book = commands.add_parser(
        'book', help='整本/全部缓存书籍 → TXT/EPUB/PDF/HTML',
    )
    book.add_argument(
        'nid', type=book_target,
        help='小说 ID；使用 all 处理全部已缓存书籍',
    )
    add_output_group(book, author=True)
    volumes = book.add_argument_group('范围')
    volumes.add_argument(
        '-v', '--volumes', help='卷范围: 2 / 2-5 / 2,4-6 (按目录顺序)',
    )
    add_pacing_group(book, allow_partial=True)
    add_source_argument(book)
    add_logging_group(book, debug=True)

    bookshelf = commands.add_parser(
        'bookshelf', help='生成书架页面（扫描已下载的书）',
    )
    bookshelf.add_argument(
        '--dir', default='output',
        help='扫描书籍的目录（默认 output/）',
    )
    bookshelf.add_argument(
        '-o', '--output', default='web/bookshelf.html',
        help='书架 HTML 输出路径（默认 output/web/bookshelf.html）',
    )
    return parser


def settings_from_args(args, defaults=None, config=None):
    defaults = defaults or DownloadSettings()
    config = config or {}
    return defaults.with_cli_overrides(
        source=getattr(args, 'source', None) or config.get('source'),
        workers=getattr(args, 'workers', None) or config.get('workers'),
        image_workers=(
            getattr(args, 'image_workers', None) or config.get('image_workers')
        ),
        pace=getattr(args, 'pace', None) or config.get('pace'),
        page_delay=getattr(args, 'delay', None),
        image_delay=getattr(args, 'image_delay', None),
    )


def run(args, runtime):
    if (
        getattr(args, 'pdf_font', None)
        and getattr(args, 'format', None) != 'pdf'
    ):
        raise ValueError('--pdf-font 只能与 --format pdf 一起使用')
    COMMANDS[args.cmd](runtime, args)


def main(argv=None):
    _configure_console_encoding()
    raw_config = load_config(Path.cwd().resolve())
    config = sanitize_config(raw_config)
    for key in raw_config:
        if key not in config:
            stage('警告', f'config.json 的 "{key}" 无效，已忽略')
    args = build_parser().parse_args(argv)
    if getattr(args, 'format', None) is None:
        args.format = config.get('format', 'epub')
    if args.cmd == 'search':
        return _main_search(args, config)
    settings = settings_from_args(args, config=config)

    with ApplicationRuntime.create(settings) as runtime:
        keyboard = _start_keyboard(runtime, args)
        try:
            run(args, runtime)
        except (KeyboardInterrupt, DownloadCancelled) as exc:
            runtime.control.cancel()
            stage('退出', f'{exc or "用户中断"}；缓存已保留')
            raise SystemExit(130) from exc
        except (EbookHackError, ValueError) as exc:
            stage('失败', str(exc))
            raise SystemExit(1) from exc
        finally:
            if keyboard is not None:
                keyboard.stop()


def _main_search(args, config):
    """主界面 TUI：URL 在 TUI 中才输入，站点需解析后才知道，
    因此先跑 TUI 拿 ``(source, book_id, params)``，
    再用正确的来源与表单参数创建运行时下载。"""
    if not sys.stdin.isatty():
        stage('提示', '主界面需要真实终端；也可直接使用 book <ID> -s <站点>')
        return 0
    from .home_tui import run_home

    result = run_home()
    if result is None or result[0] != 'search':
        return 0
    _, source, book_id, params = result
    settings = DownloadSettings().with_cli_overrides(
        source=source,
        workers=params['workers'],
        image_workers=params['image_workers'],
        pace=params['pace'],
    )
    book_args = argparse.Namespace(
        cmd='book', nid=book_id, source=source, volumes=None,
        format=params['format'], pdf_font=None, allow_partial=False,
        output=None, title=None, author=None, quiet=False, debug=False,
    )
    from .commands import _command_single_book

    with ApplicationRuntime.create(settings) as runtime:
        keyboard = _start_keyboard(runtime, book_args)
        try:
            _command_single_book(runtime, book_args, f'{source}_{book_id}')
        except (KeyboardInterrupt, DownloadCancelled) as exc:
            runtime.control.cancel()
            stage('退出', f'{exc or "用户中断"}；缓存已保留')
            raise SystemExit(130) from exc
        except (EbookHackError, ValueError) as exc:
            stage('失败', str(exc))
            raise SystemExit(1) from exc
        finally:
            if keyboard is not None:
                keyboard.stop()
    return 0


def _configure_console_encoding():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    if hasattr(sys.stderr, 'reconfigure'):
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')


def _start_keyboard(runtime, args):
    if args.cmd not in {'book', 'chapter'}:
        return None
    quiet = getattr(args, 'quiet', False)

    def control_notice(action):
        if action == 'paused' and not quiet:
            stage('暂停', '等待进行中的请求结束 · 按 P 继续，按 Q 退出')
        elif action == 'resumed' and not quiet:
            stage('继续', '下载已恢复')
        elif action == 'cancelled':
            stage('退出', '正在取消排队任务并保存缓存…')

    keyboard = KeyboardController(runtime.control, on_action=control_notice)
    if keyboard.start() and not quiet:
        stage('操作', 'P 暂停/继续 · Q 安全退出 · Ctrl+C 中断')
    return keyboard
