"""Store scoping for all tenant data access.

Every store-scoped endpoint lives under /api/stores/<store_id>/... and mixes
in StoreScopedMixin, which resolves the store only through the requesting
user's memberships. A store outside the user's organizations behaves exactly
like a nonexistent one (404), so tenancy is enforced before any queryset runs.
"""

from django.http import Http404

from .models import Store


class StoreScopedMixin:
    """Resolves `self.store` from the `store_id` URL kwarg, restricted to
    stores the authenticated user has a membership for."""

    store_url_kwarg = "store_id"

    def get_store(self) -> Store | None:
        if getattr(self, "_store", None) is not None:
            return self._store
        user = self.request.user
        if not user or not user.is_authenticated:
            return None
        store_id = self.kwargs.get(self.store_url_kwarg)
        self._store = (
            Store.objects.select_related("organization")
            .filter(pk=store_id, organization__memberships__user=user)
            .first()
        )
        return self._store

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if self.kwargs.get(self.store_url_kwarg) is not None and self.get_store() is None:
            raise Http404("Store not found")

    def scoped(self, queryset):
        """Filter any store-owned queryset to the resolved store."""
        return queryset.filter(store=self.get_store())
