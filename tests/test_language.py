import pytest

from support_bot.language import choose_reply_language, detect


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("Where is my order?", "en"),
        ("Is my order shipped yet", "en"),
        ("mera order kab aayega?", "roman_ur"),
        ("mujhe kisi insaan se baat karni hai", "roman_ur"),
        ("میرا آرڈر کہاں ہے؟", "ur"),
        ("آرڈر RB-10421 ہے", "ur"),
    ],
)
def test_detect(text: str, lang: str) -> None:
    assert detect(text).lang == lang


def test_no_signal_has_zero_confidence() -> None:
    assert detect("RB-10421 0121").confidence == 0.0


@pytest.mark.parametrize(
    ("previous", "text", "expected"),
    [
        ("roman_ur", "ok", "roman_ur"),
        ("ur", "RB-10421", "ur"),
        ("roman_ur", "thanks", "roman_ur"),
        ("roman_ur", "Where is my parcel now?", "en"),
        ("en", "mera parcel kab aayega", "roman_ur"),
        ("roman_ur", "میرا پارسل", "ur"),
        (None, "ok", "en"),
    ],
)
def test_choose_reply_language(previous: str | None, text: str, expected: str) -> None:
    assert choose_reply_language(text, previous) == expected  # type: ignore[arg-type]
