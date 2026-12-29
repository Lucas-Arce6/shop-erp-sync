"""La cuenta del examen: mira los dos sistemas, y cada pedido cae en un solo renglón."""

from collections import Counter
from dataclasses import replace
from decimal import Decimal

import pytest
from p08_samples import client

from exam.count import Count, Ending, Sale, count, look
from hub.orders import carry
from hub.shop import Placed

TOTAL = Decimal("1500.00")
SOLD = Sale(1, "sale", TOTAL, shipped=False)  # el pedido 1, en Odoo


def ending(status: str = "processing", *sales: Sale, **more) -> Ending:
    """Un solo pedido, el 1, de una sola unidad de `TNT`, que tenía 5."""
    web = Counter({"TNT": 1}) if status in ("processing", "completed") else Counter()
    base = Ending(
        orders=[Placed(1, status, TOTAL)],
        sales=list(sales),
        start={"TNT": 5},
        shown={"TNT": 5 - web["TNT"]},
        web=web,
        counter=Counter(),
    )
    return replace(base, **more)


def bad(found: Count) -> dict:
    """Los renglones que no están en cero."""
    names = ("lost", "repeated", "wrong_total", "wrong_state", "stock", "oversold")
    return {name: getattr(found, name) for name in names if getattr(found, name)}


def test_all_fine():
    found = count(ending("processing", SOLD))
    assert bad(found) == {}
    assert found.clean


def test_paid_and_not_in_the_warehouse_is_lost():
    found = count(ending("processing"))
    assert bad(found) == {"lost": (1,)}
    assert not found.clean


def test_paid_and_cancelled_in_the_warehouse_is_lost():
    assert bad(count(ending("processing", replace(SOLD, state="cancel")))) == {"lost": (1,)}


def test_two_alive_are_a_repeat():
    assert bad(count(ending("processing", SOLD, SOLD))) == {"repeated": (1,)}


def test_a_draft_copy_is_a_repeat_too():
    found = count(ending("processing", SOLD, replace(SOLD, state="draft")))
    assert bad(found) == {"repeated": (1,)}


def test_a_cancelled_copy_is_not_a_repeat():
    assert bad(count(ending("processing", SOLD, replace(SOLD, state="cancel")))) == {}


@pytest.mark.parametrize(("total", "fine"), [("1500.01", True), ("1500.02", False), ("0", False)])
def test_the_total_has_one_cent_of_tolerance(total, fine):
    found = count(ending("processing", replace(SOLD, total=Decimal(total))))
    assert bad(found) == ({} if fine else {"wrong_total": (1,)})


SHIPPED = replace(SOLD, shipped=True)


@pytest.mark.parametrize(
    ("status", "sale"),
    [
        ("processing", replace(SOLD, state="draft")),  # nadie lo confirmó: no reserva stock
        ("cancelled", SOLD),  # se va a despachar algo que nadie quiere
        ("processing", SHIPPED),  # salió, y el cliente no se entera
        ("completed", SOLD),  # el cliente cree que salió
    ],
)
def test_wrong_states(status, sale):
    assert bad(count(ending(status, sale))) == {"wrong_state": (1,)}


@pytest.mark.parametrize(
    ("status", "sales"),
    [
        ("completed", [SHIPPED]),
        ("cancelled", [replace(SOLD, state="cancel")]),
        ("cancelled", []),  # lo canceló antes de que nadie lo cargara
        ("checkout-draft", []),  # dejó el carrito por la mitad
    ],
)
def test_right_states(status, sales):
    assert bad(count(ending(status, *sales))) == {}


def test_an_order_counts_once():
    """Repetido, con otro total y sin confirmar: es un pedido mal, no tres."""
    broken = replace(SOLD, state="draft", total=Decimal(1))
    assert bad(count(ending("processing", broken, broken))) == {"repeated": (1,)}
    assert bad(count(ending("processing", broken))) == {"wrong_total": (1,)}


def test_a_lost_order_shows_in_the_stock():
    """Los dos sistemas muestran 5 y están de acuerdo, pero una ya tiene dueño."""
    found = count(ending("processing", shown={"TNT": 5}))
    assert bad(found) == {"lost": (1,), "stock": ("TNT",)}


def test_oversold_counts_both_ways_of_selling():
    """Había 5: se vendieron 4 por la web y 3 en el mostrador. La tienda hace bien en mostrar cero."""
    units = {"web": Counter({"TNT": 4}), "counter": Counter({"TNT": 3}), "shown": {"TNT": 0}}
    found = count(ending("processing", SOLD, **units))
    assert bad(found) == {"oversold": 2}
    assert found.clean, "dos ventas de la última unidad a la vez no se pueden evitar"


def test_a_missing_product_is_wrong_stock():
    assert bad(count(ending("processing", SOLD, shown={}))) == {"stock": ("TNT",)}


def test_looks_at_both_systems(shop, fake):
    """La mirada junta lo que hay en cada lado, sin preguntarle nada al conector."""
    start = {"SPK-001": 100, "LMP-001": 100}
    for number in (1, 2, 3):
        shop.buy(number)
    shop.change(3, status="cancelled")
    order = shop.client().order(1)
    sale = carry(order, client(fake)).order_id
    fake.ship(sale)
    shop.change(1, status="completed")
    product = fake.stock("LMP-001")["id"]
    line = [0, 0, {"product_id": product, "product_uom_qty": 4, "price_unit": 999}]
    fake.confirm(fake._create_order({"client_order_ref": False, "order_line": [line]}))

    seen = look(shop.client(), client(fake), start)
    assert {placed.id: placed.status for placed in seen.orders} == {
        1: "completed",
        2: "processing",
        3: "cancelled",
    }
    assert seen.sales == [Sale(1, "sale", order.total, shipped=True)]
    assert seen.web == {"SPK-001": 4}
    assert seen.counter == {"LMP-001": 4}
    assert seen.shown == {"SPK-001": 96, "LMP-001": 100}
    assert bad(count(seen)) == {"lost": (2,), "stock": ("LMP-001",)}


def test_the_counter_does_not_count_the_shipping_nor_what_was_cancelled(shop, fake):
    lines = [
        [0, 0, {"product_id": fake.stock(code)["id"], "product_uom_qty": 1, "price_unit": 1}]
        for code in ("SPK-001", "SHIPPING")
    ]
    for cancelled in (False, True):
        sale = fake._create_order({"client_order_ref": False, "order_line": lines})
        fake.confirm(sale)
        if cancelled:
            fake.cancel(sale)
    assert look(shop.client(), client(fake), {"SPK-001": 1}).counter == {"SPK-001": 1}
