from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.scoping import StoreScopedMixin

from . import engine
from .models import AlertMetric, AlertRule, Comparator, TriggeredAlert


class AlertView(StoreScopedMixin, APIView):
    permission_classes = [IsAuthenticated]


def _rule_dict(rule: AlertRule) -> dict:
    return {
        "id": rule.pk,
        "metric": rule.metric,
        "comparator": rule.comparator,
        "threshold": rule.threshold,
        "subject": rule.subject,
        "active": rule.active,
        "created_at": rule.created_at,
    }


class RulesView(AlertView):
    def get(self, request, store_id):
        rules = AlertRule.objects.filter(store=self.get_store()).order_by("created_at")
        return Response({"rules": [_rule_dict(r) for r in rules]})

    def post(self, request, store_id):
        metric = request.data.get("metric")
        comparator = request.data.get("comparator")
        if metric not in AlertMetric.values or comparator not in Comparator.values:
            return Response(
                {"detail": "Invalid metric or comparator."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            threshold = float(request.data.get("threshold"))
        except (TypeError, ValueError):
            return Response(
                {"detail": "threshold must be a number."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        rule = AlertRule.objects.create(
            store=self.get_store(),
            metric=metric,
            comparator=comparator,
            threshold=threshold,
            subject=str(request.data.get("subject", "")).strip()[:120],
        )
        return Response(_rule_dict(rule), status=status.HTTP_201_CREATED)


class RuleDetailView(AlertView):
    def delete(self, request, store_id, rule_id):
        AlertRule.objects.filter(store=self.get_store(), pk=rule_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    def patch(self, request, store_id, rule_id):
        rule = AlertRule.objects.filter(store=self.get_store(), pk=rule_id).first()
        if rule is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if "active" in request.data:
            rule.active = bool(request.data["active"])
            rule.save(update_fields=["active"])
        return Response(_rule_dict(rule))


class TriggeredView(AlertView):
    def get(self, request, store_id):
        alerts = TriggeredAlert.objects.filter(store=self.get_store()).select_related(
            "rule"
        )[:100]
        return Response(
            {
                "alerts": [
                    {
                        "id": a.pk,
                        "metric": a.rule.metric,
                        "message": a.message,
                        "observed": a.observed,
                        "threshold": a.threshold,
                        "created_at": a.created_at,
                    }
                    for a in alerts
                ]
            }
        )

    def post(self, request, store_id):
        """Manual evaluation (also runs daily via Celery Beat)."""
        created = engine.evaluate_alerts(self.get_store())
        return Response({"created": created})
