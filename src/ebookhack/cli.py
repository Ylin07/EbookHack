"""Argument parsing and lifecycle for the ``linovel`` command."""

import argparse
import sys

from .commands import COMMANDS
from .config import DownloadSettings
from .core.control import DownloadCancelled, KeyboardController
from .core.ui import stage
from .errors import EbookHackError
from .runtime import ApplicationRuntime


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
    """Accept one cache kind, ``all``, or a positive novel ID."""
    target = value.lower()
    if target in {'pages', 'images', 'all'}:
        return target
    try:
        return str(positive_int(value))
    except (TypeError, ValueError, argparse.ArgumentTypeError) as exc:
        raise argparse.ArgumentTypeError(
            '只能是小说 ID、pages、images 或 all',
        ) from exc


def build_parser(defaults=None):
    defaults = defaults or DownloadSettings()
    parser = argparse.ArgumentParser(
        prog='linovel', description='哔哩轻小说下载工具',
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

    page = commands.add_parser('page', help='单页 → TXT')
    page.add_argument('url')
    page.add_argument('-o', help='输出文件（缺省 output/out.txt）')

    rate_help = (
        f'页面请求间隔秒 (默认 {1 / defaults.page_rate:.2f} '
        f'→ {defaults.page_rate:.0f}/秒)'
    )
    chapter = commands.add_parser('chapter', help='单章 → TXT/EPUB/PDF/HTML')
    chapter.add_argument('nid', type=positive_int)
    chapter.add_argument('cid', type=positive_int)
    chapter.add_argument('-o')
    chapter.add_argument('-t')
    chapter.add_argument(
        '-f', '--format', choices=['txt', 'epub', 'pdf', 'html'], default='epub',
        help='输出格式（默认 epub）',
    )
    chapter.add_argument('--pdf-font', help='PDF 使用的中文 TTF/TTC 字体文件')
    chapter.add_argument('-d', '--delay', type=positive_float, help=rate_help)
    chapter.add_argument(
        '--img-delay', type=positive_float,
        help=f'图片请求间隔秒 (默认 {1 / defaults.image_rate:.2f})',
    )
    chapter.add_argument(
        '--quiet', action='store_true', help='仅显示警告、错误和最终输出',
    )

    book = commands.add_parser(
        'book', help='整本/全部缓存书籍 → TXT/EPUB/PDF/HTML',
    )
    book.add_argument(
        'nid', type=book_target,
        help='小说 ID；使用 all 处理全部已缓存书籍',
    )
    book.add_argument('-o')
    book.add_argument('-t')
    book.add_argument('-a')
    book.add_argument(
        '-f', '--format', choices=['txt', 'epub', 'pdf', 'html'], default='epub',
        help='输出格式（默认 epub）',
    )
    book.add_argument('--pdf-font', help='PDF 使用的中文 TTF/TTC 字体文件')
    book.add_argument(
        '-v', '--volumes', help='卷范围: 2 / 2-5 / 2,4-6 (按目录顺序)',
    )
    book.add_argument(
        '-w', '--workers', type=positive_int, default=defaults.workers,
        help=f'章节并发数 (默认 {defaults.workers})',
    )
    book.add_argument('-d', '--delay', type=positive_float, help=rate_help)
    book.add_argument(
        '--img-delay', type=positive_float,
        help=f'图片请求间隔秒 (默认 {1 / defaults.image_rate:.2f} '
             f'→ {defaults.image_rate:.0f}/秒, CDN)',
    )
    book.add_argument(
        '--allow-partial', action='store_true',
        help='明确允许下载失败，并在原目录位置生成说明页',
    )
    logging = book.add_mutually_exclusive_group()
    logging.add_argument(
        '--debug', action='store_true',
        help='显示隐藏章节恢复详情等调试日志',
    )
    logging.add_argument(
        '--quiet', action='store_true',
        help='仅显示警告、错误和最终输出',
    )

    bookshelf = commands.add_parser(
        'bookshelf', help='生成书架页面（扫描已下载的书）',
    )
    bookshelf.add_argument(
        '-d', '--dir', default='output',
        help='扫描书籍的目录（默认 output/）',
    )
    bookshelf.add_argument(
        '-o', '--output', default='bookshelf.html',
        help='书架 HTML 输出路径（默认 output/bookshelf.html）',
    )
    return parser


def settings_from_args(args, defaults=None):
    defaults = defaults or DownloadSettings()
    return defaults.with_cli_overrides(
        workers=getattr(args, 'workers', None),
        page_delay=getattr(args, 'delay', None),
        image_delay=getattr(args, 'img_delay', None),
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
    defaults = DownloadSettings()
    args = build_parser(defaults).parse_args(argv)
    settings = settings_from_args(args, defaults)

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
