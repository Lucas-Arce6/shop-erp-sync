"""Los programas que corre una persona: comprar en la tienda y cruzar un pedido."""

import json
import re
from pathlib import Path

import httpx
import pytest
from fake_odoo import FakeOdoo

import cross_order
from buy import SAMPLE_BUYER, buy
from cross_order import SENTENCES, cross, main
from hub import orders
from hub.errors import Refused
from hub.odoo import OdooClient
from hub.shop import ShopClient, sign

ORDER = json.loads(Path(__file__).with_name("shop_order.json").read_text("utf-8"))


@pytest.fixture
def fake() -> FakeOdoo:
    odoo = FakeOdoo()
    odoo.product("SPK-1")
    odoo.product("SHIPPING")
    return odoo


def shop(**changes) -> ShopClient:
    return shop_that(lambda request: httpx.Response(200, json=ORDER | changes))


def shop_that(answer) -> ShopClient:
    http = httpx.Client(transport=httpx.MockTransport(answer))
    return ShopClient("http://localhost:8080", "http://localhost:8080", "ck", "cs", http)


def warehouse(fake: FakeOdoo) -> OdooClient:
    return OdooClient("http://localhost:8069", "odoo", "key", fake.http())


def off(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("apagado", request=request)


# --- Cruzar un pedido


def test_crossed(fake):
    code, said = cross(42, shop(), warehouse(fake))
    assert code == 0
    assert "42" in said and "S00001" in said and "SPK-1" not in said


def test_crossed_without_enough_stock(fake):
    fake.tables["product.product"][1]["free_qty"] = 1
    code, said = cross(42, shop(), warehouse(fake))
    assert code == 0  # el cliente ya compró: se carga igual
    assert "S00001" in said and "SPK-1" in said


@pytest.mark.parametrize("status", ["on-hold", "refunded"])
def test_only_paid_orders_are_carried(fake, status):
    code, said = cross(42, shop(status=status), warehouse(fake))
    assert code == 1 and status in said and "solo se llevan los pagados" in said
    assert not fake.calls


def test_needs_a_person(fake):
    fake.tables["product.product"].pop(1)
    code, said = cross(42, shop(), warehouse(fake))
    assert code == 2 and "SPK-1" in said


FACTS = {
    "not_simple": {"odd": ["coupon", "currency"]},
    "no_email": {},
    "unknown_code": {"codes": ["LAMP-X"]},
    "repeated_code": {"codes": ["SPK-1", "TNT-101"]},
    "two_customers": {"email": "ana@mail.test", "customers": ["Ana", "Ana N."]},
    "no_address": {},
    "changed_after_loading": {"order": "S00001", "changed": ["address", "lines"]},
    "total_differs": {"order": "S00001", "shop": "10.00 ARS", "warehouse": "12.00 ARS"},
    "cancelled_in_warehouse": {"order": "S00001"},
}


@pytest.mark.parametrize("reason", FACTS)
def test_every_reason_has_a_sentence_with_its_facts(fake, monkeypatch, reason):
    def ask_a_person(order, odoo):
        raise orders.NeedsPerson(reason, **FACTS[reason])

    monkeypatch.setattr(cross_order, "carry", ask_a_person)
    code, said = cross(42, shop(), warehouse(fake))
    assert code == 2
    for fact in FACTS[reason].values():
        for word in [fact] if isinstance(fact, str) else fact:
            assert cross_order.ODD.get(word, word) in said
    assert not re.search(r"[{}\[\]]", said)


def test_no_reason_is_left_without_a_sentence():
    source = Path(orders.__file__).read_text("utf-8")
    used = set(re.findall(r'NeedsPerson\(\s*"(\w+)"', source))
    assert used == set(SENTENCES) == set(FACTS)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (off, r"tienda no contesta.*start\.py"),
        (lambda _: httpx.Response(500, json={"message": "se rompió"}), "tienda falló.*se rompió"),
        (
            lambda _: httpx.Response(404, json={"message": "Invalid ID."}),
            "tienda dijo que no.*Invalid",
        ),
    ],
)
def test_the_shop_fails(fake, answer, expected):
    code, said = cross(42, shop_that(answer), warehouse(fake))
    assert code == 1 and re.search(expected, said)
    assert not fake.calls


def test_an_expired_key_says_how_to_get_another(fake):
    """La clave de Odoo dura 90 días, y Docker puede quedar prendido más que eso."""
    refuse = httpx.MockTransport(lambda _: httpx.Response(401, json={"message": "Invalid apikey"}))
    odoo = OdooClient("http://localhost:8069", "odoo", "key", httpx.Client(transport=refuse))
    code, said = cross(42, shop(), odoo)
    assert code == 1 and "start.py" in said and "Insistir" not in said


def test_the_warehouse_is_off(fake):
    fake.unplug_at = 1
    code, said = cross(42, shop(), warehouse(fake))
    assert code == 1 and re.search(r"depósito no contesta.*start\.py", said)


def test_exit_code_and_message_reach_the_terminal(monkeypatch, capsys):
    monkeypatch.setattr(cross_order, "clients", lambda: (None, None))
    monkeypatch.setattr(cross_order, "cross", lambda order_id, *_: (2, f"mirar el {order_id}"))
    with pytest.raises(SystemExit) as caught:
        main(["42"])
    assert caught.value.code == 2
    assert "mirar el 42" in capsys.readouterr().out


def test_without_the_circuit_it_says_what_to_run(monkeypatch, tmp_path):
    monkeypatch.setattr(cross_order, "HERE", tmp_path)
    with pytest.raises(SystemExit, match=r"start\.py"):
        main(["42"])


def test_connects_without_the_slow_name(monkeypatch, tmp_path):
    """En Windows `localhost` pierde dos segundos por conexión: se llega por 127.0.0.1. La firma, en
    cambio, va con el nombre que la tienda usa para sí misma."""
    (tmp_path / ".env").write_text("SHOP_API_KEY=ck\nSHOP_API_SECRET=cs\n", "utf-8")
    (tmp_path / "odoo.json").write_text('{"key": "k", "expires": "2027-03-28"}', "utf-8")
    monkeypatch.setattr(cross_order, "HERE", tmp_path)
    monkeypatch.setattr(cross_order, "keys_path", lambda: tmp_path / "odoo.json")
    monkeypatch.setenv("SHOP_PORT", "18080")
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        return httpx.Response(200, json=ORDER if "orders" in request.url.path else [])

    client = httpx.Client(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(cross_order.httpx, "Client", lambda: client)
    shop_client, odoo = cross_order.clients()
    shop_client.order(42)
    odoo.call("res.partner", "search_read", domain=[], fields=[])
    assert [(url.host, url.port) for url in seen] == [("127.0.0.1", 18080), ("127.0.0.1", 8069)]
    sent = dict(seen[0].params)
    address = "http://localhost:18080/wp-json/wc/v3/orders/42"
    nonce, timestamp = sent["oauth_nonce"], int(sent["oauth_timestamp"])
    assert sent == sign("GET", address, {}, "ck", "cs", nonce, timestamp)


# --- Comprar como un cliente


class FakeStore:
    """La API pública de la tienda: un carrito que se reconoce por su `Cart-Token`."""

    def __init__(self):
        self.cart: dict[int, int] = {}
        self.checkout: dict = {}
        self.ids = {"SPK-1": 15, "LMP-1": 16}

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


def test_buying_something_the_shop_does_not_have():
    with pytest.raises(LookupError, match="NOPE-1"):
        buy("http://localhost:8080", {"NOPE-1": 1}, "cod", SAMPLE_BUYER, FakeStore().http())
