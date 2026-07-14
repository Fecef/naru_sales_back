"""Text-to-SQL agent over the store-scoped analytics views."""

import re

import psycopg
from django.conf import settings

from accounts.models import Store

from . import llm, quota
from .sql_guard import ALLOWED_TABLES, UnsafeSQL, validate_sql, wrap_with_limit

SCHEMA_DOC = """
Available views (PostgreSQL). Data is already scoped to the merchant's store.
- analytics_rfm(customer_id, customer_name, segment, recency, frequency, monetary)
  segments: champions, loyal, new, potential, at_risk, hibernating, cant_lose, lost
- analytics_ltv(customer_id, customer_name, ltv)
- analytics_churn(customer_id, customer_name, level, days_since_last, expected_interval_days)
  levels: active, at_risk, churned
- analytics_cycles(sku, product_name, median_days, intervals_count, status)
- analytics_basket_rules(antecedents, consequents, support, confidence, lift)
- analytics_cohorts(cohort_month, month_offset, cohort_size, retained, retention)
- analytics_product_sales(segment, sku, product_name, month, orders, units, revenue)
"""

PROMPT = """You translate merchant questions about their e-commerce data into a single
PostgreSQL SELECT query over these views:
{schema}

Rules:
- Output ONLY the SQL, no explanation, no markdown fences.
- One SELECT statement. Never modify data. Never reference other tables.
- Prefer aggregates; keep results under 50 rows.

Question (pt-BR or en): {question}
SQL:"""


class TextToSQLError(Exception):
    pass


def _extract_sql(raw: str) -> str:
    text = raw.strip()
    fence = re.search(r"```(?:sql)?\s*(.+?)```", text, re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    return text


def generate_sql(question: str) -> str:
    raw = llm.generate(
        PROMPT.format(schema=SCHEMA_DOC, question=question),
        model=settings.GENAI_MODEL_SQL,
    )
    return _extract_sql(raw)


def execute_scoped(store_id: int, sql: str) -> tuple[list[str], list[list]]:
    """Runs validated SQL through the read-only analytics role with the
    store filter set server-side. Never uses the app's own DB credentials."""
    if not settings.ANALYTICS_DB_USER:
        raise TextToSQLError(
            "Analytics role not configured (run manage.py setup_analytics_role)."
        )
    db = settings.DATABASES["default"]
    with psycopg.connect(
        host=db["HOST"],
        port=db["PORT"],
        dbname=db["NAME"],
        user=settings.ANALYTICS_DB_USER,
        password=settings.ANALYTICS_DB_PASSWORD,
    ) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                "SET statement_timeout = %s", [settings.TEXT_TO_SQL_TIMEOUT_MS]
            )
            # Server-side tenant filter: the views read this setting.
            cursor.execute("SELECT set_config('app.current_store', %s, false)", [str(store_id)])
            cursor.execute(wrap_with_limit(sql, settings.TEXT_TO_SQL_ROW_LIMIT))
            columns = [c.name for c in cursor.description]
            rows = [list(r) for r in cursor.fetchall()]
    return columns, rows


def ask(store: Store, question: str) -> dict:
    """Full flow: quota -> LLM -> validate -> scoped read-only execution."""
    quota.consume(store, "text_to_sql")
    sql = generate_sql(question)
    try:
        sql = validate_sql(sql)
    except UnsafeSQL as exc:
        raise TextToSQLError(f"Generated query was rejected: {exc}") from exc
    columns, rows = execute_scoped(store.pk, sql)
    return {"sql": sql, "columns": columns, "rows": rows, "tables": sorted(ALLOWED_TABLES)}
