"""Segment-personalized campaign copy (WhatsApp-oriented).

Prompts carry aggregate segment statistics only — never CPF, phone, email or
full names. Output is a draft for merchant review; nothing is ever sent.
"""

import json
import re

from django.db.models import Avg, Count

from accounts.models import Store
from ingestion.models import DatasetVersion
from insights.models import ChurnRisk, CustomerLTV, RFMScore

from . import llm, quota
from .models import CampaignCopy

PROMPT = """Você escreve mensagens curtas de WhatsApp para clientes de e-commerce no Brasil.

Contexto do segmento "{segment}":
{stats}

Oferta do lojista: {offer}
Tom desejado: {tone}

Regras:
- 3 variações de mensagem, cada uma com no máximo 300 caracteres.
- Use o placeholder {{primeiro_nome}} para personalização (nunca outro dado pessoal).
- Inclua uma chamada para ação clara. Emojis com moderação.
- Responda APENAS com um array JSON de 3 strings.
"""


def _segment_stats(store: Store, segment: str) -> dict:
    version = DatasetVersion.active_for(store)
    if version is None:
        return {}
    scores = RFMScore.objects.filter(dataset_version=version, segment=segment)
    customer_ids = scores.values_list("customer_id", flat=True)
    ltv = CustomerLTV.objects.filter(customer_id__in=customer_ids).aggregate(v=Avg("ltv"))["v"]
    churn = (
        ChurnRisk.objects.filter(customer_id__in=customer_ids)
        .values("level")
        .annotate(n=Count("id"))
    )
    return {
        "customers": scores.count(),
        "avg_ltv": round(float(ltv), 2) if ltv is not None else None,
        "churn_levels": {c["level"]: c["n"] for c in churn},
    }


def _parse_variants(raw: str) -> list[str]:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(.+?)```", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return [str(v) for v in parsed][:3]
    except json.JSONDecodeError:
        pass
    # Fallback: split lines that look like messages.
    lines = [l.strip("-• ").strip() for l in text.splitlines() if l.strip()]
    return lines[:3]


def generate_campaign_copy(
    store: Store, segment: str, offer: str = "", tone: str = ""
) -> CampaignCopy:
    quota.consume(store, "campaign_copy")
    stats = _segment_stats(store, segment)
    raw = llm.generate(
        PROMPT.format(
            segment=segment,
            stats=json.dumps(stats, ensure_ascii=False),
            offer=offer or "nenhuma oferta específica",
            tone=tone or "amigável e direto",
        )
    )
    variants = _parse_variants(raw)
    return CampaignCopy.objects.create(
        store=store, segment=segment, tone=tone, offer=offer, variants=variants
    )
