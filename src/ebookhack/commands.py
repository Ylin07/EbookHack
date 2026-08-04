"""CLI command handlers and their compact presentation helpers."""

import re
import sys
import time
from pathlib import Path

from .bookshelf import generate_bookshelf, scan_books
from .config import CONFIG_NAME, DEFAULT_SOURCE
from .config_ui import reset_config, run_wizard, show_config
from .core.cache import safe_filename, valid_novel_id
from .core.ui import ProgressUI, detail, stage
from .errors import DownloadError, EbookHackError


def display_size(size):
    value = float(size)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if value < 1024 or unit == 'GB':
            return f'{value:.0f} {unit}' if unit == 'B' else f'{value:.1f} {unit}'
        value /= 1024


def display_duration(seconds):
    seconds = max(0, round(seconds))
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f'{hours:02d}:{minutes:02d}:{seconds:02d}'
    return f'{minutes:02d}:{seconds:02d}'


def parse_volume_range(expression, maximum):
    """Parse ``2``, ``2-5`` or ``2,4-6`` into one-based indexes."""
    selected = set()
    for part in expression.split(','):
        match = re.fullmatch(r'(\d+)(?:-(\d+))?', part.strip())
        if not match:
            raise ValueError(
                f'卷范围格式错误: {part!r}，应为 2 或 2-5 或 2,4-6',
            )
        start = int(match.group(1))
        end = int(match.group(2) or match.group(1))
        if start < 1 or end > maximum or start > end:
            raise ValueError(
                f'卷范围 {part} 越界 (共 {maximum} 卷, 可选 1-{maximum})',
            )
        selected.update(range(start, end + 1))
    return selected


def internal_novel_id(novel_id, source):
    """Convert a user-supplied id into the source-scoped cache identifier."""
    return f'{source or DEFAULT_SOURCE}_{novel_id}'


def book_output_name(
    book, volumes_expression=None, single=False, file_format='epub',
):
    safe_book = safe_filename(book)
    if not volumes_expression or single:
        return f'{safe_book}.{file_format}'
    return f'{safe_book}-第{safe_filename(volumes_expression)}卷.{file_format}'


def html_package_path(cache, file_name):
    """HTML 打包为 <输出目录>/web/<书名>/<书名>.html，图片位于同目录 images/."""
    return cache.output_path(Path(file_name).stem, 'html') / file_name


def _publish(
    runtime, book, output_path, image_dir, file_format, pdf_font=None,
    quiet=False,
):
    publisher = runtime.publisher_for(file_format, pdf_font)
    if file_format != 'pdf':
        return publisher.publish(book, output_path, image_dir)

    image_count = len(book.image_names())
    progress = ProgressUI(
        image_count + 1, quiet=quiet,
        label='打包', unit='步', style='ui.package',
    )

    def update(done, total):
        detail = 'PDF 已生成' if done == total else f'图片 {done}/{total - 1}'
        progress.set_progress(done, detail)

    try:
        return publisher.publish(
            book, output_path, image_dir, on_progress=update,
        )
    except Exception:
        progress.item_failed()
        raise
    finally:
        progress.done()


def _publish_and_report(
    runtime, book, novel_id, args, output_path, started, summary,
):
    if not args.quiet and summary:
        stage('打包', summary)
    output = _publish(
        runtime, book, output_path, runtime.cache.image_dir(novel_id),
        args.format, args.pdf_font, args.quiet,
    )
    stage(
        '完成',
        f'{output} · {display_size(output.stat().st_size)} · '
        f'用时 {display_duration(time.monotonic() - started)}',
    )


def command_clear(runtime, args):
    targets = args.what
    if not targets:
        stage('提示', '未指定清理目标，未删除任何文件')
        detail('用法：clear <小说ID>；全量清理使用 clear all --yes')
        return

    novel_ids = [target for target in targets if valid_novel_id(target)]
    kinds = [target for target in targets if not valid_novel_id(target)]
    if novel_ids and kinds:
        raise ValueError('小说 ID 不能与 pages、images 或 all 混合清理')

    if novel_ids:
        for novel_id in dict.fromkeys(novel_ids):
            summary = runtime.cache.clear_book(novel_id, dry_run=True)
            _report_clear_summary(f'小说 {novel_id}', summary)
            if not args.dry_run and summary.groups:
                runtime.cache.clear_book(novel_id)
        action = '预览完成，未删除任何文件' if args.dry_run else '指定书籍缓存已清理'
        stage('完成', action)
        return

    if 'all' in kinds:
        if len(kinds) != 1:
            raise ValueError('all 不能与 pages 或 images 同时使用')
        kinds = ['pages', 'images']
    else:
        kinds = list(dict.fromkeys(kinds))

    preview = runtime.cache.clear(kinds, dry_run=True)
    for kind, summary in preview.items():
        _report_clear_summary(f'cache/{kind}', summary)
    if args.dry_run:
        stage('完成', '预览完成，未删除任何文件')
        return
    if not args.yes:
        raise ValueError('全量清理未执行；确认预览后请添加 --yes')

    runtime.cache.clear(kinds)
    stage('完成', '缓存已清空，下次运行将重新抓取相关内容。')


