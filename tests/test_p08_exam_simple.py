"""Los dos conectores simples del examen. Sin fallas, tienen que andar tan bien como el hub."""

import base64
import hashlib
import hmac
import json
from decimal import Decimal

import pytest
from fake_odoo import FakeOdoo
from fastapi.testclient import TestClient
from p08_samples import client, stocked

from exam.count import count, look
from exam.simple import Stubborn, copy_back, create_app
from hub.errors import NoAnswer

SECRET = "un-secreto-solo-de-los-tests"
START = {"SPK-001": 100, "LMP-001": 100}


def seal(body: bytes, secret: str = SECRET) -> str:
    return base64.b64encode(hmac.digest(secret.encode(), body, hashlib.sha256)).decode()


def notify(app, order: dict, signature: str | None = None) -> int:
    """La tienda avisa. Devuelve el código que le contestaron."""
    body = json.dumps(order).encode()
    headers = {"X-WC-Webhook-Signature": signature or seal(body)}
    headers["Content-Type"] = "application/json"  # como la tienda
    return TestClient(app).post("/shop/notices", content=body, headers=headers).status_code


def direct(fake: FakeOdoo, tries_each: int = 1, tries: int = 1):
    """`tries_each` repite cada paso; `tries`, el trabajo entero."""
    return create_app(Stubborn(client(fake), tries_each, wait=0), SECRET, tries, wait=0)


def alive(fake: FakeOdoo) -> list[dict]:
    return [sale for sale in fake.rows("sale.order") if sale["state"] != "cancel"]


def test_a_purchase_is_loaded_and_confirmed(shop, fake):
    shop.buy(42)
    assert notify(direct(fake), shop.orders[42]) == 200
    order = shop.client().order(42)
    [sale] = fake.rows("sale.order")
    assert (sale["client_order_ref"], sale["state"]) == ("WEB-42", "sale")
    assert Decimal(str(sale["amount_total"])) == order.total
    assert len(sale["order_line"]) == 2, "el producto y el envío"
    customer = fake.tables["res.partner"][sale["partner_id"]]
    assert (customer["name"], customer["email"]) == (order.customer, order.email)
    delivery = fake.tables["res.partner"][sale["partner_shipping_id"]]
    assert (delivery["street"], delivery["parent_id"]) == (order.address.street, customer["id"])
    assert delivery["state_id"] and delivery["type"] == "delivery"


def test_two_notices_one_order(shop, fake):
    shop.buy(42)
    app = direct(fake)
    assert [notify(app, shop.orders[42]) for _ in range(2)] == [200, 200]
    assert len(fake.rows("sale.order")) == 1


def test_a_known_customer_is_not_repeated(shop, fake):
    app = direct(fake)
    for number in (1, 2):
        shop.buy(number)
        notify(app, shop.orders[number])
    first, second = fake.rows("sale.order")
    assert first["partner_id"] == second["partner_id"]


def test_a_half_made_order_is_finished(shop, fake):
    shop.buy(42)
    fake.unplug_at = call_number(shop, "action_confirm")
    app = direct(fake)
    assert notify(app, shop.orders[42]) == 500
    assert [sale["state"] for sale in fake.rows("sale.order")] == ["draft"]
    assert notify(app, shop.orders[42]) == 200
    assert [sale["state"] for sale in fake.rows("sale.order")] == ["sale"]


def test_a_cancelled_order_is_cancelled(shop, fake):
    shop.buy(42)
    app = direct(fake)
    notify(app, shop.orders[42])
    late = dict(shop.orders[42])
    shop.change(42, status="cancelled")
    assert notify(app, shop.orders[42]) == 200
    assert [sale["state"] for sale in fake.rows("sale.order")] == ["cancel"]
    notify(app, late)  # un aviso viejo, que se demoró
    assert alive(fake) == []


@pytest.mark.parametrize("status", ["cancelled", "on-hold", "checkout-draft"])
def test_what_was_not_paid_is_not_loaded(shop, fake, status):
    shop.buy(42, status=status)
    assert notify(direct(fake), shop.orders[42]) == 200
    assert fake.rows("sale.order") == []


def test_a_failure_answers_500(shop, fake):
    shop.buy(42)
    fake.down = 0
    assert notify(direct(fake), shop.orders[42]) == 500


def test_a_false_notice_is_refused(shop, fake):
    shop.buy(42)
    assert notify(direct(fake), shop.orders[42], seal(b"otra cosa")) == 401
    assert fake.calls == []


def test_the_first_message_of_the_shop_is_fine(fake):
    """Al dar de alta un aviso, la tienda manda una prueba sin firma."""
    answer = TestClient(direct(fake)).post("/shop/notices", content=b"webhook_id=3")
    assert answer.status_code == 200


def test_a_deleted_order_says_only_its_number(fake):
    assert notify(direct(fake), {"id": 42}) == 200
    assert fake.calls == []


