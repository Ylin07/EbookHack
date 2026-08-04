"""Low-density, semantic terminal UI built with Rich."""

import threading

from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)
from rich.text import Text
from rich.theme import Theme


THEME = Theme({
    'ui.directory': 'bold bright_blue',
    'ui.task': 'bold bright_magenta',
    'ui.download': 'bold bright_cyan',
    'ui.package': 'bold yellow',
    'ui.success': 'bold bright_green',
    'ui.warning': 'bold yellow',
    'ui.danger': 'bold bright_red',
    'ui.cache': 'bold cyan',
    'ui.control': 'bold bright_yellow',
    'ui.book': 'bold bright_blue',
    'ui.scope': 'bold bright_magenta',
    'ui.muted': 'grey62',
})

CONSOLE = Console(stderr=True, theme=THEME, highlight=False)

_LABEL_STYLES = {
    '目录': 'ui.directory',
    '任务': 'ui.task',
    '下载': 'ui.download',
    '打包': 'ui.package',
    '完成': 'ui.success',
    '警告': 'ui.warning',
    '失败': 'ui.danger',
    '缓存': 'ui.cache',
    '书籍': 'ui.book',
    '范围': 'ui.scope',
    '操作': 'ui.control',
    '暂停': 'ui.control',
    '继续': 'ui.success',
    '退出': 'ui.danger',
}


def stage(label, message, *, console=None):
    """Render one aligned stage line; text labels preserve meaning without color."""
    target = console or CONSOLE
    style = _LABEL_STYLES.get(label, 'bold')
    line = Text()
    line.append(f'  {label}', style=style)
    line.append('  ')
    message_style = style if label in {'完成', '失败'} else None
    line.append(str(message), style=message_style)
    target.print(line)


def detail(message, *, style='ui.muted', console=None):
    target = console or CONSOLE
    target.print(Text(f'        {message}', style=style))


class ProgressUI:
    """One compact progress row with a short optional secondary status."""

    def __init__(
        self, total=None, console=None, quiet=False,
        label='下载', unit='个条目', style='ui.download',
    ):
        self.console = console or CONSOLE
        self.total = total
        self.quiet = quiet
        self.label = label
        self.unit = unit
        self.succeeded = 0
        self.failed = 0
        self._lock = threading.Lock()
        self.interactive = self.console.is_terminal and not quiet

        self.spinner_column = SpinnerColumn(
            style='bright_magenta', finished_text='[bright_green]✓[/]',
        )
        self.bar_column = None
        if total is None:
            columns = (
                self.spinner_column,
                TextColumn(f'[{style}]{{task.description}}'),
                TextColumn('[ui.muted]第 {task.completed:.0f} 页'),
                TimeElapsedColumn(),
                TextColumn('[ui.muted]{task.fields[detail]}'),
            )
        else:
            self.bar_column = BarColumn(
                bar_width=30,
                style='grey23',
                complete_style='bright_magenta',
                finished_style='bright_green',
                pulse_style='bright_cyan',
            )
            columns = (
                self.spinner_column,
                TextColumn(f'[{style}]{{task.description}}'),
                self.bar_column,
                MofNCompleteColumn(),
                TimeRemainingColumn(elapsed_when_finished=True),
                TextColumn('[ui.muted]{task.fields[detail]}'),
            )

        self.progress = Progress(
            *columns,
            console=self.console,
            auto_refresh=self.interactive,
            refresh_per_second=8,
            transient=False,
            disable=not self.interactive,
        )
        self.progress.start()
        self.task_id = self.progress.add_task(label, total=total, detail='')

    def item_done(self):
        with self._lock:
            self.succeeded += 1
            self.progress.advance(self.task_id)

    def item_failed(self):
        with self._lock:
            self.failed += 1
            self._use_failure_style()
            self.progress.advance(self.task_id)

    def mark_failed(self):
        """Mark a non-item operation, such as a single chapter, as failed."""
        with self._lock:
            self.failed += 1
            self._use_failure_style()

    def _use_failure_style(self):
        self.spinner_column.finished_text = '[bright_red]×[/]'
        if self.bar_column is not None:
            self.bar_column.finished_style = 'bright_red'

    def activity(self, message):
        """Show only a short subordinate state, e.g. '插图 17/19'."""
        if not self.interactive:
            return
        with self._lock:
            self.progress.update(self.task_id, detail=message)

    def set_progress(self, completed, detail=''):
        with self._lock:
            self.succeeded = completed
            self.progress.update(
                self.task_id, completed=completed, detail=detail,
            )

    def page(self, cid, page):
        with self._lock:
            if self.interactive:
                self.progress.update(self.task_id, completed=page, detail=f'章节 {cid}')
            elif not self.quiet and (page == 1 or page % 5 == 0):
                stage('下载', f'章节 {cid} · 第 {page} 页', console=self.console)

    def done(self):
        with self._lock:
            task = self.progress.tasks[self.task_id]
            if self.total is None:
                completed = max(task.completed, 1)
                self.progress.update(
                    self.task_id, total=completed, completed=completed,
                    description='完成' if self.failed == 0 else '结束', detail='',
                )
            else:
                self.progress.update(
                    self.task_id,
                    description='完成' if self.failed == 0 else '结束',
                    detail='',
                )
            if self.interactive:
                self.progress.refresh()
            self.progress.stop()
            if not self.interactive and not self.quiet and self.total is not None:
                stage(
                    self.label,
                    f'{self.succeeded + self.failed}/{self.total} {self.unit}',
                    console=self.console,
                )
