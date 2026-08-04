import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.config import default_value  # noqa: E402
from ebookhack.home_tui import HomeApp  # noqa: E402


def make_app(config_path, initial='search'):
    return HomeApp(
        initial=initial,
        config_path=config_path,
        lookup=lambda source, book_id: ('测试书名', '测试作者'),
    )


async def activate_tab(app, pilot, tab_id):
    from textual.widgets import TabbedContent

    app.query_one(TabbedContent).active = tab_id
    await pilot.pause()


class SearchTabTests(unittest.IsolatedAsyncioTestCase):
    async def test_parse_then_confirm_returns_search_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = make_app(Path(temporary) / 'config.json')
            async with app.run_test(size=(90, 40)) as pilot:
                from textual.widgets import Input

                app.query_one('#url', Input).value = (
                    'https://www.wenku8.net/book/13.htm'
                )
                await pilot.pause()
                await pilot.click('#parse')
                await pilot.pause()
                await pilot.pause()  # 等待书名 worker
                hint = app.query_one('#search-hint')
                text = str(hint.render())
                self.assertIn('wenku8', text)
                self.assertIn('测试书名', text)
                await pilot.click('#parse')  # 再次确认 → 退出

            self.assertEqual(app.result, ('search', 'wenku8', '13'))

    async def test_invalid_url_shows_error_and_stays(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = make_app(Path(temporary) / 'config.json')
            async with app.run_test(size=(90, 40)) as pilot:
                from textual.widgets import Input

                app.query_one('#url', Input).value = 'https://example.com/'
                await pilot.pause()
                await pilot.click('#parse')
                await pilot.pause()
                self.assertIn(
                    '无法识别', str(app.query_one('#search-hint').render()),
                )
                self.assertIsNone(app.search_selection)
                await pilot.click('#cancel')

            self.assertIsNone(app.result)

    async def test_enter_submits_then_confirm_exits(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = make_app(Path(temporary) / 'config.json')
            async with app.run_test(size=(90, 40)) as pilot:
                from textual.widgets import Input

                url_input = app.query_one('#url', Input)
                url_input.value = 'https://www.linovelib.com/novel/204/catalog'
                url_input.focus()
                await pilot.pause()
                await pilot.press('enter')
                await pilot.pause()
                self.assertIsNotNone(app.search_selection)
                await pilot.press('enter')

            self.assertEqual(app.result, ('search', 'linovelib', '204'))


class ConfigTabTests(unittest.IsolatedAsyncioTestCase):
    async def test_save_writes_only_changed_values(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            app = make_app(path, initial='config')
            async with app.run_test(size=(90, 40)) as pilot:
                from textual.widgets import Input, Select

                await activate_tab(app, pilot, 'pane-config')
                app.query_one('#source', Select).value = 'wenku8'
                app.query_one('#workers', Input).value = '8'
                await pilot.pause()
                await pilot.click('#save')

            self.assertEqual(app.result, ('config-saved',))
            data = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(data['source'], 'wenku8')
            self.assertEqual(data['workers'], 8)
            self.assertNotIn('format', data)

    async def test_save_keeping_defaults_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            app = make_app(path, initial='config')
            async with app.run_test(size=(90, 40)) as pilot:
                await activate_tab(app, pilot, 'pane-config')
                await pilot.click('#save')

            self.assertEqual(app.result, ('config-saved',))
            self.assertFalse(path.exists())

    async def test_existing_config_is_prefilled(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            path.write_text(
                '{"source": "wenku8", "pace": "fast", "workers": 8}',
                encoding='utf-8',
            )
            app = make_app(path, initial='config')
            async with app.run_test(size=(90, 40)) as pilot:
                from textual.widgets import Input, Select

                await activate_tab(app, pilot, 'pane-config')
                self.assertEqual(
                    app.query_one('#source', Select).value, 'wenku8',
                )
                self.assertEqual(
                    app.query_one('#pace', Select).value, 'fast',
                )
                self.assertEqual(
                    app.query_one('#workers', Input).value, '8',
                )
                self.assertEqual(
                    app.query_one('#format', Select).value,
                    default_value('format'),
                )

    async def test_invalid_worker_input_shows_error_and_stays(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            app = make_app(path, initial='config')
            async with app.run_test(size=(90, 40)) as pilot:
                from textual.widgets import Input

                await activate_tab(app, pilot, 'pane-config')
                app.query_one('#workers', Input).value = ''
                await pilot.pause()
                await pilot.click('#save')
                await pilot.pause()
                self.assertIn(
                    '必须为正整数',
                    str(app.query_one('#config-hint').render()),
                )

            self.assertIsNone(app.result)
            self.assertFalse(path.exists())

    async def test_quit_exits_without_writing(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            app = make_app(path, initial='config')
            async with app.run_test(size=(90, 40)) as pilot:
                from textual.widgets import Select

                await activate_tab(app, pilot, 'pane-config')
                app.query_one('#source', Select).value = 'wenku8'
                await pilot.pause()
                await pilot.click('#quit')

            self.assertIsNone(app.result)
            self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()
