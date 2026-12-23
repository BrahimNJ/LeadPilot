from app.memory.bm25 import rank
from app.memory.text import terms


def scores(query, *texts):
    return rank(terms(query), [terms(t) for t in texts])


def test_documents_without_the_words_score_zero():
    miss, hit = scores("security review", "pricing call", "security review on Friday")
    assert miss == 0.0
    assert hit > 0


def test_rare_words_count_more_than_common_ones():
    ranked = scores(
        "procurement",
        "call about the deal",
        "call about the deal and procurement",
        "call about the deal",
    )
    assert ranked[1] > 0 and ranked[0] == ranked[2] == 0


def test_more_matching_words_rank_higher():
    one, both = scores("security questionnaire", "security", "security questionnaire")
    assert both > one > 0


def test_a_short_note_beats_a_long_one_with_the_same_match():
    short, long = scores(
        "budget",
        "budget approved",
        "budget approved " + "unrelated words about lunch and parking " * 10,
    )
    assert short > long


def test_an_empty_corpus_gives_no_scores():
    assert rank(["anything"], []) == []
