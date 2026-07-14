from ingestion.mapping import propose_mapping

NUVEMSHOP_HEADERS = [
    "Número do pedido",
    "Data do pedido",
    "Nome do comprador",
    "CPF/CNPJ",
    "E-mail",
    "Telefone",
    "SKU",
    "Nome do produto",
    "Quantidade",
    "Preço unitário",
    "Valor total",
    "Canal",
]

NUVEMSHOP_ROWS = [
    {
        "Número do pedido": "1001",
        "Data do pedido": "05/01/2026 10:00",
        "Nome do comprador": "Ana Souza",
        "CPF/CNPJ": "529.982.247-25",
        "E-mail": "ana@example.com",
        "Telefone": "(11) 98888-7777",
        "SKU": "CAFE-500",
        "Nome do produto": "Café Torrado 500g",
        "Quantidade": "2",
        "Preço unitário": "R$ 39,90",
        "Valor total": "R$ 79,80",
        "Canal": "nuvemshop",
    }
] * 5


def test_nuvemshop_headers_fully_mapped():
    proposed, unmapped = propose_mapping(NUVEMSHOP_HEADERS, NUVEMSHOP_ROWS, 0.7)
    assert unmapped == []
    assert proposed["order_id"]["column"] == "Número do pedido"
    assert proposed["order_date"]["column"] == "Data do pedido"
    assert proposed["cpf"]["column"] == "CPF/CNPJ"
    assert proposed["email"]["column"] == "E-mail"
    assert proposed["sku"]["column"] == "SKU"
    assert proposed["total"]["column"] == "Valor total"


def test_unknown_headers_pause_for_mapping():
    headers = ["col_a", "col_b", "col_c"]
    rows = [{"col_a": "x", "col_b": "y", "col_c": "z"}] * 3
    proposed, unmapped = propose_mapping(headers, rows, 0.7)
    assert "order_id" in unmapped
    assert "customer_identifier" in unmapped


def test_content_detection_rescues_ambiguous_header():
    headers = ["pedido", "quando", "contato", "produto_ref", "valor"]
    rows = [
        {
            "pedido": "1",
            "quando": "2026-01-05",
            "contato": "ana@example.com",
            "produto_ref": "SKU-1",
            "valor": "10.00",
        }
    ] * 10
    proposed, unmapped = propose_mapping(headers, rows, 0.7)
    # "contato" is not an email synonym, but the values are all emails.
    assert proposed["email"]["column"] == "contato"
    assert "customer_identifier" not in unmapped
