"""Export payload builders. The platform never sends messages itself: these
produce WhatsApp Business API-compatible payloads, email-marketing rows, and
CSV downloads for the merchant's own channels."""

import csv
import io

from accounts.models import Store
from ingestion.models import Customer, DatasetVersion
from insights.models import RFMScore


def _first_name(name: str) -> str:
    return name.split()[0].title() if name.strip() else "Cliente"


def segment_customers(store: Store, segment: str) -> list[Customer]:
    version = DatasetVersion.active_for(store)
    if version is None:
        return []
    ids = RFMScore.objects.filter(dataset_version=version, segment=segment).values_list(
        "customer_id", flat=True
    )
    return list(Customer.objects.filter(pk__in=ids))


def whatsapp_payload(customers: list[Customer], message: str) -> dict:
    """WhatsApp Business API-shaped: one entry per target with E.164 phone.
    Customers without a phone are listed separately so nothing silently drops."""
    targets = []
    skipped = []
    for customer in customers:
        if not customer.phone:
            skipped.append({"customer_id": customer.pk, "reason": "no_phone"})
            continue
        first_name = _first_name(customer.name)
        targets.append(
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": customer.phone,  # already E.164
                "type": "text",
                "text": {"body": message.replace("{primeiro_nome}", first_name)},
            }
        )
    return {"targets": targets, "skipped": skipped}


def email_payload(customers: list[Customer], subject: str, message: str) -> dict:
    targets = []
    skipped = []
    for customer in customers:
        if not customer.email:
            skipped.append({"customer_id": customer.pk, "reason": "no_email"})
            continue
        first_name = _first_name(customer.name)
        targets.append(
            {
                "to": customer.email,
                "subject": subject,
                "body": message.replace("{primeiro_nome}", first_name),
            }
        )
    return {"targets": targets, "skipped": skipped}


def actions_csv(actions: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["customer_id", "customer_name", "action", "impact", "signals"])
    for action in actions:
        writer.writerow(
            [
                action["customer_id"],
                action["customer_name"],
                action["action"],
                action["impact"],
                action["signals"],
            ]
        )
    return buffer.getvalue()


def campaign_csv(customers: list[Customer], message: str) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["customer_id", "first_name", "phone_e164", "email", "message"])
    for customer in customers:
        first_name = _first_name(customer.name)
        writer.writerow(
            [
                customer.pk,
                first_name,
                customer.phone,
                customer.email,
                message.replace("{primeiro_nome}", first_name),
            ]
        )
    return buffer.getvalue()
