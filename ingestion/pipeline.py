"""The ingestion pipeline: parse -> map -> validate -> identity -> aggregate.

Stages update `Upload.stage/status/progress` so the frontend can poll.
A new DatasetVersion is only activated after every stage succeeds; any
failure leaves the previously active version (and its insights) untouched.
"""

import logging
from collections import defaultdict
from decimal import Decimal

from django.conf import settings
from django.db import transaction

from .mapping import CANONICAL_FIELDS, propose_mapping
from .models import (
    Customer,
    DatasetVersion,
    Order,
    OrderItem,
    Product,
    StagedRow,
    Upload,
    UploadStage,
    UploadStatus,
)
from .normalize import normalize_cpf, normalize_email, normalize_phone
from .parsing import parse_date, parse_money, parse_quantity, read_dataframe

logger = logging.getLogger(__name__)

BATCH = 2000


def run_pipeline(upload: Upload, *, skip_parse: bool = False) -> None:
    try:
        if not skip_parse:
            _parse_stage(upload)
        if not _mapping_stage(upload):
            return  # paused in needs_mapping
        records = _validation_stage(upload)
        customers = _identity_stage(upload, records)
        version = _aggregation_stage(upload, records, customers)
        _insights_stage(upload, version)
        upload.set_state(
            status=UploadStatus.COMPLETED, stage=UploadStage.DONE, progress=100
        )
    except Exception as exc:  # any stage failure preserves the previous version
        logger.exception("Upload %s failed", upload.pk)
        upload.set_state(status=UploadStatus.FAILED, error=str(exc))


# --- Stage 1: parse ------------------------------------------------------


def _parse_stage(upload: Upload) -> None:
    upload.set_state(
        status=UploadStatus.PROCESSING, stage=UploadStage.PARSING, progress=5
    )
    df = read_dataframe(upload.file.path)
    upload.rows.all().delete()
    rows = [
        StagedRow(upload=upload, row_number=i + 1, data=record)
        for i, record in enumerate(df.to_dict(orient="records"))
    ]
    for start in range(0, len(rows), BATCH):
        StagedRow.objects.bulk_create(rows[start : start + BATCH])
    upload.row_count = len(rows)
    upload.save(update_fields=["row_count"])


# --- Stage 2: mapping ----------------------------------------------------


def _mapping_stage(upload: Upload) -> bool:
    """Returns False when the upload paused waiting for merchant mapping."""
    upload.set_state(stage=UploadStage.MAPPING, progress=20)
    sample = list(
        upload.rows.order_by("row_number").values_list("data", flat=True)[:100]
    )
    if not sample:
        raise ValueError("The file contains no data rows.")
    headers = list(sample[0].keys())
    proposed, unmapped_required = propose_mapping(
        headers, sample, settings.MAPPING_CONFIDENCE_THRESHOLD
    )
    upload.proposed_mapping = proposed
    upload.unmapped_required = unmapped_required

    if not upload.column_mapping:
        # No merchant-confirmed mapping yet: pause for confirmation. The
        # spec requires confirmation before processing continues, and never
        # auto-applying required fields below the confidence threshold.
        upload.status = UploadStatus.NEEDS_MAPPING
        upload.save(update_fields=["proposed_mapping", "unmapped_required", "status"])
        return False

    missing = _missing_required(upload.column_mapping)
    if missing:
        upload.unmapped_required = missing
        upload.status = UploadStatus.NEEDS_MAPPING
        upload.save(update_fields=["proposed_mapping", "unmapped_required", "status"])
        return False

    upload.save(update_fields=["proposed_mapping", "unmapped_required"])
    return True


def _missing_required(mapping: dict) -> list[str]:
    missing = [
        field
        for field, meta in CANONICAL_FIELDS.items()
        if meta.get("required") and not mapping.get(field)
    ]
    if not any(
        mapping.get(f) for f, m in CANONICAL_FIELDS.items() if m.get("identifier")
    ):
        missing.append("customer_identifier")
    return missing


# --- Stage 3: validation --------------------------------------------------


