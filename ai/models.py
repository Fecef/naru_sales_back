from django.db import models

from accounts.models import Store
from ingestion.models import Customer, DatasetVersion, Product


class AIUsage(models.Model):
    """Per-store daily counters backing the LLM quota service."""

    store = models.ForeignKey(Store, on_delete=models.CASCADE)
    feature = models.CharField(max_length=40)
    date = models.DateField()
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["store", "feature", "date"], name="unique_usage_per_day"
            )
        ]


class CampaignCopy(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE)
    segment = models.CharField(max_length=30)
    tone = models.CharField(max_length=120, blank=True, default="")
    offer = models.CharField(max_length=255, blank=True, default="")
    variants = models.JSONField(default=list)  # ["message text", ...]
    created_at = models.DateTimeField(auto_now_add=True)


class Recommendation(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE)
    dataset_version = models.ForeignKey(
        DatasetVersion, on_delete=models.CASCADE, related_name="recommendations"
    )
    customer = models.ForeignKey(
        Customer, on_delete=models.CASCADE, related_name="recommendations"
    )
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    rank = models.PositiveSmallIntegerField()
    score = models.FloatField()
    # Deterministic stats grounding the LLM explanation.
    support_stats = models.JSONField(default=dict)

    class Meta:
        indexes = [models.Index(fields=["dataset_version", "customer", "rank"])]


class ExplanationCache(models.Model):
    """LLM explanations cached per (store, segment, product)."""

    store = models.ForeignKey(Store, on_delete=models.CASCADE)
    segment = models.CharField(max_length=30)
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["store", "segment", "product"], name="unique_explanation"
            )
        ]


class Anomaly(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE)
    subject_type = models.CharField(max_length=10)  # "category" | "sku"
    subject = models.CharField(max_length=120)
    period_start = models.DateField()
    period_end = models.DateField()
    metric = models.CharField(max_length=20, default="revenue")
    observed = models.FloatField()
    baseline = models.FloatField()
    z_score = models.FloatField()
    direction = models.CharField(max_length=4)  # "up" | "down"
    summary = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["store", "subject_type", "subject", "period_start"],
                name="unique_anomaly_period",
            )
        ]


class ChurnPrediction(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE)
    dataset_version = models.ForeignKey(
        DatasetVersion, on_delete=models.CASCADE, related_name="churn_predictions"
    )
    customer = models.OneToOneField(
        Customer, on_delete=models.CASCADE, related_name="churn_prediction"
    )
    probability = models.FloatField()
    method = models.CharField(max_length=10, default="model")  # "model" | "rules"
