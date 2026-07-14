"""Insight engine orchestrator.

Runs every deterministic engine over a dataset version's canonical data and
writes the derived tables in one transaction. Rows FK the dataset version,
so a version's insights are computed exactly once and replaced atomically
with the version itself.
"""

from django.db import transaction

from ingestion.models import DatasetVersion

from ..models import (
    BasketRule,
    ChurnRisk,
    CohortCell,
    CustomerLTV,
    RepurchaseCycle,
    RFMScore,
)
from . import basket, churn, cohorts, cycles, rfm
from .frames import Frames, load_frames

BATCH = 2000


def _ltv_rows(frames: Frames) -> list[CustomerLTV]:
    return [
        CustomerLTV(
            store=frames.version.store,
            dataset_version=frames.version,
            customer_id=int(row.customer_id),
            ltv=row.total_spent,
        )
        for row in frames.customers.itertuples()
    ]


def run_all(dataset_version_id: int) -> None:
    version = DatasetVersion.objects.select_related("store").get(pk=dataset_version_id)
    frames = load_frames(version)

    rfm_rows = rfm.compute(frames)
    cohort_rows = cohorts.compute(frames)
    cycle_rows = cycles.compute(frames)
    basket_rows = basket.compute(frames)
    churn_rows = churn.compute(frames)
    ltv_rows = _ltv_rows(frames)

    with transaction.atomic():
        for model, rows in (
            (RFMScore, rfm_rows),
            (CohortCell, cohort_rows),
            (RepurchaseCycle, cycle_rows),
            (BasketRule, basket_rows),
            (ChurnRisk, churn_rows),
            (CustomerLTV, ltv_rows),
        ):
            model.objects.filter(dataset_version=version).delete()
            model.objects.bulk_create(rows, batch_size=BATCH)
