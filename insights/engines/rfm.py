"""RFM segmentation: quintile scores + named segments."""

import numpy as np
import pandas as pd

from ..models import RFMScore
from .frames import Frames


def _quintile(series: pd.Series, ascending: bool) -> pd.Series:
    """Rank-based quintiles (1..5) robust to heavy value ties."""
    pct = series.rank(pct=True, ascending=ascending, method="average")
    return np.ceil(pct * 5).clip(1, 5).astype(int)


def segment_label(r: int, f: int) -> str:
    if r >= 4 and f >= 4:
        return "champions"
    if r >= 4 and f >= 2:
        return "loyal"
    if r >= 4:
        return "new"
    if r >= 3:
        return "potential"
    if r >= 2 and f >= 3:
        return "at_risk"
    if r >= 2:
        return "hibernating"
    if f >= 4:
        return "cant_lose"
    return "lost"


def compute(frames: Frames) -> list[RFMScore]:
    customers = frames.customers
    if customers.empty:
        return []
    df = customers.copy()
    df["recency_days"] = (frames.reference_date - df["last_purchase"]).dt.days
    df["r"] = _quintile(df["recency_days"], ascending=False)  # fewer days = better
    df["f"] = _quintile(df["orders_count"], ascending=True)
    df["m"] = _quintile(df["total_spent"], ascending=True)

    return [
        RFMScore(
            store=frames.version.store,
            dataset_version=frames.version,
            customer_id=int(row.customer_id),
            recency=int(row.r),
            frequency=int(row.f),
            monetary=int(row.m),
            segment=segment_label(int(row.r), int(row.f)),
        )
        for row in df.itertuples()
    ]
