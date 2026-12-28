"""La mirada: lo que hay en Odoo se ve en la tienda, sin mostrar nunca de más mientras la gente compra."""

from decimal import Decimal

import pytest
from fake_shop import FakeShop
from p08_samples import client

from hub.errors import Failed, NoAnswer
from hub.mirror import mirror
from hub.shelf import Change, OnSale
from hub.shop import OpenOrder
from hub.worker import Config, Worker


@pytest.fixture
def worker(notebook, shop, fake) -> Worker:
    return Worker(notebook, shop.client(), client(fake), Config())


@pytest.fixture
def look(notebook, shop, fake):
    """Una mirada completa. Devuelve cuántos productos cambió."""
    return lambda night=False: mirror(notebook, shop.client(), client(fake), night)


def load(worker: Worker, *order_ids: int) -> None:
    """El hub los trabaja, como cuando avisa la tienda."""
    for order_id in order_ids:
        worker.notebook.notice(order_id, "order.updated")
    while worker._work():
        pass


def cases(notebook) -> list[tuple]:
    return [(row["order"] or row["product"], row["reason"]) for row in notebook.board()["cases"]]


# --- Hablar con la tienda


def test_reads_every_page_of_the_shelf(shop):
    for number in range(150):
        shop.sells(f"X-{number}", None, "")
    shop.sells("Y-1", 3, "10.50", sale_price="9.00")
    shop.sells("Y-2", 3, type="variable")  # no es un producto simple
    products = shop.client().products()
    assert len(products) == 153
    assert products[0] == OnSale(1, "SPK-001", 100, Decimal("1500.00"), False)
    assert products[2] == OnSale(3, "X-0", None, None, False)
    assert products[-1] == OnSale(153, "Y-1", 3, Decimal("10.50"), True)


def test_reads_every_page_of_open_orders(shop):
    for number in range(1, 121):
        shop.buy(number, status="on-hold" if number % 2 else "processing")
    for number, status in ((201, "completed"), (202, "cancelled"), (203, "completed")):
        shop.buy(number, status=status)
    found = shop.client().open_orders(also=[201, 202, 5, 999])
    assert [order.id for order in found] == [*range(1, 121), 201, 202]
    assert found[-2] == OpenOrder(201, "completed", (("SPK-001", 2),))


def test_says_which_ones_the_shop_refused(shop):
    """En una tanda, la tienda contesta que salió bien aunque uno haya fallado."""
    shop.refuses["SPK-001"] = "no se puede"
    spikes, lamp = shop.client().products()
    changes = [Change(product, -1, None, Decimal("5.00")) for product in (spikes, lamp)]
    assert shop.client().publish(changes) == {"SPK-001": "no se puede"}
    assert (shop.stock("LMP-001"), shop.product("LMP-001")["regular_price"]) == (99, "5.00")


def test_a_price_the_shop_did_not_take_is_said(shop, monkeypatch):
    """Si no entiende un precio lo borra, y contesta que salió bien."""
    update = FakeShop._update
    monkeypatch.setattr(
        FakeShop, "_update", lambda self, change: update(self, change | {"regular_price": ""})
    )
    [spikes, _] = shop.client().products()
    refused = shop.client().publish([Change(spikes, None, None, Decimal("5.00"))])
    assert list(refused) == ["SPK-001"]


def test_starts_counting_the_stock(shop):
    shop.sells("TNT-101", None)
    tent = shop.client().products()[-1]
    assert shop.client().publish([Change(tent, None, 7, None)]) == {}
    assert (shop.stock("TNT-101"), shop.product("TNT-101")["manage_stock"]) == (7, True)


# --- Lo de todos los días


def test_what_changes_in_the_warehouse_changes_in_the_shop(look, shop, fake, notebook):
    assert look() == 0
    fake.counter_sale("SPK-001", 3)
    fake.stock("LMP-001")["list_price"] = 1200.0
    shop.product("LMP-001")["sale_price"] = "500.00"
    assert look() == 2
    lamp = shop.product("LMP-001")
    assert (shop.stock("SPK-001"), lamp["regular_price"], lamp["sale_price"]) == (97, "1200.00", "")
    told = {(row["what"], *row["facts"].values()) for row in notebook.board()["recent"]}
    assert told == {
        ("new_stock", "SPK-001", "100", "97"),
        ("new_price", "LMP-001", "999.00", "1200.00"),
    }
    assert look() == 0


