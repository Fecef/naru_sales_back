"""End-to-end ingestion tests: upload -> mapping confirmation -> processing.

Celery runs eagerly in tests, so the pipeline executes inline with the API
calls, exercising the exact production code path.
"""

import io

import pytest

from ingestion.models import Customer, DatasetVersion, Order, Upload

pytestmark = pytest.mark.django_db

NUVEMSHOP_CSV = """\
Número do pedido,Data do pedido,Nome do comprador,CPF/CNPJ,E-mail,Telefone,SKU,Nome do produto,Quantidade,Preço unitário,Valor total,Canal
1001,05/01/2026 10:00,Ana Souza,529.982.247-25,ana@example.com,(11) 98888-7777,CAFE-500,Cafe Torrado 500g,2,"R$ 39,90","R$ 79,80",nuvemshop
1001,05/01/2026 10:00,Ana Souza,529.982.247-25,ana@example.com,(11) 98888-7777,FILTRO-01,Filtro de Papel,1,"R$ 10,00","R$ 10,00",nuvemshop
1002,10/01/2026 09:00,Bruno Lima,111.444.777-35,bruno@example.com,(21) 96666-5555,CAFE-500,Cafe Torrado 500g,1,"R$ 39,90","R$ 39,90",mercadolivre
1003,15/02/2026 18:20,Ana S.,,ana@example.com,(21) 97777-6666,CAFE-500,Cafe Torrado 500g,1,"R$ 39,90","R$ 39,90",shopify
1004,data invalida,Carla Dias,,carla@example.com,,CAFE-500,Cafe Torrado 500g,1,"R$ 39,90","R$ 39,90",nuvemshop
1005,20/02/2026 11:00,Carlos Sem Contato,123.456.789-00,,,CAFE-500,Cafe Torrado 500g,1,"R$ 39,90","R$ 39,90",nuvemshop
"""


@pytest.fixture
def media_tmp(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


def upload_csv(client, store, content: str, name="pedidos.csv"):
    file = io.BytesIO(content.encode("utf-8"))
    file.name = name
    return client.post(f"/api/stores/{store.pk}/uploads/", {"file": file}, format="multipart")


def confirm_proposed_mapping(client, store, upload_id):
    detail = client.get(f"/api/stores/{store.pk}/uploads/{upload_id}/")
    mapping = {
        field: info["column"] for field, info in detail.data["proposed_mapping"].items()
    }
    return client.put(
        f"/api/stores/{store.pk}/uploads/{upload_id}/mapping/",
        {"mapping": mapping},
        format="json",
    )


def test_full_pipeline_nuvemshop_fixture(make_tenant, media_tmp):
    _, _, store, client = make_tenant()

    response = upload_csv(client, store, NUVEMSHOP_CSV)
    assert response.status_code == 202
    upload_id = response.data["job_id"]

    # Pauses for mapping confirmation (spec: never silently applied).
    detail = client.get(f"/api/stores/{store.pk}/uploads/{upload_id}/")
    assert detail.data["status"] == "needs_mapping"
    assert detail.data["proposed_mapping"]["cpf"]["column"] == "CPF/CNPJ"

    response = confirm_proposed_mapping(client, store, upload_id)
    assert response.status_code == 200

    detail = client.get(f"/api/stores/{store.pk}/uploads/{upload_id}/")
    assert detail.data["status"] == "completed"
    assert detail.data["row_count"] == 6
    assert detail.data["invalid_row_count"] == 2  # bad date + no identifier

    version = DatasetVersion.active_for(store)
    assert version is not None

    # Ana's two channels merged via email; Bruno separate.
    customers = Customer.objects.filter(dataset_version=version)
    assert customers.count() == 2
    ana = customers.get(cpf="52998224725")
    assert ana.email == "ana@example.com"
    assert ana.orders_count == 2
    assert ana.merge_log  # audit trail records the merge
    assert Order.objects.filter(dataset_version=version).count() == 3

    # Order 1001 groups two item rows into one order with summed total.
    order_1001 = Order.objects.get(dataset_version=version, external_id="1001")
    assert str(order_1001.total) == "89.80"
    assert order_1001.items.count() == 2


def test_error_report_lists_flagged_rows(make_tenant, media_tmp):
    _, _, store, client = make_tenant()
    upload_id = upload_csv(client, store, NUVEMSHOP_CSV).data["job_id"]
    confirm_proposed_mapping(client, store, upload_id)

    report = client.get(f"/api/stores/{store.pk}/uploads/{upload_id}/errors/")
    assert report.status_code == 200
    body = report.content.decode()
    assert "invalid_order_date" in body
    assert "missing_customer_identifier" in body
    assert "invalid_cpf" in body


def test_failed_upload_preserves_previous_version(make_tenant, media_tmp):
    _, _, store, client = make_tenant()
    first_id = upload_csv(client, store, NUVEMSHOP_CSV).data["job_id"]
    confirm_proposed_mapping(client, store, first_id)
    first_version = DatasetVersion.active_for(store)
    assert first_version is not None

    # Second upload: same columns, but every row invalid -> pipeline fails.
    broken = NUVEMSHOP_CSV.split("\n")[0] + "\n" + (
        "9001,not-a-date,X,,,,SKU-9,Item,1,10,10,web\n"
    )
    second_id = upload_csv(client, store, broken).data["job_id"]
    confirm_proposed_mapping(client, store, second_id)

    detail = client.get(f"/api/stores/{store.pk}/uploads/{second_id}/")
    assert detail.data["status"] == "failed"
    assert DatasetVersion.active_for(store).pk == first_version.pk


def test_unsupported_file_rejected(make_tenant, media_tmp):
    _, _, store, client = make_tenant()
    file = io.BytesIO(b"whatever")
    file.name = "orders.txt"
    response = client.post(
        f"/api/stores/{store.pk}/uploads/", {"file": file}, format="multipart"
    )
    assert response.status_code == 400
    assert Upload.objects.count() == 0


def test_uploads_scoped_per_store(make_tenant, media_tmp):
    _, _, store_a, client_a = make_tenant(email="a@x.com")
    _, _, store_b, client_b = make_tenant(email="b@x.com")
    upload_id = upload_csv(client_a, store_a, NUVEMSHOP_CSV).data["job_id"]
    # Other tenant cannot see the upload through their own store or A's store.
    assert client_b.get(f"/api/stores/{store_a.pk}/uploads/{upload_id}/").status_code == 404
    assert client_b.get(f"/api/stores/{store_b.pk}/uploads/{upload_id}/").status_code == 404
