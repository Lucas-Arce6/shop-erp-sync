"""Llevar un pedido de la tienda a Odoo, o cancelarlo.

Se puede cortar en cualquier paso y volver a empezar: cada uno se fija primero si ya está hecho. Y si
Odoo guardó algo pero la respuesta se perdió, el segundo intento no lo repite, porque cada cosa que
creamos lleva la clave que tiene en la tienda (`shop_key`) y la base de Odoo no deja repetirla.

Que haya uno solo no quiere decir que siga igual: si en la tienda lo cambiaron después, no se da por bueno.
"""

import html
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from hub.errors import Failed, Refused
from hub.odoo import OdooClient
from hub.shop import CENT, CURRENCY, ShopOrder

SHIPPING = "SHIPPING"  # el producto de Odoo que representa el envío
PAID = {"processing", "completed"}  # pagado, o paga al recibir
NOT_CONFIRMED = {"draft", "sent"}
SHORT = {
    "confirmed",
    "partially_available",
}  # esperan mercadería: no alcanzó, o alcanzó para una parte


class NeedsPerson(Exception):
    """No se puede seguir sin que alguien decida. `facts` es lo que esa persona necesita saber."""

    def __init__(self, reason: str, **facts: str | list[str]):
        super().__init__(f"{reason} {facts}")
        self.reason = reason
        self.facts = facts


@dataclass(frozen=True)
class Crossed:
    """El pedido ya está en Odoo. `short` son los códigos que no alcanzan para despachar."""

    order_id: int
    name: str
    short: tuple[str, ...]


def ready(order: ShopOrder) -> bool:
    """Si ya se puede llevar. El que espera una transferencia, todavía no."""
    return order.status in PAID


def carry(order: ShopOrder, odoo: OdooClient) -> Crossed:
    """Deja el pedido cargado y confirmado en Odoo, una sola vez por más que se repita."""
    if order.odd:
        raise NeedsPerson("not_simple", odd=list(order.odd))
    if not order.email:
        raise NeedsPerson("no_email")
    if not (order.address.street and order.address.city):
        raise NeedsPerson("no_address")
    products = find_products(order, odoo)  # antes de crear nada: si falta un código, no queda nada
    customer = find_customer(order, odoo)
    address, lines = address_in_odoo(order, odoo), lines_in_odoo(order, products)
    delivery = find_delivery(order, customer, address, odoo)
    sale = find_sale(order, customer, delivery["id"], lines, odoo)
    if sale["state"] == "cancel":
        raise NeedsPerson("cancelled_in_warehouse", order=sale["name"])
    same = {"address": same_address(delivery, address), "lines": same_lines(sale, lines, odoo)}
    if changed := [what for what, is_same in same.items() if not is_same]:
        if sale["state"] in NOT_CONFIRMED:  # se cortó por la mitad, y todavía no reservó stock
            raise NeedsPerson("changed_before_confirming", order=sale["name"], changed=changed)
        raise NeedsPerson("changed_after_loading", order=sale["name"], changed=changed)
    total, currency = Decimal(str(sale["amount_total"])).quantize(CENT), sale["currency_id"][1]
    if abs(total - order.total) > CENT or currency != CURRENCY:
        raise NeedsPerson(
            "total_differs",
            order=sale["name"],
            shop=f"{order.total} {CURRENCY}",
            warehouse=f"{total} {currency}",
        )
    if sale["state"] in NOT_CONFIRMED:
        confirm(sale, order, odoo)
    return Crossed(sale["id"], sale["name"], short_of_stock(sale["id"], products, odoo))


def cancel(order_id: int, odoo: OdooClient) -> str | None:
    """Lo cancela y libera el stock. Devuelve su nombre en Odoo, o `None` si nunca se cargó.

    Odoo deja cancelar un pedido que ya salió, y contesta que está todo bien. Por eso se mira antes, y
    otra vez después: lo pueden haber despachado justo en el medio.
    """
    sales = look_for_sale(order_id, odoo)
    if not sales:
        return None
    [sale] = sales
    if shipped(sale["id"], odoo):
        raise NeedsPerson("already_shipped", order=sale["name"])
    if sale["state"] != "cancel":
        odoo.call("sale.order", "action_cancel", [sale["id"]])
        if shipped(sale["id"], odoo):
            raise NeedsPerson("already_shipped", order=sale["name"])
    return sale["name"]


