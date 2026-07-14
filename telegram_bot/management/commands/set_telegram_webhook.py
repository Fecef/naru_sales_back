"""Registers (or removes) this deployment's Telegram webhook.

Usage:
    manage.py set_telegram_webhook --base-url https://api.example.com
    manage.py set_telegram_webhook --delete
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse

from telegram_bot import client


class Command(BaseCommand):
    help = "Register or delete the Telegram bot webhook for this deployment."

    def add_arguments(self, parser):
        parser.add_argument("--base-url", help="Public https base URL of this API")
        parser.add_argument("--delete", action="store_true", help="Delete the webhook")

    def handle(self, *args, **options):
        if not settings.TELEGRAM_BOT_TOKEN:
            raise CommandError("TELEGRAM_BOT_TOKEN is not set.")
        if options["delete"]:
            if client.delete_webhook() is None:
                raise CommandError("Telegram rejected deleteWebhook (see logs).")
            self.stdout.write(self.style.SUCCESS("Webhook deleted."))
            return
        if not settings.TELEGRAM_WEBHOOK_SECRET:
            raise CommandError("TELEGRAM_WEBHOOK_SECRET is not set.")
        base_url = options.get("base_url")
        if not base_url:
            raise CommandError("Provide --base-url (public https URL of this API).")
        url = base_url.rstrip("/") + reverse("telegram-webhook")
        if client.set_webhook(url, settings.TELEGRAM_WEBHOOK_SECRET) is None:
            raise CommandError("Telegram rejected setWebhook (see logs).")
        self.stdout.write(self.style.SUCCESS(f"Webhook set to {url}"))
