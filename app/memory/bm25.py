"""BM25, the ranking behind most search engines, over a small in-memory corpus.

A CRM team's notes and emails run to thousands, not millions: ranking them in Python on each
query is fast enough and works the same on SQLite and PostgreSQL, with nothing to install.
"""

import math
from collections import Counter
from collections.abc import Sequence

K1 = 1.2  # how quickly repeating a word stops adding to the score
B = 0.75  # how much a long document is penalised for being long


def rank(query: Sequence[str], documents: Sequence[Sequence[str]]) -> list[float]:
    """The BM25 score of each document for the query terms; 0 when no term matches."""
    if not documents:
        return []
    count = len(documents)
    average = sum(len(d) for d in documents) / count or 1.0
    frequency: Counter[str] = Counter()
    for document in documents:
        frequency.update(set(document))

    scores = []
    wanted = set(query)
    for document in documents:
        occurrences = Counter(t for t in document if t in wanted)
        score = 0.0
        for term in wanted:
            tf = occurrences[term]
            if not tf:
                continue
            df = frequency[term]
            idf = math.log(1 + (count - df + 0.5) / (df + 0.5))
            norm = tf + K1 * (1 - B + B * len(document) / average)
            score += idf * tf * (K1 + 1) / norm
        scores.append(score)
    return scores