def _validation_stage(upload: Upload) -> list[dict]:
    upload.set_state(
        status=UploadStatus.PROCESSING, stage=UploadStage.VALIDATION, progress=40
    )
    mapping = upload.column_mapping
    records: list[dict] = []
    invalid = 0
    to_update: list[StagedRow] = []

    for row in upload.rows.iterator(chunk_size=BATCH):
        raw = row.data
        get = lambda field: raw.get(mapping.get(field) or "", None)  # noqa: E731
        errors: list[str] = []

        order_id = str(get("order_id") or "").strip()
        if not order_id:
            errors.append("missing_order_id")
        order_date = parse_date(get("order_date"))
        if order_date is None:
            errors.append("invalid_order_date")
        total = parse_money(get("total"))
        if total is None:
            errors.append("invalid_total")
        sku = str(get("sku") or "").strip()
        if not sku:
            errors.append("missing_sku")

        cpf = normalize_cpf(get("cpf"))
        if get("cpf") and cpf is None:
            errors.append("invalid_cpf")
        email = normalize_email(get("email"))
        phone = normalize_phone(get("phone"))
        if not (cpf or email or phone):
            errors.append("missing_customer_identifier")

        row_valid = not errors
        if row.is_valid != row_valid or row.errors != errors:
            row.is_valid = row_valid
            row.errors = errors
            to_update.append(row)
        if not row_valid:
            invalid += 1
            continue

        records.append(
            {
                "row_number": row.row_number,
                "order_id": order_id,
                "order_date": order_date,
                "total": total,
                "sku": sku,
                "product_name": str(get("product_name") or "").strip(),
                "category": str(get("category") or "").strip(),
                "quantity": parse_quantity(get("quantity")) or Decimal(1),
                "unit_price": parse_money(get("unit_price")),
                "customer_name": str(get("customer_name") or "").strip(),
                "cpf": cpf or "",
                "email": email or "",
                "phone": phone or "",
                "channel": str(get("channel") or "").strip(),
            }
        )
        if len(to_update) >= BATCH:
            StagedRow.objects.bulk_update(to_update, ["is_valid", "errors"])
            to_update = []

    if to_update:
        StagedRow.objects.bulk_update(to_update, ["is_valid", "errors"])
    upload.invalid_row_count = invalid
    upload.save(update_fields=["invalid_row_count"])
    if not records:
        raise ValueError("No valid rows after validation.")
    return records


# --- Stage 4: identity resolution ------------------------------------------


def _identity_stage(upload: Upload, records: list[dict]) -> dict[int, dict]:
    """Union-find over strong identifiers (CPF > email > phone).

    Returns cluster_id -> customer entity dict; each record gains a
    `_cluster` key pointing at its customer cluster.
    """
    upload.set_state(stage=UploadStage.IDENTITY, progress=60)

    parent: dict[int, int] = {}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    key_to_cluster: dict[tuple[str, str], int] = {}
    for idx, record in enumerate(records):
        parent[idx] = idx
        for kind in ("cpf", "email", "phone"):
            value = record[kind]
            if not value:
                continue
            key = (kind, value)
            if key in key_to_cluster:
                union(key_to_cluster[key], idx)
            else:
                key_to_cluster[key] = idx

    clusters: dict[int, dict] = {}
    for idx, record in enumerate(records):
        root = find(idx)
        record["_cluster"] = root
        entity = clusters.setdefault(
            root,
            {
                "name": "",
                "cpf": "",
                "email": "",
                "phone": "",
                "merge_log": [],
                "matched_kinds": set(),
            },
        )
        for kind in ("cpf", "email", "phone"):
            value = record[kind]
            if value:
                if entity[kind] and entity[kind] != value:
                    entity["merge_log"].append(
                        {"matched_on": kind, "merged_value": value}
                    )
                elif not entity[kind]:
                    entity[kind] = value
                    entity["matched_kinds"].add(kind)
        if record["customer_name"] and not entity["name"]:
            entity["name"] = record["customer_name"]

    for entity in clusters.values():
        kinds = sorted(entity.pop("matched_kinds"))
        if len(kinds) > 1 or entity["merge_log"]:
            entity["merge_log"].insert(
                0, {"matched_on": kinds, "note": "records merged across identifiers"}
            )
    return clusters


