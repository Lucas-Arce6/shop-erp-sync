"""Llevar un pedido de la tienda a Odoo: una sola vez, entero, y sin adivinar cuando hay dudas."""

import copy
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fake_odoo import FakeOdoo, OdooError

from hub.errors import NoAnswer, Refused
from hub.odoo import OdooClient
from hub.orders import Crossed, NeedsPerson, carry, ready
from hub.shop import Address, Line, ShopOrder

ADDRESS = Address(
    name="Íñigo D'Angelo",
    street="Av. San Martín 1200, Piso 3",
    city="Córdoba",
    state="X",
    postcode="5000",
    country="AR",
    phone="341 555 0101",
)
ORDER = ShopOrder(
    id=42,
    status="processing",
    total=Decimal("2920.55"),
    shipping=Decimal("500.55"),
    email="ana@mail.test",
    customer="Ana Núñez",
    address=ADDRESS,
    lines=(Line("SPK-001", 2, Decimal("1000.00")), Line("LMP-001", 1, Decimal("420.00"))),
    modified=datetime(2026, 12, 28, 3, 10, 7, tzinfo=UTC),
    odd=(),
    note="",
)


@pytest.fixture
def fake() -> FakeOdoo:
    """Un depósito con tres productos. Los precios de hoy no son los que pagó el cliente."""
    odoo = FakeOdoo()
    odoo.product("SPK-001", price=1500)
    odoo.product("LMP-001", price=999)
    odoo.product("SHIPPING")
    return odoo


def client(fake: FakeOdoo) -> OdooClient:
    return OdooClient("http://localhost:8069", "odoo", "key", fake.http())


def needs_person(fake: FakeOdoo, order: ShopOrder) -> NeedsPerson:
    with pytest.raises(NeedsPerson) as caught:
        carry(order, client(fake))
    return caught.value


def saved(fake: FakeOdoo) -> dict:
    return {model: rows for model, rows in fake.tables.items() if rows}


# --- Un pedido común


def test_paid_order_becomes_a_confirmed_sale(fake):
    assert carry(ORDER, client(fake)) == Crossed(1, "S00001", ())
    [sale] = fake.rows("sale.order")
    assert (sale["state"], sale["amount_total"]) == ("sale", 2920.55)
    assert (sale["shop_key"], sale["client_order_ref"]) == ("42", "WEB-42")
    # Con lo que pagó el cliente, no con el precio de hoy en Odoo, y el envío como un renglón más.
    assert [
        (x["product_id"], x["product_uom_qty"], x["price_unit"]) for x in sale["order_line"]
    ] == [
        (1, 2, 1000.0),
        (2, 1, 420.0),
        (3, 1, 500.55),
    ]
    customer, delivery = fake.rows("res.partner")
    assert (customer["name"], customer["email"]) == ("Ana Núñez", "ana@mail.test")
    assert customer["shop_key"] == "ana@mail.test" and not customer["parent_id"]
    assert (sale["partner_id"], sale["partner_shipping_id"]) == (customer["id"], delivery["id"])
    assert (delivery["parent_id"], delivery["type"]) == (customer["id"], "delivery")
    assert (delivery["name"], delivery["street"]) == (
        "Íñigo D'Angelo",
        "Av. San Martín 1200, Piso 3",
    )
    assert (delivery["city"], delivery["zip"]) == ("Córdoba", "5000")
    assert (delivery["state_id"], delivery["country_id"]) == (2, 10)
    assert (delivery["phone"], delivery["shop_key"]) == ("341 555 0101", "order:42")


def test_free_shipping_adds_no_line(fake):
    carry(replace(ORDER, shipping=Decimal("0.00"), total=Decimal("2420.00")), client(fake))
    [sale] = fake.rows("sale.order")
    assert len(sale["order_line"]) == 2


def test_only_paid_orders_are_ready():
    paid = {"processing", "completed"}
    others = {"pending", "on-hold", "cancelled", "refunded", "failed", "checkout-draft"}
    assert {s for s in paid | others if ready(replace(ORDER, status=s))} == paid


# --- Que no se repita


def test_carrying_twice_changes_nothing(fake):
    first = carry(ORDER, client(fake))
    before = copy.deepcopy(saved(fake))
    assert carry(ORDER, client(fake)) == first
    assert saved(fake) == before


@pytest.mark.parametrize("how", ["lose_answer", "unplug_at"])
def test_can_be_cut_at_any_step(fake, how):
    """Se corta en la llamada N (con lo guardado adentro, o sin que llegue) y se prueba de nuevo."""
    whole = copy.deepcopy(fake)
    expected = carry(ORDER, client(whole))
    steps = len(whole.calls)
    assert steps > 6
    for step in range(1, steps + 1):
        cut = copy.deepcopy(fake)
        setattr(cut, how, step)
        with pytest.raises(NoAnswer):
            carry(ORDER, client(cut))
        assert carry(ORDER, client(cut)) == expected, step
        assert saved(cut) == saved(whole), step


