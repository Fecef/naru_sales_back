from django.conf import settings
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .features import features_for
from .models import Membership, MembershipRole, Organization, Store, User
from .permissions import FeatureRequired, IsOrganizationOwner
from .scoping import StoreScopedMixin
from .serializers import (
    BrandingSerializer,
    LoginSerializer,
    MeSerializer,
    RegisterSerializer,
)

VERIFICATION_SALT = "accounts.email-verification"
VERIFICATION_MAX_AGE = 60 * 60 * 24 * 3  # 3 days


def send_verification_email(user: User) -> None:
    token = signing.dumps({"user_id": user.pk}, salt=VERIFICATION_SALT)
    url = f"{settings.FRONTEND_BASE_URL}/verify-email?token={token}"
    send_mail(
        subject="Confirme seu email — Naru Sales",
        message=f"Confirme seu email acessando: {url}",
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
    )


class RegisterView(APIView):
    permission_classes = [AllowAny]

    @transaction.atomic
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = User.objects.create_user(email=data["email"], password=data["password"])
        org = Organization.objects.create(
            name=data["organization_name"], type=data["organization_type"]
        )
        Membership.objects.create(user=user, organization=org, role=MembershipRole.OWNER)
        Store.objects.create(
            organization=org, name=data.get("store_name") or data["organization_name"]
        )
        send_verification_email(user)
        return Response(
            {"detail": "Account created. Check your email to verify your account."},
            status=status.HTTP_201_CREATED,
        )


class VerifyEmailView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        token = request.data.get("token", "")
        try:
            payload = signing.loads(
                token, salt=VERIFICATION_SALT, max_age=VERIFICATION_MAX_AGE
            )
        except signing.BadSignature:
            return Response(
                {"detail": "Invalid or expired verification token."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        updated = User.objects.filter(pk=payload["user_id"]).update(email_verified=True)
        if not updated:
            return Response(
                {"detail": "Account not found."}, status=status.HTTP_400_BAD_REQUEST
            )
        return Response({"detail": "Email verified."})


class LoginView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        token, _ = Token.objects.get_or_create(user=user)
        return Response({"token": token.key, "user": MeSerializer(user).data})


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response({"detail": "Logged out."})


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(MeSerializer(request.user).data)


class StoreFeaturesView(StoreScopedMixin, APIView):
    """Feature flags for the selected store — the frontend reads these to
    render locked states. Enforcement stays server-side regardless."""

    permission_classes = [IsAuthenticated]

    def get(self, request, store_id):
        store = self.get_store()
        return Response(
            {
                "store": store.pk,
                "plan": store.organization.plan,
                "features": sorted(features_for(store.organization)),
                "branding": store.organization.branding,
            }
        )


class BrandingView(StoreScopedMixin, APIView):
    permission_classes = [IsAuthenticated, IsOrganizationOwner, FeatureRequired]
    required_feature = "branding"

    def put(self, request, store_id):
        serializer = BrandingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        org = self.get_store().organization
        org.branding = serializer.validated_data
        org.save(update_fields=["branding"])
        return Response({"branding": org.branding})


class StoreDeleteView(StoreScopedMixin, APIView):
    """LGPD deletion: cascades staging → canonical → derived via FK cascade."""

    permission_classes = [IsAuthenticated, IsOrganizationOwner]

    def delete(self, request, store_id):
        store = self.get_store()
        store.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
