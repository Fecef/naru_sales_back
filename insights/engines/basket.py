"""Market basket analysis: FP-Growth association rules for cross-sell.

Rules below the configured support/confidence/lift thresholds are not
stored; an empty rule set is the API's explicit "not enough data" state.
"""

from django.conf import settings
from mlxtend.frequent_patterns import association_rules, fpgrowth
from mlxtend.preprocessing import TransactionEncoder

import pandas as pd

from ..models import BasketRule
from .frames import Frames


def compute(frames: Frames) -> list[BasketRule]:
    items = frames.items
    if items.empty:
        return []
    transactions = (
        items.groupby("order_id")["sku"].apply(lambda s: sorted(set(s))).tolist()
    )
    # Single-item orders stay in the support base; rules just can't come
    # from them. Without any multi-item order there is nothing to mine.
    if not any(len(t) >= 2 for t in transactions):
        return []

    encoder = TransactionEncoder()
    matrix = pd.DataFrame(
        encoder.fit_transform(transactions), columns=encoder.columns_
    )
    frequent = fpgrowth(
        matrix, min_support=settings.BASKET_MIN_SUPPORT, use_colnames=True
    )
    if frequent.empty:
        return []
    rules = association_rules(
        frequent, metric="confidence", min_threshold=settings.BASKET_MIN_CONFIDENCE
    )
    rules = rules[rules["lift"] >= settings.BASKET_MIN_LIFT]

    return [
        BasketRule(
            store=frames.version.store,
            dataset_version=frames.version,
            antecedents=sorted(row.antecedents),
            consequents=sorted(row.consequents),
            support=round(float(row.support), 4),
            confidence=round(float(row.confidence), 4),
            lift=round(float(row.lift), 4),
        )
        for row in rules.itertuples()
    ]
