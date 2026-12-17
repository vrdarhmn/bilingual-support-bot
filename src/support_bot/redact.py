"""Strip details a support chat should never keep: card numbers, CNICs and one-time codes.

Customers sometimes paste these unasked. They are removed before the text is stored
or sent to the model, and the bot is told something was removed so it can explain why.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Pakistani CNIC: 12345-1234567-1, or 13 digits in a row.
_CNIC = re.compile(r"(?<!\d)\d{5}[-\s]?\d{7}[-\s]?\d(?!\d)")
# 13 to 19 digits, optionally grouped by spaces or dashes. Checked with Luhn.
_CARD = re.compile(r"(?<!\d)(?:\d[ \-]?){12,18}\d(?!\d)")
# "OTP 482913", "code: 4829", "pin 1234", "my otp is 482913", "code hai 4829"
_OTP = re.compile(
    r"\b(otp|code|pin|کوڈ|پن)\s*(?:(?:is|hai|ہے)\s*)?[:#\-]?\s*(\d{4,8})\b", re.IGNORECASE
)
# "order code 10421" is an order number, not a secret.
_ORDER_BEFORE = re.compile(r"(order|آرڈر)\W*$", re.IGNORECASE)


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


@dataclass(frozen=True)
class Redaction:
    text: str
    kinds: tuple[str, ...]


def redact(text: str) -> Redaction:
    kinds: list[str] = []

    def card(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and luhn_ok(digits):
            kinds.append("card number")
            return "[card number removed]"
        return m.group(0)

    def cnic(m: re.Match[str]) -> str:
        kinds.append("CNIC")
        return "[CNIC removed]"

    def otp(m: re.Match[str]) -> str:
        if _ORDER_BEFORE.search(m.string[max(0, m.start() - 12) : m.start()]):
            return m.group(0)
        kinds.append("one-time code")
        return f"{m.group(1)} [removed]"

    text = _CARD.sub(card, text)
    text = _CNIC.sub(cnic, text)
    text = _OTP.sub(otp, text)
    return Redaction(text, tuple(dict.fromkeys(kinds)))
