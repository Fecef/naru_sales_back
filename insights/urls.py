from django.urls import path

from . import views

base = "stores/<int:store_id>/insights"

urlpatterns = [
    path(f"{base}/kpis/", views.KPIView.as_view(), name="insights-kpis"),
    path(f"{base}/rfm/", views.RFMView.as_view(), name="insights-rfm"),
    path(
        f"{base}/rfm/customers/",
        views.RFMCustomersView.as_view(),
        name="insights-rfm-customers",
    ),
    path(f"{base}/cohorts/", views.CohortView.as_view(), name="insights-cohorts"),
    path(f"{base}/cycles/", views.CyclesView.as_view(), name="insights-cycles"),
    path(f"{base}/basket/", views.BasketView.as_view(), name="insights-basket"),
    path(f"{base}/ltv/", views.LTVView.as_view(), name="insights-ltv"),
    path(f"{base}/churn/", views.ChurnView.as_view(), name="insights-churn"),
]