def test_loading_an_order_does_not_move_the_stock(look, worker, shop, fake):
    """El pedido pasa por todos sus estados, y la tienda siempre muestra lo mismo."""
    shop.buy(42)
    assert (shop.stock("SPK-001"), look()) == (98, 0)
    load(worker, 42)
    assert fake.stock("SPK-001")["free_qty"] == 98
    assert look() == 0
    fake.ship(1)
    assert look() == 0
    shop.change(42, status="completed")
    assert (look(), shop.stock("SPK-001")) == (0, 98)


def test_a_bank_transfer_holds_its_units(look, shop):
    shop.buy(42, status="on-hold")
    assert (look(), shop.stock("SPK-001")) == (0, 98)
    shop.change(42, status="cancelled")  # nunca pagó: la tienda ya lo devolvió sola
    assert (look(), shop.stock("SPK-001")) == (0, 100)


def test_completed_by_hand_before_loading_holds_its_units(look, worker, shop, notebook):
    """La tienda ya no lo da por abierto, pero el depósito todavía no se enteró."""
    shop.buy(42, status="completed")
    notebook.notice(42, "order.created")
    assert (look(), shop.stock("SPK-001")) == (0, 98)
    load(worker)
    assert (look(), shop.stock("SPK-001")) == (0, 98)


def test_a_stuck_order_still_holds_its_units(look, worker, shop, notebook):
    """Trae un código que nadie conoce, y también dos estacas: siguen vendidas."""
    shop.buy(42)
    lines = shop.orders[42]["line_items"]
    shop.change(42, line_items=[*lines, lines[0] | {"sku": "LAMP-X"}])
    load(worker, 42)
    assert cases(notebook) == [(42, "unknown_code")]
    assert (look(), shop.stock("SPK-001")) == (0, 98)
    notebook.close(42, "Lo cargué a mano")  # a mano: Odoo ya las descuenta por su lado
    look()
    assert shop.stock("SPK-001") == 100


@pytest.mark.parametrize("gone", ["cancel", "cancel_delivery"])
def test_cancelled_in_the_warehouse_holds_its_units(look, worker, shop, fake, notebook, gone):
    """Odoo las da por libres, y hay alguien que las pagó: hasta que una persona decida, no se venden."""
    shop.buy(42)
    load(worker, 42)
    getattr(fake, gone)(1)
    look()
    load(worker)
    look()
    assert shop.stock("SPK-001") == 98
    notebook.close(42, "Le devolví la plata")
    look()
    assert shop.stock("SPK-001") == 100


def test_alive_again_in_the_shop_holds_its_units(look, worker, shop, fake, notebook):
    """Se canceló en los dos lados, y después la tienda lo vuelve a dar por pagado."""
    shop.buy(42)
    load(worker, 42)
    shop.change(42, status="cancelled")
    load(worker, 42)
    assert (look(), shop.stock("SPK-001")) == (0, 100)
    shop.change(42, status="processing")
    assert (look(), shop.stock("SPK-001")) == (0, 98)
    load(worker, 42)
    assert cases(notebook) == [(42, "cancelled_in_warehouse")]
    assert (look(), shop.stock("SPK-001")) == (0, 98)


def test_an_old_answer_does_not_free_the_units(look, worker, shop, fake, notebook):
    """Una persona cerró un caso por otra cosa. Que ahora lo cancelen es algo nuevo."""
    fake.stock("SPK-001").update(free_qty=1, qty_available=1)
    shop.buy(42)
    load(worker, 42)
    assert cases(notebook) == [(42, "short_of_stock")]
    notebook.close(42, "Llega mañana")
    fake.stock("SPK-001").update(free_qty=98, qty_available=100)
    look()
    fake.cancel(1)
    look()
    assert shop.stock("SPK-001") == 98


# --- Mientras tanto, la gente compra


def in_the_gap(shop: FakeShop, fake, number: int, action) -> list:
    """Hace algo justo antes de la pregunta número tal, sea a la tienda o al depósito. Devuelve la lista
    donde se van anotando."""
    asked = []

    def tick(*_) -> None:
        asked.append(1)
        if len(asked) == number:
            action()

    shop.watch, fake.guard = tick, tick
    return asked


GAPS = range(1, 8)  # la última es después de la última pregunta