# --- Los pasos --------------------------------------------------------------------------------


def find_products(order: ShopOrder, odoo: OdooClient) -> dict[str, int]:
    """El producto de Odoo de cada código. No se elige al azar ni se inventa ninguno."""
    codes = list(dict.fromkeys(line.sku for line in order.lines))
    if order.shipping:
        codes.append(SHIPPING)
    found = defaultdict(list)
    for product in odoo.call(
        "product.product",
        "search_read",
        domain=[["default_code", "in", codes]],
        fields=["default_code"],
    ):
        found[product["default_code"]].append(product["id"])
    if unknown := [code for code in codes if not found[code]]:
        raise NeedsPerson("unknown_code", codes=unknown)
    if repeated := [code for code in codes if len(found[code]) > 1]:
        raise NeedsPerson("repeated_code", codes=repeated)
    return {code: found[code][0] for code in codes}


def find_customer(order: ShopOrder, odoo: OdooClient) -> int:
    """El cliente con ese mail. Si ya estaba en Odoo, se usa sin tocarle nada."""

    def look() -> list[dict]:
        # El que trajo la tienda vale aunque en Odoo le hayan cambiado el mail o lo hayan archivado: la
        # base no va a dejar crear otro con la misma clave.
        same_mail = [["active", "=", True], ["email_normalized", "=", order.email]]
        return odoo.call(
            "res.partner",
            "search_read",
            domain=[
                *("|", ["shop_key", "=", order.email]),
                *("&", "&", *same_mail, ["parent_id", "=", False]),
            ],
            fields=["name"],
            context={"active_test": False},
        )

    customers = find_or_create(
        odoo,
        "res.partner",
        look,
        lambda: {"name": order.customer, "email": order.email, "shop_key": order.email},
    )
    if len(customers) > 1:
        names = [customer["name"] for customer in customers]
        raise NeedsPerson("two_customers", email=order.email, customers=names)
    return customers[0]["id"]


def address_in_odoo(order: ShopOrder, odoo: OdooClient) -> dict:
    """La dirección de entrega, como la guarda Odoo."""
    address, place = order.address, {}
    states = odoo.call(
        "res.country.state",
        "search_read",
        domain=[["country_id.code", "=", address.country], ["code", "=", address.state]],
        fields=["country_id"],
    )
    if states:
        place = {"state_id": states[0]["id"], "country_id": states[0]["country_id"][0]}
    return place | {
        "name": address.name or order.customer,
        "street": address.street,
        "city": address.city,
        "zip": address.postcode,
        "phone": address.phone,
    }


def find_delivery(order: ShopOrder, customer: int, address: dict, odoo: OdooClient) -> dict:
    """La dirección de envío de este pedido, colgada del cliente."""
    key = f"order:{order.id}"

    def look() -> list[dict]:
        return odoo.call(
            "res.partner",
            "search_read",
            domain=[["shop_key", "=", key]],
            fields=list(address),
            context={"active_test": False},
        )

    new = address | {"parent_id": customer, "type": "delivery", "shop_key": key}
    return find_or_create(odoo, "res.partner", look, lambda: new)[0]


def same_address(delivery: dict, address: dict) -> bool:
    def plain(value: object) -> object:
        """Odoo contesta `[7, "Córdoba"]` por un enlace, y `False` por un campo vacío."""
        return value[0] if isinstance(value, list) else value or ""

    return all(plain(delivery[field]) == plain(value) for field, value in address.items())


def lines_in_odoo(order: ShopOrder, products: dict[str, int]) -> list[tuple[int, int, Decimal]]:
    """Producto, cantidad y precio de cada renglón. El envío es uno más."""
    lines = [(products[line.sku], line.quantity, line.unit) for line in order.lines]
    if order.shipping:
        lines.append((products[SHIPPING], 1, order.shipping))
    return lines