def test_lost_race_uses_the_winner(fake):
    """Otro lo lleva al mismo tiempo: no estaba al buscar, y al crear Odoo dice que ya está."""
    rival = {}

    def rival_carries_it():
        rival["crossed"] = carry(ORDER, client(fake))

    for model in ("res.partner", "sale.order"):
        fake.before[(model, "create")] = rival_carries_it
    assert carry(ORDER, client(fake)) == rival["crossed"]
    assert len(fake.rows("sale.order")) == 1
    assert len(fake.rows("res.partner")) == 2


def test_someone_else_confirms_it_first(fake):
    fake.before[("sale.order", "action_confirm")] = lambda: carry(ORDER, client(fake))
    assert carry(ORDER, client(fake)) == Crossed(1, "S00001", ())
    assert len(fake.rows("stock.move")) == 2


@pytest.mark.parametrize("call", [("res.partner", "create"), ("sale.order", "action_confirm")])
def test_other_refusals_are_not_hidden(fake, call):
    def refuse():
        raise OdooError(422, "The salesperson is not allowed.")

    fake.before[call] = refuse
    with pytest.raises(Refused, match="not allowed"):
        carry(ORDER, client(fake))


# --- Si en la tienda lo cambian después

SWAPPED = (Line("LMP-001", 2, Decimal("1000.00")), Line("SPK-001", 1, Decimal("420.00")))
REPRICED = (Line("SPK-001", 1, Decimal("2000.00")), ORDER.lines[1])  # la misma plata


@pytest.mark.parametrize("state", ["draft", "sale"])
@pytest.mark.parametrize(
    ("change", "what"),
    [
        ({"address": replace(ADDRESS, street="Otra calle 5")}, ["address"]),
        ({"address": replace(ADDRESS, state="S")}, ["address"]),
        ({"address": replace(ADDRESS, phone="")}, ["address"]),
        ({"lines": SWAPPED}, ["lines"]),
        ({"lines": REPRICED}, ["lines"]),
        ({"lines": SWAPPED, "address": replace(ADDRESS, city="Rosario")}, ["address", "lines"]),
    ],
)
def test_changed_after_loading_goes_to_a_person(fake, state, change, what):
    """Ya estaba cargado, y con el mismo total. No se da por bueno, ni se confirma lo viejo."""
    carry(ORDER, client(fake))
    fake.tables["sale.order"][1]["state"] = state
    before = copy.deepcopy(saved(fake))
    asked = needs_person(fake, replace(ORDER, **change))
    assert asked.reason == "changed_after_loading"
    assert asked.facts == {"order": "S00001", "changed": what}
    assert saved(fake) == before


def test_once_a_person_fixes_it_the_order_goes_on(fake):
    fake.lose_answer = 7  # se corta después de crear la dirección, antes del pedido
    with pytest.raises(NoAnswer):
        carry(ORDER, client(fake))
    assert [row["street"] for row in fake.rows("res.partner")[1:]] == [ADDRESS.street]
    corrected = replace(ORDER, address=replace(ADDRESS, street="Belgrano 450"))
    assert needs_person(fake, corrected).reason == "changed_after_loading"
    assert fake.rows("sale.order")[0]["state"] == "draft"
    fake.tables["res.partner"][2]["street"] = "Belgrano 450"  # la persona la corrige en Odoo
    assert carry(corrected, client(fake)).name == "S00001"
    assert fake.rows("sale.order")[0]["state"] == "sale"


def test_the_customer_note_travels_with_the_order(fake):
    carry(replace(ORDER, note="El timbre <no> anda.\nLlamar al llegar"), client(fake))
    carry(replace(ORDER, id=43), client(fake))
    with_note, without = fake.rows("sale.order")
    # Odoo guarda ahí una página: los símbolos van escapados para que se lean tal cual.
    assert with_note["note"] == (
        "<p>Customer note: El timbre &lt;no&gt; anda.<br>Llamar al llegar</p>"
    )
    assert "note" not in without


# --- El cliente


def test_known_customer_is_not_changed(fake):
    fake.partner(name="Ana de Siempre", email="ana@mail.test", phone="11 5555 0000")
    before = dict(fake.rows("res.partner")[0])
    carry(ORDER, client(fake))
    known, delivery = fake.rows("res.partner")
    assert known == before
    assert delivery["parent_id"] == known["id"]


def test_same_mail_written_differently_is_one_customer(fake):
    fake.partner(name="Ana de Siempre", email=" ANA@Mail.test")
    carry(ORDER, client(fake))
    [sale] = fake.rows("sale.order")
    assert sale["partner_id"] == 1


def test_customer_whose_mail_changed_in_the_warehouse_is_still_the_same(fake):
    carry(ORDER, client(fake))
    fake.tables["res.partner"][1] |= {
        "email": "nueva@mail.test",
        "email_normalized": "nueva@mail.test",
    }
    carry(replace(ORDER, id=43), client(fake))
    assert [sale["partner_id"] for sale in fake.rows("sale.order")] == [1, 1]


