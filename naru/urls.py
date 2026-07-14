from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path


def health(_request):
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/health/", health),
    path("api/auth/", include("accounts.urls")),
    path("api/", include("ingestion.urls")),
    path("api/", include("insights.urls")),
    path("api/", include("ai.urls")),
    path("api/", include("activation.urls")),
    path("api/", include("alerts.urls")),
    path("api/", include("telegram_bot.urls")),
]
