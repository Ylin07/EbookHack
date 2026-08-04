import ast
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'src' / 'ebookhack'
sys.path.insert(0, str(ROOT / 'src'))

from ebookhack.runtime import ApplicationRuntime  # noqa: E402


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

    def test_domain_and_site_layers_do_not_import_cli_or_runtime(self):
        forbidden = {'cli', 'commands', 'runtime', 'ui'}
        checked = [
            SOURCE / 'models.py',
            SOURCE / 'config.py',
            SOURCE / 'errors.py',
            SOURCE / 'site' / 'linovelib.py',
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
