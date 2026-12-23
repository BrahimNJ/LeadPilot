"""Turn French or English CRM text into search terms."""

import re
import unicodedata

# Words too common to tell two notes apart, in the two languages the CRM is written in.
_STOPWORDS_TEXT = """
    a an and are as at be been but by can could did do does for from had has have he her
    his how i if in into is it its me my no not of on or our she so than that the their
    them then there these they this to too us was we were what when where which who why
    will with would you your about after all also any just more most other some such only
    au aux avec ce ces cet cette dans de des du elle elles en est et etre eu il ils je la
    le les leur leurs lui ma mais me mes moi mon ne nos notre nous on ou par pas pour qu
    que qui sa se ses son sur ta te tes toi ton tu un une vos votre vous y ete a sont
"""
STOPWORDS = frozenset(_STOPWORDS_TEXT.split())
_WORD = re.compile(r"[a-z0-9]+")


def fold(text: str) -> str:
    """Lowercase without accents, so "sécurité" and "securite" are the same word."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _stem(word: str) -> str:
    # Plurals only: "deals" and "deal", "prix" stays "prix". Anything more aggressive mangles
    # product names and French words alike.
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def terms(text: str) -> list[str]:
    """The search terms of `text`, in order, repeats kept (they count in the ranking)."""
    return [_stem(w) for w in _WORD.findall(fold(text)) if w not in STOPWORDS and len(w) > 1]
