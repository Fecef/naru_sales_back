from django.db import models

from accounts.models import Store
from ingestion.models import Customer, DatasetVersion, Product


class RFMScore(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE)
    dataset_version = models.ForeignKey(
        DatasetVersion, on_delete=models.CASCADE, related_name="rfm_scores"
    )
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="rfm_scores")
    recency = models.PositiveSmallIntegerField()  # 1-5
    frequency = models.PositiveSmallIntegerField()
    monetary = models.PositiveSmallIntegerField()
    segment = models.CharField(max_length=30, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["dataset_version", "segment"])]


class CohortCell(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE)
    dataset_version = models.ForeignKey(
        DatasetVersion, on_delete=models.CASCADE, related_name="cohort_cells"
    )
    cohort_month = models.DateField()  # first day of acquisition month
    month_offset = models.PositiveSmallIntegerField()
    cohort_size = models.PositiveIntegerField()
    retained = models.PositiveIntegerField()
    retention = models.FloatField()  # retained / cohort_size

    class Meta:
        indexes = [models.Index(fields=["dataset_version", "cohort_month"])]


class CycleStatus(models.TextChoices):
    OK = "ok", "OK"
    INSUFFICIENT = "insufficient_data", "Insufficient data"


class RepurchaseCycle(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE)
    dataset_version = models.ForeignKey(
        DatasetVersion, on_delete=models.CASCADE, related_name="repurchase_cycles"
    )
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="cycles")
    median_days = models.FloatField(null=True, blank=True)
    intervals_count = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=20, choices=CycleStatus.choices, default=CycleStatus.INSUFFICIENT
    )


class BasketRule(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE)
    dataset_version = models.ForeignKey(
        DatasetVersion, on_delete=models.CASCADE, related_name="basket_rules"
    )
    antecedents = models.JSONField()  # list of SKUs
    consequents = models.JSONField()
    support = models.FloatField()
    confidence = models.FloatField()
    lift = models.FloatField()

    class Meta:
        indexes = [models.Index(fields=["dataset_version", "-lift"])]


class CustomerLTV(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE)
    dataset_version = models.ForeignKey(
        DatasetVersion, on_delete=models.CASCADE, related_name="ltv_rows"
    )
    customer = models.OneToOneField(Customer, on_delete=models.CASCADE, related_name="ltv")
    ltv = models.DecimalField(max_digits=14, decimal_places=2)


class ChurnLevel(models.TextChoices):
    ACTIVE = "active", "Active"
    AT_RISK = "at_risk", "At risk"
    CHURNED = "churned", "Churned"


class ChurnBasis(models.TextChoices):
    PERSONAL = "personal", "Personal cycle"
    SKU = "sku", "SKU median cycle"
    STORE = "store", "Store median cycle"
    DEFAULT = "default", "Default window"


class ChurnRisk(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE)
    dataset_version = models.ForeignKey(
        DatasetVersion, on_delete=models.CASCADE, related_name="churn_risks"
    )
    customer = models.OneToOneField(Customer, on_delete=models.CASCADE, related_name="churn_risk")
    level = models.CharField(max_length=10, choices=ChurnLevel.choices, db_index=True)
    days_since_last = models.PositiveIntegerField()
    expected_interval_days = models.FloatField()
    basis = models.CharField(max_length=10, choices=ChurnBasis.choices)

    class Meta:
        indexes = [models.Index(fields=["dataset_version", "level"])]
