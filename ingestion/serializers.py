from pathlib import Path

from django.conf import settings
from rest_framework import serializers

from .mapping import CANONICAL_FIELDS
from .models import Upload


class UploadCreateSerializer(serializers.Serializer):
    file = serializers.FileField()

    def validate_file(self, file):
        suffix = Path(file.name).suffix.lower()
        if suffix not in settings.UPLOAD_ALLOWED_EXTENSIONS:
            raise serializers.ValidationError(
                f"Unsupported file type '{suffix}'. Use CSV or XLSX."
            )
        if file.size > settings.UPLOAD_MAX_BYTES:
            raise serializers.ValidationError(
                f"File exceeds the {settings.UPLOAD_MAX_BYTES // (1024 * 1024)} MB limit."
            )
        return file


class UploadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Upload
        fields = [
            "id",
            "original_filename",
            "status",
            "stage",
            "progress",
            "proposed_mapping",
            "column_mapping",
            "unmapped_required",
            "row_count",
            "invalid_row_count",
            "error",
            "created_at",
        ]


class MappingSerializer(serializers.Serializer):
    """canonical_field -> uploaded column name (or null to unmap)."""

    mapping = serializers.DictField(
        child=serializers.CharField(allow_null=True, allow_blank=True)
    )

    def validate_mapping(self, mapping):
        unknown = set(mapping) - set(CANONICAL_FIELDS)
        if unknown:
            raise serializers.ValidationError(
                f"Unknown canonical fields: {sorted(unknown)}"
            )
        return {k: v for k, v in mapping.items() if v}
