from django.urls import path

from . import views

base = "stores/<int:store_id>/alerts"

urlpatterns = [
    path(f"{base}/rules/", views.RulesView.as_view(), name="alert-rules"),
    path(
        f"{base}/rules/<int:rule_id>/",
        views.RuleDetailView.as_view(),
        name="alert-rule-detail",
    ),
    path(f"{base}/triggered/", views.TriggeredView.as_view(), name="alerts-triggered"),
]
