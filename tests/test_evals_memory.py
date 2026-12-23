"""The memory retrieval eval: its tooling, and its result as a guard against regressions."""

import pytest

from evals.dataset import DatasetError
from evals.memory import Outcome, Question, load, main, run, score


def test_the_dataset_loads_and_every_expected_record_exists():
    customers, questions = load()

    assert len(customers) == 10
    assert len(questions) == 24
    assert sum(q.paraphrase for q in questions) == 4


def test_a_question_expecting_an_unknown_record_is_rejected(tmp_path):
    (tmp_path / "bad.yaml").write_text(
        "customers: []\nquestions:\n  - {question: \"Who\", expected: [nobody]}\n", encoding="utf-8"
    )

    with pytest.raises(DatasetError, match="nobody"):
        load("bad", tmp_path)


def test_scores():
    q = Question("q", ("a", "b"))
    outcomes = [
        Outcome(q, 1, ("a", "b"), ("a", "b")),
        Outcome(q, 2, ("b",), ("x", "b")),
        Outcome(q, None, (), ("x", "y")),
    ]

    s = score(outcomes)

    assert (s.questions, s.hit_at_1, s.hit_at_k) == (3, 1 / 3, 2 / 3)
    assert s.recall_at_k == pytest.approx((1 + 0.5 + 0) / 3)
    assert s.mrr == pytest.approx((1 + 0.5) / 3)


def test_search_quality_does_not_regress():
    outcomes, scores = run()

    same_words = [o for o in outcomes if not o.question.paraphrase]
    assert all(o.rank is not None for o in same_words), [
        o.question.question for o in same_words if o.rank is None
    ]
    assert scores.hit_at_k >= 0.85
    assert scores.mrr >= 0.75


def test_main_writes_the_report(tmp_path, capsys):
    out = tmp_path / "report.md"

    assert main(["--out", str(out)]) == 0

    report = out.read_text(encoding="utf-8")
    assert report.startswith("# Memory retrieval eval")
    assert "| Hit rate @5 |" in report
    assert report in capsys.readouterr().out


def test_hybrid_needs_a_key(monkeypatch, capsys):
    from app.config import get_settings

    monkeypatch.setenv("VOYAGE_API_KEY", "")
    get_settings.cache_clear()
    try:
        assert main(["--hybrid"]) == 2
    finally:
        get_settings.cache_clear()
    assert "VOYAGE_API_KEY" in capsys.readouterr().err
