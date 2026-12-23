"""Retrieval eval for the CRM memory: `python -m evals.memory [--out FILE]`.

Loads a small CRM into an in-memory database, asks each question of the memory search, and
measures how high the records that answer it come out. No model and no network: it runs in
seconds, and CI runs it on every push. With VOYAGE_API_KEY set, `--hybrid` measures the
hybrid search too (it calls the Voyage API).
"""

import argparse
import sys
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401  (registers the tables)
from app.db import Base, build_engine
from app.memory.embeddings import Embedder
from app.memory.search import search
from app.models import Activity, Company, Contact, Deal
from evals.dataset import DATASETS, DatasetError

K = 5


@dataclass(frozen=True)
class Question:
    question: str
    expected: tuple[str, ...]
    paraphrase: bool = False  # worded unlike the records that answer it


@dataclass(frozen=True)
class Outcome:
    question: Question
    rank: int | None  # position of the first expected record, from 1; None: not in the top K
    found: tuple[str, ...]  # expected records in the top K
    top: tuple[str, ...]  # labels of the top K


@dataclass(frozen=True)
class Scores:
    questions: int
    hit_at_1: float
    hit_at_k: float
    recall_at_k: float
    mrr: float


def load(
    name: str = "memory_retrieval", directory: Path = DATASETS
) -> tuple[list[Any], list[Question]]:
    raw = yaml.safe_load((directory / f"{name}.yaml").read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "customers" not in raw or "questions" not in raw:
        raise DatasetError(f"{name}: expected 'customers' and 'questions'")
    labels = {
        item["id"]
        for customer in raw["customers"]
        for item in customer.get("deals", []) + customer.get("activities", [])
    }
    questions = [
        Question(q["question"], tuple(q["expected"]), bool(q.get("paraphrase")))
        for q in raw["questions"]
    ]
    for q in questions:
        if unknown := set(q.expected) - labels:
            raise DatasetError(f"{name}: {q.question!r} expects unknown records {sorted(unknown)}")
    return raw["customers"], questions


def _slug(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return "".join(c for c in folded.lower() if c.isalnum())


def build(session: Session, customers: Sequence[dict[str, Any]]) -> dict[str, str]:
    """Insert the customers; return each record label's memory source ("activity:3")."""
    records: dict[str, Deal | Activity] = {}
    for customer in customers:
        company = Company(**customer["company"])
        person = customer["contact"]
        email = f"{_slug(person['first_name'])}@{_slug(company.name)}.example.com"
        contact = Contact(**person, email=email, company=company)
        session.add(contact)
        for deal in customer.get("deals", []):
            label, fields = deal["id"], {k: v for k, v in deal.items() if k != "id"}
            records[label] = Deal(**fields, contact=contact)
        for activity in customer.get("activities", []):
            label, fields = activity["id"], {k: v for k, v in activity.items() if k != "id"}
            records[label] = Activity(**fields, contact=contact)
    session.add_all(records.values())
    session.flush()
    return {
        label: f"{'deal' if isinstance(r, Deal) else 'activity'}:{r.id}"
        for label, r in records.items()
    }


def evaluate(
    session: Session,
    questions: Sequence[Question],
    sources: dict[str, str],
    embedder: Embedder | None = None,
    k: int = K,
) -> list[Outcome]:
    label_of = {source: label for label, source in sources.items()}
    outcomes = []
    for q in questions:
        top = tuple(
            label_of[h.source] for h in search(session, q.question, k, embedder=embedder).hits
        )
        ranks = [i for i, label in enumerate(top, start=1) if label in q.expected]
        found = tuple(label for label in top if label in q.expected)
        outcomes.append(Outcome(q, ranks[0] if ranks else None, found, top))
    return outcomes


def score(outcomes: Sequence[Outcome]) -> Scores:
    n = len(outcomes)
    if not n:
        return Scores(0, 0.0, 0.0, 0.0, 0.0)
    return Scores(
        questions=n,
        hit_at_1=sum(o.rank == 1 for o in outcomes) / n,
        hit_at_k=sum(o.rank is not None for o in outcomes) / n,
        recall_at_k=sum(len(o.found) / len(o.question.expected) for o in outcomes) / n,
        mrr=sum(1 / o.rank for o in outcomes if o.rank) / n,
    )


def run(embedder: Embedder | None = None) -> tuple[list[Outcome], Scores]:
    engine = build_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    customers, questions = load()
    with sessionmaker(bind=engine)() as session:
        outcomes = evaluate(session, questions, build(session, customers), embedder)
    engine.dispose()
    return outcomes, score(outcomes)


def render(outcomes: Sequence[Outcome], scores: Scores, method: str, today: date) -> str:
    lines = [
        f"# Memory retrieval eval: {today:%Y-%m-%d}",
        "",
        f"- Search: {method}; dataset `evals/datasets/memory_retrieval.yaml`,"
        f" {scores.questions} questions over 10 customers",
        f"- A question is a hit at k when a record that answers it is in the top {K}.",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Hit rate @1 | {scores.hit_at_1:.0%} |",
        f"| Hit rate @{K} | {scores.hit_at_k:.0%} |",
        f"| Recall @{K} | {scores.recall_at_k:.0%} |",
        f"| MRR | {scores.mrr:.2f} |",
        "",
        f"## Questions not answered in the top {K}",
        "",
    ]
    same = score([o for o in outcomes if not o.question.paraphrase])
    other = score([o for o in outcomes if o.question.paraphrase])
    lines[-3:-3] = [
        f"| Hit rate @{K}, questions in the records' words ({same.questions}) |"
        f" {same.hit_at_k:.0%} |",
        f"| Hit rate @{K}, questions in other words ({other.questions}) | {other.hit_at_k:.0%} |",
    ]
    misses = [o for o in outcomes if o.rank is None]
    lines += (
        ["| Question | Expected | Top results |", "| --- | --- | --- |"] if misses else ["None."]
    )
    lines += [
        f"| {o.question.question} | {', '.join(o.question.expected)} | {', '.join(o.top) or '-'} |"
        for o in misses
    ]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.memory", description=__doc__)
    parser.add_argument("--out", type=Path, help="write the report to this Markdown file")
    parser.add_argument("--hybrid", action="store_true", help="use embeddings (needs a key)")
    args = parser.parse_args(argv)

    embedder = None
    if args.hybrid:
        from app.config import get_settings
        from app.memory.embeddings import from_settings

        if (embedder := from_settings(get_settings())) is None:
            print("--hybrid needs VOYAGE_API_KEY", file=sys.stderr)
            return 2
    outcomes, scores = run(embedder)
    report = render(outcomes, scores, "hybrid" if embedder else "words (BM25)", date.today())
    if args.out:
        args.out.write_text(report, encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
