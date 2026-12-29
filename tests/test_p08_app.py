"""La ventanilla: qué avisos se aceptan, y lo que se puede ver y pedir desde esta compu."""

import base64
import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from hub.app import MAX_BODY, create_app
from hub.notebook import Visit

SECRET = "un-secreto-de-los-tests-nada-mas"
NOTICE = json.dumps({"id": 42, "status": "processing", "billing": {"email": "ana@mail.test"}})


@pytest.fixture
def web(notebook) -> TestClient:
    app = create_app(notebook, SECRET)
    return TestClient(app, base_url="http://hub:8090", raise_server_exceptions=False)


def seal(body: str, secret: str = SECRET) -> str:
    return base64.b64encode(hmac.digest(secret.encode(), body.encode(), hashlib.sha256)).decode()


def tell(web: TestClient, body: str = NOTICE, **headers) -> int:
    sent = {"X-WC-Webhook-Topic": "order.updated", "X-WC-Webhook-Signature": seal(body)}
    sent |= {f"X-WC-Webhook-{name.title()}": value for name, value in headers.items()}
    sent = {name: value for name, value in sent.items() if value is not None}
    return web.post("/shop/notices", content=body, headers=sent).status_code


def waiting(notebook) -> list[int]:
    return [row["order"] for row in notebook.board()["waiting"]]


def test_a_signed_notice_is_written_down(web, notebook):
    assert tell(web) == 200
    assert waiting(notebook) == [42]
    with notebook.engine.connect() as connection:
        saved = connection.exec_driver_sql("SELECT order_id, topic FROM notices").all()
    assert [tuple(row) for row in saved] == [(42, "order.updated")]  # y nada del cliente


@pytest.mark.parametrize("signature", [None, "", "no", "ñ", seal(NOTICE, "otro"), seal("otro")])
def test_a_false_notice_leaves_nothing(web, notebook, signature):
    if signature == "ñ":
        signature = signature.encode()
    assert tell(web, signature=signature) == 401
    assert waiting(notebook) == []


def test_the_test_message_gets_a_yes(web, notebook):
    """Al dar de alta un aviso, la tienda prueba la dirección con esto, sin firmar. Si se le contesta
    mal, no lo da de alta."""
    assert tell(web, "webhook_id=1", signature=None) == 200
    assert tell(web, "webhook_id=1&id=42", signature=None) == 401
    assert waiting(notebook) == []


@pytest.mark.parametrize("body", ["", "hola", "[]", "{}", '{"id": "42"}', '{"id": true}'])
def test_signed_but_without_an_order(web, notebook, body):
    assert tell(web, body) == 400
    assert waiting(notebook) == []


@pytest.mark.parametrize("order_id", [0, -1, 2**31, 10**30])
def test_an_order_number_that_cannot_be(web, notebook, order_id):
    assert tell(web, json.dumps({"id": order_id})) == 400
    assert web.post(f"/api/orders/{order_id}/again").status_code == 422


def test_too_big_is_refused(web, notebook):
    assert tell(web, NOTICE + " " * MAX_BODY) == 413
    assert waiting(notebook) == []


def test_other_sites_cannot_use_it(web, notebook):
    notebook.notice(42, "order.created")
    path = "/api/orders/42/again"
    assert web.post(path, headers={"Origin": "https://evil.test"}).status_code == 403
    assert web.post(path, headers={"Host": "evil.test"}).status_code == 400
    assert web.post(path, headers={"Origin": "http://127.0.0.1:8090"}).status_code == 200


@pytest.fixture
def no_base(notebook, monkeypatch, tmp_path):
    """El cuaderno se queda sin su base."""
    lost = tmp_path / "no" / "existe.db"
    monkeypatch.setattr(notebook, "engine", create_engine(f"sqlite:///{lost.as_posix()}"))


def test_without_the_notebook_it_says_so(web, no_base):
    assert tell(web) == 503  # la tienda ve que falló, y el repaso lo va a encontrar
    assert web.get("/api/board").status_code == 503


def test_a_person_sees_the_board_and_closes_a_case(web, notebook):
    notebook.notice(42, "order.created")
    with notebook.take() as job:
        job.done(Visit("new", reason="unknown_code", facts={"codes": ["LAMP-X"]}))
    [case] = web.get("/api/board").json()["cases"]
    assert (case["order"], case["reason"]) == (42, "unknown_code")
    assert web.post("/api/orders/42/close", json={"note": "  "}).status_code == 422
    assert web.post("/api/orders/42/close", json={"note": "Ya está"}).status_code == 200
    assert web.post("/api/orders/42/close", json={"note": "Ya está"}).status_code == 404
    path = "/api/orders/42/again"
    assert web.post(path).status_code == 409  # lo resolvió una persona: hay que decirlo aparte
    plain = {"Content-Type": "text/plain"}  # lo único que otra página puede mandar sin permiso
    assert web.post(path, content='{"load": true}', headers=plain).status_code == 422
    assert waiting(notebook) == []
    assert web.post(path, json={"load": True}).status_code == 200
    assert web.post("/api/orders/43/again").status_code == 404
    assert waiting(notebook) == [42]


def test_healthy(web):
    assert web.get("/healthz").status_code == 200


def test_not_healthy_without_the_notebook(web, no_base):
    assert web.get("/healthz").status_code == 503


def test_a_short_secret_is_not_accepted(notebook):
    with pytest.raises(ValueError, match="make_keys"):
        create_app(notebook, "corta")


def test_a_person_closes_a_product(web, notebook):
    notebook.product_problems({"A/B 1": ("no_price", {})}, night=False)
    path = "/api/products/A%2FB%201/close"
    assert web.post(path, json={"note": "  "}).status_code == 422
    assert web.post(path, json={"note": "Ya está"}).json() == {"product": "A/B 1"}
    assert web.post(path, json={"note": "Ya está"}).status_code == 404
    assert web.post(f"/api/products/{'x' * 300}/close", json={"note": "x"}).status_code == 422


def test_a_person_asks_for_a_check(web, notebook):
    assert not notebook.check_wanted()
    assert web.post("/api/check").status_code == 200
    assert notebook.check_wanted()