def test_archived_customer_does_not_block_the_order(fake):
    carry(ORDER, client(fake))
    fake.tables["res.partner"][1]["active"] = False
    carry(replace(ORDER, id=43), client(fake))
    assert [sale["partner_id"] for sale in fake.rows("sale.order")] == [1, 1]


def test_archived_address_does_not_block_the_order(fake):
    """Se cortó justo antes de crear el pedido y, mientras tanto, alguien archivó la dirección."""
    carry(ORDER, client(fake))
    fake.tables["sale.order"].clear()
    delivery = fake.tables["res.partner"][2]
    delivery["active"] = False
    assert carry(ORDER, client(fake)).name == "S00001"
    assert fake.rows("sale.order")[0]["partner_shipping_id"] == delivery["id"]


def test_someone_else_with_the_mail_inside_a_company_is_not_the_customer(fake):
    company = fake.partner(name="Un club")
    fake.partner(name="Ana, del club", email="ana@mail.test", parent_id=company)
    carry(ORDER, client(fake))
    [sale] = fake.rows("sale.order")
    assert sale["partner_id"] == 3


def test_two_contacts_with_the_same_mail_go_to_a_person(fake):
    fake.partner(name="Ana", email="ana@mail.test")
    fake.partner(name="Ana N.", email="Ana@mail.test")
    before = copy.deepcopy(saved(fake))
    asked = needs_person(fake, ORDER)
    assert asked.reason == "two_customers"
    assert asked.facts == {"email": "ana@mail.test", "customers": ["Ana", "Ana N."]}
    assert saved(fake) == before


# --- Lo que decide una persona


def test_unknown_code_creates_nothing(fake):
    before = copy.deepcopy(saved(fake))
    lines = (*ORDER.lines, Line("LAMP-X", 1, Decimal("1.00")))
    asked = needs_person(fake, replace(ORDER, lines=lines))
    assert (asked.reason, asked.facts) == ("unknown_code", {"codes": ["LAMP-X"]})
    assert saved(fake) == before


def test_missing_shipping_product_creates_nothing(fake):
    fake.tables["product.product"].pop(3)
    before = copy.deepcopy(saved(fake))
    asked = needs_person(fake, ORDER)
    assert (asked.reason, asked.facts) == ("unknown_code", {"codes": ["SHIPPING"]})
    assert saved(fake) == before


def test_repeated_code_goes_to_a_person(fake):
    fake.product("SPK-001", price=1)
    before = copy.deepcopy(saved(fake))
    asked = needs_person(fake, ORDER)
    assert (asked.reason, asked.facts) == ("repeated_code", {"codes": ["SPK-001"]})
    assert saved(fake) == before


def test_not_simple_goes_to_a_person(fake):
    asked = needs_person(fake, replace(ORDER, odd=("coupon", "fee")))
    assert (asked.reason, asked.facts) == ("not_simple", {"odd": ["coupon", "fee"]})
    assert needs_person(fake, replace(ORDER, email="")).reason == "no_email"
    for missing in ("street", "city"):
        nowhere = replace(ORDER, address=replace(ADDRESS, **{missing: ""}))
        assert needs_person(fake, nowhere).reason == "no_address"
    assert not fake.calls  # ni hizo falta preguntarle a Odoo


def test_different_total_is_not_confirmed(fake):
    asked = needs_person(fake, replace(ORDER, total=Decimal("2920.57")))
    assert asked.reason == "total_differs"
    assert asked.facts == {"order": "S00001", "shop": "2920.57 ARS", "warehouse": "2920.55 ARS"}
    [sale] = fake.rows("sale.order")
    assert sale["state"] == "draft" and not fake.rows("stock.move")


def test_same_number_in_another_currency_is_not_the_same_total(fake):
    """El cliente tiene en Odoo una lista de precios en dólares: 2920 pesos no son 2920 dólares."""
    fake.currency = "USD"
    asked = needs_person(fake, ORDER)
    assert asked.reason == "total_differs"
    assert asked.facts == {"order": "S00001", "shop": "2920.55 ARS", "warehouse": "2920.55 USD"}
    assert fake.rows("sale.order")[0]["state"] == "draft"


@pytest.mark.parametrize("total", ["2920.54", "2920.56"])
def test_one_cent_of_rounding_is_accepted(fake, total):
    assert carry(replace(ORDER, total=Decimal(total)), client(fake)).name == "S00001"


def test_cancelled_in_the_warehouse_goes_to_a_person(fake):
    carry(ORDER, client(fake))
    fake.tables["sale.order"][1]["state"] = "cancel"
    asked = needs_person(fake, ORDER)
    assert (asked.reason, asked.facts) == ("cancelled_in_warehouse", {"order": "S00001"})


@pytest.mark.parametrize("free", [0, 1])
def test_short_stock_is_confirmed_and_told(fake, free):
    fake.tables["product.product"][1]["free_qty"] = free
    assert carry(ORDER, client(fake)) == Crossed(1, "S00001", ("SPK-001",))
    assert fake.rows("sale.order")[0]["state"] == "sale"
    assert carry(ORDER, client(fake)).short == ("SPK-001",)  # y al volver a mirar, también
