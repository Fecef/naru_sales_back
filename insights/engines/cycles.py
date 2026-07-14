"""Repurchase cycle per SKU: median days between a customer's consecutive
purchases of the same SKU, across all customers with repeats."""

from django.conf import settings

from ..models import CycleStatus, RepurchaseCycle
from .frames import Frames


def sku_intervals(frames: Frames) -> dict[int, list[float]]:
    """product_id -> list of inter-purchase intervals in days."""
    items = frames.items
    if items.empty:
        return {}
    # One purchase event per (customer, product, order date).
    events = items[["customer_id", "product_id", "date"]].drop_duplicates()
    events = events.sort_values(["customer_id", "product_id", "date"])
    diffs = events.groupby(["customer_id", "product_id"])["date"].diff().dropna()
    intervals: dict[int, list[float]] = {}
    for (_, product_id), delta in zip(
        events.loc[diffs.index, ["customer_id", "product_id"]].itertuples(
            index=False, name=None
        ),
        diffs,
    ):
        intervals.setdefault(int(product_id), []).append(delta.total_seconds() / 86400)
    return intervals


def compute(frames: Frames) -> list[RepurchaseCycle]:
    import statistics

    items = frames.items
    if items.empty:
        return []
    intervals = sku_intervals(frames)
    minimum = settings.REPURCHASE_MIN_INTERVALS
    rows = []
    for product_id in items["product_id"].unique():
        product_intervals = intervals.get(int(product_id), [])
        sufficient = len(product_intervals) >= minimum
        rows.append(
            RepurchaseCycle(
                store=frames.version.store,
                dataset_version=frames.version,
                product_id=int(product_id),
                median_days=(
                    round(statistics.median(product_intervals), 1) if sufficient else None
                ),
                intervals_count=len(product_intervals),
                status=CycleStatus.OK if sufficient else CycleStatus.INSUFFICIENT,
            )
        )
    return rows
