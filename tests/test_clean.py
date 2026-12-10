"""Unit tests for the pure cleaning/dedup helpers (no network, no models)."""

from dr.clean.canon import canonical_url, domain_of, looks_blocked, tier_of
from dr.clean.chunk import chunk_text, est_tokens, sha_of, split_sentences
from dr.clean.simhash import hamming, near_duplicate, simhash64

TEXT_A = (
    "Solid-state batteries promise higher energy density than lithium-ion cells. "
    "Several manufacturers are scaling pilot lines during 2026. "
    "The main obstacle remains dendrite formation during fast charging cycles."
)
TEXT_B = (
    "Quantum gardening robots water seedlings at dawn and dusk every day. "
    "Their solar panels fold when rain clouds gather overhead. "
    "A tiny camera identifies weeds between rows of young tomato plants."
)


# ── canonical_url / domain_of ────────────────────────────────────────────────

def test_canonical_strips_tracking_www_fragment_and_trailing_slash():
    url = "https://www.Example.com/path/to/article/?utm_source=x&b=2&a=1#comments"
    assert canonical_url(url) == "https://example.com/path/to/article?a=1&b=2"


def test_canonical_strips_amp_suffix_and_default_port():
    assert canonical_url("https://example.com/news/story/amp/") == "https://example.com/news/story"
    assert canonical_url("http://example.com:80/a") == "http://example.com/a"


def test_canonical_keeps_nondefault_port():
    assert canonical_url("https://example.com:8443/a") == "https://example.com:8443/a"


def test_domain_of_strips_www():
    assert domain_of("https://www.bbc.co.uk/news/uk-1") == "bbc.co.uk"


# ── source tiers ─────────────────────────────────────────────────────────────

def test_tier_primary_reputable_general_ugc():
    assert tier_of("https://www.mit.edu/research") == 1          # .edu primary
    assert tier_of("https://www.reuters.com/technology/x") == 2  # reputable
    assert tier_of("https://en.wikipedia.org/wiki/Battery") == 3  # general
    assert tier_of("https://www.reddit.com/r/science/comments/x") == 4  # UGC
    assert tier_of("https://unknown-blog.example/post") == 3      # default


def test_looks_blocked_paywall_detection():
    assert looks_blocked("Subscribe to continue reading this article.")
    assert not looks_blocked("")
    assert not looks_blocked("x" * 900)  # long texts are never treated as blocked


# ── simhash near-duplicate detection ─────────────────────────────────────────

def test_simhash_empty_text_is_zero():
    assert simhash64("") == 0
    assert simhash64("   ") == 0


def test_simhash_identical_texts_match():
    assert simhash64(TEXT_A) == simhash64(TEXT_A)
    assert hamming(simhash64(TEXT_A), simhash64(TEXT_A)) == 0


def test_near_duplicate_finds_identical_but_not_unrelated():
    known = [(7, simhash64(TEXT_A))]
    assert near_duplicate(simhash64(TEXT_A), known) == 7
    assert near_duplicate(simhash64(TEXT_B), known) is None


# ── chunking ─────────────────────────────────────────────────────────────────

def test_est_tokens_rounds_up_with_minimum_one():
    assert est_tokens("") == 1
    assert est_tokens("abcd") == 1
    assert est_tokens("abcde") == 2


def test_split_sentences():
    assert split_sentences("One here. Two there! Three?") == ["One here.", "Two there!", "Three?"]


def test_chunk_short_text_single_chunk():
    chunks = chunk_text(TEXT_A, tokens=700, overlap=80, min_chars=10)
    assert len(chunks) == 1
    assert "Solid-state batteries" in chunks[0]


def test_chunk_long_text_splits_and_preserves_content():
    long_text = "\n\n".join(
        f"Paragraph {i} contains several sentences about battery manufacturing "
        f"and quality control step number {i} in the production survey."
        for i in range(12)
    )
    chunks = chunk_text(long_text, tokens=50, overlap=5, min_chars=10)
    assert len(chunks) > 1
    assert all(c.strip() for c in chunks)
    assert "Paragraph 0" in chunks[0]
    assert "Paragraph 11" in chunks[-1]


def test_sha_of_is_stable_and_content_sensitive():
    assert sha_of(TEXT_A) == sha_of(TEXT_A)
    assert sha_of(TEXT_A) != sha_of(TEXT_B)
    assert len(sha_of(TEXT_A)) == 64
