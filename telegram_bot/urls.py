from django.urls import path

from . import views

urlpatterns = [
    path("telegram/webhook/", views.WebhookView.as_view(), name="telegram-webhook"),
    path("telegram/link-codes/", views.LinkCodeView.as_view(), name="telegram-link-codes"),
    path("telegram/links/", views.LinksView.as_view(), name="telegram-links"),
    path(
        "telegram/links/<int:link_id>/",
        views.LinkDetailView.as_view(),
        name="telegram-link-detail",
    ),
]