def same_lines(sale: dict, lines: list[tuple[int, int, Decimal]], odoo: OdooClient) -> bool:
    found = odoo.call(
        "sale.order.line",
        "search_read",
        domain=[["order_id", "=", sale["id"]], ["display_type", "=", False]],  # sin los títulos
        fields=["product_id", "product_uom_qty", "price_unit"],
    )
    loaded = [
        (line["product_id"][0], line["product_uom_qty"], Decimal(str(line["price_unit"])))
        for line in found
    ]
    return sorted(loaded) == sorted(lines)


def look_for_sale(order_id: int, odoo: OdooClient) -> list[dict]:
    return odoo.call(
        "sale.order",
        "search_read",
        domain=[["shop_key", "=", str(order_id)]],
        fields=["name", "state", "amount_total", "currency_id"],
    )


def find_sale(
    order: ShopOrder,
    customer: int,
    delivery: int,
    lines: list[tuple[int, int, Decimal]],
    odoo: OdooClient,
) -> dict:
    """El pedido en Odoo, con todos sus renglones: entran juntos o no entra ninguno."""
    new = {
        "partner_id": customer,
        "partner_shipping_id": delivery,
        "shop_key": str(order.id),
        "client_order_ref": f"WEB-{order.id}",
        "order_line": [
            # El precio va escrito: es lo que pagó el cliente, aunque hoy en Odoo valga otra cosa.
            [0, 0, {"product_id": product, "product_uom_qty": count, "price_unit": float(unit)}]
            for product, count, unit in lines
        ],
    }
    if order.note:
        text = html.escape(order.note, quote=False).replace("\n", "<br>")
        new["note"] = f"<p>Customer note: {text}</p>"
    return find_or_create(odoo, "sale.order", lambda: look_for_sale(order.id, odoo), lambda: new)[0]


def find_or_create(
    odoo: OdooClient, model: str, look: Callable[[], list[dict]], values: Callable[[], dict]
) -> list[dict]:
    """Busca y, si no está, crea. Si otro lo creó justo en el medio, usa ese."""
    if found := look():
        return found
    refusal = None
    try:
        odoo.call(model, "create", vals_list=[values()])
    except Refused as error:
        if error.status != 422:
            raise
        refusal = error  # puede ser que ya esté, o cualquier otra queja: lo dice la búsqueda
    if found := look():
        return found
    raise refusal or Failed("warehouse", f"creó {model} y no aparece")


def confirm(sale: dict, order: ShopOrder, odoo: OdooClient) -> None:
    """Lo confirma, y con eso Odoo reserva el stock."""
    try:
        odoo.call("sale.order", "action_confirm", [sale["id"]])
    except Refused as error:
        if error.status != 422:
            raise
        [sale] = look_for_sale(order.id, odoo)
        if sale["state"] in NOT_CONFIRMED:
            raise  # no es que otro lo confirmó antes: la queja es otra


def shipped(sale_id: int, odoo: OdooClient) -> bool:
    """Si algo de este pedido ya salió para el cliente, aunque sea una parte."""
    gone = [["state", "=", "done"], ["location_dest_usage", "=", "customer"]]
    domain = [["sale_line_id.order_id", "=", sale_id], *gone]
    return bool(odoo.call("stock.move", "search_read", domain=domain, fields=["product_id"]))


def short_of_stock(sale_id: int, products: dict[str, int], odoo: OdooClient) -> tuple[str, ...]:
    """Los códigos sin mercadería suficiente. El despacho entero no sirve para saberlo: dice que está
    listo aunque le falte algo, así que se mira renglón por renglón."""
    moves = odoo.call(
        "stock.move",
        "search_read",
        domain=[["sale_line_id.order_id", "=", sale_id], ["state", "in", sorted(SHORT)]],
        fields=["product_id"],
    )
    missing = {move["product_id"][0] for move in moves}
    return tuple(code for code, product in products.items() if product in missing)
