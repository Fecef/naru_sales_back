"""Creates the store-scoped analytics views and the read-only role used by
the text-to-SQL agent.

The views filter by current_setting('app.current_store') and each store's
ACTIVE dataset version, so the agent role can only ever see one store's
derived data — regardless of what SQL it runs.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

VIEWS = {
    "analytics_rfm": """
        SELECT r.customer_id, c.name AS customer_name, r.segment,
               r.recency, r.frequency, r.monetary
        FROM insights_rfmscore r
        JOIN ingestion_customer c ON c.id = r.customer_id
        JOIN ingestion_datasetversion dv ON dv.id = r.dataset_version_id
        WHERE dv.is_active AND r.store_id = current_setting('app.current_store')::bigint
    """,
    "analytics_ltv": """
        SELECT l.customer_id, c.name AS customer_name, l.ltv
        FROM insights_customerltv l
        JOIN ingestion_customer c ON c.id = l.customer_id
        JOIN ingestion_datasetversion dv ON dv.id = l.dataset_version_id
        WHERE dv.is_active AND l.store_id = current_setting('app.current_store')::bigint
    """,
    "analytics_churn": """
        SELECT ch.customer_id, c.name AS customer_name, ch.level,
               ch.days_since_last, ch.expected_interval_days
        FROM insights_churnrisk ch
        JOIN ingestion_customer c ON c.id = ch.customer_id
        JOIN ingestion_datasetversion dv ON dv.id = ch.dataset_version_id
        WHERE dv.is_active AND ch.store_id = current_setting('app.current_store')::bigint
    """,
    "analytics_cycles": """
        SELECT p.sku, p.name AS product_name, rc.median_days,
               rc.intervals_count, rc.status
        FROM insights_repurchasecycle rc
        JOIN ingestion_product p ON p.id = rc.product_id
        JOIN ingestion_datasetversion dv ON dv.id = rc.dataset_version_id
        WHERE dv.is_active AND rc.store_id = current_setting('app.current_store')::bigint
    """,
    "analytics_basket_rules": """
        SELECT br.antecedents, br.consequents, br.support, br.confidence, br.lift
        FROM insights_basketrule br
        JOIN ingestion_datasetversion dv ON dv.id = br.dataset_version_id
        WHERE dv.is_active AND br.store_id = current_setting('app.current_store')::bigint
    """,
    "analytics_cohorts": """
        SELECT cc.cohort_month, cc.month_offset, cc.cohort_size, cc.retained, cc.retention
        FROM insights_cohortcell cc
        JOIN ingestion_datasetversion dv ON dv.id = cc.dataset_version_id
        WHERE dv.is_active AND cc.store_id = current_setting('app.current_store')::bigint
    """,
    "analytics_product_sales": """
        SELECT r.segment, p.sku, p.name AS product_name,
               date_trunc('month', o.date)::date AS month,
               COUNT(DISTINCT o.id) AS orders,
               SUM(oi.quantity) AS units,
               SUM(COALESCE(oi.total, 0)) AS revenue
        FROM ingestion_orderitem oi
        JOIN ingestion_order o ON o.id = oi.order_id
        JOIN ingestion_product p ON p.id = oi.product_id
        JOIN ingestion_datasetversion dv ON dv.id = o.dataset_version_id
        LEFT JOIN insights_rfmscore r
               ON r.customer_id = o.customer_id AND r.dataset_version_id = dv.id
        WHERE dv.is_active AND o.store_id = current_setting('app.current_store')::bigint
        GROUP BY r.segment, p.sku, p.name, date_trunc('month', o.date)
    """,
}


class Command(BaseCommand):
    help = "Create analytics views and the read-only text-to-SQL role."

    def handle(self, *args, **options):
        user = settings.ANALYTICS_DB_USER
        password = settings.ANALYTICS_DB_PASSWORD
        if not user or not password:
            raise CommandError("Set ANALYTICS_DB_USER and ANALYTICS_DB_PASSWORD.")

        with connection.cursor() as cursor:
            for name, body in VIEWS.items():
                cursor.execute(f"CREATE OR REPLACE VIEW {name} AS {body}")
            cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [user])
            if cursor.fetchone() is None:
                cursor.execute(
                    f"CREATE ROLE {user} LOGIN PASSWORD %s NOSUPERUSER "
                    "NOCREATEDB NOCREATEROLE",
                    [password],
                )
            db_name = connection.settings_dict["NAME"]
            cursor.execute(f'GRANT CONNECT ON DATABASE "{db_name}" TO {user}')
            cursor.execute(f"GRANT USAGE ON SCHEMA public TO {user}")
            # SELECT only on the views — never on the underlying tables.
            for name in VIEWS:
                cursor.execute(f"GRANT SELECT ON {name} TO {user}")
        self.stdout.write(self.style.SUCCESS("Analytics views and role ready."))
