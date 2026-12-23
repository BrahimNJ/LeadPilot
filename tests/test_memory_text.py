from app.memory.text import fold, terms


def test_accents_and_case_do_not_matter():
    assert fold("Sécurité ÉLEVÉE") == "securite elevee"
    assert terms("Sécurité") == terms("securite")


def test_common_words_are_dropped_in_both_languages():
    assert terms("The questionnaire de la sécurité est pour le CTO") == [
        "questionnaire",
        "securite",
        "cto",
    ]


def test_plurals_match_their_singular():
    assert terms("deals") == terms("deal") == ["deal"]
    assert terms("process") == ["process"]


def test_repeats_are_kept_for_the_ranking():
    assert terms("price, price and price") == ["price", "price", "price"]
