from celery import shared_task

from .models import Upload
from .pipeline import run_pipeline


@shared_task
def process_upload(upload_id: int) -> None:
    upload = Upload.objects.select_related("store__organization").get(pk=upload_id)
    run_pipeline(upload)


@shared_task
def reprocess_upload(upload_id: int) -> None:
    """Re-runs from the mapping stage using already-staged rows."""
    upload = Upload.objects.select_related("store__organization").get(pk=upload_id)
    run_pipeline(upload, skip_parse=True)