# --- Stage 5: aggregation (atomic version swap) -----------------------------


def _aggregation_stage(
    upload: Upload, records: list[dict], clusters: dict[int, dict]
) -> DatasetVersion:
    upload.set_state(stage=UploadStage.AGGREGATION, progress=75)
    store = upload.store

    with transaction.atomic():
        version = DatasetVersion.objects.create(store=store, upload=upload)

        cluster_to_customer: dict[int, Customer] = {}
        customer_objs = []
        cluster_ids = list(clusters.keys())
        for cluster_id in cluster_ids:
            entity = clusters[cluster_id]
            customer_objs.append(
                Customer(
                    store=store,
                    dataset_version=version,
                    name=entity["name"][:255],
                    cpf=entity["cpf"],
                    email=entity["email"],
                    phone=entity["phone"],
                    merge_log=entity["merge_log"],
                )
            )
        Customer.objects.bulk_create(customer_objs, batch_size=BATCH)
        cluster_to_customer = dict(zip(cluster_ids, customer_objs))

        products: dict[str, Product] = {}
        for record in records:
            if record["sku"] not in products:
                products[record["sku"]] = Product(
                    store=store,
                    dataset_version=version,
                    sku=record["sku"][:120],
                    name=record["product_name"][:255],
                    category=record["category"][:120],
                )
        Product.objects.bulk_create(products.values(), batch_size=BATCH)

        # Group item rows into orders; order total = sum of row totals.
        grouped: dict[str, list[dict]] = defaultdict(list)
        for record in records:
            grouped[record["order_id"]].append(record)

        orders = []
        for order_id, rows in grouped.items():
            first = rows[0]
            orders.append(
                Order(
                    store=store,
                    dataset_version=version,
                    external_id=order_id[:120],
                    customer=cluster_to_customer[first["_cluster"]],
                    date=min(r["order_date"] for r in rows),
                    total=sum((r["total"] for r in rows), Decimal(0)),
                    channel=first["channel"][:60],
                )
            )
        Order.objects.bulk_create(orders, batch_size=BATCH)
        order_by_id = {o.external_id: o for o in orders}

        items = [
            OrderItem(
                order=order_by_id[record["order_id"][:120]],
                product=products[record["sku"]],
                quantity=record["quantity"],
                unit_price=record["unit_price"],
                total=record["total"],
            )
            for record in records
        ]
        OrderItem.objects.bulk_create(items, batch_size=BATCH)

        _refresh_customer_stats(version)
        version.activate()
    return version


def _refresh_customer_stats(version: DatasetVersion) -> None:
    from django.db.models import Count, Max, Min, Sum

    stats = (
        Order.objects.filter(dataset_version=version)
        .values("customer_id")
        .annotate(
            n=Count("id"), spent=Sum("total"), first=Min("date"), last=Max("date")
        )
    )
    by_id = {s["customer_id"]: s for s in stats}
    customers = list(Customer.objects.filter(dataset_version=version))
    for customer in customers:
        s = by_id.get(customer.pk)
        if s:
            customer.orders_count = s["n"]
            customer.total_spent = s["spent"] or 0
            customer.first_purchase_at = s["first"]
            customer.last_purchase_at = s["last"]
    Customer.objects.bulk_update(
        customers,
        ["orders_count", "total_spent", "first_purchase_at", "last_purchase_at"],
        batch_size=BATCH,
    )


# --- Stage 6: insights ------------------------------------------------------


def _insights_stage(upload: Upload, version: DatasetVersion) -> None:
    upload.set_state(stage=UploadStage.INSIGHTS, progress=90)
    from insights.tasks import compute_insights

    # Same worker, sequential: insights are part of "processing finished".
    compute_insights(version.pk)
    # Paid-tier artifacts run as a separate task (plan-gated inside).
    from ai.tasks import compute_ai_artifacts

    compute_ai_artifacts.delay(version.pk)
