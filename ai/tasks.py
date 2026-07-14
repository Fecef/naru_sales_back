import logging

from celery import shared_task

from accounts.features import Feature, FeatureNotAvailable, require_feature, store_has_feature
from accounts.models import Store
from ingestion.models import DatasetVersion

logger = logging.getLogger(__name__)


@shared_task
def detect_anomalies_all_stores() -> None:
    from .anomaly import detect_anomalies

    for store in Store.objects.select_related("organization").iterator():
        if not store_has_feature(store, Feature.ANOMALY_DETECTION):
            continue
        try:
            detect_anomalies(store)
        except Exception:  # one bad store must not break the sweep
            logger.exception("Anomaly detection failed for store %s", store.pk)


@shared_task
def compute_ai_artifacts(dataset_version_id: int) -> None:
    """Post-processing after a dataset version activates: recommendations
    and predictive churn, both plan-gated before any work runs."""
    from .churn_model import train_and_score
    from .recommend import compute_recommendations

    version = DatasetVersion.objects.select_related("store__organization").get(
        pk=dataset_version_id
    )
    try:
        require_feature(version.store, Feature.RECOMMENDATIONS)
        compute_recommendations(version)
    except FeatureNotAvailable:
        pass
    try:
        require_feature(version.store, Feature.PREDICTIVE_CHURN)
        train_and_score(version)
    except FeatureNotAvailable:
        pass
