"""The passage store on a real PostgreSQL with pgvector: writes, vector and full-text search, retrieval, Drive sync."""
import io
import json
from pathlib import Path

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

from ..engine.document_rag.ingestion.google_drive_sync import synchronize_google_drive
from ..engine.document_rag.retrieval.lexical import tokenize
from ..engine.document_rag.retrieval.search import retrieve_passages
from ..engine.document_rag.vectorstore.chunk_store import ChunkStore


class TopicEmbedder:
    """One dimension per topic word, so that the nearest passages are known in advance."""
    model = 'test-topics'
    TOPICS = ('facture', 'stock', 'conges')

    def __call__(self, texts):
        return [[float(topic in tokenize(text)) + 0.01 for topic in self.TOPICS] for text in texts]


def passage(source, index, **metadata):
    return {'source': source, 'chunk_index': index, 'title': source, **metadata}


class DriveClient:
    def __init__(self, records):
        self.records = records

    def _request(self, path, parameters):
        return io.BytesIO(json.dumps({'mimeType': 'application/vnd.google-apps.folder'}).encode())

    def list_documents(self, folder_ids, max_files):
        return self.records

    def download(self, record, path):
        Path(path).write_text(record['content'])


def one_chunk_loader(path, *args):
    return [path.read_text()], [{'chunk_index': 0, 'type': 'doc_wiki'}]


@tagged('post_install', '-at_install')
class TestDocumentChunk(TransactionCase):

    def setUp(self):
        super().setUp()
        self.store = ChunkStore(self.env.cr, TopicEmbedder())

    def add(self, *rows):
        """rows: (key, text, metadata)"""
        keys, texts, metadatas = zip(*rows)
        return self.store.add(list(keys), list(texts), list(metadatas))

    def test_the_pgvector_extension_is_enabled(self):
        self.env.cr.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        self.assertTrue(self.env.cr.fetchone())

    def test_the_passages_of_a_source_come_back_in_document_order(self):
        self.add(('b', "Second part", passage('guide', 1)), ('a', "First part", passage('guide', 0)),
                 ('c', "Other", passage('other', 0)))

        chunks = self.store.by_source('guide')

        self.assertEqual([chunk['id'] for chunk in chunks], ['a', 'b'])
        self.assertEqual((chunks[0]['document'], chunks[0]['metadata']['chunk_index']), ("First part", 0))

    def test_the_nearest_passages_come_first_and_the_far_ones_are_cut(self):
        self.add(('invoice', "Valider une facture client", passage('a', 0)),
                 ('stock', "Inventaire du stock", passage('b', 0)),
                 ('leave', "Demander des conges", passage('c', 0)))

        results = self.store.vector_search("Comment payer une facture ?", top_k=3, min_similarity=0.5)

        self.assertEqual([item['id'] for item in results], ['invoice'])
        self.assertGreater(results[0]['score'], 0.99)

    def test_passages_embedded_by_another_model_are_ignored(self):
        self.add(('invoice', "Valider une facture", passage('a', 0)))
        other = ChunkStore(self.env.cr, type('OtherEmbedder', (TopicEmbedder,), {'model': 'other'})())

        self.assertFalse(other.vector_search("facture", top_k=3, min_similarity=0.0))

    def test_the_full_text_search_ignores_accents_case_and_stop_words(self):
        self.add(('leave', "Les congés payés de l'année", passage('a', 0)),
                 ('stock', "Inventaire du stock", passage('b', 0)))

        self.assertEqual([item['id'] for item in self.store.lexical_search("CONGES payes", top_k=5)], ['leave'])
        self.assertEqual(self.store.lexical_search("les de la", top_k=5), [])

    def test_a_rare_code_is_found_by_the_full_text_search(self):
        self.add(('code', "Formulaire REF-X17 a remplir", passage('a', 0)),
                 ('other', "Formulaire general", passage('b', 0)))

        self.assertEqual([item['id'] for item in self.store.lexical_search("ref-x17", top_k=5)], ['code'])

    def test_deleted_passages_are_gone(self):
        self.add(('a', "Facture", passage('a', 0)), ('b', "Stock", passage('b', 0)))

        self.assertEqual(self.store.delete(['a', 'missing']), 1)
        self.assertEqual(self.store.delete([]), 0)
        self.assertFalse(self.store.by_source('a'))

    def test_a_failed_block_writes_nothing(self):
        with self.assertRaises(ValueError), self.store.atomic():
            self.add(('a', "Facture", passage('a', 0)))
            raise ValueError("loader failed")

        self.assertFalse(self.store.by_source('a'))

    def test_retrieval_fuses_both_searches(self):
        self.add(('invoice', "Valider une facture client", passage('compta', 0)),
                 ('stock', "Inventaire du stock", passage('stock', 0)),
                 ('code', "Le formulaire REF-X17 sert aux notes de frais", passage('frais', 0)))

        results = retrieve_passages("facture REF-X17", top_k=2, store=self.store)

        self.assertEqual({item['id'] for item in results}, {'invoice', 'code'})
        self.assertIn('rrf_score', results[0])

    def test_a_drive_synchronization_indexes_then_skips_an_unchanged_document(self):
        client = DriveClient([{'id': 'file_a', 'name': 'guide.txt', 'version': '1', 'content': "Facture client"}])

        first = synchronize_google_drive(client, ['folder'], self.store, loader=one_chunk_loader)
        second = synchronize_google_drive(client, ['folder'], self.store, loader=one_chunk_loader)

        self.assertEqual((first['chunks_added'], second['skipped']),
                         (1, ['https://drive.google.com/file/d/file_a/view']))
        self.assertEqual([chunk['metadata']['drive_file_id'] for chunk in self.store.drive_chunks()], ['file_a'])

    def test_users_cannot_read_the_passages(self):
        user = new_test_user(self.env, login='miro_chunk_user')

        with self.assertRaises(AccessError):
            self.env['miro.ai.document.chunk'].with_user(user).search([])