@pytest.mark.parametrize("gap", GAPS)
def test_a_purchase_in_the_middle_never_shows_more(look, shop, fake, gap):
    fake.counter_sale("LMP-001", 1)  # para que haya algo que publicar
    asked = in_the_gap(shop, fake, gap, lambda: shop.buy(42))
    look()
    if 42 not in shop.orders:
        assert len(asked) < gap  # no hay tantas preguntas: con esta ya se probaron todas
        shop.buy(42)
    assert shop.stock("SPK-001") <= 98  # las dos que se llevó no vuelven a la venta
    look()
    assert (shop.stock("SPK-001"), shop.stock("LMP-001")) == (98, 99)


@pytest.mark.parametrize("gap", GAPS)
def test_a_purchase_of_what_is_changing_is_not_overwritten(look, shop, fake, gap):
    """Si se mandara el número y no la diferencia, la tienda se olvidaría de esta compra."""
    fake.counter_sale("SPK-001", 10)
    in_the_gap(shop, fake, gap, lambda: shop.buy(42))
    look()
    if 42 not in shop.orders:
        shop.buy(42)
    assert shop.stock("SPK-001") in (88, 98)  # al día, o para la próxima
    look()
    assert shop.stock("SPK-001") == 88


@pytest.mark.parametrize("gap", GAPS)
def test_a_cancellation_in_the_middle_never_shows_more(look, shop, fake, gap):
    shop.buy(42)
    fake.counter_sale("LMP-001", 1)
    asked = in_the_gap(shop, fake, gap, lambda: shop.change(42, status="cancelled"))
    look()
    if shop.orders[42]["status"] != "cancelled":
        assert len(asked) < gap
        shop.change(42, status="cancelled")
    assert shop.stock("SPK-001") <= 100
    look()
    assert (shop.stock("SPK-001"), shop.stock("LMP-001")) == (100, 99)


# --- Cuando algo falla


def test_a_lost_answer_is_not_applied_twice(look, shop, fake):
    fake.counter_sale("SPK-001", 3)
    shop.lose_answer = "/products/batch", "POST"
    with pytest.raises(NoAnswer):
        look()
    assert shop.stock("SPK-001") == 97  # se había aplicado
    look()
    assert shop.stock("SPK-001") == 97


def test_a_refused_product_does_not_stop_the_rest(look, shop, fake, notebook):
    fake.counter_sale("SPK-001", 3)
    fake.counter_sale("LMP-001", 3)
    shop.refuses["LMP-001"] = "no se puede"
    for _ in range(3):
        look()
    assert (shop.stock("SPK-001"), shop.stock("LMP-001")) == (97, 100)
    assert cases(notebook) == [("LMP-001", "shop_said_no")]
    shop.refuses.clear()
    look()  # la próxima vez que le salga bien, se cierra sola
    look()
    assert (shop.stock("LMP-001"), cases(notebook)) == (97, [])


def test_a_refused_product_that_somebody_is_buying_stays_open(look, shop, fake, notebook):
    fake.counter_sale("SPK-001", 3)
    shop.refuses["SPK-001"] = "no se puede"
    look()
    [case] = notebook.board()["cases"]
    in_the_gap(shop, fake, 3, lambda: shop.buy(42))
    look()  # de este producto, esta vez no se sabe nada
    assert notebook.board()["cases"] == [case]


def test_an_empty_warehouse_is_a_failure(look, shop, fake, notebook):
    """No se vacía la tienda, y tampoco se da por mirada."""
    fake.tables["product.product"].clear()
    with pytest.raises(Failed):
        look(night=True)
    assert (shop.stock("SPK-001"), cases(notebook)) == (100, [])
    assert notebook.board()["looked"] is None


def test_missing_products_wait_for_the_night(look, shop, fake, notebook):
    fake.product("TNT-101")
    shop.sells("OLD-1", 5)
    look()
    assert cases(notebook) == []
    look(night=True)
    assert cases(notebook) == [("OLD-1", "missing_in_warehouse"), ("TNT-101", "missing_in_shop")]
    fake.product("OLD-1", price=1500, free=5)
    look()
    assert cases(notebook) == [("TNT-101", "missing_in_shop")]


# --- Lo que se movió en Odoo


def test_asks_to_look_at_what_moved_in_the_warehouse(look, worker, shop, fake, notebook):
    for order_id in (42, 43, 44):
        shop.buy(order_id)
    load(worker, 42, 43, 44)
    look()
    assert notebook.board()["waiting"] == []
    fake.ship(1)
    fake.cancel(2)
    look()
    assert [row["order"] for row in notebook.board()["waiting"]] == [42, 43]
    looked = notebook.board()["looked"]
    assert looked == notebook.now()
