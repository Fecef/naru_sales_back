from django.db import models

from accounts.models import Store


class AlertMetric(models.TextChoices):
    REPURCHASE_RATE = "repurchase_rate", "Repurchase rate (%)"
    AT_RISK_COUNT = "at_risk_count", "Customers at risk"
    ANOMALY_COUNT = "anomaly_count", "Anomalies detected"


class Comparator(models.TextChoices):
    BELOW = "below", "Below"
    ABOVE = "above", "Above"


class AlertRule(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="alert_rules")
    metric = models.CharField(max_length=20, choices=AlertMetric.choices)
    comparator = models.CharField(max_length=5, choices=Comparator.choices)
    threshold = models.FloatField()
    # Optional filter for anomaly rules: only anomalies whose subject
    # (category/SKU) contains this text count toward the rule.
    subject = models.CharField(max_length=120, blank=True, default="")
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.metric} {self.comparator} {self.threshold} ({self.store_id})"


class TriggeredAlert(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="triggered_alerts")
    rule = models.ForeignKey(AlertRule, on_delete=models.CASCADE, related_name="triggers")
    # One firing per rule per evaluation day keeps the daily schedule idempotent.
    window_key = models.DateField()
    observed = models.FloatField()
    threshold = models.FloatField()
    message = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["rule", "window_key"], name="unique_alert_per_window"
            )
        ]
        ordering = ["-created_at"]
