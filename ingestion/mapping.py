"""Fuzzy column mapping: uploaded headers -> canonical order schema.

Two signals are combined per (column, canonical field) pair:
- header similarity against pt-BR/en synonym dictionaries
- content-based type detection over a sample of values (CPF, email, phone,
  date, currency)

The best-scoring column wins each canonical field. Required fields below
MAPPING_CONFIDENCE_THRESHOLD are never auto-applied — the upload pauses in
`needs_mapping` for merchant confirmation.
"""

import re
import unicodedata

# Canonical fields. `identifier` fields satisfy the customer-identity
# requirement collectively (at least one must be mapped).
CANONICAL_FIELDS = {
    "order_id": {"required": True},
    "order_date": {"required": True},
    "customer_name": {"required": False},
    "cpf": {"required": False, "identifier": True},
    "email": {"required": False, "identifier": True},
    "phone": {"required": False, "identifier": True},
    "sku": {"required": True},
    "product_name": {"required": False},
    "category": {"required": False},
    "quantity": {"required": False},
    "unit_price": {"required": False},
    "total": {"required": True},
    "channel": {"required": False},
}

SYNONYMS: dict[str, list[str]] = {
    "order_id": [
        "order id", "order number", "pedido", "numero do pedido", "n pedido",
        "id do pedido", "codigo do pedido", "order", "id venda", "venda",
        "numero da venda", "transaction id", "name",  # Shopify exports use "Name" (#1001)
    ],
    "order_date": [
        "order date", "date", "data", "data do pedido", "data da venda",
        "data da compra", "created at", "criado em", "paid at", "data pagamento",
    ],
    "customer_name": [
        "customer name", "customer", "cliente", "nome", "nome do cliente",
        "comprador", "nome do comprador", "billing name", "buyer",
    ],
    "cpf": [
        "cpf", "cpf cnpj", "cpf/cnpj", "documento", "doc", "document",
        "numero do documento", "tax id",
    ],
    "email": [
        "email", "e-mail", "email do cliente", "customer email", "e mail",
    ],
    "phone": [
        "phone", "telefone", "celular", "whatsapp", "fone", "telephone",
        "billing phone", "telefone do cliente", "mobile",
    ],
    "sku": [
        "sku", "codigo do produto", "codigo", "reference", "referencia",
        "lineitem sku", "product code", "id do produto", "mlb", "item id",
    ],
    "product_name": [
        "product", "produto", "product name", "nome do produto", "item",
        "lineitem name", "titulo do anuncio", "titulo", "descricao",
    ],
    "category": [
        "category", "categoria", "product category", "categoria do produto",
    ],
    "quantity": [
        "quantity", "quantidade", "qtd", "qty", "lineitem quantity", "unidades",
    ],
    "unit_price": [
        "unit price", "preco unitario", "preco", "price", "valor unitario",
        "lineitem price",
    ],
    "total": [
        "total", "valor total", "total do pedido", "valor da venda", "amount",
        "valor", "receita", "total da venda", "subtotal",
    ],
    "channel": [
        "channel", "canal", "canal de venda", "origem", "source", "marketplace",
        "plataforma",
    ],
}

_CPF_RE = re.compile(r"^\d{3}\.?\d{3}\.?\d{3}-?\d{2}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^\+?[\d\s()\-]{8,20}$")
_DATE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4})([ T].*)?$"
)
_CURRENCY_RE = re.compile(r"^(r\$\s*)?-?\d{1,3}([.,]\d{3})*([.,]\d{1,2})?$", re.IGNORECASE)

_CONTENT_DETECTORS = {
    "cpf": _CPF_RE,
    "email": _EMAIL_RE,
    "phone": _PHONE_RE,
    "order_date": _DATE_RE,
    "total": _CURRENCY_RE,
    "unit_price": _CURRENCY_RE,
}


def _normalize_header(header: str) -> str:
    text = unicodedata.normalize("NFKD", str(header))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[_\-./]+", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def _header_score(header: str, field: str) -> float:
    norm = _normalize_header(header)
    if not norm:
        return 0.0
    best = 0.0
    for synonym in SYNONYMS[field]:
        if norm == synonym:
            return 1.0
        if synonym in norm or norm in synonym:
            best = max(best, 0.75)
        else:
            # token overlap (e.g. "data de criacao do pedido" vs "data do pedido")
            tokens_a = set(norm.split())
            tokens_b = set(synonym.split())
            overlap = len(tokens_a & tokens_b)
            if overlap:
                best = max(best, 0.5 * overlap / max(len(tokens_b), 1))
    return best


def _content_score(values: list, field: str) -> float:
    pattern = _CONTENT_DETECTORS.get(field)
    if pattern is None:
        return 0.0
    non_empty = [str(v).strip() for v in values if str(v).strip() not in ("", "nan", "None")]
    if not non_empty:
        return 0.0
    hits = sum(1 for v in non_empty if pattern.match(v))
    return hits / len(non_empty)


def propose_mapping(
    headers: list[str], sample_rows: list[dict], threshold: float
) -> tuple[dict, list[str]]:
    """Returns (proposed, unmapped_required).

    proposed: canonical_field -> {"column": header, "confidence": float}
    unmapped_required: required canonical fields (plus the identifier group)
    with no candidate at/above the threshold.
    """
    samples = {
        h: [row.get(h) for row in sample_rows][:50] for h in headers
    }
    scores: dict[str, list[tuple[float, str]]] = {}
    for field in CANONICAL_FIELDS:
        candidates = []
        has_detector = field in _CONTENT_DETECTORS
        for header in headers:
            header_score = _header_score(header, field)
            if has_detector:
                content = _content_score(samples[header], field)
                # Strong content evidence alone is enough (0.75 cap) —
                # rescues informative values behind unrecognized headers.
                score = max(0.5 * header_score + 0.5 * content, 0.75 * content)
            else:
                score = header_score
            if score > 0:
                candidates.append((round(score, 3), header))
        candidates.sort(reverse=True)
        scores[field] = candidates

    proposed: dict[str, dict] = {}
    used_columns: set[str] = set()
    # Assign greedily by confidence so one column can't claim two fields.
    assignments = sorted(
        (
            (candidates[0][0], field, candidates[0][1])
            for field, candidates in scores.items()
            if candidates
        ),
        reverse=True,
    )
    for confidence, field, column in assignments:
        if field in proposed or column in used_columns:
            # try the next unused candidate for this field
            fallback = next(
                ((c, h) for c, h in scores[field] if h not in used_columns), None
            )
            if field in proposed or fallback is None:
                continue
            confidence, column = fallback[0], fallback[1]
        proposed[field] = {"column": column, "confidence": confidence}
        used_columns.add(column)

    unmapped_required = [
        field
        for field, meta in CANONICAL_FIELDS.items()
        if meta.get("required")
        and (field not in proposed or proposed[field]["confidence"] < threshold)
    ]
    identifier_ok = any(
        field in proposed and proposed[field]["confidence"] >= threshold
        for field, meta in CANONICAL_FIELDS.items()
        if meta.get("identifier")
    )
    if not identifier_ok:
        unmapped_required.append("customer_identifier")
    return proposed, unmapped_required
