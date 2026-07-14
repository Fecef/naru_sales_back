"""Monthly acquisition cohorts with retention per month offset (DuckDB)."""

import duckdb

from ..models import CohortCell
from .frames import Frames


def compute(frames: Frames) -> list[CohortCell]:
    orders = frames.orders
    if orders.empty:
        return []
    result = duckdb.query(
        """
        WITH firsts AS (
            SELECT customer_id, date_trunc('month', MIN(date)) AS cohort_month
            FROM orders
            GROUP BY customer_id
        ),
        activity AS (
            SELECT DISTINCT
                o.customer_id,
                f.cohort_month,
                (date_diff('month', f.cohort_month, date_trunc('month', o.date))) AS month_offset
            FROM orders o
            JOIN firsts f USING (customer_id)
        ),
        sizes AS (
            SELECT cohort_month, COUNT(*) AS cohort_size FROM firsts GROUP BY cohort_month
        )
        SELECT
            a.cohort_month,
            a.month_offset,
            s.cohort_size,
            COUNT(DISTINCT a.customer_id) AS retained
        FROM activity a
        JOIN sizes s USING (cohort_month)
        GROUP BY a.cohort_month, a.month_offset, s.cohort_size
        ORDER BY a.cohort_month, a.month_offset
        """
    ).to_df()

    return [
        CohortCell(
            store=frames.version.store,
            dataset_version=frames.version,
            cohort_month=row.cohort_month.date(),
            month_offset=int(row.month_offset),
            cohort_size=int(row.cohort_size),
            retained=int(row.retained),
            retention=round(float(row.retained) / float(row.cohort_size), 4),
        )
        for row in result.itertuples()
    ]
