"""CLI command handlers and their compact presentation helpers."""

import re
import time
from pathlib import Path

from .core.cache import safe_filename
from .core.ui import ProgressUI, detail, stage
from .errors import DownloadError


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


def book_output_name(
    book, volumes_expression=None, single=False, file_format='epub',
):
    safe_book = safe_filename(book)
    if not volumes_expression or single:
        return f'{safe_book}.{file_format}'
    return f'{safe_book}-第{safe_filename(volumes_expression)}卷.{file_format}'


def html_package_path(cache, file_name):
    """HTML 打包为 <输出目录>/<书名>/<书名>.html，图片位于同目录 images/."""
    return cache.output_path(Path(file_name).stem) / file_name


def _publish_and_report(
    runtime, book, args, output_path, started, summary, progress=None,
):
    if not args.quiet and summary:
        stage('打包', summary)
    on_progress = None
    if progress is not None:
        on_progress = lambda done, total: progress.activity(
            f'打包 {done}/{total}',
        )
    output = runtime.publisher_for(args.format, args.pdf_font).publish(
        book, output_path, runtime.cache.image_dir(args.nid),
        on_progress=on_progress,
    )
    stage(
        '完成',
        f'{output} · {display_size(output.stat().st_size)} · '
        f'用时 {display_duration(time.monotonic() - started)}',
    )


def command_clear(runtime, args):
    what = args.what
    if what and all(part.isdigit() for part in what):
        for novel_id in what:
            removed = runtime.cache.clear_book(novel_id)
            if removed:
                stage('缓存', f'已清除小说 {novel_id} 的 {removed} 个缓存目录')
            else:
                stage('缓存', f'小说 {novel_id} 无缓存')
        return
    names = what or ('pages', 'images')
    for name, count in runtime.cache.clear(names).items():
        if count is None:
            stage('缓存', f'跳过 cache/{name}/（不存在）')
        else:
            stage('缓存', f'已清空 cache/{name}/（{count} 个缓存分组/文件）')
    stage('完成', '缓存已清空，下次运行将重新抓取全部内容。')


def command_list(runtime, args):
    books = runtime.cache.list_books()
    if not books:
        stage('书库', '没有已缓存的书')
        return
    stage('书库', f'共 {len(books)} 本书已缓存')
    for novel_id, name, pages, images in books:
        detail(f'{novel_id} · {name} · 页面 {pages} 个 · 图片 {images} 张')


def command_gui(runtime, args):
    from .gui import serve

    serve(port=args.port, open_browser=not args.no_browser)


def command_page(runtime, args):
    text = runtime.downloads.download_page_text(args.url)
    output = Path(args.o) if args.o else runtime.cache.output_path('out.txt')
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text + '\n', encoding='utf-8')
    stage('完成', f'{output} · {len(text):,} 字')


def command_chapter(runtime, args):
    started = time.monotonic()
    title = args.t or f'第{args.cid}章'
    format_name = args.format.upper()
    if not args.quiet:
        pages, images = runtime.cache.statistics(args.nid)
        stage('书籍', f'{title} · 小说 ID {args.nid} · 章节 {args.cid}')
        stage('范围', '单章')
        stage('缓存', f'页面 {pages} 个 · 图片 {images} 张')

    progress = ProgressUI(quiet=args.quiet)
    runtime.fetcher.on_status = progress.activity
    try:
        book = runtime.downloads.download_chapter(
            args.nid, args.cid, title, progress,
        )
    except DownloadError as exc:
        progress.mark_failed()
        stage('失败', f'未生成 {format_name} · {exc}')
        raise SystemExit(1) from exc
    finally:
        progress.done()

    file_name = f'{safe_filename(title)}.{args.format}'
    output = Path(args.o) if args.o else (
        html_package_path(runtime.cache, file_name)
        if args.format == 'html' else runtime.cache.output_path(file_name)
    )
    summary = None
    if not args.quiet:
        _, _, image_count = book.statistics()
        summary = f'{format_name} · 1 章 · {image_count} 张插图'
    _publish_and_report(runtime, book, args, output, started, summary, progress)


def run_book(
    runtime, novel_id, *, volumes=None, title=None, author=None,
    file_format='epub', pdf_font=None, allow_partial=False,
    output=None, progress=None, on_plan=None, quiet=False,
):
    """Download and publish one book; returns ``(output_path, result)``.

    Shared by the CLI and the web GUI. ``progress`` is any object with the
    ProgressUI interface; ``on_plan`` receives the prepared BookPlan before
    the download starts (used for catalog reporting).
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
        if file_format == 'html' else runtime.cache.output_path(output_name)
    )
    on_progress = None
    if progress is not None:
        on_progress = lambda done, total: progress.activity(
            f'打包 {done}/{total}',
        )
    output_path = runtime.publisher_for(file_format, pdf_font).publish(
        result.book, output_path, runtime.cache.image_dir(novel_id),
        on_progress=on_progress,
    )
    return output_path, result


def command_book(runtime, args):
    started = time.monotonic()
    format_name = args.format.upper()
    plan_holder = {}

    def report_plan(plan):
        plan_holder['plan'] = plan
        _report_catalog(plan, args)
        if not args.quiet:
            pages, images = runtime.cache.statistics(args.nid)
            stage('书籍', f'{plan.title} · {plan.author} · ID {args.nid}')
            stage(
                '范围',
                f'{len(plan.volumes)}/{plan.all_volume_count} 卷 · '
                f'{plan.total} 个条目 · {runtime.settings.workers} 并发',
            )
            stage('缓存', f'页面 {pages} 个 · 图片 {images} 张')

    output, result = run_book(
        runtime, args.nid, volumes=args.volumes, title=args.t,
        author=args.a, file_format=args.format, pdf_font=args.pdf_font,
        allow_partial=args.allow_partial, output=args.o,
        on_plan=report_plan,
    )
    _report_failures(result.failures, args.allow_partial)
    summary = None
    if not args.quiet:
        chapters, missing, images = result.book.statistics()
        missing_note = f' · {missing} 章缺失' if missing else ''
        summary = f'{format_name} · {chapters} 章 · {images} 张插图{missing_note}'
        stage('打包', summary)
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


def _report_failures(failures, allow_partial):
    if not failures:
        return
    stage('失败', f'有 {len(failures)} 个条目处理失败：')
    for failure in failures:
        detail(
            f'{failure.volume} / {failure.chapter} · {failure.error}',
            style='ui.danger',
        )
    if not allow_partial:
        stage('警告', '缓存已保留，重新运行即可继续')
        raise SystemExit(1)
    stage('警告', '已明确允许部分输出，将在原目录位置标注失败章节。')


COMMANDS = {
    'clear': command_clear,
    'list': command_list,
    'gui': command_gui,
    'page': command_page,
    'chapter': command_chapter,
    'book': command_book,
}
