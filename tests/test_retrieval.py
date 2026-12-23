"""BM25 retrieval: stemming, number form, query-term weighting, top hits."""
from pathlib import Path

import pytest

from src.retrieval import PolicyRetriever, tokenize

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def retriever() -> PolicyRetriever:
    return PolicyRetriever.from_file(ROOT / "data" / "policy_chunks.json")


def test_tokenizer_stems_inflections():
    toks = tokenize("sanctions escalated escalation escalate")
    assert set(toks) == {"sanction", "escal"}
    assert tokenize("structuring structured structures")[0].startswith("structur")


def test_tokenizer_keeps_comma_number_parts():
    assert tokenize("USD 3,000 approval") == ["usd", "3", "000", "approval"]
    assert tokenize("amount 10,000") == ["amount", "10", "000"]
    assert tokenize("score 0.85") == ["score", "0", "85"]


def test_top_hits_for_canonical_queries(retriever):
    assert retriever.search("sanctions hit escalation compliance", k=3)[0]["id"] == "POL-01"
    assert retriever.search("structuring cash deposits usd 3,000 escalation", k=3)[0]["id"] == "POL-05"
    assert retriever.search("incomplete kyc request information", k=3)[0]["id"] == "POL-07"
    assert retriever.search("pep politically exposed enhanced due diligence", k=3)[0]["id"] == "POL-03"
    assert retriever.search("human approval audit record", k=3)[0]["id"] == "POL-09"


def test_query_term_weighting_changes_ranking(retriever):
    one = retriever.search("structuring", k=9)
    boosted = retriever.search("structuring structuring structuring", k=9)
    assert one[0]["id"] == boosted[0]["id"] == "POL-05"
    assert boosted[0]["score"] > one[0]["score"]
    # the priority matrix mentions structuring but must not outrank POL-05 under emphasis
    ids = [h["id"] for h in boosted]
    assert ids.index("POL-05") < ids.index("POL-06")


def test_results_are_deterministic_and_capped(retriever):
    a = retriever.search("large amount usd 10,000 approval", k=4)
    b = retriever.search("large amount usd 10,000 approval", k=4)
    assert [h["id"] for h in a] == [h["id"] for h in b]
    assert len(a) == 4
    assert all(a[i]["score"] >= a[i + 1]["score"] for i in range(len(a) - 1))


def test_retriever_corpus_has_nine_unique_ids(retriever):
    ids = [h["id"] for h in retriever.search("policy", k=20)]
    assert len(ids) == 9 and len(set(ids)) == 9
