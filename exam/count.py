"""Cómo terminó el día: qué pedidos y qué productos quedaron mal.

Mira solo la tienda y Odoo, los dos lados enteros, y no le pregunta nada al conector: así, los tres se miden
con la misma vara. Cada pedido cae en un solo renglón, el primero que le toque.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from hub.odoo import OdooClient
from hub.orders import NOT_CONFIRMED, PAID, REFERENCE
from hub.shelf import SHIPPING
from hub.shop import CENT, Placed, ShopClient

ALWAYS = datetime(2000, 1, 1, tzinfo=UTC)  # todos los pedidos: el circuito se arma de cero cada vez


@dataclass(frozen=True)
class Sale:
    """Un pedido en Odoo que vino de la tienda."""

    shop_order: int
    state: str
    total: Decimal
    shipped: bool


@dataclass(frozen=True)
class Ending:
    """Cómo quedaron los dos sistemas."""

    orders: list[Placed]  # en la tienda
    sales: list[Sale]  # en Odoo
    start: dict[str, int]  # cuánto había de cada código al abrir
    shown: dict[str, int]  # cuánto muestra la tienda ahora
    web: Counter[str]  # unidades vendidas por la tienda y no canceladas
    counter: Counter[str]  # y en el mostrador


@dataclass(frozen=True)
class Count:
    """Los números de los pedidos que quedaron mal, y los códigos de los productos."""

    lost: tuple[int, ...]
    repeated: tuple[int, ...]
    wrong_total: tuple[int, ...]
    wrong_state: tuple[int, ...]
    stock: tuple[str, ...]
    oversold: int  # unidades

    @property
    def clean(self) -> bool:
        """Si no quedó nada mal. Lo vendido de más se informa y no se exige: dos ventas de la última
        unidad en el mismo segundo no las evita ningún conector."""
        return not (
            self.lost or self.repeated or self.wrong_total or self.wrong_state or self.stock
        )


def count(ending: Ending) -> Count:
    wrong: dict[str, list[int]] = {
        name: [] for name in ("lost", "repeated", "wrong_total", "wrong_state")
    }
    for order in ending.orders:
        sales = [sale for sale in ending.sales if sale.shop_order == order.id]
        if problem := problem_of(order, sales):
            wrong[problem].append(order.id)
    left = {
        code: had - ending.web[code] - ending.counter[code] for code, had in ending.start.items()
    }
    return Count(
        **{name: tuple(sorted(orders)) for name, orders in wrong.items()},
        stock=tuple(
            code for code, units in sorted(left.items()) if ending.shown.get(code) != max(units, 0)
        ),
        oversold=sum(-units for units in left.values() if units < 0),
    )


def problem_of(order: Placed, sales: list[Sale]) -> str | None:
    paid = order.status in PAID
    alive = [sale for sale in sales if sale.state != "cancel"]
    if not alive:
        return "lost" if paid else None
    if len(alive) > 1:
        return "repeated"
    [sale] = alive
    if abs(sale.total - order.total) > CENT:
        return "wrong_total"
    # Sin confirmar, Odoo no le aparta la mercadería a nadie.
    confirmed = sale.state not in NOT_CONFIRMED
    told = sale.shipped == (order.status == "completed")  # el cliente sabe si salió o no
    return None if paid and confirmed and told else "wrong_state"


def look(shop: ShopClient, odoo: OdooClient, start: dict[str, int]) -> Ending:
    """Lee los dos sistemas enteros."""
    orders = shop.placed_since(ALWAYS)
    paid = {order.id for order in orders if order.status in PAID}
    web = Counter()
    for order in shop.open_orders(also=paid):
        if order.id in paid:
            for code, quantity in order.units:  # el mismo puede estar en dos renglones
                web[code] += quantity
    sales, walk_ins = [], []
    for row in odoo.call(
        "sale.order",
        "search_read",
        domain=[],
        fields=["client_order_ref", "state", "amount_total", "delivery_status"],
    ):
        reference = row["client_order_ref"] or ""
        if reference.startswith(REFERENCE):
            sales.append(
                Sale(
                    int(reference.removeprefix(REFERENCE)),
                    row["state"],
                    Decimal(str(row["amount_total"])).quantize(CENT),
                    shipped=row["delivery_status"] == "full",
                )
            )
        elif row["state"] not in {*NOT_CONFIRMED, "cancel"}:
            walk_ins.append(row["id"])
    shown = {product.code: product.stock for product in shop.products() if product.code in start}
    return Ending(orders, sales, start, shown, web, sold_at_the_counter(walk_ins, odoo))


def sold_at_the_counter(sales: list[int], odoo: OdooClient) -> Counter[str]:
    if not sales:
        return Counter()
    codes = {
        row["id"]: row["default_code"]
        for row in odoo.call(
            "product.product",
            "search_read",
            domain=[["default_code", "!=", False]],
            fields=["default_code"],
        )
    }
    units = Counter()
    for line in odoo.call(
        "sale.order.line",
        "search_read",
        domain=[["order_id", "in", sales], ["display_type", "=", False]],
        fields=["product_id", "product_uom_qty"],
    ):
        code = codes.get(line["product_id"][0])
        if code != SHIPPING:
            units[code] += int(line["product_uom_qty"])
    return units
