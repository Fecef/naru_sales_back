import csv

from django.http import HttpResponse
from rest_framework import status
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.scoping import StoreScopedMixin

from .models import Upload, UploadStatus
from .serializers import MappingSerializer, UploadCreateSerializer, UploadSerializer
from .tasks import process_upload, reprocess_upload


class UploadListCreateView(StoreScopedMixin, ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = UploadSerializer

    def get_queryset(self):
        return self.scoped(Upload.objects.all()).order_by("-created_at")

    def post(self, request, store_id):
        serializer = UploadCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        file = serializer.validated_data["file"]
        upload = Upload.objects.create(
            store=self.get_store(),
            created_by=request.user,
            file=file,
            original_filename=file.name,
        )
        process_upload.delay(upload.pk)
        return Response(
            {"job_id": upload.pk, "status": upload.status},
            status=status.HTTP_202_ACCEPTED,
        )


class UploadDetailView(StoreScopedMixin, APIView):
    permission_classes = [IsAuthenticated]

    def get_upload(self):
        return self.scoped(Upload.objects.all()).filter(pk=self.kwargs["upload_id"]).first()

    def get(self, request, store_id, upload_id):
        upload = self.get_upload()
        if upload is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(UploadSerializer(upload).data)


class UploadMappingView(UploadDetailView):
    """Confirm or correct the column mapping, then (re)process staged rows."""

    def put(self, request, store_id, upload_id):
        upload = self.get_upload()
        if upload is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if upload.status == UploadStatus.PROCESSING:
            return Response(
                {"detail": "Upload is currently processing."},
                status=status.HTTP_409_CONFLICT,
            )
        serializer = MappingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        upload.column_mapping = serializer.validated_data["mapping"]
        upload.status = UploadStatus.PENDING
        upload.error = ""
        upload.save(update_fields=["column_mapping", "status", "error"])
        reprocess_upload.delay(upload.pk)
        return Response({"job_id": upload.pk, "status": upload.status})


class UploadErrorReportView(UploadDetailView):
    """Downloadable CSV: one line per flagged row with its error reasons."""

    def get(self, request, store_id, upload_id):
        upload = self.get_upload()
        if upload is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="upload_{upload.pk}_errors.csv"'
        )
        writer = csv.writer(response)
        writer.writerow(["row_number", "errors", "raw_data"])
        for row in upload.rows.filter(is_valid=False).order_by("row_number"):
            writer.writerow([row.row_number, "; ".join(row.errors), row.data])
        return response
