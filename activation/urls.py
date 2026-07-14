from django.urls import path

from . import views

base = "stores/<int:store_id>/activation"

urlpatterns = [
    path(f"{base}/actions/", views.ActionsView.as_view(), name="activation-actions"),
    path(f"{base}/events/", views.EventsView.as_view(), name="activation-events"),
    path(
        f"{base}/discounts/",
        views.DiscountTargetsView.as_view(),
        name="activation-discounts",
    ),
    path(
        f"{base}/export/",
        views.CampaignExportView.as_view(),
        name="activation-export",
    ),
    path(f"{base}/webhook/", views.WebhookView.as_view(), name="activation-webhook"),
]