def test_a_huge_notice_is_refused(fake):
    body = b"x" * 1_000_001
    headers = {"X-WC-Webhook-Signature": seal(body)}
    answer = TestClient(direct(fake)).post("/shop/notices", content=body, headers=headers)
    assert answer.status_code == 413


# --- La vuelta


def test_the_stock_and_the_shipments_come_back(shop, fake):
    """Con todo al día, la cuenta del examen da cero."""
    for code, price in (("SPK-001", 1500), ("LMP-001", 999)):
        fake.stock(code)["list_price"] = price
    app = direct(fake)
    for number in (1, 2):
        shop.buy(number)
        notify(app, shop.orders[number])
    fake.ship(1)
    product = fake.stock("LMP-001")["id"]
    line = [0, 0, {"product_id": product, "product_uom_qty": 4, "price_unit": 999}]
    fake.confirm(fake._create_order({"client_order_ref": False, "order_line": [line]}))
    fake.stock("SPK-001")["list_price"] = 1650

    copy_back(shop.client(), client(fake))
    assert [shop.orders[number]["status"] for number in (1, 2)] == ["completed", "processing"]
    assert shop.stock("LMP-001") == 96
    assert Decimal(shop.product("SPK-001")["regular_price"]) == 1650
    assert count(look(shop.client(), client(fake), START)).clean


@pytest.mark.parametrize(
    ("free", "on_hand", "promised", "on_sale"),
    [(1, 2, 3, 0), (3 - 1e-9, 3, 0, 3), (5, 8, 3, 5)],
)
def test_the_stock_is_worked_out_as_the_hub_does(shop, fake, free, on_hand, promised, on_sale):
    """Una unidad libre que alguien ya compró no está para vender. Saberlo no pide cuaderno ni clave única: si
    el simple no lo supiera, el examen le contaría como falla una cuenta peor hecha."""
    fake.stock("LMP-001").update(free_qty=free, qty_available=on_hand, outgoing_qty=promised)
    copy_back(shop.client(), client(fake))
    assert shop.stock("LMP-001") == on_sale


def test_nothing_to_copy_nothing_sent(shop, fake):
    for code, price in (("SPK-001", 1500), ("LMP-001", 999)):
        fake.stock(code)["list_price"] = price
    copy_back(shop.client(), client(fake))
    assert {request.method for request in shop.requests} == {"GET"}


def test_what_was_sold_twice_shows_zero(shop, fake):
    fake.counter_sale("LMP-001", 103)
    copy_back(shop.client(), client(fake))
    assert shop.stock("LMP-001") == 0


# --- Los reintentos


def call_number(shop, method: str) -> int:
    """Qué número de llamada es la primera de `method` sobre un pedido, cuando nada falla."""
    calm = stocked()
    notify(direct(calm), shop.orders[42])
    return calm.calls.index(("sale.order", method)) + 1


def test_direct_does_not_try_again(shop, fake):
    shop.buy(42)
    fake.unplug_at = 1
    assert notify(direct(fake), shop.orders[42]) == 500
    assert len(fake.calls) == 1


def test_the_step_is_retried(shop, fake):
    shop.buy(42)
    fake.unplug_at = 1
    assert notify(direct(fake, tries_each=3), shop.orders[42]) == 200
    assert len(alive(fake)) == 1


def test_it_gives_up_at_the_third(fake):
    fake.down = 0
    with pytest.raises(NoAnswer):
        Stubborn(client(fake), 3, wait=0).call("sale.order", "search_read", domain=[], fields=[])
    assert len(fake.calls) == 3


def test_it_waits_between_tries(fake, monkeypatch):
    waits = []
    monkeypatch.setattr("exam.simple.time.sleep", waits.append)
    fake.down = 0
    with pytest.raises(NoAnswer):
        Stubborn(client(fake), 3, wait=1).call("sale.order", "search_read", domain=[], fields=[])
    assert waits == [1, 1]


def test_a_lost_answer_repeats_the_order_when_the_step_is_retried(shop, fake):
    """Odoo lo guardó, pero el conector no se enteró: lo manda de nuevo sin mirar."""
    shop.buy(42)
    fake.lose_answer = call_number(shop, "create")
    assert notify(direct(fake, tries_each=3), shop.orders[42]) == 200
    assert len(alive(fake)) == 2


def test_a_lost_answer_does_not_when_the_whole_job_is(shop, fake):
    """Al empezar de nuevo mira si está, y lo encuentra."""
    shop.buy(42)
    fake.lose_answer = call_number(shop, "create")
    assert notify(direct(fake, tries=3), shop.orders[42]) == 200
    assert [sale["state"] for sale in fake.rows("sale.order")] == ["sale"]


def test_a_repeated_order_is_confirmed_once(shop, fake):
    """Un segundo aviso no empeora las cosas: con uno confirmado, no toca la copia."""
    shop.buy(42)
    fake.lose_answer = call_number(shop, "create")
    app = direct(fake, tries_each=3)
    for _ in range(2):
        notify(app, shop.orders[42])
    assert sorted(sale["state"] for sale in fake.rows("sale.order")) == ["draft", "sale"]
