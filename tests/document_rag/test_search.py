"""Hybrid document retrieval: terms, rank fusion and the retrieve() pipeline over a store stub."""

import unittest

import pytest

from engine.document_rag.retrieval.lexical import tokenize
from engine.document_rag.retrieval.search import hybrid_search, retrieve_passages
from engine.document_rag.retrieval.search_ranking import reciprocal_rank_fusion, select_top

from .fake_store import FakeStore, chunk


class TestTokenizer(unittest.TestCase):
    """Test the terms of the full-text search."""

    def test_basic_tokenization(self):
        tokens = tokenize("Comment créer une facture dans Odoo ?")
        # "comment", "creer", "facture", "odoo" — stops removed
        self.assertIn("comment", tokens)
        self.assertIn("facture", tokens)
        self.assertIn("odoo", tokens)
        # "une" and "dans" are stop words
        self.assertNotIn("une", tokens)
        self.assertNotIn("dans", tokens)

    def test_accented_words_are_not_split(self):
        self.assertEqual(tokenize("Contrôle des écritures défensif"), ["controle", "ecritures", "defensif"])

    def test_code_tokens_preserved(self):
        tokens = tokenize("def _compute_total(self): account_move_line")
        self.assertIn("_compute_total", tokens)
        self.assertIn("account_move_line", tokens)
        self.assertIn("def", tokens)

    def test_empty_input(self):
        self.assertEqual(tokenize(""), [])
        self.assertEqual(tokenize("   "), [])

    def test_stop_words_filtered(self):
        tokens = tokenize("le la les un une des du de")
        self.assertEqual(tokens, [])

    def test_short_tokens_filtered(self):
        tokens = tokenize("a b c test ok")
        # "a", "b", "c" filtered (len <= 1), "ok" kept
        self.assertNotIn("a", tokens)
        self.assertIn("ok", tokens)
        self.assertIn("test", tokens)


class TestRRF(unittest.TestCase):
    """Test Reciprocal Rank Fusion."""

    def _make_result(self, doc_id, text="dummy", score=1.0):
        return {
            "id": doc_id,
            "document": text,
            "metadata": {"source": "test"},
            "score": score,
        }

    def test_basic_fusion(self):
        vec = [self._make_result("a"), self._make_result("b")]
        lexical = [self._make_result("b"), self._make_result("c")]

        fused = reciprocal_rank_fusion(vec, lexical, relevance_threshold=0.0)

        # "b" appears in both → highest score
        ids = [r["id"] for r in fused]
        self.assertEqual(ids[0], "b")
        self.assertIn("a", ids)
        self.assertIn("c", ids)

    def test_empty_inputs(self):
        fused = reciprocal_rank_fusion([], [], relevance_threshold=0.0)
        self.assertEqual(fused, [])

    def test_single_source(self):
        vec = [self._make_result("x"), self._make_result("y")]
        fused = reciprocal_rank_fusion(vec, [], relevance_threshold=0.0)
        self.assertEqual(len(fused), 2)

    def test_threshold_filtering(self):
        vec = [self._make_result("a")]
        lexical = [self._make_result("b")]

        # With a high threshold, results with low RRF scores get filtered
        fused_low = reciprocal_rank_fusion(vec, lexical, relevance_threshold=0.0)
        fused_high = reciprocal_rank_fusion(vec, lexical, relevance_threshold=0.99)

        self.assertGreaterEqual(len(fused_low), len(fused_high))

    def test_weights_affect_ranking(self):
        vec = [self._make_result("a"), self._make_result("b")]
        lexical = [self._make_result("b"), self._make_result("a")]

        # Heavy vector weight → "a" should rank higher (rank 1 in vector)
        fused_vec_heavy = reciprocal_rank_fusion(
            vec, lexical, vector_weight=0.9, lexical_weight=0.1, relevance_threshold=0.0
        )
        # Heavy full-text weight → "b" should rank higher (rank 1 in full-text)
        fused_lexical_heavy = reciprocal_rank_fusion(
            vec, lexical, vector_weight=0.1, lexical_weight=0.9, relevance_threshold=0.0
        )

        self.assertEqual(fused_vec_heavy[0]["id"], "a")
        self.assertEqual(fused_lexical_heavy[0]["id"], "b")

    def test_rrf_scores_normalized(self):
        vec = [self._make_result("a"), self._make_result("b")]
        lexical = [self._make_result("c")]

        fused = reciprocal_rank_fusion(vec, lexical, relevance_threshold=0.0)

        # Max score should be 1.0 (normalized)
        self.assertAlmostEqual(fused[0]["rrf_score"], 1.0)
        # All scores in [0, 1]
        for r in fused:
            self.assertGreaterEqual(r["rrf_score"], 0.0)
            self.assertLessEqual(r["rrf_score"], 1.0)

    def test_rrf_records_the_lexical_rank(self):
        vec = [self._make_result("a")]
        lexical = [self._make_result("c"), self._make_result("a")]

        ranks = {r["id"]: r["lexical_rank"] for r in reciprocal_rank_fusion(vec, lexical, relevance_threshold=0.0)}

        self.assertEqual(ranks, {"a": 2, "c": 1})

    def test_select_top_keeps_the_best_lexical_hits(self):
        fused = [{"id": f"v{i}", "lexical_rank": None} for i in range(10)]
        fused += [{"id": "rare_term", "lexical_rank": 1}, {"id": "third", "lexical_rank": 3}]

        ids = [r["id"] for r in select_top(fused, 10, lexical_slots=2)]

        self.assertEqual(len(ids), 10)
        self.assertEqual(ids[:9], [f"v{i}" for i in range(9)])
        self.assertEqual(ids[9], "rare_term")
        self.assertNotIn("third", ids)

    def test_select_top_is_the_plain_cut_without_lexical_hits(self):
        fused = [{"id": f"v{i}", "lexical_rank": None} for i in range(12)]

        self.assertEqual(select_top(fused, 10, lexical_slots=2), fused[:10])


def test_both_searches_are_fused_and_the_best_of_both_comes_first():
    store = FakeStore(vector=[chunk("a", score=0.9, source="a"), chunk("b", score=0.8, source="b")],
                      lexical=[chunk("b", score=0.5, source="b"), chunk("c", score=0.4, source="c")])

    ids = [item["id"] for item in hybrid_search(store, "question", top_k=10, relevance_threshold=0.0)]

    assert ids[0] == "b" and set(ids) == {"a", "b", "c"}


def test_vector_neighbours_below_the_similarity_floor_are_left_out():
    store = FakeStore(vector=[chunk("near", score=0.9, source="a"), chunk("far", score=0.1, source="b")])

    assert [item["id"] for item in hybrid_search(store, "question", top_k=10, min_similarity=0.2)] == ["near"]


def test_retrieve_returns_at_most_top_k_scored_passages():
    store = FakeStore(vector=[chunk(f"v{i}", score=0.9 - i / 100, source=f"s{i}", chunk_index=0) for i in range(8)])

    results = retrieve_passages("question", top_k=3, store=store)

    assert [item["id"] for item in results] == ["v0", "v1", "v2"]
    assert "rrf_score" in results[0]


def test_retrieve_returns_nothing_when_no_passage_matches():
    assert retrieve_passages("question", top_k=3, store=FakeStore()) == []


def test_a_store_failure_reaches_the_caller():
    class Broken(FakeStore):
        def vector_search(self, query, top_k, min_similarity):
            raise ConnectionError("embedding server unreachable")

    with pytest.raises(ConnectionError):
        retrieve_passages("question", store=Broken())
