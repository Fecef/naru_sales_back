from django.db import models

from accounts.models import Store
from ingestion.models import Customer, Product


class TriggerType(models.TextChoices):
    REPURCHASE_WINDOW = "repurchase_window", "Repurchase window"
    CHURN_THRESHOLD = "churn_threshold", "Churn threshold crossed"


class ActionEvent(models.Model):
    """A trigger firing for a customer. `window_key` identifies the window
    instance (the purchase that opened it), so daily evaluation runs are
    idempotent: the same (customer, trigger, product, window) never refires."""

    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="action_events")
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE)
    trigger = models.CharField(max_length=30, choices=TriggerType.choices)
    product = models.ForeignKey(Product, on_delete=models.CASCADE, null=True, blank=True)
    window_key = models.CharField(max_length=64)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["store", "customer", "trigger", "product", "window_key"],
                name="unique_trigger_window",
            )
        ]
        indexes = [models.Index(fields=["store", "-created_at"])]


class Webhook(models.Model):
    store = models.OneToOneField(Store, on_delete=models.CASCADE, related_name="webhook")
    url = models.URLField()
    secret = models.CharField(max_length=64)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
