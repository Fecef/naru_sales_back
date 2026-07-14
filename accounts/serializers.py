from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from .models import Membership, Organization, OrganizationType, Store, User


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    organization_name = serializers.CharField(max_length=200)
    organization_type = serializers.ChoiceField(
        choices=OrganizationType.choices, default=OrganizationType.MERCHANT
    )
    store_name = serializers.CharField(max_length=200, required=False)

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value.lower()

    def validate_password(self, value):
        validate_password(value)
        return value


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        user = authenticate(email=attrs["email"].lower(), password=attrs["password"])
        if user is None:
            raise serializers.ValidationError("Invalid credentials.")
        if not user.email_verified:
            raise serializers.ValidationError("Email not verified.", code="email_unverified")
        attrs["user"] = user
        return attrs


class StoreSerializer(serializers.ModelSerializer):
    class Meta:
        model = Store
        fields = ["id", "name", "organization"]


class OrganizationSerializer(serializers.ModelSerializer):
    stores = StoreSerializer(many=True, read_only=True)

    class Meta:
        model = Organization
        fields = ["id", "name", "type", "plan", "branding", "stores"]


class MeSerializer(serializers.ModelSerializer):
    organizations = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "email", "email_verified", "organizations"]

    def get_organizations(self, user):
        orgs = Organization.objects.filter(memberships__user=user).prefetch_related("stores")
        return OrganizationSerializer(orgs, many=True).data


class BrandingSerializer(serializers.Serializer):
    logo_url = serializers.URLField(required=False, allow_blank=True)
    primary_color = serializers.RegexField(
        regex=r"^#[0-9a-fA-F]{6}$", required=False, allow_blank=True
    )
    product_name = serializers.CharField(max_length=100, required=False, allow_blank=True)


def mask_cpf(cpf: str | None) -> str | None:
    """LGPD: never expose full CPF via API. Keeps only the final 2 digits."""
    if not cpf:
        return cpf
    digits = "".join(ch for ch in cpf if ch.isdigit())
    if len(digits) != 11:
        return "***"
    return f"***.***.***-{digits[-2:]}"
