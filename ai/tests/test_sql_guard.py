import pytest

from ai.sql_guard import UnsafeSQL, validate_sql, wrap_with_limit


def test_valid_select_passes():
    sql = "SELECT segment, COUNT(*) FROM analytics_rfm GROUP BY segment"
    assert validate_sql(sql) == sql


def test_valid_cte_passes():
    sql = (
        "WITH vip AS (SELECT customer_id FROM analytics_rfm WHERE segment = 'champions') "
        "SELECT COUNT(*) FROM vip"
    )
    assert validate_sql(sql)


def test_trailing_semicolon_stripped():
    assert validate_sql("SELECT * FROM analytics_ltv;") == "SELECT * FROM analytics_ltv"


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM analytics_rfm",
        "DROP TABLE analytics_rfm",
        "INSERT INTO analytics_rfm VALUES (1)",
        "UPDATE analytics_rfm SET segment = 'x'",
        "SELECT * FROM analytics_rfm; DROP TABLE users",  # stacked statements
        "SELECT * FROM ingestion_customer",  # raw table, not a view
        "SELECT * FROM accounts_user",
        "SELECT * FROM pg_catalog.pg_tables",  # schema-qualified
        "SELECT * INTO backup FROM analytics_rfm",  # SELECT INTO
        "SELECT pg_sleep(60) FROM analytics_rfm",  # DoS function
        "SELECT set_config('app.current_store', '2', false) FROM analytics_rfm",
        "SELECT * FROM analytics_rfm -- comment",
        "SELECT 1",  # no FROM: not an analytics question
        "CREATE VIEW x AS SELECT 1",
        "GRANT ALL ON analytics_rfm TO public",
        "",
    ],
)
def test_unsafe_sql_rejected(sql):
    with pytest.raises(UnsafeSQL):
        validate_sql(sql)


def test_wrap_with_limit():
    wrapped = wrap_with_limit("SELECT * FROM analytics_ltv", 200)
    assert wrapped == "SELECT * FROM (SELECT * FROM analytics_ltv) AS naru_result LIMIT 200"