def _report_clear_summary(label, summary):
    stage(
        '缓存',
        f'{label} · {summary.groups} 个缓存组 · {summary.files} 个文件 · '
        f'{display_size(summary.bytes)}',
    )


def command_list(runtime, args):
    books = runtime.cache.list_books()
    if not books:
        stage('书库', '没有已缓存的书')
        return
    stage('书库', f'共 {len(books)} 本书已缓存')
    for novel_id, name, pages, images in books:
        detail(f'{novel_id} · {name} · 页面 {pages} 个 · 图片 {images} 张')


def command_page(runtime, args):
    text = runtime.downloads.download_page_text(args.url)
    output = (
        Path(args.output)
        if args.output else runtime.cache.output_path('out.txt', 'txt')
    )
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text + '\n', encoding='utf-8')
    stage('完成', f'{output} · {len(text):,} 字')


def command_chapter(runtime, args):
    started = time.monotonic()
    novel_id = internal_novel_id(args.nid, args.source)
    title = args.title or f'第{args.cid}章'
    format_name = args.format.upper()
    if not args.quiet:
        pages, images = runtime.cache.statistics(novel_id)
        stage('书籍', f'{title} · 小说 ID {args.nid} · 章节 {args.cid}')
        stage('范围', '单章')
        stage('缓存', f'页面 {pages} 个 · 图片 {images} 张')

    progress = ProgressUI(quiet=args.quiet)
    runtime.fetcher.on_status = progress.activity
    try:
        book = runtime.downloads.download_chapter(
            novel_id, args.cid, title, progress,
        )
    except DownloadError as exc:
        progress.mark_failed()
        stage('失败', f'未生成 {format_name} · {exc}')
        raise SystemExit(1) from exc
    finally:
        progress.done()

    file_name = f'{safe_filename(title)}.{args.format}'
    output = Path(args.output) if args.output else (
        html_package_path(runtime.cache, file_name)
        if args.format == 'html'
        else runtime.cache.output_path(file_name, args.format)
    )
    summary = None
    if not args.quiet:
        _, _, image_count = book.statistics()
        summary = f'{format_name} · 1 章 · {image_count} 张插图'
    _publish_and_report(runtime, book, novel_id, args, output, started, summary)


def run_book(
    runtime, novel_id, *, volumes=None, title=None, author=None,
    file_format='epub', pdf_font=None, allow_partial=False,
    output=None, progress=None, on_plan=None, quiet=False,
):
    """Download and publish one book; returns ``(output_path, result)``.

    ``progress`` is any object with the ProgressUI interface; ``on_plan``
    receives the prepared BookPlan before the download starts.
    """
    catalog = runtime.site.catalog(novel_id)
    selected = (
        parse_volume_range(volumes, len(catalog.volumes))
        if volumes else None
    )
    plan = runtime.downloads.prepare_book(
        novel_id, selected, title=title, author=author, catalog=catalog,
    )
    if on_plan:
        on_plan(plan)

    if progress is None:
        progress = ProgressUI(plan.total, quiet=quiet)
    runtime.fetcher.on_status = progress.activity
    try:
        result = runtime.downloads.download_book(
            plan, progress, allow_partial=allow_partial,
        )
    finally:
        progress.done()
    if result.failures and not allow_partial:
        raise DownloadError(
            f'{len(result.failures)} 个条目下载失败，未生成 '
            f'{file_format.upper()}；缓存已保留',
        )
    if not result.book.volumes:
        raise DownloadError(
            f'没有成功下载的内容，未生成 {file_format.upper()}',
        )

    single = len(plan.volumes) == 1
    output_name = book_output_name(
        plan.title, volumes, single, file_format=file_format,
    )
    output_path = Path(output) if output else (
        html_package_path(runtime.cache, output_name)
        if file_format == 'html'
        else runtime.cache.output_path(output_name, file_format)
    )
    output_path = _publish(
        runtime, result.book, output_path, runtime.cache.image_dir(novel_id),
        file_format, pdf_font, quiet,
    )
    return output_path, result


def command_book(runtime, args):
    if args.nid == 'all':
        return _command_all_books(runtime, args)
    return _command_single_book(
        runtime, args, internal_novel_id(args.nid, args.source),
    )


