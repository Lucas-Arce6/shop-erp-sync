"""La mirada: cada pocos segundos se miran los dos lados, y la tienda queda como dice el depósito.

Publica el stock y los precios, y pide revisar los pedidos que se movieron en Odoo. Qué se hace con un
pedido no se decide acá: lo decide `visit`, como siempre.

La gente compra mientras se mira. Por eso los pedidos se leen dos veces, antes y después de leer el stock:
si uno entró o se canceló en el medio, no se sabe si ese stock ya lo tenía descontado, y sus productos se
dejan para la próxima.
"""

from collections import Counter
from collections.abc import Iterable
from decimal import Decimal
from itertools import batched

from hub.errors import Failed
from hub.notebook import Notebook
from hub.odoo import OdooClient
from hub.orders import has_its_goods, news, sales_of
from hub.shelf import Change, Kept, compare
from hub.shop import CENT, OpenOrder, ShopClient

HOLDS = {"on-hold", "processing", "completed"}  # así, la tienda ya descontó la mercadería
AT_ONCE = 50  # cuántos productos se cambian en cada pedido a la tienda


def mirror(notebook: Notebook, shop: ShopClient, odoo: OdooClient, night: bool = False) -> int:
    """Una mirada completa. Devuelve cuántos productos hubo que cambiar en la tienda.

    Con `night`, además, avisa de los códigos que están en un solo lado: de día puede ser que recién los
    estén cargando.
    """
    before = shop.open_orders(notebook.unloaded())
    on_sale = shop.products()
    after = shop.open_orders(order.id for order in before)
    warehouse = kept(odoo)
    if not warehouse:
        raise Failed("warehouse", "no mostró ningún producto")
    in_odoo = notebook.waiting_to_ship()
    sales = sales_of(in_odoo | {order.id for order in after}, odoo)
    notebook.moved({order_id: news(sales[order_id]) for order_id in in_odoo})

    unsure = moving(before, after)
    changes, problems = compare(on_sale, warehouse, held(after, sales, notebook))
    changes = [change for change in changes if change.product.code not in unsure]
    changed = 0
    for some in batched(changes, AT_ONCE, strict=False):
        refused = shop.publish(list(some))
        for code, message in refused.items():
            problems[code] = ("shop_said_no", {"message": message})
        done = [change for change in some if change.product.code not in refused]
        changed += len(done)
        write_down(notebook, done)
    notebook.product_problems(problems, night, unsure)
    notebook.looked()
    return changed


def kept(odoo: OdooClient) -> list[Kept]:
    """Los productos del depósito que están para vender."""
    rows = odoo.call(
        "product.product",
        "search_read",
        domain=[["default_code", "!=", False], ["sale_ok", "=", True]],
        fields=[
            "default_code",
            "free_qty",
            "qty_available",
            "outgoing_qty",
            "list_price",
            "is_storable",
        ],
    )
    return [
        Kept(
            code=row["default_code"],
            free=row["free_qty"],
            on_hand=row["qty_available"],
            promised=row["outgoing_qty"],
            price=Decimal(str(row["list_price"])).quantize(CENT),
            counted=row["is_storable"],
        )
        for row in rows
    ]


def moving(before: Iterable[OpenOrder], after: Iterable[OpenOrder]) -> set[str]:
    """Los códigos de los pedidos que cambiaron entre las dos lecturas."""
    return {code for order in set(before) ^ set(after) for code, _ in order.units}


def held(orders: list[OpenOrder], sales: dict[int, list[dict]], notebook: Notebook) -> Counter[str]:
    """Las unidades que la tienda vendió y Odoo da por libres: todavía no tiene el pedido, o lo cancelaron
    ahí y en la tienda sigue pagado.

    Las de un pedido que resolvió una persona no cuentan: si lo cargó a mano, Odoo ya las descuenta.
    """
    resolved = notebook.resolved(order.id for order in orders)
    units = Counter()
    for order in orders:
        set_aside = any(has_its_goods(sale) for sale in sales[order.id])
        if order.status in HOLDS and not set_aside and order.id not in resolved:
            for code, count in order.units:
                units[code] += count
    return units


def write_down(notebook: Notebook, changes: Iterable[Change]) -> None:
    for change in changes:
        before, code = change.product, change.product.code
        if change.add is not None:
            after = str(before.stock + change.add)
            notebook.changed_product(code, "new_stock", str(before.stock), after)
        if change.stock is not None:
            notebook.changed_product(code, "new_stock", "", str(change.stock))
        if change.price is not None:
            what = "offer_removed" if before.price == change.price else "new_price"
            notebook.changed_product(code, what, str(before.price or ""), str(change.price))
