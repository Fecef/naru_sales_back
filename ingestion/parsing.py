"""File parsing and value coercion helpers for the ingestion pipeline."""

import datetime as dt
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

import chardet
import pandas as pd
from django.utils import timezone


def read_dataframe(path: str | Path) -> pd.DataFrame:
    """Reads CSV (detecting encoding and separator) or XLSX into strings."""
    path = Path(path)
    if path.suffix.lower() == ".xlsx":
        df = pd.read_excel(path, dtype=str)
    else:
        raw = path.read_bytes()
        detected = chardet.detect(raw[:100_000])
        encoding = detected.get("encoding") or "utf-8"
        df = pd.read_csv(
            path, dtype=str, encoding=encoding, sep=None, engine="python"
        )
    df.columns = [str(c).strip() for c in df.columns]
    return df.where(pd.notna(df), None)


_CURRENCY_STRIP = re.compile(r"[rR]\$|\s")


def parse_money(value) -> Decimal | None:
    """Handles BR (1.234,56) and US (1,234.56) formats plus plain numbers."""
    if value is None:
        return None
    text = _CURRENCY_STRIP.sub("", str(value).strip())
    if not text:
        return None
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):  # BR: dot thousands, comma decimal
            text = text.replace(".", "").replace(",", ".")
        else:  # US: comma thousands
            text = text.replace(",", "")
    elif "," in text:
        head, _, tail = text.rpartition(",")
        if len(tail) <= 2 and head:  # decimal comma
            text = head.replace(",", "") + "." + tail
        else:  # thousands comma
            text = text.replace(",", "")
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def parse_quantity(value) -> Decimal | None:
    money = parse_money(value)
    if money is None or money <= 0:
        return None
    return money


_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def parse_date(value) -> dt.datetime | None:
    """pt-BR exports are day-first; ISO dates are detected explicitly."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        parsed = value
    else:
        text = str(value).strip()
        if not text:
            return None
        dayfirst = not _ISO_RE.match(text)
        try:
            stamp = pd.to_datetime(text, dayfirst=dayfirst)
        except (ValueError, TypeError):
            return None
        if pd.isna(stamp):
            return None
        parsed = stamp.to_pydatetime()
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, dt.timezone.utc)
    return parsed
