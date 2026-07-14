"""Validator for LLM-generated SQL. Defense in depth, layer 2 of 3:

1. prompt is scoped to the analytics views;
2. THIS validator rejects anything but a single SELECT over those views;
3. execution uses a read-only role that can only SELECT the views, with a
   server-side store filter (current_setting) and statement timeout.
"""

import re

# The only relations the agent may reference (store-scoped Postgres views).
ALLOWED_TABLES = frozenset(
    {
        "analytics_rfm",
        "analytics_ltv",
        "analytics_churn",
        "analytics_cycles",
        "analytics_basket_rules",
        "analytics_cohorts",
        "analytics_product_sales",
    }
)

_DENIED_KEYWORDS = frozenset(
    {
        "insert", "update", "delete", "drop", "alter", "create", "grant",
        "revoke", "truncate", "copy", "execute", "call", "do", "set", "into",
        "merge", "vacuum", "analyze", "listen", "notify", "prepare",
        "deallocate", "lock", "cluster", "reindex", "comment", "security",
    }
)

_DENIED_FUNCTIONS = re.compile(
    r"\b(pg_sleep|pg_read_file|pg_ls_dir|lo_import|lo_export|dblink|current_setting|set_config)\s*\(",
    re.IGNORECASE,
)

_IDENTIFIER = r"[a-zA-Z_][a-zA-Z0-9_.]*"
_FROM_JOIN = re.compile(rf"\b(?:from|join)\s+({_IDENTIFIER})", re.IGNORECASE)


class UnsafeSQL(Exception):
    pass


def validate_sql(sql: str) -> str:
    """Returns the cleaned SQL or raises UnsafeSQL."""
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise UnsafeSQL("Empty query.")
    if "--" in cleaned or "/*" in cleaned or "*/" in cleaned:
        raise UnsafeSQL("Comments are not allowed.")
    if ";" in cleaned:
        raise UnsafeSQL("Only a single statement is allowed.")

    first_word = cleaned.split(None, 1)[0].lower()
    if first_word not in ("select", "with"):
        raise UnsafeSQL("Only SELECT queries are allowed.")

    words = set(re.findall(r"[a-zA-Z_]+", cleaned.lower()))
    denied = words & _DENIED_KEYWORDS
    if denied:
        raise UnsafeSQL(f"Disallowed keyword(s): {sorted(denied)}")
    if _DENIED_FUNCTIONS.search(cleaned):
        raise UnsafeSQL("Disallowed function call.")

    # CTE names may be referenced in FROM; collect them as allowed aliases.
    cte_names = {
        m.group(1).lower()
        for m in re.finditer(rf"\b({_IDENTIFIER})\s+as\s*\(", cleaned, re.IGNORECASE)
    }
    for match in _FROM_JOIN.finditer(cleaned):
        table = match.group(1).lower()
        if "." in table:
            raise UnsafeSQL(f"Schema-qualified names are not allowed: {table}")
        if table not in ALLOWED_TABLES and table not in cte_names:
            raise UnsafeSQL(f"Table not allowed: {table}")
    if not _FROM_JOIN.search(cleaned):
        raise UnsafeSQL("Query must read from an analytics view.")
    return cleaned


def wrap_with_limit(sql: str, row_limit: int) -> str:
    return f"SELECT * FROM ({sql}) AS naru_result LIMIT {int(row_limit)}"
