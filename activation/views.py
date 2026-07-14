import secrets

from django.http import HttpResponse
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.features import Feature
from accounts.permissions import FeatureRequired
from accounts.scoping import StoreScopedMixin
from ai.models import CampaignCopy

from . import engine, exports
from .models import ActionEvent, Webhook


class ActivationView(StoreScopedMixin, APIView):
    permission_classes = [IsAuthenticated, FeatureRequired]
    required_feature = Feature.ACTIVATION


class ActionsView(ActivationView):
    def get(self, request, store_id):
        actions = engine.next_best_actions(self.get_store())
        if request.query_params.get("download") == "csv":
            response = HttpResponse(
                exports.actions_csv(actions), content_type="text/csv"
            )
            response["Content-Disposition"] = 'attachment; filename="actions.csv"'
            return response
        return Response({"actions": actions})


class EventsView(ActivationView):
    def get(self, request, store_id):
        events = (
            ActionEvent.objects.filter(store=self.get_store())
            .select_related("customer", "product")
            .order_by("-created_at")[:200]
        )
        return Response(
            {
                "events": [
                    {
                        "id": e.pk,
                        "trigger": e.trigger,
                        "customer_id": e.customer_id,
                        "customer_name": e.customer.name,
                        "sku": e.product.sku if e.product else None,
                        "payload": e.payload,
                        "created_at": e.created_at,
                        "delivered_at": e.delivered_at,
                    }
                    for e in events
                ]
            }
        )

    def post(self, request, store_id):
        """Manual trigger evaluation (also runs daily via Celery Beat)."""
        created = engine.evaluate_triggers(self.get_store())
        return Response({"created": created})


class DiscountTargetsView(ActivationView):
    def get(self, request, store_id):
        try:
            percentile = float(request.query_params.get("percentile", 75))
            depth = int(request.query_params.get("depth", 10))
        except ValueError:
            return Response(
                {"detail": "percentile and depth must be numbers."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        targets = engine.discount_targets(
            self.get_store(), percentile=percentile, depth_percent=depth
        )
        return Response({"targets": targets, "percentile": percentile, "depth": depth})


class CampaignExportView(ActivationView):
    """Exports a campaign for a segment: WhatsApp payload, email payload or CSV."""

    def get(self, request, store_id):
        segment = request.query_params.get("segment", "")
        # "channel" not "format": DRF reserves ?format= for renderer negotiation.
        export_format = request.query_params.get("channel", "whatsapp")
        message = request.query_params.get("message", "")
        copy_id = request.query_params.get("copy_id")
        if copy_id and not message:
            draft = CampaignCopy.objects.filter(
                store=self.get_store(), pk=copy_id
            ).first()
            if draft and draft.variants:
                message = draft.variants[0]
        if not segment or not message:
            return Response(
                {"detail": "Provide segment and message (or copy_id)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        customers = exports.segment_customers(self.get_store(), segment)
        if export_format == "whatsapp":
            return Response(exports.whatsapp_payload(customers, message))
        if export_format == "email":
            subject = request.query_params.get("subject", "Uma oferta para você")
            return Response(exports.email_payload(customers, subject, message))
        if export_format == "csv":
            response = HttpResponse(
                exports.campaign_csv(customers, message), content_type="text/csv"
            )
            response["Content-Disposition"] = (
                f'attachment; filename="campaign_{segment}.csv"'
            )
            return response
        return Response(
            {"detail": "channel must be whatsapp, email or csv."},
            status=status.HTTP_400_BAD_REQUEST,
        )


class WebhookView(ActivationView):
    def get(self, request, store_id):
        webhook = Webhook.objects.filter(store=self.get_store()).first()
        if webhook is None:
            return Response({"webhook": None})
        return Response(
            {"webhook": {"url": webhook.url, "active": webhook.active}}
        )

    def put(self, request, store_id):
        url = str(request.data.get("url", "")).strip()
        if not url.startswith("https://") and not url.startswith("http://"):
            return Response(
                {"detail": "Provide a valid webhook URL."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        webhook, created = Webhook.objects.update_or_create(
            store=self.get_store(),
            defaults={"url": url, "active": True},
        )
        if created or not webhook.secret:
            webhook.secret = secrets.token_hex(32)
            webhook.save(update_fields=["secret"])
        # The secret is shown once, at registration time.
        return Response(
            {"url": webhook.url, "secret": webhook.secret},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    def delete(self, request, store_id):
        Webhook.objects.filter(store=self.get_store()).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
