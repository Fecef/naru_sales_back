"""Hybrid recommendations: item-based collaborative filtering ranks,
the LLM only explains. Rankings are deterministic and reproducible."""

import numpy as np
import pandas as pd

from accounts.models import Store
from ingestion.models import DatasetVersion, OrderItem
from insights.models import RFMScore

from . import llm, quota
from .models import ExplanationCache, Recommendation

TOP_N = 5


def compute_recommendations(version: DatasetVersion) -> int:
    """Item-item cosine similarity over the binary customer x product matrix;
    per customer, unowned products scored by summed similarity to owned ones."""
    rows = pd.DataFrame.from_records(
        OrderItem.objects.filter(order__dataset_version=version).values(
            "order__customer_id", "product_id"
        )
    ).rename(columns={"order__customer_id": "customer_id"})
    Recommendation.objects.filter(dataset_version=version).delete()
    if rows.empty:
        return 0

    matrix = pd.crosstab(rows["customer_id"], rows["product_id"]).clip(upper=1)
    if matrix.shape[1] < 2:
        return 0
    values = matrix.to_numpy(dtype=float)
    norms = np.linalg.norm(values, axis=0)
    norms[norms == 0] = 1.0
    similarity = (values.T @ values) / np.outer(norms, norms)
    np.fill_diagonal(similarity, 0.0)

    # Co-purchase confidence for grounding explanations:
    # P(buy j | bought i) = co-count / count(i)
    co_counts = values.T @ values
    owners = values.sum(axis=0)

    products = list(matrix.columns)
    recommendations = []
    for row_index, customer_id in enumerate(matrix.index):
        owned = values[row_index] > 0
        scores = similarity[owned].sum(axis=0)
        scores[owned] = -1.0  # never recommend what they already buy
        top = np.argsort(scores)[::-1][:TOP_N]
        rank = 0
        for product_index in top:
            if scores[product_index] <= 0:
                break
            rank += 1
            owned_indexes = np.where(owned)[0]
            best_anchor = owned_indexes[
                int(np.argmax(similarity[owned_indexes, product_index]))
            ]
            anchor_owners = owners[best_anchor]
            confidence = (
                co_counts[best_anchor, product_index] / anchor_owners
                if anchor_owners
                else 0.0
            )
            recommendations.append(
                Recommendation(
                    store=version.store,
                    dataset_version=version,
                    customer_id=int(customer_id),
                    product_id=int(products[product_index]),
                    rank=rank,
                    score=round(float(scores[product_index]), 4),
                    support_stats={
                        "anchor_product_id": int(products[best_anchor]),
                        "co_purchase_rate": round(float(confidence), 4),
                    },
                )
            )
    Recommendation.objects.bulk_create(recommendations, batch_size=2000)
    return len(recommendations)


EXPLAIN_PROMPT = """Explique em uma frase curta (pt-BR), para um lojista, por que o produto
"{product}" é recomendado para clientes do segmento "{segment}" que compram
"{anchor}". Dado real: {rate}% de quem compra "{anchor}" também compra
"{product}". Baseie-se apenas nesse dado. Responda apenas a frase."""


def explanation_for(store: Store, recommendation: Recommendation) -> str:
    """LLM explanation grounded in CF stats, cached per (segment, product)."""
    segment_row = (
        RFMScore.objects.filter(
            dataset_version=recommendation.dataset_version,
            customer=recommendation.customer,
        )
        .values_list("segment", flat=True)
        .first()
    )
    segment = segment_row or "geral"
    cached = ExplanationCache.objects.filter(
        store=store, segment=segment, product=recommendation.product
    ).first()
    if cached:
        return cached.text

    from ingestion.models import Product

    anchor = Product.objects.filter(
        pk=recommendation.support_stats.get("anchor_product_id")
    ).first()
    rate = round(recommendation.support_stats.get("co_purchase_rate", 0) * 100)
    quota.consume(store, "explanations")
    text = llm.generate(
        EXPLAIN_PROMPT.format(
            product=recommendation.product.name or recommendation.product.sku,
            segment=segment,
            anchor=(anchor.name or anchor.sku) if anchor else "outros produtos",
            rate=rate,
        )
    ).strip()
    ExplanationCache.objects.update_or_create(
        store=store,
        segment=segment,
        product=recommendation.product,
        defaults={"text": text},
    )
    return text
