import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('sqlite_audit', Path(__file__).parents[1] / 'bin/sqlite_audit.py')
audit_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit_module)


class StorageAudit(unittest.TestCase):
    def test_read_only_bounded_and_no_row_contents(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'db.sqlite'
            with sqlite3.connect(path) as connection:
                connection.execute('CREATE TABLE evidence(value TEXT)')
                connection.execute("INSERT INTO evidence VALUES ('private row content')")
            before = path.read_bytes()
            report = audit_module.audit(path, 1)
            self.assertEqual(before, path.read_bytes())
            self.assertNotIn('private row content', str(report))
            self.assertEqual(report['file_bytes'], report['pages'] * report['page_size'])
            self.assertLessEqual(len(report.get('objects', [])), 1)
            with self.assertRaises(ValueError):
                audit_module.audit(path, 0)

    def test_missing_file_is_not_created(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'missing'
            with self.assertRaises(FileNotFoundError):
                audit_module.audit(path)
            self.assertFalse(path.exists())
