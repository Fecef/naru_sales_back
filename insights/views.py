from datetime import timedelta

from django.db.models import Avg, Count, Q, Sum
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.features import Feature
from accounts.permissions import FeatureRequired
from accounts.scoping import StoreScopedMixin
from accounts.serializers import mask_cpf
from ingestion.models import Customer, DatasetVersion, Order

from .models import BasketRule, ChurnRisk, CohortCell, CustomerLTV, RepurchaseCycle, RFMScore

NO_DATA = {"status": "no_data", "detail": "Upload order data to compute this insight."}


class InsightView(StoreScopedMixin, APIView):
    permission_classes = [IsAuthenticated, FeatureRequired]

    def get_version(self) -> DatasetVersion | None:
        return DatasetVersion.active_for(self.get_store())


class KPIView(InsightView):
    """Executive KPIs (free): repurchase rate, recurring revenue, segment
    distribution, average LTV — current vs previous 30-day window."""

    def get(self, request, store_id):
        version = self.get_version()
        if version is None:
            return Response(NO_DATA)
        customers = Customer.objects.filter(dataset_version=version)
        total_customers = customers.count()
        repeat_customers = customers.filter(orders_count__gt=1).count()

        orders = Order.objects.filter(dataset_version=version)
        latest = orders.order_by("-date").values_list("date", flat=True).first()
        current_start = latest - timedelta(days=30)
        previous_start = latest - timedelta(days=60)
        repeat_q = Q(customer__orders_count__gt=1)

        def window_revenue(start, end):
            return orders.filter(repeat_q, date__gt=start, date__lte=end).aggregate(
                v=Sum("total")
            )["v"] or 0

        segments = dict(
            RFMScore.objects.filter(dataset_version=version)
            .values_list("segment")
            .annotate(n=Count("id"))
        )
        avg_ltv = CustomerLTV.objects.filter(dataset_version=version).aggregate(
            v=Avg("ltv")
        )["v"]

        return Response(
            {
                "status": "ok",
                "reference_date": latest,
                "repurchase_rate": (
                    round(repeat_customers / total_customers, 4) if total_customers else None
                ),
                "customers": total_customers,
                "repeat_customers": repeat_customers,
                "recurring_revenue": {
                    "current_30d": window_revenue(current_start, latest),
                    "previous_30d": window_revenue(previous_start, current_start),
                },
                "segments": segments,
                "avg_ltv": round(float(avg_ltv), 2) if avg_ltv is not None else None,
            }
        )


class RFMView(InsightView):
    required_feature = Feature.RFM

    def get(self, request, store_id):
        version = self.get_version()
        if version is None:
            return Response(NO_DATA)
        scores = RFMScore.objects.filter(dataset_version=version)
        summary = list(scores.values("segment").annotate(customers=Count("id")))
        return Response({"status": "ok", "segments": summary})


class RFMCustomersView(InsightView):
    """Drill-down: customers in a segment, CPF masked (LGPD)."""

    required_feature = Feature.RFM

    def get(self, request, store_id):
        version = self.get_version()
        if version is None:
            return Response(NO_DATA)
        scores = RFMScore.objects.filter(dataset_version=version).select_related("customer")
        segment = request.query_params.get("segment")
        if segment:
            scores = scores.filter(segment=segment)
        page = scores.order_by("-monetary", "-frequency")[:200]
        return Response(
            {
                "status": "ok",
                "customers": [
                    {
                        "id": s.customer_id,
                        "name": s.customer.name,
                        "cpf": mask_cpf(s.customer.cpf),
                        "email": s.customer.email,
                        "segment": s.segment,
                        "r": s.recency,
                        "f": s.frequency,
                        "m": s.monetary,
                        "total_spent": s.customer.total_spent,
                        "orders_count": s.customer.orders_count,
                    }
                    for s in page
                ],
            }
        )


class CohortView(InsightView):
    required_feature = Feature.COHORTS

    def get(self, request, store_id):
        version = self.get_version()
        if version is None:
            return Response(NO_DATA)
        cells = CohortCell.objects.filter(dataset_version=version).order_by(
            "cohort_month", "month_offset"
        )
        matrix: dict[str, dict] = {}
        for cell in cells:
            row = matrix.setdefault(
                cell.cohort_month.isoformat(),
                {"cohort_size": cell.cohort_size, "offsets": {}},
            )
            row["offsets"][cell.month_offset] = {
                "retained": cell.retained,
                "retention": cell.retention,
            }
        return Response({"status": "ok", "matrix": matrix})


class CyclesView(InsightView):
    required_feature = Feature.REPURCHASE_CYCLES

    def get(self, request, store_id):
        version = self.get_version()
        if version is None:
            return Response(NO_DATA)
        cycles = RepurchaseCycle.objects.filter(dataset_version=version).select_related(
            "product"
        )
        return Response(
            {
                "status": "ok",
                "cycles": [
                    {
                        "sku": c.product.sku,
                        "product_name": c.product.name,
                        "median_days": c.median_days,
                        "intervals_count": c.intervals_count,
                        "status": c.status,
                    }
                    for c in cycles.order_by("product__sku")
                ],
            }
        )


class BasketView(InsightView):
    required_feature = Feature.BASKET_ANALYSIS

    def get(self, request, store_id):
        version = self.get_version()
        if version is None:
            return Response(NO_DATA)
        rules = BasketRule.objects.filter(dataset_version=version).order_by("-lift")[:100]
        if not rules:
            return Response(
                {
                    "status": "not_enough_data",
                    "detail": (
                        "No association rules met the quality thresholds yet. "
                        "More multi-item orders are needed."
                    ),
                    "rules": [],
                }
            )
        return Response(
            {
                "status": "ok",
                "rules": [
                    {
                        "antecedents": r.antecedents,
                        "consequents": r.consequents,
                        "support": r.support,
                        "confidence": r.confidence,
                        "lift": r.lift,
                    }
                    for r in rules
                ],
            }
        )


class LTVView(InsightView):
    required_feature = Feature.LTV

    def get(self, request, store_id):
        version = self.get_version()
        if version is None:
            return Response(NO_DATA)
        by_segment = (
            RFMScore.objects.filter(dataset_version=version)
            .values("segment")
            .annotate(
                customers=Count("id"),
                avg_ltv=Avg("customer__ltv__ltv"),
                total_ltv=Sum("customer__ltv__ltv"),
            )
        )
        return Response({"status": "ok", "by_segment": list(by_segment)})


class ChurnView(InsightView):
    required_feature = Feature.CHURN_RULES

    def get(self, request, store_id):
        version = self.get_version()
        if version is None:
            return Response(NO_DATA)
        risks = ChurnRisk.objects.filter(dataset_version=version)
        distribution = list(risks.values("level").annotate(customers=Count("id")))
        at_risk = risks.filter(level="at_risk").select_related("customer")[:200]
        return Response(
            {
                "status": "ok",
                "distribution": distribution,
                "at_risk_customers": [
                    {
                        "id": r.customer_id,
                        "name": r.customer.name,
                        "cpf": mask_cpf(r.customer.cpf),
                        "days_since_last": r.days_since_last,
                        "expected_interval_days": r.expected_interval_days,
                        "basis": r.basis,
                    }
                    for r in at_risk
                ],
            }
        )
