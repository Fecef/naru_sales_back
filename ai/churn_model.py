"""Predictive churn (premium): gradient boosting + survival statistics.

Training protocol (per store, per dataset version):
- Observation cutoff = reference date minus HOLDOUT_DAYS.
- Features computed from orders BEFORE the cutoff; label = customer made no
  purchase in the holdout window.
- Kaplan-Meier median inter-purchase survival time enters as a feature
  normalizer (days since last purchase / KM median).

Stores below CHURN_MODEL_MIN_CUSTOMERS repeat customers fall back to the
rule-based engine; the API reports which method produced each score.
"""

import numpy as np
import pandas as pd
from django.conf import settings

from ingestion.models import DatasetVersion, Order

from .models import ChurnPrediction

HOLDOUT_DAYS = 90


def _order_frame(version: DatasetVersion) -> pd.DataFrame:
    rows = pd.DataFrame.from_records(
        Order.objects.filter(dataset_version=version).values(
            "customer_id", "date", "total"
        )
    )
    if rows.empty:
        return rows
    rows["date"] = pd.to_datetime(rows["date"], utc=True)
    rows["total"] = rows["total"].astype(float)
    return rows


def _features(orders: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    subset = orders[orders["date"] <= cutoff]
    if subset.empty:
        return pd.DataFrame()
    grouped = subset.groupby("customer_id")
    features = pd.DataFrame(
        {
            "frequency": grouped.size(),
            "monetary": grouped["total"].sum(),
            "recency_days": (cutoff - grouped["date"].max()).dt.days,
            "tenure_days": (cutoff - grouped["date"].min()).dt.days,
        }
    )
    gaps = subset.sort_values(["customer_id", "date"]).groupby("customer_id")["date"].diff()
    mean_gap = gaps.dt.days.groupby(subset["customer_id"]).mean()
    features["mean_gap_days"] = mean_gap.reindex(features.index)
    features["mean_gap_days"] = features["mean_gap_days"].fillna(
        features["mean_gap_days"].median() or 30.0
    )
    features["overdue_ratio"] = features["recency_days"] / features["mean_gap_days"].clip(
        lower=1.0
    )
    return features


def _km_median_gap(orders: pd.DataFrame) -> float | None:
    """Kaplan-Meier median of inter-purchase gaps (all observed = events)."""
    gaps = (
        orders.sort_values(["customer_id", "date"])
        .groupby("customer_id")["date"]
        .diff()
        .dt.days.dropna()
    )
    if len(gaps) < 10:
        return None
    from lifelines import KaplanMeierFitter

    fitter = KaplanMeierFitter()
    fitter.fit(gaps, event_observed=np.ones(len(gaps)))
    median = fitter.median_survival_time_
    return float(median) if np.isfinite(median) else None


def train_and_score(version: DatasetVersion) -> str:
    """Returns the method used: 'model' or 'rules' (fallback, no rows written)."""
    orders = _order_frame(version)
    ChurnPrediction.objects.filter(dataset_version=version).delete()
    if orders.empty:
        return "rules"

    repeat_customers = (orders.groupby("customer_id").size() > 1).sum()
    if repeat_customers < settings.CHURN_MODEL_MIN_CUSTOMERS:
        return "rules"

    reference = orders["date"].max()
    cutoff = reference - pd.Timedelta(days=HOLDOUT_DAYS)
    features = _features(orders, cutoff)
    if len(features) < settings.CHURN_MODEL_MIN_CUSTOMERS:
        return "rules"

    active_after = set(orders.loc[orders["date"] > cutoff, "customer_id"])
    labels = (~features.index.isin(active_after)).astype(int)
    if labels.sum() == 0 or labels.sum() == len(labels):
        return "rules"  # degenerate labels: nothing to learn

    km_median = _km_median_gap(orders[orders["date"] <= cutoff])
    if km_median:
        features["km_overdue"] = features["recency_days"] / km_median

    from sklearn.ensemble import GradientBoostingClassifier

    model = GradientBoostingClassifier(random_state=42)
    model.fit(features, labels)

    # Score every current customer with features as of the reference date.
    current = _features(orders, reference)
    if km_median:
        current["km_overdue"] = current["recency_days"] / km_median
    current = current[features.columns]
    probabilities = model.predict_proba(current)[:, 1]

    ChurnPrediction.objects.bulk_create(
        [
            ChurnPrediction(
                store=version.store,
                dataset_version=version,
                customer_id=int(customer_id),
                probability=round(float(p), 4),
                method="model",
            )
            for customer_id, p in zip(current.index, probabilities)
        ],
        batch_size=2000,
    )
    return "model"
