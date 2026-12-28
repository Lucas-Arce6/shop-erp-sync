"""El pedido y el depósito de muestra que usan varios tests."""

from datetime import UTC, datetime
from decimal import Decimal

from fake_odoo import FakeOdoo

from hub.odoo import OdooClient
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


def stocked() -> FakeOdoo:
    """Un depósito con tres productos. Los precios de hoy no son los que pagó el cliente."""
    odoo = FakeOdoo()
    odoo.product("SPK-001", price=1500)
    odoo.product("LMP-001", price=999)
    odoo.product("SHIPPING")
    return odoo


def client(fake: FakeOdoo) -> OdooClient:
    return OdooClient("http://localhost:8069", "odoo", lambda: "key", fake.http())
