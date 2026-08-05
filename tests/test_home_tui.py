import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.config import default_value  # noqa: E402
from ebookhack.home_tui import HomeApp  # noqa: E402


def make_app(config_path, lookup=None):
    return HomeApp(
        config_path=config_path,
        lookup=lookup or (lambda source, book_id: ('测试书名', '测试作者')),
    )


class HomeAppTests(unittest.IsolatedAsyncioTestCase):
    async def test_url_parse_fills_source_and_book_id(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = make_app(Path(temporary) / 'config.json')
            async with app.run_test(size=(100, 40)) as pilot:
                from textual.widgets import Input, Select

                url = app.query_one('#url', Input)
                url.value = 'https://www.wenku8.net/book/13.htm'
                url.focus()
                await pilot.pause()
                await pilot.press('enter')
                await pilot.pause()
                await pilot.pause()  # 等待书名 worker

                self.assertEqual(
                    app.query_one('#source', Select).value, 'wenku8',
                )
                self.assertEqual(
                    app.query_one('#book-id', Input).value, '13',
                )
                self.assertIn(
                    '测试书名', str(app.query_one('#book-hint').render()),
                )

    async def test_download_returns_params_and_writes_defaults(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            app = make_app(path)
            async with app.run_test(size=(100, 40)) as pilot:
                from textual.widgets import Input, Select

                url = app.query_one('#url', Input)
                url.value = 'https://www.linovelib.com/novel/204/catalog'
                url.focus()
                await pilot.pause()
                await pilot.press('enter')
                await pilot.pause()
                await pilot.pause()
                # 修改默认参数：格式 pdf、速率 fast
                app.query_one('#format', Select).value = 'pdf'
                app.query_one('#pace', Select).value = 'fast'
                await pilot.pause()
                await pilot.click('#download')

            self.assertEqual(app.result[0], 'search')
            _, source, book_id, params = app.result
            self.assertEqual((source, book_id), ('linovelib', '204'))
            self.assertEqual(params['format'], 'pdf')
            self.assertEqual(params['pace'], 'fast')
            data = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(data['format'], 'pdf')
            self.assertEqual(data['pace'], 'fast')

    async def test_save_writes_only_changed_params(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            app = make_app(path)
            async with app.run_test(size=(100, 40)) as pilot:
                from textual.widgets import Input, Select

                app.query_one('#format', Select).value = 'pdf'
                app.query_one('#workers', Input).value = '8'
                await pilot.pause()
                await pilot.click('#save')
                await pilot.pause()
                self.assertIn(
                    '已写入', str(app.query_one('#status').render()),
                )
                await pilot.click('#quit')

            self.assertIsNone(app.result)
            data = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(data['format'], 'pdf')
            self.assertEqual(data['workers'], 8)
            self.assertNotIn('pace', data)

    async def test_invalid_url_shows_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = make_app(Path(temporary) / 'config.json')
            async with app.run_test(size=(100, 40)) as pilot:
                from textual.widgets import Input

                url = app.query_one('#url', Input)
                url.value = 'https://example.com/'
                url.focus()
                await pilot.pause()
                await pilot.press('enter')
                await pilot.pause()

                self.assertIn(
                    '无法识别', str(app.query_one('#book-hint').render()),
                )
                self.assertEqual(
                    app.query_one('#book-id', Input).value, '',
                )
                await pilot.click('#quit')

    async def test_download_without_url_requires_book_id(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = make_app(Path(temporary) / 'config.json')
            async with app.run_test(size=(100, 40)) as pilot:
                await pilot.click('#download')
                await pilot.pause()
                self.assertIn(
                    '请先粘贴', str(app.query_one('#status').render()),
                )
                self.assertIsNone(app.result)
                await pilot.click('#quit')

    async def test_invalid_workers_blocks_download(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = make_app(Path(temporary) / 'config.json')
            async with app.run_test(size=(100, 40)) as pilot:
                from textual.widgets import Input, Select

                url = app.query_one('#url', Input)
                url.value = 'https://www.wenku8.net/book/13.htm'
                url.focus()
                await pilot.pause()
                await pilot.press('enter')
                await pilot.pause()
                await pilot.pause()
                app.query_one('#workers', Input).value = ''
                await pilot.pause()
                await pilot.click('#download')
                await pilot.pause()
                self.assertIn(
                    '必须为正整数', str(app.query_one('#status').render()),
                )
                self.assertIsNone(app.result)
                await pilot.click('#quit')

    async def test_existing_config_is_prefilled(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'config.json'
            path.write_text(
                '{"source": "wenku8", "pace": "fast", "workers": 8}',
                encoding='utf-8',
            )
            app = make_app(path)
            async with app.run_test(size=(100, 40)) as pilot:
                from textual.widgets import Input, Select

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


if __name__ == '__main__':
    unittest.main()
