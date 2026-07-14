"""Shared dataframe loading for the insight engines.

Engines operate on pandas frames (heavy groupbys go through DuckDB) and
return unsaved model rows; `run_all` persists them.
"""

from dataclasses import dataclass

import pandas as pd

from ingestion.models import Customer, DatasetVersion, Order, OrderItem


@dataclass
class Frames:
    version: DatasetVersion
    orders: pd.DataFrame  # order_id, customer_id, date, total
    items: pd.DataFrame  # order_id, customer_id, product_id, sku, category, date
    customers: pd.DataFrame  # customer_id, orders_count, total_spent, last_purchase
    reference_date: pd.Timestamp  # deterministic "now": max order date


def load_frames(version: DatasetVersion) -> Frames:
    orders = pd.DataFrame.from_records(
        Order.objects.filter(dataset_version=version).values(
            "id", "customer_id", "date", "total"
        )
    ).rename(columns={"id": "order_id"})
    items = pd.DataFrame.from_records(
        OrderItem.objects.filter(order__dataset_version=version).values(
            "order_id",
            "order__customer_id",
            "product_id",
            "product__sku",
            "product__category",
            "order__date",
        )
    ).rename(
        columns={
            "order__customer_id": "customer_id",
            "product__sku": "sku",
            "product__category": "category",
            "order__date": "date",
        }
    )
    customers = pd.DataFrame.from_records(
        Customer.objects.filter(dataset_version=version).values(
            "id", "orders_count", "total_spent", "last_purchase_at"
        )
    ).rename(columns={"id": "customer_id", "last_purchase_at": "last_purchase"})

    for frame, column in ((orders, "date"), (items, "date"), (customers, "last_purchase")):
        if not frame.empty:
            frame[column] = pd.to_datetime(frame[column], utc=True)
    if not orders.empty:
        orders["total"] = orders["total"].astype(float)
    if not customers.empty:
        customers["total_spent"] = customers["total_spent"].astype(float)

    reference = orders["date"].max() if not orders.empty else pd.Timestamp.utcnow()
    return Frames(
        version=version,
        orders=orders,
        items=items,
        customers=customers,
        reference_date=reference,
    )
