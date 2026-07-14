"""Rule-based churn risk.

Expected repurchase interval fallback chain per customer:
personal mean cycle -> median cycle of purchased SKUs -> store-wide median
-> 30-day default (store has no repeat purchases at all).
Levels are multiples of the expected interval (settings.CHURN_*_MULTIPLIER).
"""

import statistics

from django.conf import settings

from ..models import ChurnBasis, ChurnLevel, ChurnRisk
from .frames import Frames
from .cycles import sku_intervals

DEFAULT_INTERVAL_DAYS = 30.0


def compute(frames: Frames) -> list[ChurnRisk]:
    orders = frames.orders
    customers = frames.customers
    if customers.empty:
        return []

    # Personal cycles: mean gap between a customer's consecutive orders.
    ordered = orders.sort_values(["customer_id", "date"])
    gaps = ordered.groupby("customer_id")["date"].diff().dropna()
    personal: dict[int, list[float]] = {}
    all_gaps: list[float] = []
    for customer_id, delta in zip(ordered.loc[gaps.index, "customer_id"], gaps):
        days = delta.total_seconds() / 86400
        personal.setdefault(int(customer_id), []).append(days)
        all_gaps.append(days)
    personal_mean = {cid: statistics.fmean(v) for cid, v in personal.items()}
    store_median = statistics.median(all_gaps) if all_gaps else None

    # SKU medians for customers without personal history.
    intervals_by_product = sku_intervals(frames)
    sku_median = {
        pid: statistics.median(vals)
        for pid, vals in intervals_by_product.items()
        if vals
    }
    products_by_customer: dict[int, list[int]] = {}
    if not frames.items.empty:
        for row in frames.items[["customer_id", "product_id"]].drop_duplicates().itertuples():
            products_by_customer.setdefault(int(row.customer_id), []).append(
                int(row.product_id)
            )

    at_risk_mult = settings.CHURN_AT_RISK_MULTIPLIER
    churned_mult = settings.CHURN_CHURNED_MULTIPLIER
    rows = []
    for customer in customers.itertuples():
        cid = int(customer.customer_id)
        if cid in personal_mean:
            expected, basis = personal_mean[cid], ChurnBasis.PERSONAL
        else:
            medians = [
                sku_median[pid]
                for pid in products_by_customer.get(cid, [])
                if pid in sku_median
            ]
            if medians:
                expected, basis = statistics.median(medians), ChurnBasis.SKU
            elif store_median is not None:
                expected, basis = store_median, ChurnBasis.STORE
            else:
                expected, basis = DEFAULT_INTERVAL_DAYS, ChurnBasis.DEFAULT

        days_since = max((frames.reference_date - customer.last_purchase).days, 0)
        if days_since > churned_mult * expected:
            level = ChurnLevel.CHURNED
        elif days_since > at_risk_mult * expected:
            level = ChurnLevel.AT_RISK
        else:
            level = ChurnLevel.ACTIVE

        rows.append(
            ChurnRisk(
                store=frames.version.store,
                dataset_version=frames.version,
                customer_id=cid,
                level=level,
                days_since_last=days_since,
                expected_interval_days=round(expected, 1),
                basis=basis,
            )
        )
    return rows
