from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.features import Feature
from accounts.permissions import FeatureRequired
from accounts.scoping import StoreScopedMixin
from ingestion.models import DatasetVersion
from insights.models import ChurnRisk

from . import text2sql
from .copywriter import generate_campaign_copy
from .llm import LLMNotConfigured
from .models import Anomaly, CampaignCopy, ChurnPrediction, Recommendation
from .quota import QuotaExceeded
from .recommend import explanation_for

QUOTA_RESPONSE = {
    "detail": "Daily AI quota exceeded. Try again tomorrow.",
    "code": "quota_exceeded",
}
LLM_UNAVAILABLE = {"detail": "AI provider not configured.", "code": "llm_unavailable"}


class AIView(StoreScopedMixin, APIView):
    permission_classes = [IsAuthenticated, FeatureRequired]

    def get_version(self) -> DatasetVersion | None:
        return DatasetVersion.active_for(self.get_store())


class AskView(AIView):
    required_feature = Feature.TEXT_TO_SQL

    def post(self, request, store_id):
        question = str(request.data.get("question", "")).strip()
        if not question:
            return Response(
                {"detail": "Provide a question."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            result = text2sql.ask(self.get_store(), question)
        except QuotaExceeded:
            return Response(QUOTA_RESPONSE, status=status.HTTP_429_TOO_MANY_REQUESTS)
        except LLMNotConfigured:
            return Response(LLM_UNAVAILABLE, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except text2sql.TextToSQLError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(result)


class CampaignCopyView(AIView):
    required_feature = Feature.CAMPAIGN_COPY

    def get(self, request, store_id):
        drafts = CampaignCopy.objects.filter(store=self.get_store()).order_by("-created_at")[:20]
        return Response(
            {
                "drafts": [
                    {
                        "id": d.pk,
                        "segment": d.segment,
                        "offer": d.offer,
                        "tone": d.tone,
                        "variants": d.variants,
                        "created_at": d.created_at,
                    }
                    for d in drafts
                ]
            }
        )

    def post(self, request, store_id):
        segment = str(request.data.get("segment", "")).strip()
        if not segment:
            return Response(
                {"detail": "Provide a segment."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            draft = generate_campaign_copy(
                self.get_store(),
                segment,
                offer=str(request.data.get("offer", "")),
                tone=str(request.data.get("tone", "")),
            )
        except QuotaExceeded:
            return Response(QUOTA_RESPONSE, status=status.HTTP_429_TOO_MANY_REQUESTS)
        except LLMNotConfigured:
            return Response(LLM_UNAVAILABLE, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(
            {"id": draft.pk, "segment": draft.segment, "variants": draft.variants},
            status=status.HTTP_201_CREATED,
        )


class RecommendationsView(AIView):
    required_feature = Feature.RECOMMENDATIONS

    def get(self, request, store_id):
        version = self.get_version()
        if version is None:
            return Response({"status": "no_data", "recommendations": []})
        recommendations = Recommendation.objects.filter(
            dataset_version=version
        ).select_related("product", "customer")
        customer_id = request.query_params.get("customer_id")
        if customer_id:
            recommendations = recommendations.filter(customer_id=customer_id)
        recommendations = recommendations.order_by("customer_id", "rank")[:100]
        include_explanations = (
            request.query_params.get("explanations") == "true"
        )
        payload = []
        for rec in recommendations:
            explanation = None
            if include_explanations:
                try:
                    explanation = explanation_for(self.get_store(), rec)
                except (LLMNotConfigured, QuotaExceeded):
                    explanation = None
            payload.append(
                {
                    "customer_id": rec.customer_id,
                    "customer_name": rec.customer.name,
                    "sku": rec.product.sku,
                    "product_name": rec.product.name,
                    "rank": rec.rank,
                    "score": rec.score,
                    "stats": rec.support_stats,
                    "explanation": explanation,
                }
            )
        return Response({"status": "ok", "recommendations": payload})


class AnomaliesView(AIView):
    required_feature = Feature.ANOMALY_DETECTION

    def get(self, request, store_id):
        anomalies = Anomaly.objects.filter(store=self.get_store()).order_by(
            "-period_start"
        )[:50]
        return Response(
            {
                "anomalies": [
                    {
                        "subject_type": a.subject_type,
                        "subject": a.subject,
                        "period_start": a.period_start,
                        "period_end": a.period_end,
                        "observed": a.observed,
                        "baseline": a.baseline,
                        "z_score": a.z_score,
                        "direction": a.direction,
                        "summary": a.summary,
                    }
                    for a in anomalies
                ]
            }
        )


class ChurnPredictionsView(AIView):
    required_feature = Feature.PREDICTIVE_CHURN

    def get(self, request, store_id):
        version = self.get_version()
        if version is None:
            return Response({"status": "no_data", "scores": []})
        predictions = ChurnPrediction.objects.filter(
            dataset_version=version
        ).select_related("customer")
        if predictions.exists():
            scores = [
                {
                    "customer_id": p.customer_id,
                    "customer_name": p.customer.name,
                    "probability": p.probability,
                    "method": "model",
                }
                for p in predictions.order_by("-probability")[:500]
            ]
            return Response({"status": "ok", "method": "model", "scores": scores})
        # Fallback: rule-based levels, reported as such.
        risks = ChurnRisk.objects.filter(dataset_version=version).select_related("customer")
        scores = [
            {
                "customer_id": r.customer_id,
                "customer_name": r.customer.name,
                "level": r.level,
                "method": "rules",
            }
            for r in risks.order_by("-days_since_last")[:500]
        ]
        return Response({"status": "ok", "method": "rules", "scores": scores})
