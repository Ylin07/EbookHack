import ast
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'src' / 'ebookhack'
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.runtime import ApplicationRuntime  # noqa: E402
from ebookhack.site import SITES, parse_book_url, register_site  # noqa: E402
from ebookhack.site.protocols import SitePlugin  # noqa: E402


class ArchitectureTests(unittest.TestCase):
    def test_runtime_state_is_not_shared_between_invocations(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            runtime_a = ApplicationRuntime.create(paths=Path(first))
            runtime_b = ApplicationRuntime.create(paths=Path(second))
            try:
                self.assertIsNot(runtime_a.control, runtime_b.control)
                self.assertIsNot(runtime_a.fetcher, runtime_b.fetcher)
                self.assertIs(
                    runtime_a.publisher_for('txt'), runtime_a.txt_publisher,
                )
                runtime_a.control.cancel()
                self.assertFalse(runtime_b.control.cancelled)
            finally:
                runtime_a.close()
                runtime_b.close()

    def test_site_registry_entries_are_symmetric(self):
        self.assertEqual(set(SITES), {'linovelib', 'wenku8'})
        for source, entry in SITES.items():
            self.assertEqual(entry.name, source)
            self.assertTrue(callable(entry.client), source)
            self.assertTrue(entry.base_url.startswith('https://'), source)
            self.assertTrue(entry.domains, source)
            self.assertTrue(callable(entry.parse_book_url), source)

    def test_registered_site_plugins_parse_book_urls(self):
        self.assertEqual(
            parse_book_url('https://www.linovelib.com/novel/204/catalog'),
            ('linovelib', '204'),
        )
        self.assertEqual(
            parse_book_url('https://www.wenku8.net/book/2253.htm'),
            ('wenku8', '2253'),
        )

    def test_runtime_site_registry_accepts_third_party_plugin(self):
        class DummyClient:
            pass

        plugin = SitePlugin(
            name='dummy',
            client=DummyClient,
            base_url='https://dummy.example',
            domains=('dummy.example',),
            parse_book_url=lambda url: '42' if '/books/42' in url else None,
        )
        try:
            register_site(plugin)
            self.assertIs(SITES['dummy'], plugin)
            self.assertEqual(
                parse_book_url('https://dummy.example/books/42'),
                ('dummy', '42'),
            )
        finally:
            SITES.pop('dummy', None)

    def test_domain_and_site_layers_do_not_import_cli_or_runtime(self):
        forbidden = {'cli', 'commands', 'runtime', 'ui'}
        checked = [
            SOURCE / 'models.py',
            SOURCE / 'config.py',
            SOURCE / 'errors.py',
            SOURCE / 'site' / 'linovelib.py',
            SOURCE / 'site' / 'wenku8.py',
            SOURCE / 'site' / 'protocols.py',
        ]
        for path in checked:
            tree = ast.parse(path.read_text(encoding='utf-8'))
            imported = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module.rsplit('.', 1)[-1])
            self.assertFalse(
                imported & forbidden,
                f'{path.name} has an inverted dependency: {imported & forbidden}',
            )


if __name__ == '__main__':
    unittest.main()