@tagged('post_install', '-at_install')
class TestTimeLimits(TransactionCase):

    def deadline(self, function, limit_time_real_cron, limit_time_real=120, start_time=1000.0, share=0.5):
        from unittest.mock import patch
        from .. import time_limit

        limits = {'limit_time_real_cron': limit_time_real_cron, 'limit_time_real': limit_time_real}
        with patch.object(time_limit, 'server_config', limits), \
                patch.object(time_limit.threading.current_thread(), 'start_time', start_time, create=True):
            return getattr(time_limit, function)(share)

    def test_the_long_steps_end_within_the_time_limits_of_odoo(self):
        self.assertEqual(self.deadline('cron_pass_deadline', -1), 1060.0)
        self.assertEqual(self.deadline('cron_pass_deadline', 600), 1300.0)
        self.assertEqual(self.deadline('request_deadline', 600, limit_time_real=60), 1030.0)
        self.assertIsNone(self.deadline('cron_pass_deadline', 0, limit_time_real=0))

    def test_an_interrupted_synchronization_wakes_its_cron_again(self):
        from unittest.mock import patch
        from ..engine.core.deadline import DeadlineReached

        cron = self.env.ref('miro_ai.cron_miro_ai_drive_sync')
        target = 'odoo.addons.miro_ai.models.miro_ai_drive_sync.synchronize_drive'
        for outcome in ({'return_value': {'status': 'interrupted', 'interrupted': True}},
                        {'side_effect': DeadlineReached}):
            self.env['ir.cron.trigger'].search([('cron_id', '=', cron.id)]).unlink()
            with self.subTest(outcome=outcome), patch(target, **outcome):
                self.env['miro.ai.drive.sync']._cron_synchronize()

                self.assertTrue(self.env['ir.cron.trigger'].search([('cron_id', '=', cron.id)]))
