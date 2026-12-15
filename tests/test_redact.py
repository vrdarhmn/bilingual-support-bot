from support_bot.redact import luhn_ok, redact


def test_card_numbers_are_removed() -> None:
    r = redact("card 4242 4242 4242 4242 please")
    assert "4242" not in r.text and r.kinds == ("card number",)


def test_numbers_that_fail_luhn_stay() -> None:
    assert not luhn_ok("4242424242424241")
    assert redact("ref 4242424242424241").kinds == ()


def test_cnic_and_codes_are_removed() -> None:
    r = redact("CNIC 42101-1234567-1 and OTP 482913")
    assert "42101" not in r.text and "482913" not in r.text
    assert set(r.kinds) == {"CNIC", "one-time code"}


def test_order_numbers_and_phone_digits_stay() -> None:
    assert redact("RB-10421, phone 0300-0000121, last 4 0121").kinds == ()
