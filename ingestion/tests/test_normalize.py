import pytest

from ingestion.normalize import normalize_cpf, normalize_email, normalize_phone
from ingestion.parsing import parse_date, parse_money


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("529.982.247-25", "52998224725"),  # valid, formatted
        ("52998224725", "52998224725"),  # valid, digits only
        ("111.444.777-35", "11144477735"),  # valid
        ("123.456.789-00", None),  # bad check digits
        ("11111111111", None),  # repeated digits
        ("1234567890", None),  # wrong length
        ("", None),
        (None, None),
    ],
)
def test_normalize_cpf(raw, expected):
    assert normalize_cpf(raw) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("  Ana@Example.COM ", "ana@example.com"),
        ("not-an-email", None),
        ("a@b", None),
        (None, None),
    ],
)
def test_normalize_email(raw, expected):
    assert normalize_email(raw) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("(11) 98888-7777", "+5511988887777"),  # BR mobile with DDD
        ("11988887777", "+5511988887777"),
        ("+55 11 98888-7777", "+5511988887777"),
        ("5511988887777", "+5511988887777"),  # country code without +
        ("123", None),
        ("", None),
        (None, None),
    ],
)
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("R$ 1.234,56", "1234.56"),
        ("1.234,56", "1234.56"),
        ("1,234.56", "1234.56"),
        ("1234.56", "1234.56"),
        ("1234,56", "1234.56"),
        ("1,234", "1234"),
        ("abc", None),
        ("", None),
    ],
)
def test_parse_money(raw, expected):
    result = parse_money(raw)
    assert (str(result) if result is not None else None) == expected


def test_parse_date_br_dayfirst_and_iso():
    br = parse_date("05/02/2026 14:30")
    assert (br.year, br.month, br.day) == (2026, 2, 5)
    iso = parse_date("2026-02-05T14:30:00")
    assert (iso.year, iso.month, iso.day) == (2026, 2, 5)
    assert parse_date("not a date") is None
