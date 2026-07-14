"""Plan-tier feature flags.

Single source of truth for what each plan can do. Enforced server-side in
DRF permissions (`accounts.permissions.FeatureRequired`) and in Celery tasks
(`require_feature`) — frontend gating is cosmetic only.
"""

from .models import Organization, PlanTier, Store


class Feature:
    # Free tier
    RFM = "rfm"
    COHORTS = "cohorts"
    UPLOADS = "uploads"
    # Paid tier
    REPURCHASE_CYCLES = "repurchase_cycles"
    BASKET_ANALYSIS = "basket_analysis"
    LTV = "ltv"
    CHURN_RULES = "churn_rules"
    TEXT_TO_SQL = "text_to_sql"
    CAMPAIGN_COPY = "campaign_copy"
    RECOMMENDATIONS = "recommendations"
    ANOMALY_DETECTION = "anomaly_detection"
    ACTIVATION = "activation"
    API_INTEGRATIONS = "api_integrations"
    # Premium (paid) extras
    PREDICTIVE_CHURN = "predictive_churn"
    # White-label extras
    MULTI_STORE = "multi_store"
    BRANDING = "branding"


_FREE = {Feature.UPLOADS, Feature.RFM, Feature.COHORTS}
_PAID = _FREE | {
    Feature.REPURCHASE_CYCLES,
    Feature.BASKET_ANALYSIS,
    Feature.LTV,
    Feature.CHURN_RULES,
    Feature.TEXT_TO_SQL,
    Feature.CAMPAIGN_COPY,
    Feature.RECOMMENDATIONS,
    Feature.ANOMALY_DETECTION,
    Feature.ACTIVATION,
    Feature.API_INTEGRATIONS,
    Feature.PREDICTIVE_CHURN,
}
_WHITE_LABEL = _PAID | {Feature.MULTI_STORE, Feature.BRANDING}

PLAN_FEATURES: dict[str, frozenset[str]] = {
    PlanTier.FREE: frozenset(_FREE),
    PlanTier.PAID: frozenset(_PAID),
    PlanTier.WHITE_LABEL: frozenset(_WHITE_LABEL),
}


def features_for(organization: Organization) -> frozenset[str]:
    return PLAN_FEATURES.get(organization.plan, PLAN_FEATURES[PlanTier.FREE])


def org_has_feature(organization: Organization, feature: str) -> bool:
    return feature in features_for(organization)


def store_has_feature(store: Store, feature: str) -> bool:
    return org_has_feature(store.organization, feature)


class FeatureNotAvailable(Exception):
    """Raised by background tasks when a store's plan lacks a feature."""

    def __init__(self, feature: str):
        self.feature = feature
        super().__init__(f"Plan does not include feature: {feature}")


def require_feature(store: Store, feature: str) -> None:
    """Guard for Celery tasks: raise before any gated (esp. LLM) work runs."""
    if not store_has_feature(store, feature):
        raise FeatureNotAvailable(feature)
