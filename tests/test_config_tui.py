import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.config_tui import ConfigApp  # noqa: E402
from ebookhack.config_ui import _default_value  # noqa: E402


class ConfigAppTests(unittest.IsolatedAsyncioTestCase):
    async def test_save_writes_only_changed_values(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            app = ConfigApp(path)
            async with app.run_test(size=(90, 40)) as pilot:
                from textual.widgets import Input, Select

                select = app.query_one('#source', Select)
                select.value = 'wenku8'
                workers = app.query_one('#workers', Input)
                workers.value = '8'
                await pilot.pause()
                await pilot.click('#save')

            self.assertTrue(app.saved)
            data = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(data['source'], 'wenku8')
            self.assertEqual(data['workers'], 8)
            self.assertNotIn('format', data)
            self.assertNotIn('pace', data)
            self.assertNotIn('image_workers', data)

    async def test_save_keeping_defaults_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            app = ConfigApp(path)
            async with app.run_test(size=(90, 40)) as pilot:
                await pilot.click('#save')

            self.assertTrue(app.saved)
            self.assertFalse(path.exists())

    async def test_cancel_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            app = ConfigApp(path)
            async with app.run_test(size=(90, 40)) as pilot:
                await pilot.click('#cancel')

            self.assertFalse(app.saved)
            self.assertFalse(path.exists())

    async def test_existing_config_is_prefilled(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            path.write_text(
                '{"source": "wenku8", "pace": "fast", "workers": 8}',
                encoding='utf-8',
            )
            app = ConfigApp(path)
            async with app.run_test(size=(90, 40)):
                from textual.widgets import Input, Select

                self.assertEqual(
                    app.query_one('#source', Select).value, 'wenku8',
                )
                self.assertEqual(app.query_one('#pace', Select).value, 'fast')
                self.assertEqual(
                    app.query_one('#workers', Input).value, '8',
                )
                self.assertEqual(
                    app.query_one('#format', Select).value,
                    _default_value('format'),
                )

    async def test_invalid_worker_input_shows_error_and_stays(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            app = ConfigApp(path)
            async with app.run_test(size=(90, 40)) as pilot:
                from textual.widgets import Input

                app.query_one('#workers', Input).value = ''
                await pilot.pause()
                await pilot.click('#save')
                await pilot.pause()

                status = app.query_one('#status')
                self.assertIn('必须为正整数', str(status.render()))

            self.assertFalse(app.saved)
            self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()