def _command_all_books(runtime, args):
    unsupported = [
        flag for flag, value in (
            ('-o/--output', args.output),
            ('-t/--title', args.title),
            ('-a/--author', args.author),
            ('-v/--volumes', args.volumes),
        )
        if value is not None
    ]
    if unsupported:
        raise ValueError(
            f'book all 不支持单书参数: {", ".join(unsupported)}',
        )

    books = runtime.cache.list_books()
    prefix = f'{(args.source or DEFAULT_SOURCE)}_'
    books = [book for book in books if book[0].startswith(prefix)]
    if not books:
        stage('书库', '没有已缓存的书；请先用 book <小说ID> 建立缓存')
        return

    if not args.quiet:
        stage('任务', f'批量处理 {len(books)} 本已缓存书籍 · {args.format.upper()}')

    failures = []
    for index, (novel_id, name, _, _) in enumerate(books, 1):
        if not args.quiet:
            stage('任务', f'{index}/{len(books)} · {name} · ID {novel_id}')
        try:
            _command_single_book(runtime, args, novel_id)
        except (EbookHackError, ValueError) as exc:
            failures.append((novel_id, name, exc))
            stage('失败', f'{name} · ID {novel_id} · {exc}')

    succeeded = len(books) - len(failures)
    if failures:
        raise DownloadError(
            f'批量处理结束：成功 {succeeded} 本，失败 {len(failures)} 本',
        )
    stage('完成', f'批量处理完成 · 共 {succeeded} 本 {args.format.upper()}')


def _command_single_book(runtime, args, novel_id):
    started = time.monotonic()

    def report_plan(plan):
        _report_catalog(plan, args)
        if not args.quiet:
            pages, images = runtime.cache.statistics(novel_id)
            stage('书籍', f'{plan.title} · {plan.author} · ID {novel_id}')
            stage(
                '范围',
                f'{len(plan.volumes)}/{plan.all_volume_count} 卷 · '
                f'{plan.total} 个条目 · {runtime.settings.workers} 并发',
            )
            stage('缓存', f'页面 {pages} 个 · 图片 {images} 张')

    output, result = run_book(
        runtime, novel_id, volumes=args.volumes, title=args.title,
        author=args.author, file_format=args.format, pdf_font=args.pdf_font,
        allow_partial=args.allow_partial, output=args.output,
        on_plan=report_plan, quiet=args.quiet,
    )
    _report_partial_failures(result.failures)
    stage(
        '完成',
        f'{output} · {display_size(output.stat().st_size)} · '
        f'用时 {display_duration(time.monotonic() - started)}',
    )


def _report_catalog(plan, args):
    if plan.recovered and args.debug and not args.quiet:
        stage('目录', f'通过章节顺序恢复 {len(plan.recovered)} 个隐藏条目')
        for volume, title, chapter_id in plan.recovered:
            detail(f'{volume} / {title} · ID {chapter_id}')
    if not plan.unavailable:
        return
    stage('警告', f'发现 {len(plan.unavailable)} 个站点标记为不可下载的章节：')
    for volume, title in plan.unavailable[:20]:
        detail(f'{volume} / {title}')
    if len(plan.unavailable) > 20:
        detail(f'其余 {len(plan.unavailable) - 20} 个省略')
    if not args.quiet:
        stage('提示', '将在目录原位置生成“章节缺失”说明页。')


def _report_partial_failures(failures):
    if not failures:
        return
    stage('失败', f'有 {len(failures)} 个条目处理失败：')
    for failure in failures:
        detail(
            f'{failure.volume} / {failure.chapter} · {failure.error}',
            style='ui.danger',
        )
    stage('警告', '已明确允许部分输出，将在原目录位置标注失败章节。')


def command_bookshelf(runtime, args):
    directory = Path(args.dir)
    if not directory.is_absolute():
        directory = runtime.cache.root / directory
    directory = directory.resolve()

    output = Path(args.output)
    if not output.is_absolute():
        output = runtime.cache.output / output
    output = output.resolve()

    if not directory.is_dir():
        stage('书架', f'目录不存在: {directory}')
        return

    stage('书架', f'扫描 {directory}')
    books = scan_books(directory)

    # 书架仅显示 HTML 书，并排除书架页面自身
    books = [
        book for book in books
        if book['format'] == 'HTML' and Path(book['path']) != output
    ]

    if not books:
        stage('书架', '未找到任何 HTML 书籍文件')
        return

    stage('书架', f'找到 {len(books)} 本书')
    for book in books:
        detail(
            f'{book["title"]} · {book["author"]} · '
            f'{book["format"].upper()} · '
            f'{display_size(book["size"])}',
        )

    result = generate_bookshelf(books, output)
    stage(
        '完成',
        f'书架已生成: {result} · '
        f'{display_size(result.stat().st_size)}',
    )


def command_config(runtime, args):
    config_path = runtime.cache.root / CONFIG_NAME
    if args.show:
        show_config(config_path)
    elif args.reset:
        reset_config(config_path)
    else:
        if not sys.stdin.isatty():
            stage(
                '提示',
                '交互式配置需要真实终端；使用 config --show 查看，'
                '或直接编辑 config.json',
            )
            return
        try:
            from .config_tui import run_config_tui
        except ImportError:
            stage(
                '提示',
                '未安装 Textual 全屏界面；运行 pip install -e ".[tui]" 获取，'
                '当前使用简易向导',
            )
            run_wizard(config_path)
        else:
            run_config_tui(config_path)


COMMANDS = {
    'clear': command_clear,
    'list': command_list,
    'config': command_config,
    'page': command_page,
    'chapter': command_chapter,
    'book': command_book,
    'bookshelf': command_bookshelf,
}
