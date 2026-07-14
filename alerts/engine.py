"""Alert rule evaluation over the active dataset version.

Metrics are recomputed from canonical/derived tables at evaluation time so
alerts always reflect the currently active version. Rules whose metric cannot
be computed (no data yet) are skipped silently.
"""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import Store
from ai.models import Anomaly
from ingestion.models import Customer, DatasetVersion
from insights.models import ChurnLevel, ChurnRisk

from .models import AlertMetric, AlertRule, Comparator, TriggeredAlert

ANOMALY_LOOKBACK_DAYS = 7

METRIC_LABELS = {
    AlertMetric.REPURCHASE_RATE: "Taxa de recompra",
    AlertMetric.AT_RISK_COUNT: "Clientes em risco",
    AlertMetric.ANOMALY_COUNT: "Anomalias detectadas",
}


def metric_value(store: Store, rule: AlertRule) -> float | None:
    version = DatasetVersion.active_for(store)
    if rule.metric == AlertMetric.REPURCHASE_RATE:
        if version is None:
            return None
        customers = Customer.objects.filter(dataset_version=version)
        total = customers.count()
        if not total:
            return None
        repeat = customers.filter(orders_count__gt=1).count()
        return round(repeat / total * 100, 2)
    if rule.metric == AlertMetric.AT_RISK_COUNT:
        if version is None:
            return None
        return float(
            ChurnRisk.objects.filter(
                dataset_version=version, level=ChurnLevel.AT_RISK
            ).count()
        )
    if rule.metric == AlertMetric.ANOMALY_COUNT:
        since = timezone.now() - timedelta(days=ANOMALY_LOOKBACK_DAYS)
        anomalies = Anomaly.objects.filter(store=store, created_at__gte=since)
        if rule.subject:
            anomalies = anomalies.filter(subject__icontains=rule.subject)
        return float(anomalies.count())
    return None


def _condition_met(rule: AlertRule, value: float) -> bool:
    if rule.comparator == Comparator.BELOW:
        return value < rule.threshold
    return value > rule.threshold


def _message(rule: AlertRule, value: float) -> str:
    label = METRIC_LABELS.get(rule.metric, rule.metric)
    if rule.subject:
        label = f"{label} ({rule.subject})"
    direction = "abaixo de" if rule.comparator == Comparator.BELOW else "acima de"
    unit = "%" if rule.metric == AlertMetric.REPURCHASE_RATE else ""
    return f"{label}: {value:g}{unit} — {direction} {rule.threshold:g}{unit}"


def evaluate_alerts(store: Store) -> int:
    """Evaluate all active rules; returns how many new alerts fired."""
    today = timezone.now().date()
    created = 0
    for rule in AlertRule.objects.filter(store=store, active=True):
        value = metric_value(store, rule)
        if value is None or not _condition_met(rule, value):
            continue
        try:
            with transaction.atomic():
                TriggeredAlert.objects.create(
                    store=store,
                    rule=rule,
                    window_key=today,
                    observed=value,
                    threshold=rule.threshold,
                    message=_message(rule, value),
                )
            created += 1
        except IntegrityError:
            pass  # already fired today
    return created
