import hmac
import json

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponseForbidden, JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import TelegramLink, TelegramLinkCode
from .tasks import handle_update

SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"
DEDUPE_TTL_SECONDS = 6 * 60 * 60  # Telegram retries webhooks for a few hours


@method_decorator(csrf_exempt, name="dispatch")
class WebhookView(View):
    """Telegram update ingestion. Authenticated solely by the webhook secret
    header (constant-time compare); acks fast and defers work to Celery so
    LLM latency never triggers Telegram's retry/backoff."""

    def post(self, request):
        secret = settings.TELEGRAM_WEBHOOK_SECRET
        provided = request.headers.get(SECRET_HEADER, "")
        if not secret or not hmac.compare_digest(provided, secret):
            return HttpResponseForbidden()
        try:
            update = json.loads(request.body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"ok": False}, status=400)
        update_id = update.get("update_id")
        if update_id is not None:
            # SETNX+TTL: first delivery wins, retries are dropped.
            if not cache.add(f"telegram:update:{update_id}", 1, DEDUPE_TTL_SECONDS):
                return JsonResponse({"ok": True})
        handle_update.delay(update)
        return JsonResponse({"ok": True})


class LinkCodeView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        code = TelegramLinkCode.issue_for(request.user)
        deep_link = (
            f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start={code.code}"
            if settings.TELEGRAM_BOT_USERNAME
            else None
        )
        return Response(
            {"code": code.code, "expires_at": code.expires_at, "deep_link": deep_link},
            status=status.HTTP_201_CREATED,
        )


class LinksView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        links = TelegramLink.objects.filter(
            user=request.user, revoked_at__isnull=True
        ).select_related("active_store")
        return Response(
            {
                "bot": {
                    "configured": bool(settings.TELEGRAM_BOT_TOKEN),
                    "username": settings.TELEGRAM_BOT_USERNAME,
                },
                "links": [
                    {
                        "id": link.pk,
                        "telegram_username": link.telegram_username,
                        "active_store": link.active_store.name if link.active_store else None,
                        "created_at": link.created_at,
                    }
                    for link in links
                ]
            }
        )


class LinkDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, link_id):
        link = TelegramLink.objects.filter(pk=link_id, user=request.user).first()
        if link is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        link.revoke()
        return Response(status=status.HTTP_204_NO_CONTENT)
