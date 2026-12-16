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


def test_cross_encoder_returns_short_lists_unchanged():
    reranker = CrossEncoderReranker("local/model")
    one = [SimpleNamespace(title="only", snippet="", rerank_score=None)]

    assert reranker.rerank("question", one) is one
    assert reranker.rerank("question", []) == []


def test_cross_encoder_rejects_an_empty_model_name():
    with pytest.raises(ValueError, match="cannot be empty"):
        CrossEncoderReranker("  ")


def test_cross_encoder_explains_a_missing_optional_dependency(monkeypatch):
    def missing(name):
        raise ImportError(name)

    monkeypatch.setattr("dr.rerank.import_module", missing)
    reranker = CrossEncoderReranker("local/model")
    results = [SimpleNamespace(title="a", snippet="", rerank_score=None),
               SimpleNamespace(title="b", snippet="", rerank_score=None)]

    with pytest.raises(RerankerError, match="sentence-transformers is not installed"):
        reranker.rerank("question", results)


def test_cross_encoder_wraps_load_and_scoring_failures(monkeypatch):
    def broken_loader(*args, **kwargs):
        raise RuntimeError("cannot load")

    monkeypatch.setattr(
        "dr.rerank.import_module",
        lambda name: SimpleNamespace(CrossEncoder=broken_loader),
    )
    reranker = CrossEncoderReranker("local/model")
    results = [SimpleNamespace(title="a", snippet="", rerank_score=None),
               SimpleNamespace(title="b", snippet="", rerank_score=None)]
    with pytest.raises(RerankerError, match="could not load local cross-encoder"):
        reranker.rerank("question", results)

    def broken_predict(pairs):
        raise RuntimeError("bad tensor")

    reranker._model = SimpleNamespace(predict=broken_predict)
    with pytest.raises(RerankerError, match="scoring failed"):
        reranker.rerank("question", results)


def test_cross_encoder_rejects_non_finite_scores():
    reranker = CrossEncoderReranker("local/model")
    reranker._model = SimpleNamespace(predict=lambda pairs: [0.5, float("nan")])
    results = [SimpleNamespace(title="a", snippet="", rerank_score=None),
               SimpleNamespace(title="b", snippet="", rerank_score=None)]

    with pytest.raises(RerankerError, match="non-finite"):
        reranker.rerank("question", results)


def test_cross_encoder_caches_the_loaded_model():
    calls = []

    class Model:
        def predict(self, pairs):
            calls.append(pairs)
            return [0.1, 0.2]

    reranker = CrossEncoderReranker("local/model")
    reranker._model = Model()
    results = [SimpleNamespace(title="a", snippet="", rerank_score=None),
               SimpleNamespace(title="b", snippet="b text", rerank_score=None)]

    reranker.rerank("q", results)
    reranker.rerank("q", results)

    assert len(calls) == 2
    assert calls[0] == [("q", "a"), ("q", "b b text")]

