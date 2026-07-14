"""Sales anomaly detection: rolling median + MAD z-score per category/SKU.

Detection is fully deterministic; the LLM (when configured and within quota)
only writes the human-readable summary — otherwise a deterministic summary
is used.
"""

import logging

import numpy as np
import pandas as pd

from accounts.models import Store
from ingestion.models import DatasetVersion, OrderItem

from . import llm, quota
from .models import Anomaly
from .quota import QuotaExceeded

logger = logging.getLogger(__name__)

Z_THRESHOLD = 3.5
MIN_WEEKS = 6


def _weekly_series(version: DatasetVersion) -> pd.DataFrame:
    rows = pd.DataFrame.from_records(
        OrderItem.objects.filter(order__dataset_version=version).values(
            "order__date", "total", "product__sku", "product__category"
        )
    ).rename(
        columns={
            "order__date": "date",
            "product__sku": "sku",
            "product__category": "category",
        }
    )
    if rows.empty:
        return rows
    rows["date"] = pd.to_datetime(rows["date"], utc=True)
    rows["total"] = rows["total"].astype(float)
    rows["week"] = rows["date"].dt.to_period("W").dt.start_time
    return rows


def _detect(series: pd.Series) -> list[tuple[pd.Timestamp, float, float, float]]:
    """Returns (week, observed, baseline, z) for anomalous weeks."""
    if len(series) < MIN_WEEKS:
        return []
    anomalies = []
    values = series.sort_index()
    for i in range(MIN_WEEKS - 1, len(values)):
        window = values.iloc[max(0, i - 8) : i]
        if len(window) < MIN_WEEKS - 1:
            continue
        median = float(np.median(window))
        mad = float(np.median(np.abs(window - median)))
        scale = 1.4826 * mad if mad > 0 else max(abs(median), 1.0) * 0.1
        z = (float(values.iloc[i]) - median) / scale
        if abs(z) >= Z_THRESHOLD:
            anomalies.append((values.index[i], float(values.iloc[i]), median, z))
    return anomalies


def _summary(store: Store, subject: str, observed: float, baseline: float, z: float) -> str:
    direction = "acima" if z > 0 else "abaixo"
    deterministic = (
        f"Vendas de {subject} ficaram {direction} do padrão: "
        f"R$ {observed:,.2f} contra baseline de R$ {baseline:,.2f} (z={z:.1f})."
    )
    try:
        quota.consume(store, "explanations")
        return llm.generate(
            "Resuma em uma frase (pt-BR), para um lojista, esta anomalia de vendas: "
            + deterministic
        ).strip()
    except (llm.LLMNotConfigured, QuotaExceeded, Exception) as exc:  # noqa: BLE001
        logger.debug("Anomaly summary fallback: %s", exc)
        return deterministic


def detect_anomalies(store: Store) -> int:
    version = DatasetVersion.active_for(store)
    if version is None:
        return 0
    rows = _weekly_series(version)
    if rows.empty:
        return 0

    created = 0
    groupings = [("category", "category"), ("sku", "sku")]
    for subject_type, column in groupings:
        grouped = rows.groupby([column, "week"])["total"].sum()
        for subject in grouped.index.get_level_values(0).unique():
            if not subject:
                continue
            series = grouped.loc[subject]
            if isinstance(series, float):
                continue
            for week, observed, baseline, z in _detect(series):
                _, was_created = Anomaly.objects.get_or_create(
                    store=store,
                    subject_type=subject_type,
                    subject=str(subject)[:120],
                    period_start=week.date(),
                    defaults={
                        "period_end": (week + pd.Timedelta(days=6)).date(),
                        "observed": round(observed, 2),
                        "baseline": round(baseline, 2),
                        "z_score": round(z, 2),
                        "direction": "up" if z > 0 else "down",
                        "summary": _summary(store, str(subject), observed, baseline, z),
                    },
                )
                created += int(was_created)
    return created
