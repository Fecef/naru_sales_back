from django.urls import path

from . import views

base = "stores/<int:store_id>/ai"

urlpatterns = [
    path(f"{base}/ask/", views.AskView.as_view(), name="ai-ask"),
    path(f"{base}/campaign-copy/", views.CampaignCopyView.as_view(), name="ai-copy"),
    path(
        f"{base}/recommendations/",
        views.RecommendationsView.as_view(),
        name="ai-recommendations",
    ),
    path(f"{base}/anomalies/", views.AnomaliesView.as_view(), name="ai-anomalies"),
    path(
        f"{base}/churn-predictions/",
        views.ChurnPredictionsView.as_view(),
        name="ai-churn-predictions",
    ),
]
