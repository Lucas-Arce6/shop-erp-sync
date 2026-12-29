"""Los programas de alrededor: comprar en la tienda, encontrar cada sistema y prender el hub."""

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

import local
import run_hub
import start
from buy import SAMPLE_BUYER, buy
from hub.errors import NoAnswer, Refused
from hub.shop import sign

ORDER = json.loads(Path(__file__).with_name("shop_order.json").read_text("utf-8"))


# --- Encontrar cada sistema


def test_without_the_circuit_it_says_what_to_run(monkeypatch, tmp_path):
    monkeypatch.setattr(start, "HERE", tmp_path)
    with pytest.raises(start.StartProblem, match=r"start\.py"):
        local.clients()


def test_connects_without_the_slow_name(monkeypatch, tmp_path):
    """En Windows `localhost` pierde dos segundos por conexión: se llega por 127.0.0.1. La firma, en
    cambio, va con el nombre que la tienda usa para sí misma."""
    (tmp_path / ".env").write_text("SHOP_API_KEY=ck\nSHOP_API_SECRET=cs\n", "utf-8")
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "try")
    (tmp_path / "keys" / "try").mkdir(parents=True)
    (tmp_path / "keys" / "try" / "odoo.json").write_text(
        '{"key": "k", "expires": "2027-03-28"}', "utf-8"
    )
    monkeypatch.setattr(start, "HERE", tmp_path)
    monkeypatch.setenv("SHOP_PORT", "18080")
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        return httpx.Response(200, json=ORDER if "orders" in request.url.path else [])

    client = httpx.Client(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(local.httpx, "Client", lambda: client)
    shop_client, odoo = local.clients()
    shop_client.order(42)
    odoo.call("res.partner", "search_read", domain=[], fields=[])
    assert [(url.host, url.port) for url in seen] == [("127.0.0.1", 18080), ("127.0.0.1", 8069)]
    sent = dict(seen[0].params)
    address = "http://localhost:18080/wp-json/wc/v3/orders/42"
    nonce, timestamp = sent["oauth_nonce"], int(sent["oauth_timestamp"])
    assert sent == sign("GET", address, {}, "ck", "cs", nonce, timestamp)


class FakeOdooPage:
    """La pantalla de Odoo: hay que entrar con usuario y clave, y la entrada se vence."""

    def __init__(self):
        self.logins = 0
        self.inside = False

    def answer(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/web/session/authenticate":
            self.logins += 1
            self.inside = True
            return httpx.Response(200, json={"result": {"uid": 2}})
        if not self.inside:
            return httpx.Response(200, json={"error": {"code": 100, "message": "Session Expired"}})
        called = json.loads(request.content)["params"]
        if called["method"] == "no":
            return httpx.Response(200, json={"error": {"data": {"message": "falta stock"}}})
        return httpx.Response(200, json={"result": called["args"]})


@pytest.fixture
def odoo_page(monkeypatch, tmp_path) -> FakeOdooPage:
    page = FakeOdooPage()
    client = httpx.Client(transport=httpx.MockTransport(page.answer))
    monkeypatch.setattr(local.httpx, "Client", lambda **_: client)
    monkeypatch.setattr(start, "HERE", tmp_path)
    (tmp_path / ".env").write_text("WAREHOUSE_ADMIN_PASSWORD=abc\n", "utf-8")
    monkeypatch.setenv("WAREHOUSE_PORT", tmp_path.name)  # cada test, su propio Odoo
    monkeypatch.setattr(local, "address", lambda *_: f"http://{tmp_path.name.replace('_', '-')}")
    return page


def test_enters_odoo_only_once(odoo_page):
    """Entrar tarda más de un segundo, y una venta de mostrador son cuatro pedidos."""
    for number in range(4):
        assert local.as_admin("res.partner", "search", number) == [number]
    assert odoo_page.logins == 1


def test_enters_again_when_the_session_expires(odoo_page):
    local.as_admin("res.partner", "search")
    odoo_page.inside = False
    assert local.as_admin("res.partner", "search", 7) == [7]
    assert odoo_page.logins == 2


def test_what_odoo_refuses_is_said(odoo_page):
    with pytest.raises(start.StartProblem, match="falta stock"):
        local.as_admin("sale.order", "no")
    assert odoo_page.logins == 1


# --- El hub, adentro de su caja


@pytest.mark.parametrize("url", [None, "http://wire:8090"])
def test_the_warehouse_can_be_somewhere_else(monkeypatch, url):
    """El examen pone un intermediario en el camino."""
    asked = []

    def stop(request: httpx.Request) -> httpx.Response:
        asked.append(f"{request.url.scheme}://{request.url.netloc.decode()}")
        raise KeyboardInterrupt

    client = httpx.Client(transport=httpx.MockTransport(stop))
    monkeypatch.setattr(run_hub, "warehouse_key", lambda: "key")
    if url:
        monkeypatch.setenv("WAREHOUSE_URL", url)
    with pytest.raises(KeyboardInterrupt):
        run_hub.warehouse(client).alive()
    assert asked == [url or "http://warehouse:8069"]


def test_the_key_is_read_each_time(tmp_path):
    """`start.py` la cambia cuando está por vencer, y el que trabaja no se reinicia por eso."""
    file = tmp_path / "odoo.json"
    with pytest.raises(NoAnswer, match=r"start\.py"):
        run_hub.warehouse_key(file)
    for key in ("una", "otra"):
        file.write_text(json.dumps({"key": key}), "utf-8")
        assert run_hub.warehouse_key(file) == key


def test_when_the_key_expires(tmp_path):
    file = tmp_path / "odoo.json"
    assert run_hub.key_expires(file) is None
    for text, expected in (("{}", None), ('{"expires": "2027-03-28"}', date(2027, 3, 28))):
        file.write_text(text, "utf-8")
        assert run_hub.key_expires(file) == expected


def test_it_waits_for_the_notebook():
    """Prendieron la compu y la base todavía no anda: espera, y la alarma cuenta el tiempo."""
    turns, failed, slept = (
        [ConnectionError("sin base"), ConnectionError("sin base"), "cuaderno"],
        [],
        [],
    )

    def start():
        turn = turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        return turn

    alarm = SimpleNamespace(failed=failed.append)
    assert run_hub.insist(start, alarm, slept.append) == "cuaderno"
    assert len(failed) == 2 and slept == [run_hub.AFTER_ERROR] * 2


class Broken:
    """Un trabajador con el que falla todo: la base caída, un error nuestro, y después nada."""

    def __init__(self):
        self.turns = [ConnectionError("sin base"), KeyError("x"), True, False]
        self.started_over = 0

    def step(self) -> bool:
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        return turn

    def start_over(self) -> None:
        self.started_over += 1


def test_nothing_stops_the_worker():
    worker, slept = Broken(), []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        if not worker.turns:
            raise KeyboardInterrupt

    called = []
    mailer = SimpleNamespace(step=lambda: called.append("mails"))
    alarm = SimpleNamespace(
        failed=lambda error: called.append(type(error).__name__), fine=lambda: called.append("bien")
    )
    with pytest.raises(KeyboardInterrupt):
        run_hub.keep_working(worker, mailer, alarm, sleep)
    assert called == ["ConnectionError", "KeyError", "bien", "mails", "bien", "mails"]
    assert worker.started_over == 2  # no se sabe qué se perdió: repasa
    assert slept == [
        run_hub.AFTER_ERROR,
        run_hub.AFTER_ERROR,
        run_hub.IDLE,
    ]  # con trabajo, no espera


# --- Comprar como un cliente


class FakeStore:
    """La API pública de la tienda: un carrito que se reconoce por su `Cart-Token`."""

    def __init__(self):
        self.cart: dict[int, int] = {}
        self.checkout: dict = {}
        self.ids = {"SPK-1": 15, "LMP-1": 16}
        self.gone = False  # se agotó mientras pagaba

    def http(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.answer))

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/wp-json/wc/store/v1")
        if path == "/products":
            found = self.ids.get(request.url.params["sku"])
            return httpx.Response(200, json=[{"id": found}] if found else [])
        if path == "/cart":
            return httpx.Response(200, json={"items": []}, headers={"Cart-Token": "token"})
        assert request.headers["Cart-Token"] == "token"
        body = json.loads(request.content)
        if path == "/cart/add-item":
            if body["quantity"] > 5:
                return httpx.Response(400, json={"message": "Not enough units"})
            self.cart[body["id"]] = body["quantity"]
            return httpx.Response(201, json={})
        assert path == "/checkout"
        if self.gone:
            return httpx.Response(409, json={"message": "It is out of stock"})
        self.checkout = body
        return httpx.Response(200, json={"order_id": 42, "status": "processing"})


def test_buys_like_a_customer():
    store = FakeStore()
    items = {"SPK-1": 2, "LMP-1": 1}
    assert buy("http://localhost:8080", items, "cod", SAMPLE_BUYER, store.http()) == 42
    assert store.cart == {15: 2, 16: 1}
    assert store.checkout["payment_method"] == "cod"
    billing = store.checkout["billing_address"]
    assert (billing["last_name"], billing["email"]) == (SAMPLE_BUYER.last_name, SAMPLE_BUYER.email)
    assert (billing["state"], billing["country"]) == (SAMPLE_BUYER.state, "AR")
    assert store.checkout["shipping_address"]["address_1"] == SAMPLE_BUYER.street
    assert store.checkout["customer_note"] == "El timbre no anda. Llamar al llegar"


def test_buying_more_than_there_is_is_refused_and_pays_nothing():
    store = FakeStore()
    with pytest.raises(Refused, match="Not enough"):
        buy("http://localhost:8080", {"SPK-1": 6}, "cod", SAMPLE_BUYER, store.http())
    assert not store.checkout


def test_takes_the_rest_when_something_is_sold_out():
    store = FakeStore()
    items = {"SPK-1": 6, "LMP-1": 1}
    url = "http://localhost:8080"
    assert buy(url, items, "cod", SAMPLE_BUYER, store.http(), skip_sold_out=True) == 42
    assert store.cart == {16: 1}


def test_leaves_without_buying_when_all_is_sold_out():
    store = FakeStore()
    url, items = "http://localhost:8080", {"SPK-1": 6}
    assert buy(url, items, "cod", SAMPLE_BUYER, store.http(), skip_sold_out=True) is None
    assert not store.checkout


def test_the_last_one_was_sold_while_paying():
    """Estaba en el carrito, y otro lo pagó antes."""
    store = FakeStore()
    store.gone = True
    url, items = "http://localhost:8080", {"SPK-1": 1}
    assert buy(url, items, "cod", SAMPLE_BUYER, store.http(), skip_sold_out=True) is None
    with pytest.raises(Refused, match="out of stock"):
        buy(url, items, "cod", SAMPLE_BUYER, store.http())


def test_buying_something_the_shop_does_not_have():
    with pytest.raises(LookupError, match="NOPE-1"):
        buy("http://localhost:8080", {"NOPE-1": 1}, "cod", SAMPLE_BUYER, FakeStore().http())
