"""Offline shared-corpus reconciliation and retrieval safety tests."""

import ast
import io
import json
from pathlib import Path
import unittest
from urllib.error import HTTPError

from engine.document_rag.ingestion.google_drive_sync import synchronize_google_drive
from engine.document_rag.ingestion.google_drive_job import failure_report

from .fake_store import FakeStore, chunk

ROOT = Path(__file__).resolve().parents[2]


class Client:
    def __init__(self):
        self.records = []
        self.error = None
        self.folder_error = None

    def _request(self, path, parameters):
        if self.folder_error:
            raise self.folder_error
        return io.BytesIO(json.dumps({'mimeType': 'application/vnd.google-apps.folder'}).encode())

    def list_documents(self, folder_ids, max_files):
        if self.error:
            raise self.error
        return self.records

    def download(self, record, path):
        Path(path).write_text('Current guide')


def loader(path, *args):
    return [path.read_text()], [{'chunk_index': 0}]


def store():
    return FakeStore([chunk('old', origin='google_drive', drive_file_id='old_file', source='old_source'),
                      chunk('local', source='local.txt')])


def load_function(relative_path, name, namespace):
    tree = ast.parse((ROOT / relative_path).read_text())
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name)
    module = ast.Module(body=[function], type_ignores=[])
    exec(compile(module, relative_path, 'exec'), namespace)
    return namespace[name]


class SharedDriveSyncTests(unittest.TestCase):
    def setUp(self):
        self.store = store()
        self.client = Client()

    def sync(self):
        return synchronize_google_drive(self.client, ['folder_a'], self.store, loader=loader)

    def test_complete_inventory_removes_absent_drive_but_not_local_chunks(self):
        result = self.sync()
        self.assertNotIn('old', self.store.rows)
        self.assertIn('local', self.store.rows)
        self.assertEqual(result['chunks_deleted'], 1)

    def test_incomplete_inventory_never_deactivates_chunks(self):
        self.client.error = RuntimeError('incomplete inventory')
        with self.assertRaises(RuntimeError):
            self.sync()
        self.assertIn('old', self.store.rows)

    def test_network_failure_does_not_delete(self):
        self.client.folder_error = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.sync()
        self.assertIn('old', self.store.rows)

    def test_missing_folder_blocks_shared_corpus_only(self):
        self.client.folder_error = HTTPError('fixture', 404, 'missing', {}, None)
        result = self.sync()
        self.assertEqual(result['status'], 'blocked')
        self.assertNotIn('old', self.store.rows)
        self.assertIn('local', self.store.rows)

    def test_generic_forbidden_is_not_confused_with_deletion(self):
        self.client.folder_error = HTTPError('fixture', 403, 'quota or access error', {}, None)
        with self.assertRaises(HTTPError):
            self.sync()
        self.assertIn('old', self.store.rows)

    def test_download_disabled_file_is_removed(self):
        self.client.records = [{'id': 'old_file', 'name': 'guide.txt', 'capabilities': {'canDownload': False}}]
        self.sync()
        self.assertNotIn('old', self.store.rows)

    def test_current_documents_are_indexed(self):
        self.client.records = [{'id': 'new_file', 'name': 'guide.txt', 'version': '1'}]
        result = self.sync()
        self.assertEqual(len(result['added']), 1)
        self.assertTrue(any(row['metadata'].get('drive_file_id') == 'new_file' for row in self.store.rows.values()))

    def test_failure_report_keeps_the_error_message_truncated(self):
        report = failure_report(OSError('x' * 500))
        self.assertEqual(report['error_type'], 'OSError')
        self.assertEqual(len(report['error']), 200)

    def test_failure_report_omits_an_empty_message(self):
        self.assertEqual(failure_report(TimeoutError()), {'status': 'failed', 'error_type': 'TimeoutError'})



if __name__ == '__main__':
    unittest.main()
