import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.site import parse_book_url  # noqa: E402


class ParseBookUrlTests(unittest.TestCase):
    def test_linovelib_urls(self):
        self.assertEqual(
            parse_book_url('https://www.linovelib.com/novel/204/catalog'),
            ('linovelib', '204'),
        )
        self.assertEqual(
            parse_book_url('https://www.linovelib.com/novel/204/22520_3.html'),
            ('linovelib', '204'),
        )
        self.assertEqual(
            parse_book_url('https://www.linovelib.com/novel/204/'),
            ('linovelib', '204'),
        )

    def test_wenku8_urls(self):
        self.assertEqual(
            parse_book_url('https://www.wenku8.net/book/13.htm'),
            ('wenku8', '13'),
        )
        self.assertEqual(
            parse_book_url('https://www.wenku8.net/novel/2/13/index.htm'),
            ('wenku8', '13'),
        )
        self.assertEqual(
            parse_book_url('https://www.wenku8.net/novel/2/13/82449.htm'),
            ('wenku8', '13'),
        )

    def test_unrecognized_urls_return_none(self):
        self.assertIsNone(parse_book_url('https://example.com/novel/204'))
        self.assertIsNone(parse_book_url('https://www.linovelib.com/'))
        self.assertIsNone(parse_book_url('不是 URL'))


class SearchAppTests(unittest.IsolatedAsyncioTestCase):
    def make_app(self):
        from ebookhack.search_tui import SearchApp

        return SearchApp(lookup=lambda source, book_id: ('测试书名', '测试作者'))

    async def test_parse_then_confirm_returns_result(self):
        app = self.make_app()
        async with app.run_test(size=(90, 20)) as pilot:
            from textual.widgets import Input

            app.query_one('#url', Input).value = (
                'https://www.wenku8.net/book/13.htm'
            )
            await pilot.pause()
            await pilot.click('#parse')
            await pilot.pause()
            await pilot.pause()  # 等待书名 worker 完成
            hint = app.query_one('#hint')
            text = str(hint.render())
            self.assertIn('wenku8', text)
            self.assertIn('13', text)
            self.assertIn('测试书名', text)
            await pilot.click('#parse')  # 再次确认 → 退出

        self.assertEqual(app.result, ('wenku8', '13'))

    async def test_invalid_url_shows_error_and_stays(self):
        app = self.make_app()
        async with app.run_test(size=(90, 20)) as pilot:
            from textual.widgets import Input

            app.query_one('#url', Input).value = 'https://example.com/'
            await pilot.pause()
            await pilot.click('#parse')
            await pilot.pause()
            hint = app.query_one('#hint')
            self.assertIn('无法识别', str(hint.render()))
            self.assertIsNone(app.result)
            await pilot.click('#cancel')

        self.assertIsNone(app.result)

    async def test_enter_submits_then_confirm_exits(self):
        app = self.make_app()
        async with app.run_test(size=(90, 20)) as pilot:
            from textual.widgets import Input

            url_input = app.query_one('#url', Input)
            url_input.value = 'https://www.linovelib.com/novel/204/catalog'
            url_input.focus()
            await pilot.pause()
            await pilot.press('enter')
            await pilot.pause()
            self.assertIsNotNone(app.result)
            await pilot.press('enter')

        self.assertEqual(app.result, ('linovelib', '204'))


class SearchCliTests(unittest.TestCase):
    def test_search_without_tty_degrades_gracefully(self):
        from ebookhack.cli import main

        with patch('ebookhack.cli.sys.stdin') as stdin, patch(
            'ebookhack.cli.stage',
        ) as stage_mock, patch('ebookhack.cli.build_parser') as parser_mock:
            stdin.isatty.return_value = False
            args = type('A', (), {'cmd': 'search', 'format': 'epub'})()
            parser_mock.return_value.parse_args.return_value = args
            main(['search'])
        self.assertTrue(stage_mock.called)
        self.assertIn('真实终端', stage_mock.call_args[0][1])


if __name__ == '__main__':
    unittest.main()
