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
    run_wizard,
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


class WizardTests(unittest.TestCase):
    def run_wizard_with(self, temporary, select_choices, int_choices,
                        confirm=True):
        path = Path(temporary) / 'config.json'
        stream, console = make_console()
        with patch(
            'ebookhack.config_ui.select_option', side_effect=select_choices,
        ), patch(
            'ebookhack.config_ui.ask_int', side_effect=int_choices,
        ), patch(
            'ebookhack.config_ui.Confirm.ask', return_value=confirm,
        ):
            result = run_wizard(path, console)
        return result, path, stream.getvalue()

    def test_wizard_writes_only_changed_keys(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, path, _ = self.run_wizard_with(
                temporary,
                select_choices=[
                    'wenku8（https://www.wenku8.net）', 'pdf', 'normal',
                ],
                int_choices=[8, 6],
            )
            self.assertTrue(result)
            data = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(
                data,
                {'source': 'wenku8', 'format': 'pdf', 'workers': 8},
            )

    def test_wizard_keeping_defaults_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, path, text = self.run_wizard_with(
                temporary,
                select_choices=[
                    'linovelib（https://www.linovelib.com）', 'epub',
                    'normal',
                ],
                int_choices=[4, 6],
            )
            self.assertFalse(result)
            self.assertFalse(path.exists())
            self.assertIn('无需写入', text)

    def test_wizard_cancel_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, path, text = self.run_wizard_with(
                temporary, select_choices=[None], int_choices=[],
            )
            self.assertFalse(result)
            self.assertFalse(path.exists())
            self.assertIn('已取消', text)

    def test_wizard_declined_confirm_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            result, path, _ = self.run_wizard_with(
                temporary,
                select_choices=[
                    'wenku8（https://www.wenku8.net）', 'pdf', 'normal',
                ],
                int_choices=[8, 6],
                confirm=False,
            )
            self.assertFalse(result)
            self.assertFalse(path.exists())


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


if __name__ == '__main__':
    unittest.main()
