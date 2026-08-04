import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rich.console import Console


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.config_ui import (  # noqa: E402
    reset_config,
    show_config,
)
from ebookhack.core import ui  # noqa: E402


def make_console():
    stream = io.StringIO()
    return stream, Console(file=stream, theme=ui.THEME, highlight=False)


class ShowConfigTests(unittest.TestCase):
    def test_show_without_file_reports_defaults(self):
        with tempfile.TemporaryDirectory() as temporary:
            stream, console = make_console()
            show_config(Path(temporary) / 'config.json', console)
            text = stream.getvalue()
            self.assertIn('配置文件不存在', text)
            self.assertIn('内置默认', text)
            self.assertIn('source = linovelib', text)
            self.assertIn('format = epub', text)

    def test_show_with_file_marks_config_values_and_drops_invalid(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            path.write_text(
                '{"pace": "fast", "format": "pdf", "bogus": 1}',
                encoding='utf-8',
            )
            stream, console = make_console()
            show_config(path, console)
            text = stream.getvalue()
            self.assertIn('来自 config.json', text)
            self.assertIn('无效键已忽略：bogus', text)
            self.assertIn('pace = fast', text)
            self.assertIn('format = pdf', text)


class ResetConfigTests(unittest.TestCase):
    def test_reset_removes_existing_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            path.write_text('{"pace": "fast"}', encoding='utf-8')
            stream, console = make_console()
            self.assertTrue(reset_config(path, console))
            self.assertFalse(path.exists())
            self.assertIn('已删除', stream.getvalue())

    def test_reset_without_file_is_noop(self):
        with tempfile.TemporaryDirectory() as temporary:
            stream, console = make_console()
            self.assertFalse(
                reset_config(Path(temporary) / 'config.json', console),
            )


class CommandConfigTests(unittest.TestCase):
    def test_non_tty_degrades_with_hint(self):
        from types import SimpleNamespace

        from ebookhack.commands import command_config

        with tempfile.TemporaryDirectory() as temporary:
            runtime = SimpleNamespace(cache=type(
                'C', (), {'root': Path(temporary)})(),
            )
            args = SimpleNamespace(show=False, reset=False)
            with patch('ebookhack.commands.sys.stdin') as stdin, patch(
                'ebookhack.commands.stage',
            ) as stage_mock:
                stdin.isatty.return_value = False
                command_config(runtime, args)
            stage_mock.assert_called_once()
            self.assertIn('真实终端', stage_mock.call_args[0][1])

    def test_show_flag_dispatches_without_tty_check(self):
        from types import SimpleNamespace

        from ebookhack.commands import command_config

        with tempfile.TemporaryDirectory() as temporary:
            runtime = SimpleNamespace(cache=type(
                'C', (), {'root': Path(temporary)})(),
            )
            args = SimpleNamespace(show=True, reset=False)
            with patch('ebookhack.commands.show_config') as show_mock:
                command_config(runtime, args)
            show_mock.assert_called_once()

    def test_missing_textual_raises_instead_of_fallback(self):
        from types import SimpleNamespace

        from ebookhack.commands import command_config

        with tempfile.TemporaryDirectory() as temporary:
            runtime = SimpleNamespace(cache=type(
                'C', (), {'root': Path(temporary)})(),
            )
            args = SimpleNamespace(show=False, reset=False)
            with patch('ebookhack.commands.sys.stdin') as stdin, patch.dict(
                'sys.modules', {'ebookhack.config_tui': None},
            ):
                stdin.isatty.return_value = True
                with self.assertRaisesRegex(ValueError, 'Textual'):
                    command_config(runtime, args)


if __name__ == '__main__':
    unittest.main()
