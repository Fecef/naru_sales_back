"""Identifier normalization for identity resolution.

Normalized forms are what gets stored and matched on:
- CPF: 11 digits, check-digit validated (invalid CPFs are rejected as keys)
- email: lowercased and trimmed
- phone: E.164, defaulting to Brazil (+55) when no country code is present
"""

import re

_NON_DIGITS = re.compile(r"\D")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_cpf(value) -> str | None:
    """Returns the 11-digit CPF if formatting and check digits are valid."""
    if value is None:
        return None
    digits = _NON_DIGITS.sub("", str(value))
    if len(digits) != 11 or digits == digits[0] * 11:
        return None
    for check_pos in (9, 10):
        total = sum(
            int(digits[i]) * ((check_pos + 1) - i) for i in range(check_pos)
        )
        expected = (total * 10) % 11
        if expected == 10:
            expected = 0
        if int(digits[check_pos]) != expected:
            return None
    return digits


def normalize_email(value) -> str | None:
    if value is None:
        return None
    email = str(value).strip().lower()
    if not _EMAIL_RE.match(email):
        return None
    return email


def normalize_phone(value, default_country_code: str = "55") -> str | None:
    """Best-effort E.164. Brazilian numbers (10-11 local digits) get +55."""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    digits = _NON_DIGITS.sub("", raw)
    if not digits:
        return None
    if raw.startswith("+"):
        national = digits
    elif digits.startswith("00"):
        national = digits[2:]
    elif len(digits) in (10, 11):  # DDD + number, no country code
        national = default_country_code + digits
    elif len(digits) in (12, 13) and digits.startswith(default_country_code):
        national = digits
    else:
        return None
    if not (11 <= len(national) <= 15):
        return None
    return f"+{national}"
