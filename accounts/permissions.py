from rest_framework import permissions

from .features import store_has_feature
from .models import Membership, MembershipRole


class FeatureRequired(permissions.BasePermission):
    """Object-agnostic plan gate. Views must define `required_feature` and
    resolve their store via `get_store()` (provided by StoreScopedMixin)."""

    message = "This feature is not available on your current plan."
    code = "plan_upgrade_required"

    def has_permission(self, request, view):
        feature = getattr(view, "required_feature", None)
        if feature is None:
            return True
        store = view.get_store()
        if store is None:
            return False
        return store_has_feature(store, feature)


class IsOrganizationOwner(permissions.BasePermission):
    """Requires an owner membership on the store's organization."""

    message = "Only organization owners can perform this action."

    def has_permission(self, request, view):
        store = view.get_store()
        if store is None:
            return False
        return Membership.objects.filter(
            user=request.user,
            organization=store.organization,
            role=MembershipRole.OWNER,
        ).exists()
