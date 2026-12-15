from support_bot.policies import PolicySearch, _stem, expand, parse_page


def test_parse_page_splits_sections() -> None:
    md = "# Title\n\n## First part\nAlpha beta.\n\n## Second\nGamma.\n"
    sections = parse_page("demo", md)
    assert [s.id for s in sections] == ["demo#first-part", "demo#second"]
    assert sections[0].page == "Title"
    assert sections[1].text == "Gamma."


def test_expand_adds_english_for_urdu_and_roman_urdu() -> None:
    assert "return" in expand("wapas karna hai")
    assert "refund" in expand("پیسے کب ملیں گے")


def test_stemmer_joins_word_forms() -> None:
    assert _stem("cancelling") == _stem("cancel") == _stem("cancelled")
    assert _stem("takes") == _stem("take")


def test_search_in_three_languages(policies: PolicySearch) -> None:
    for query in ("delivery charges", "delivery charges kitne hain", "ڈلیوری چارجز"):
        top = policies.search(query, k=1)
        assert top and top[0][0].id == "shipping#delivery-charges", query


def test_search_with_no_match_is_empty(policies: PolicySearch) -> None:
    assert policies.search("zzzz qqqq") == []
