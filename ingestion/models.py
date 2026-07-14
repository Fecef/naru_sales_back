from django.conf import settings
from django.db import models

from accounts.models import Store


class UploadStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    PROCESSING = "processing", "Processing"
    NEEDS_MAPPING = "needs_mapping", "Needs mapping"
    FAILED = "failed", "Failed"
    COMPLETED = "completed", "Completed"


class UploadStage(models.TextChoices):
    PARSING = "parsing", "Parsing"
    MAPPING = "mapping", "Mapping"
    VALIDATION = "validation", "Validation"
    IDENTITY = "identity", "Identity resolution"
    AGGREGATION = "aggregation", "Aggregation"
    INSIGHTS = "insights", "Insights"
    DONE = "done", "Done"


def upload_path(instance, filename):
    return f"uploads/store_{instance.store_id}/{filename}"


class Upload(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="uploads")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    file = models.FileField(upload_to=upload_path)
    original_filename = models.CharField(max_length=255)
    status = models.CharField(
        max_length=20, choices=UploadStatus.choices, default=UploadStatus.PENDING
    )
    stage = models.CharField(
        max_length=20, choices=UploadStage.choices, default=UploadStage.PARSING
    )
    progress = models.PositiveSmallIntegerField(default=0)  # 0-100
    # canonical_field -> uploaded column name (confirmed by the merchant)
    column_mapping = models.JSONField(default=dict, blank=True)
    # canonical_field -> {"column": str, "confidence": float} (proposed)
    proposed_mapping = models.JSONField(default=dict, blank=True)
    unmapped_required = models.JSONField(default=list, blank=True)
    row_count = models.PositiveIntegerField(default=0)
    invalid_row_count = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    def set_state(self, *, status=None, stage=None, progress=None, error=None):
        fields = []
        if status is not None:
            self.status = status
            fields.append("status")
        if stage is not None:
            self.stage = stage
            fields.append("stage")
        if progress is not None:
            self.progress = progress
            fields.append("progress")
        if error is not None:
            self.error = error
            fields.append("error")
        self.save(update_fields=fields)


class StagedRow(models.Model):
    upload = models.ForeignKey(Upload, on_delete=models.CASCADE, related_name="rows")
    row_number = models.PositiveIntegerField()
    data = models.JSONField()  # raw column -> raw value, nothing discarded
    is_valid = models.BooleanField(default=True)
    errors = models.JSONField(default=list, blank=True)  # ["reason", ...]

    class Meta:
        indexes = [models.Index(fields=["upload", "is_valid"])]


class DatasetVersion(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="dataset_versions")
    upload = models.OneToOneField(
        Upload, on_delete=models.SET_NULL, null=True, blank=True, related_name="dataset_version"
    )
    is_active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    @classmethod
    def active_for(cls, store):
        return cls.objects.filter(store=store, is_active=True).first()

    def activate(self):
        """Atomic pointer swap: only one active version per store."""
        DatasetVersion.objects.filter(store=self.store, is_active=True).update(is_active=False)
        self.is_active = True
        self.save(update_fields=["is_active"])


class Customer(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="customers")
    dataset_version = models.ForeignKey(
        DatasetVersion, on_delete=models.CASCADE, related_name="customers"
    )
    name = models.CharField(max_length=255, blank=True, default="")
    cpf = models.CharField(max_length=11, blank=True, default="", db_index=True)
    email = models.EmailField(blank=True, default="", db_index=True)
    phone = models.CharField(max_length=20, blank=True, default="", db_index=True)
    first_purchase_at = models.DateTimeField(null=True, blank=True)
    last_purchase_at = models.DateTimeField(null=True, blank=True)
    orders_count = models.PositiveIntegerField(default=0)
    total_spent = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    # Identity-resolution audit trail: [{"matched_on": "cpf", "identifiers": {...}}, ...]
    merge_log = models.JSONField(default=list, blank=True)

    class Meta:
        indexes = [models.Index(fields=["dataset_version"])]


class Product(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="products")
    dataset_version = models.ForeignKey(
        DatasetVersion, on_delete=models.CASCADE, related_name="products"
    )
    sku = models.CharField(max_length=120, db_index=True)
    name = models.CharField(max_length=255, blank=True, default="")
    category = models.CharField(max_length=120, blank=True, default="")


class Order(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="orders")
    dataset_version = models.ForeignKey(
        DatasetVersion, on_delete=models.CASCADE, related_name="orders"
    )
    external_id = models.CharField(max_length=120, db_index=True)
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="orders")
    date = models.DateTimeField()
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    channel = models.CharField(max_length=60, blank=True, default="")

    class Meta:
        indexes = [models.Index(fields=["dataset_version", "date"])]


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="items")
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    unit_price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    total = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
