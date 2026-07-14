import pytest
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from accounts.models import Membership, MembershipRole, Organization, PlanTier, Store, User


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def make_tenant(db):
    """Creates (user, organization, store) with an owner membership and
    returns them plus an authenticated client."""

    def _make(email="owner@example.com", plan=PlanTier.FREE, org_type="merchant"):
        user = User.objects.create_user(email=email, password="s3cret-pass!", email_verified=True)
        org = Organization.objects.create(name=f"Org {email}", type=org_type, plan=plan)
        Membership.objects.create(user=user, organization=org, role=MembershipRole.OWNER)
        store = Store.objects.create(organization=org, name="Main store")
        client = APIClient()
        token, _ = Token.objects.get_or_create(user=user)
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        return user, org, store, client

    return _make


import datetime as dt
from decimal import Decimal

from ingestion.models import Customer, DatasetVersion, Order, OrderItem, Product


def day(n: int) -> dt.datetime:
    """Deterministic timeline: day(0) = 2026-01-01 UTC."""
    return dt.datetime(2026, 1, 1, 12, 0, tzinfo=dt.timezone.utc) + dt.timedelta(days=n)


@pytest.fixture
def make_dataset(make_tenant):
    """Builds canonical data from a compact spec:
    orders = [(customer_key, day_number, [(sku, quantity, item_total)]), ...]
    Returns (store, version, authenticated_client)."""

    counter = {"n": 0}

    def _make(orders_spec, plan="paid"):
        counter["n"] += 1
        _, _, store, client = make_tenant(email=f"merchant{counter['n']}@x.com", plan=plan)
        version = DatasetVersion.objects.create(store=store, upload=None)

        customers: dict[str, Customer] = {}
        products: dict[str, Product] = {}
        for customer_key, _, items in orders_spec:
            if customer_key not in customers:
                customers[customer_key] = Customer.objects.create(
                    store=store,
                    dataset_version=version,
                    name=f"Customer {customer_key}",
                    email=f"{customer_key}@example.com".lower(),
                )
            for sku, _, _ in items:
                if sku not in products:
                    products[sku] = Product.objects.create(
                        store=store, dataset_version=version, sku=sku, name=sku
                    )

        for i, (customer_key, day_n, items) in enumerate(orders_spec):
            total = sum(Decimal(str(t)) for _, _, t in items)
            order = Order.objects.create(
                store=store,
                dataset_version=version,
                external_id=str(1000 + i),
                customer=customers[customer_key],
                date=day(day_n),
                total=total,
            )
            for sku, qty, item_total in items:
                OrderItem.objects.create(
                    order=order,
                    product=products[sku],
                    quantity=qty,
                    total=Decimal(str(item_total)),
                )

        # Mirror what the ingestion pipeline maintains.
        for customer in customers.values():
            orders = customer.orders.all()
            customer.orders_count = orders.count()
            customer.total_spent = sum((o.total for o in orders), Decimal(0))
            customer.first_purchase_at = min(o.date for o in orders)
            customer.last_purchase_at = max(o.date for o in orders)
            customer.save()

        version.activate()
        return store, version, client

    return _make
