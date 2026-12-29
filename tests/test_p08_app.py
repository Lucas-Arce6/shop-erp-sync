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


@pytest.mark.parametrize(
    ("lines", "item"),
    [
        ([{"sku": "TNT-101"}, {"sku": "SPK-001"}], "TNT-101"),
        ([{"sku": ""}], None),
        ([{"sku": None}], None),
        ([{"sku": 7}], None),
        ([{"sku": "A\nB" + "x" * 500}], None),
        ([{}], None),
        ([], None),
        (["hola"], None),
        ("hola", None),
        (None, None),
    ],
)
def test_the_notice_says_what_was_bought(web, notebook, lines, item):
    """Para mostrar la ficha con su dibujo mientras espera. Si viene raro, el pedido se anota igual."""
    assert tell(web, json.dumps({"id": 42, "line_items": lines})) == 200
    [row] = notebook.board()["waiting"]
    assert (row["order"], row["item"]) == (42, item)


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


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("Le cobré $\u00a012.900", "Le cobré $ 12.900"),
        ("S00012\tcargado\n a mano ", "S00012 cargado a mano"),
        ("Listo \U0001f468\u200d\U0001f527", "Listo \U0001f468\U0001f527"),
    ],
)
def test_what_a_person_pastes_is_accepted(web, notebook, typed, kept):
    """De una planilla o de Odoo vienen espacios raros que no se ven: no es motivo para decir que no."""
    notebook.product_problems({"TNT-101": ("no_price", {})}, night=False)
    path = "/api/products/TNT-101/close"
    assert web.post(path, json={"note": "\u200d\u200d"}).status_code == 422  # no dice nada
    assert web.post(path, json={"note": typed}).status_code == 200
    [told] = [row for row in notebook.board()["recent"] if row["what"] == "product_closed"]
    assert told["facts"]["note"] == kept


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


# --- La página ---------------------------------------------------------------------------------


@pytest.fixture
def paged(notebook, tmp_path) -> TestClient:
    """El hub con la página armada al lado, y un secreto justo afuera de su carpeta."""
    page = tmp_path / "dist"
    (page / "assets").mkdir(parents=True)
    (page / "index.html").write_text("<h1>El tablero</h1>", "utf-8")
    (page / "assets" / "index-abc.js").write_text("1", "utf-8")
    (page / "icon.svg").write_text("<svg/>", "utf-8")
    (tmp_path / "secret.txt").write_text(SECRET, "utf-8")
    app = create_app(notebook, SECRET, page=page)
    return TestClient(app, base_url="http://127.0.0.1:8090", raise_server_exceptions=False)


def test_the_page_loads_only_its_own_files(paged):
    page = paged.get("/")
    assert (page.status_code, page.text) == (200, "<h1>El tablero</h1>")
    rules = page.headers["content-security-policy"]
    assert "default-src 'none'" in rules and "frame-ancestors 'none'" in rules
    assert "unsafe" not in rules and "http" not in rules and "*" not in rules
    assert paged.get("/assets/index-abc.js").text == "1"
    assert paged.get("/icon.svg").headers["content-type"].startswith("image/svg")
    # La API sigue con las suyas: ahí hay textos que escribió un cliente.
    api = paged.get("/api/board").headers["content-security-policy"]
    assert api == "default-src 'none'; frame-ancestors 'none'"


def test_what_never_changes_is_kept_and_the_rest_is_asked_again(paged):
    """Los archivos llevan en el nombre una huella de lo que tienen adentro."""
    assert "immutable" in paged.get("/assets/index-abc.js").headers["cache-control"]
    for path in ("/", "/icon.svg", "/api/board", "/assets/no-esta.js"):
        assert paged.get(path).headers["cache-control"] == "no-store"


def test_without_the_page_the_api_still_works(notebook, tmp_path):
    app = create_app(notebook, SECRET, page=tmp_path / "no-esta")
    web = TestClient(app, base_url="http://127.0.0.1:8090")
    assert web.get("/").status_code == 404
    assert web.get("/api/board").status_code == 200


@pytest.mark.parametrize(
    "path",
    [
        "/%2e%2e/secret.txt",
        "/..%2fsecret.txt",
        "/assets/%2e%2e/%2e%2e/secret.txt",
        "/assets/..%5c..%5csecret.txt",
        "/assets/%2e%2e%2f%2e%2e%2fsecret.txt",
        "/secret.txt",
        "/run_hub.py",
        "/assets/",
        "/assets",
    ],
)
def test_a_file_outside_the_page_is_not_served(paged, path):
    answer = paged.get(path, follow_redirects=False)
    assert answer.status_code in (307, 404) and SECRET not in answer.text


def test_other_sites_cannot_open_the_page(paged):
    assert paged.get("/", headers={"Host": "evil.test"}).status_code == 400
