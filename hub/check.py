"""El control de la noche: compara los dos lados enteros, por si algo se escapó durante el día.

Compara de a muchos y no decide nada: si un pedido no coincide, pide revisarlo, y ahí se hace lo de siempre.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import batched
from zoneinfo import ZoneInfo

from hub.mirror import mirror
from hub.notebook import Notebook
from hub.odoo import OdooClient
from hub.orders import PAID, loaded_since, news, sales_of
from hub.shop import CENT, Placed, ShopClient

AT_ONCE = 500  # cuántos pedidos se buscan juntos en Odoo


@dataclass(frozen=True)
class Checked:
    orders: int  # cuántos se compararon
    products: int
    again: list[int]  # los pedidos que no coincidían, y de los que nadie sabía
    fixed: int  # cuántos productos hubo que corregir en la tienda


def due(now: datetime, last: datetime | None, hour: int, zone: ZoneInfo) -> bool:
    """Si desde el último control ya pasó una hora de control. Uno que quedó sin hacer porque el hub
    estaba apagado se hace apenas prende."""
    here = now.astimezone(zone)
    latest = here.replace(hour=hour, minute=0, second=0, microsecond=0)
    if latest > here:
        latest -= timedelta(days=1)
    return last is None or last < latest


def check(notebook: Notebook, shop: ShopClient, odoo: OdooClient, days: int = 30) -> Checked:
    """Compara los pedidos de los últimos `days` días, y todos los productos. Se anota recién al final: si
    se corta, se hace de nuevo."""
    since = notebook.now() - timedelta(days=days)
    placed = shop.placed_since(since)
    different = []
    for some in batched(placed, AT_ONCE, strict=False):
        sales = sales_of([order.id for order in some], odoo)
        different += [order.id for order in some if differs(order, sales[order.id])]
    different += gone(since, {order.id for order in placed}, shop, odoo)
    # Uno que falló y espera su próximo intento no es una novedad.
    different = sorted(set(different) - notebook.in_line())
    # Se piden todos, también los que ya vio una persona: puede haber cambiado algo. Pero esos no se
    # cuentan como novedad.
    notebook.ask(different, "night")
    known = notebook.known_problems(different)
    again = [order_id for order_id in different if order_id not in known]
    fixed = mirror(notebook, shop, odoo, night=True)
    done = Checked(len(placed), len(shop.products()), again, fixed)
    notebook.checked(done.orders, done.products, len(again), fixed)
    return done


def differs(order: Placed, sales: list[dict]) -> bool:
    """Si un pedido de la tienda no está igual en Odoo."""
    alive = [sale for sale in sales if sale["state"] != "cancel"]
    if order.status not in PAID:
        return bool(alive)
    if len(alive) != 1 or not alive[0]["shop_key"]:  # falta, lo cancelaron, está repetido o a mano
        return True
    total = Decimal(str(alive[0]["amount_total"]))
    return abs(total - order.total) > CENT or (
        order.status != "completed" and news(alive) in ("full", "stopped")
    )


def gone(since: datetime, placed: set[int], shop: ShopClient, odoo: OdooClient) -> list[int]:
    """Los que están en Odoo y ya no están en la tienda. Uno cargado mucho después de la compra tampoco
    está entre los de estos días: por eso se le pregunta a la tienda por cada uno."""
    missing = loaded_since(since, odoo) - placed
    if not missing:
        return []
    return list(missing - {order.id for order in shop.open_orders(also=missing)})
