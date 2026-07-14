from celery import shared_task


@shared_task
def compute_insights_task(dataset_version_id: int) -> None:
    compute_insights(dataset_version_id)


def compute_insights(dataset_version_id: int) -> None:
    """Runs every insight engine for a dataset version. Filled in by the
    deterministic-insights engines; safe no-op until they land."""
    from . import engines

    engines.run_all(dataset_version_id)
