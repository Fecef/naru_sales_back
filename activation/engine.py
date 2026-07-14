"""Activation engine: lifecycle triggers, next-best-action, discount targeting.

Trigger evaluation is designed for a daily schedule: window keys derive from
the purchase that opened the window, so re-running any number of times
creates each event exactly once.
"""

import numpy as np
from django.db.models import Max

from accounts.models import Store
from ingestion.models import Customer, DatasetVersion, OrderItem
from insights.models import (
    BasketRule,
    ChurnLevel,
    ChurnRisk,
    CustomerLTV,
    CycleStatus,
    RepurchaseCycle,
)

from .models import ActionEvent, TriggerType

# The repurchase window opens at 80% of the SKU's median cycle and closes
# at 130% (after that the customer is churn territory, not reminder territory).
WINDOW_OPEN = 0.8
WINDOW_CLOSE = 1.3

DEFAULT_LTV_PERCENTILE = 75


def evaluate_triggers(store: Store) -> int:
    """Creates ActionEvents for repurchase windows and churn crossings.
    Returns the number of newly created events."""
    version = DatasetVersion.active_for(store)
    if version is None:
        return 0
    reference = version.orders.aggregate(m=Max("date"))["m"]
    if reference is None:
        return 0

    created = 0

    # --- Repurchase window entry -----------------------------------------
    cycles = {
        c.product_id: c.median_days
        for c in RepurchaseCycle.objects.filter(
            dataset_version=version, status=CycleStatus.OK
        )
    }
    if cycles:
        last_purchases = (
            OrderItem.objects.filter(
                order__dataset_version=version, product_id__in=cycles
            )
            .values("order__customer_id", "product_id")
            .annotate(last=Max("order__date"))
        )
        for row in last_purchases:
            median = cycles[row["product_id"]]
            days_since = (reference - row["last"]).total_seconds() / 86400
            if WINDOW_OPEN * median <= days_since <= WINDOW_CLOSE * median:
                _, was_created = ActionEvent.objects.get_or_create(
                    store=store,
                    customer_id=row["order__customer_id"],
                    trigger=TriggerType.REPURCHASE_WINDOW,
                    product_id=row["product_id"],
                    window_key=row["last"].date().isoformat(),
                    defaults={
                        "payload": {
                            "median_cycle_days": median,
                            "days_since_purchase": round(days_since, 1),
                        }
                    },
                )
                created += int(was_created)

    # --- Churn threshold crossing -----------------------------------------
    for risk in ChurnRisk.objects.filter(
        dataset_version=version, level__in=[ChurnLevel.AT_RISK, ChurnLevel.CHURNED]
    ).select_related("customer"):
        last = risk.customer.last_purchase_at
        _, was_created = ActionEvent.objects.get_or_create(
            store=store,
            customer=risk.customer,
            trigger=TriggerType.CHURN_THRESHOLD,
            product=None,
            window_key=f"{last.date().isoformat()}:{risk.level}" if last else risk.level,
            defaults={
                "payload": {
                    "level": risk.level,
                    "days_since_last": risk.days_since_last,
                    "expected_interval_days": risk.expected_interval_days,
                }
            },
        )
        created += int(was_created)
    return created


def _ltv_map(version: DatasetVersion) -> dict[int, float]:
    return {
        row["customer_id"]: float(row["ltv"])
        for row in CustomerLTV.objects.filter(dataset_version=version).values(
            "customer_id", "ltv"
        )
    }


def _ltv_threshold(ltv_map: dict[int, float], percentile: float) -> float:
    if not ltv_map:
        return 0.0
    return float(np.percentile(list(ltv_map.values()), percentile))


_LEVEL_WEIGHT = {ChurnLevel.AT_RISK: 1.0, ChurnLevel.CHURNED: 0.6, ChurnLevel.ACTIVE: 0.0}


def next_best_actions(store: Store, limit: int = 100) -> list[dict]:
    """Prioritized store-wide action list. Impact = churn-risk weight x LTV;
    customers in a repurchase window get a reminder action even when active."""
    version = DatasetVersion.active_for(store)
    if version is None:
        return []
    ltv_map = _ltv_map(version)
    high_ltv_threshold = _ltv_threshold(ltv_map, DEFAULT_LTV_PERCENTILE)

    risks = ChurnRisk.objects.filter(dataset_version=version).select_related("customer")
    window_events = {
        e.customer_id: e
        for e in ActionEvent.objects.filter(
            store=store, trigger=TriggerType.REPURCHASE_WINDOW
        ).select_related("product")
    }
    basket_map: dict[str, list[str]] = {}
    for rule in BasketRule.objects.filter(dataset_version=version).order_by("-lift")[:50]:
        for antecedent in rule.antecedents:
            basket_map.setdefault(antecedent, rule.consequents)

    owned_skus: dict[int, set[str]] = {}
    for row in (
        OrderItem.objects.filter(order__dataset_version=version)
        .values("order__customer_id", "product__sku")
        .distinct()
    ):
        owned_skus.setdefault(row["order__customer_id"], set()).add(row["product__sku"])

    actions = []
    for risk in risks:
        ltv = ltv_map.get(risk.customer_id, 0.0)
        weight = _LEVEL_WEIGHT.get(risk.level, 0.0)
        window_event = window_events.get(risk.customer_id)
        signals = {
            "churn_level": risk.level,
            "days_since_last": risk.days_since_last,
            "expected_interval_days": risk.expected_interval_days,
            "ltv": round(ltv, 2),
        }

        if risk.level == ChurnLevel.AT_RISK and ltv >= high_ltv_threshold:
            action, impact = "retention_discount", 1.2 * ltv
            signals["high_ltv"] = True
        elif window_event is not None:
            action, impact = "repurchase_reminder", max(weight, 0.5) * ltv
            signals["repurchase_sku"] = window_event.product.sku if window_event.product else None
            signals["window"] = window_event.payload
        elif weight > 0:
            action, impact = "winback_message", weight * ltv
        else:
            cross = None
            for sku in owned_skus.get(risk.customer_id, set()):
                if sku in basket_map:
                    cross = basket_map[sku]
                    break
            if cross is None:
                continue
            action, impact = "cross_sell_offer", 0.3 * ltv
            signals["suggested_skus"] = cross

        actions.append(
            {
                "customer_id": risk.customer_id,
                "customer_name": risk.customer.name,
                "action": action,
                "impact": round(impact, 2),
                "signals": signals,
            }
        )
    actions.sort(key=lambda a: a["impact"], reverse=True)
    return actions[:limit]


def discount_targets(
    store: Store, percentile: float = DEFAULT_LTV_PERCENTILE, depth_percent: int = 10
) -> list[dict]:
    """Discounts ONLY for at-risk customers above the LTV percentile —
    never for active customers or low-LTV at-risk customers."""
    version = DatasetVersion.active_for(store)
    if version is None:
        return []
    ltv_map = _ltv_map(version)
    threshold = _ltv_threshold(ltv_map, percentile)
    targets = []
    for risk in ChurnRisk.objects.filter(
        dataset_version=version, level=ChurnLevel.AT_RISK
    ).select_related("customer"):
        ltv = ltv_map.get(risk.customer_id, 0.0)
        if ltv < threshold:
            continue
        targets.append(
            {
                "customer_id": risk.customer_id,
                "customer_name": risk.customer.name,
                "ltv": round(ltv, 2),
                "days_since_last": risk.days_since_last,
                "discount_percent": depth_percent,
            }
        )
    targets.sort(key=lambda t: t["ltv"], reverse=True)
    return targets
