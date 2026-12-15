from types import SimpleNamespace

import pytest

from dr.rerank import CrossEncoderReranker, RerankerError


def test_cross_encoder_reranks_candidates_and_keeps_stable_ties():
    reranker = CrossEncoderReranker("local/model")
    reranker._model = SimpleNamespace(predict=lambda pairs: [0.2, 0.9, 0.9])
    results = [
        SimpleNamespace(title="first", snippet="", rerank_score=None),
        SimpleNamespace(title="second", snippet="", rerank_score=None),
        SimpleNamespace(title="third", snippet="", rerank_score=None),
    ]

    ranked = reranker.rerank("question", results)

    assert [item.title for item in ranked] == ["second", "third", "first"]
    assert ranked[0].rerank_score == 0.9


def test_cross_encoder_rejects_mismatched_score_count():
    reranker = CrossEncoderReranker("local/model")
    reranker._model = SimpleNamespace(predict=lambda pairs: [0.2])
    results = [
        SimpleNamespace(title="first", snippet="", rerank_score=None),
        SimpleNamespace(title="second", snippet="", rerank_score=None),
    ]

    with pytest.raises(RerankerError, match="returned 1 scores for 2"):
        reranker.rerank("question", results)
