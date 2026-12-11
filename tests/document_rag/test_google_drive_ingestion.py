"""Offline Google Drive connector and ingestion regression tests."""

import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from engine.document_rag.ingestion import google_drive as drive
from engine.document_rag.ingestion.google_drive_sync import WRITE_BATCH_SIZE, refresh_documents, synchronize_google_drive

from .fake_store import FakeStore, chunk



class FakeClient:
    def __init__(self):
        self.record = {'id': 'file_a', 'name': 'guide.txt', 'mimeType': 'text/plain', 'version': '1'}
        self.downloads = 0
        self.content = 'Guide'

    def list_documents(self, folder_ids, max_files):
        return [self.record]

    def download(self, record, destination):
        self.downloads += 1
        Path(destination).write_text(self.content)


def loader(path, chunk_size, chunk_overlap, scan_root):
    return [path.read_text()], [{'source': str(path), 'type': 'doc_wiki', 'chunk_index': 0}]


class GoogleDriveTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.store = FakeStore()

    def ingest(self):
        return refresh_documents(self.client, [self.client.record], self.store, loader=loader)

    def test_source_is_drive_url_not_temporary_file(self):
        result = self.ingest()
        metadata = next(iter(self.store.rows.values()))['metadata']
        self.assertEqual(metadata['source'], 'https://' + 'drive.google.com/file/d/file_a/view')
        self.assertEqual(metadata['drive_file_id'], 'file_a')
        self.assertEqual(len(result['added']), 1)

    def test_unchanged_revision_skips_download_and_duplicates(self):
        self.ingest()
        result = self.ingest()
        self.assertEqual(self.client.downloads, 1)
        self.assertEqual(len(self.store.rows), 1)
        self.assertEqual(len(result['skipped']), 1)

    def test_changed_revision_replaces_only_after_successful_write(self):
        self.ingest()
        self.client.record['version'] = '2'
        self.client.content = 'Updated'
        result = self.ingest()
        self.assertEqual(len(self.store.rows), 1)
        self.assertEqual(result['chunks_deleted'], 1)
        self.assertEqual(len(result['updated']), 1)

    def test_write_failure_keeps_previous_chunks(self):
        self.ingest()
        original = dict(self.store.rows)
        self.client.record['version'] = '2'
        self.store.fail_writes = True
        result = self.ingest()
        self.assertEqual(self.store.rows, original)
        self.assertEqual(len(result['failed']), 1)

    def test_parser_failure_keeps_previous_chunks(self):
        self.ingest()
        original = dict(self.store.rows)
        self.client.record['version'] = '2'
        result = refresh_documents(self.client, [self.client.record], self.store, loader=lambda *args: ([], []))
        self.assertEqual(self.store.rows, original)
        self.assertTrue(result['failed'])

    def test_new_chunk_settings_refresh_metadata(self):
        self.ingest()
        refresh_documents(self.client, [self.client.record], self.store, loader=loader, chunk_size=256)
        result = refresh_documents(self.client, [self.client.record], self.store, loader=loader, chunk_size=256)
        self.assertEqual(self.client.downloads, 2)
        self.assertEqual(len(result['skipped']), 1)

    def test_a_pass_past_its_deadline_stops_before_the_next_document(self):
        result = refresh_documents(self.client, [self.client.record], self.store, loader=loader, deadline=0)

        self.assertTrue(result['interrupted'])
        self.assertEqual((self.client.downloads, self.store.rows), (0, {}))

    def test_a_long_document_is_written_by_batches_and_resumed_by_the_next_pass(self):
        self.client.record['version'] = '2'
        many = lambda path, *args: ([f'passage {index}' for index in range(WRITE_BATCH_SIZE + 5)],
                                    [{'chunk_index': index} for index in range(WRITE_BATCH_SIZE + 5)])
        old = {'old': chunk('old', 'Old', source='https://' + 'drive.google.com/file/d/file_a/view', drive_revision='1')}
        self.store.rows.update(old)
        checkpoints = []
        clock = iter([0, 100])
        with patch('engine.document_rag.ingestion.google_drive_sync.time.time', lambda: next(clock)):
            first = refresh_documents(self.client, [self.client.record], self.store, loader=many,
                                      checkpoint=lambda: checkpoints.append(len(self.store.rows)), deadline=50)

        self.assertTrue(first['interrupted'])
        self.assertEqual(checkpoints, [WRITE_BATCH_SIZE + 1])
        self.assertIn('old', self.store.rows)
        second = refresh_documents(self.client, [self.client.record], self.store, loader=many)
        self.assertEqual((second['chunks_added'], second['chunks_deleted']), (5, 1))
        self.assertEqual(len(self.store.rows), WRITE_BATCH_SIZE + 5)

    def test_native_docs_export_as_docx_and_shortcuts_are_skipped(self):
        self.assertEqual(drive.document_suffix({'mimeType': drive.DOC_MIME}), '.docx')
        self.assertIsNone(drive.document_suffix({'mimeType': 'application/vnd.google-apps.shortcut', 'name': 'guide.pdf'}))
        self.assertIsNone(drive.document_suffix({'name': '~$guide.docx'}))

    def test_invalid_ids_and_empty_scope_are_rejected(self):
        for value in ('../outside', "a' or trashed=false", ''):
            with self.subTest(value=value), self.assertRaises(ValueError):
                drive.validate_drive_id(value)
        with self.assertRaises(ValueError):
            synchronize_google_drive(self.client, [], self.store, loader=loader)

    def test_download_is_bounded_and_uses_media_endpoint(self):
        requests = []
        def opener(request, timeout):
            requests.append(request)
            return io.BytesIO(b'large file')
        client = drive.GoogleDriveClient(credentials=SimpleNamespace(valid=True, token='fixture'), opener=opener, max_bytes=4)
        with TemporaryDirectory() as directory, self.assertRaises(ValueError):
            client.download(self.client.record, Path(directory) / 'document.txt')
        self.assertEqual(parse_qs(urlsplit(requests[0].full_url).query)['alt'], ['media'])
        self.assertEqual(requests[0].get_header('Authorization'), 'Bearer fixture')

    def test_docs_download_uses_export_endpoint(self):
        requests = []
        def opener(request, timeout):
            requests.append(request)
            return io.BytesIO(b'document')
        client = drive.GoogleDriveClient(credentials=SimpleNamespace(valid=True, token='fixture'), opener=opener)
        with TemporaryDirectory() as directory:
            client.download({'id': 'file_a', 'mimeType': drive.DOC_MIME}, Path(directory) / 'document.docx')
        self.assertTrue(urlsplit(requests[0].full_url).path.endswith('/file_a/export'))
        self.assertEqual(parse_qs(urlsplit(requests[0].full_url).query)['mimeType'], [drive.DOCX_MIME])

    def test_pagination_and_recursive_folder_inventory(self):
        responses = iter([{'files': [{'id': 'child', 'mimeType': drive.FOLDER_MIME}], 'nextPageToken': 'next'},
                          {'files': [self.client.record]}, {'files': [self.client.record]}])
        requests = []
        def opener(request, timeout):
            requests.append(request)
            return io.BytesIO(json.dumps(next(responses)).encode())
        client = drive.GoogleDriveClient(credentials=SimpleNamespace(valid=True, token='fixture'), opener=opener)
        records = client.list_documents(['folder_a'])
        self.assertEqual(len(records), 1)
        self.assertEqual(len(requests), 3)
        self.assertEqual(parse_qs(urlsplit(requests[1].full_url).query)['pageToken'], ['next'])

    def test_incomplete_inventory_fails_closed(self):
        client = drive.GoogleDriveClient(credentials=SimpleNamespace(valid=True, token='fixture'),
                                         opener=lambda *args, **kwargs: io.BytesIO(b'{"incompleteSearch":true}'))
        with self.assertRaises(RuntimeError):
            client.list_documents(['folder_a'])

    def test_repeated_page_token_is_rejected(self):
        client = drive.GoogleDriveClient(credentials=SimpleNamespace(valid=True, token='fixture'),
                                         opener=lambda *args, **kwargs: io.BytesIO(b'{"nextPageToken":"same"}'))
        with self.assertRaises(RuntimeError):
            client.list_documents(['folder_a'])

    def test_permission_denied_download_is_not_attempted(self):
        client = drive.GoogleDriveClient(credentials=SimpleNamespace(valid=True, token='fixture'),
                                         opener=lambda *args, **kwargs: self.fail('Network request should not occur'))
        with self.assertRaises(PermissionError):
            client.download({'id': 'file_a', 'capabilities': {'canDownload': False}}, 'unused')

    def test_absent_files_are_not_deleted_automatically(self):
        self.ingest()
        self.client.list_documents = lambda *args, **kwargs: []
        self.ingest()
        self.assertEqual(len(self.store.rows), 1)


if __name__ == '__main__':
    unittest.main()
