"""La cuenta de qué publicar, sin hablar con nadie: lo que hay en la tienda contra lo que hay en Odoo."""

from collections import Counter
from decimal import Decimal

import pytest

from hub.shelf import Change, Kept, OnSale, compare

PRICE = Decimal("1500.00")
OTHER = Kept("LMP-001", 5, 5, 0, PRICE, True)


def on_sale(code="SPK-001", stock: int | None = 10, price=PRICE, offer=False, number=1) -> OnSale:
    return OnSale(number, code, stock, price, offer)


def kept(code="SPK-001", free=10, on_hand=None, promised=0, price=PRICE, counted=True) -> Kept:
    return Kept(code, free, free if on_hand is None else on_hand, promised, price, counted)


def one(shop: OnSale, warehouse: Kept, sold: int = 0) -> Change | None:
    """Qué se publica de un producto solo. Ninguno de estos casos necesita una persona."""
    changes, problems = compare([shop], [warehouse], Counter({shop.code: sold}))
    assert not problems and len(changes) < 2
    return changes[0] if changes else None


def test_same_on_both_sides_changes_nothing():
    assert one(on_sale(), kept()) is None


def test_a_counter_sale_takes_units_off():
    assert one(on_sale(stock=10), kept(free=7)) == Change(on_sale(stock=10), -3, None, None)
    assert one(on_sale(stock=7), kept(free=10)).add == 3


def test_unloaded_web_orders_are_taken_off():
    assert one(on_sale(stock=8), kept(free=10), sold=2) is None
    assert one(on_sale(stock=10), kept(free=10), sold=2).add == -2


def test_promised_goods_are_not_published():
    """Se vendieron 5 y hay 4: aunque Odoo diga que 2 están libres, ya tienen dueño."""
    assert one(on_sale(stock=2), kept(free=2, on_hand=4, promised=5)).add == -2


def test_never_below_zero():
    assert one(on_sale(stock=0), kept(free=1), sold=5) is None
    assert one(on_sale(stock=3), kept(free=-2)).add == -3
    assert one(on_sale(stock=-2), kept(free=0)).add == 2  # la tienda había vendido de más


@pytest.mark.parametrize(("free", "published"), [(2.5, 2), (2.9999999997, 3), (0.4, 0)])
def test_half_units_round_down(free, published):
    assert one(on_sale(stock=10), kept(free=free)).add == published - 10


def test_price_and_offer_follow_the_warehouse():
    change = one(on_sale(price=Decimal("1400.00")), kept())
    assert change == Change(on_sale(price=Decimal("1400.00")), None, None, PRICE)
    assert one(on_sale(offer=True), kept()).price == PRICE  # el precio es el mismo: sobra la oferta
    assert one(on_sale(price=None), kept()).price == PRICE
    assert one(on_sale(price=Decimal(1500)), kept()) is None


@pytest.mark.parametrize("price", ["0.00", "-1.00"])
def test_a_product_without_price_is_not_published(price):
    """El precio, no. El stock sí: si no, se seguiría vendiendo lo que ya no hay."""
    changes, problems = compare([on_sale()], [kept(free=7, price=Decimal(price))], Counter())
    assert problems == {"SPK-001": ("no_price", {})}
    assert changes == [Change(on_sale(), -3, None, None)]


def test_what_the_warehouse_does_not_count_keeps_its_stock():
    assert one(on_sale(stock=99), kept(free=0, counted=False)) is None
    assert one(on_sale(stock=None), kept(free=0, counted=False)) is None


def test_a_shop_product_without_stock_control_gets_it():
    """Ahí no hay de qué restar: es el único caso en que va el número."""
    assert one(on_sale(stock=None), kept(free=7), sold=1) == Change(
        on_sale(stock=None), None, 6, None
    )


def test_an_empty_warehouse_changes_nothing():
    assert compare([on_sale()], [], Counter()) == ([], {})


def test_a_code_on_one_side_only():
    changes, problems = compare([on_sale()], [OTHER], Counter())
    assert changes == []
    assert problems == {"SPK-001": ("missing_in_warehouse", {}), "LMP-001": ("missing_in_shop", {})}


def test_shipping_is_not_a_product():
    service = kept(code="SHIPPING", counted=False, price=Decimal("0.00"))
    assert compare([on_sale()], [kept(), service], Counter()) == ([], {})


def test_a_repeated_code_is_not_touched():
    changes, problems = compare([on_sale(stock=1)], [kept(), kept(free=3)], Counter())
    assert (changes, problems) == ([], {"SPK-001": ("repeated_code", {"where": ["warehouse"]})})
    twice = [on_sale(stock=1), on_sale(stock=2, number=2)]
    changes, problems = compare(twice, [kept(), kept(free=3)], Counter())
    both = {"where": ["shop", "warehouse"]}
    assert (changes, problems) == ([], {"SPK-001": ("repeated_code", both)})


def test_a_shop_product_without_code_is_left_alone():
    assert compare([on_sale(), on_sale(code="", number=2)], [kept()], Counter()) == ([], {})
