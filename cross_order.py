"""Lleva un pedido de la tienda al depósito.

    python cross_order.py 61        el pedido número 61
    python cross_order.py --new     compra uno de muestra y lo lleva

Se puede repetir con el mismo pedido: no lo carga dos veces. Hace falta `start.py` antes. Termina con 0 si
el pedido está en el depósito, 2 si tiene que decidir una persona y 1 si no lo pudo llevar.
"""

import argparse
import os
import random
from pathlib import Path

import httpx

from buy import SAMPLE_BUYER, buy
from hub.errors import Failed, NoAnswer, Refused, Trouble, ask
from hub.odoo import OdooClient
from hub.orders import NeedsPerson, carry, ready
from hub.shop import ShopClient
from start import StartProblem, keys_path, read_keys, warehouse_key

HERE = Path(__file__).parent
NAMES = {"shop": "La tienda", "warehouse": "El depósito"}
SENTENCES = {
    "not_simple": "tiene algo que no se pasa solo: {odd}.",
    "no_email": "no trae el mail del cliente.",
    "no_address": "no trae la calle o la ciudad de entrega.",
    "unknown_code": "trae códigos que el depósito no conoce: {codes}.",
    "repeated_code": "trae códigos que en el depósito están en más de un producto: {codes}.",
    "two_customers": "es de {email}, y en el depósito hay más de un cliente con ese mail: {customers}.",
    "changed_after_loading": (
        "ya estaba cargado como {order}, y ahora en la tienda es distinto: {changed}."
        " No toqué nada. Cuando los dos digan lo mismo, se puede correr esto de nuevo."
    ),
    "total_differs": (
        "suma {shop} en la tienda y {warehouse} en el depósito."
        " Quedó cargado como {order}, sin confirmar."
    ),
    "cancelled_in_warehouse": "ya estaba cargado como {order}, y en el depósito lo cancelaron.",
}
ODD = {
    "coupon": "un cupón",
    "refund": "una devolución",
    "fee": "un cargo extra",
    "no_code": "un producto sin código",
    "uneven_price": "un renglón que no se puede dividir en un precio por unidad",
    "currency": "otra moneda",
    # Y lo que puede haber cambiado.
    "address": "la dirección de entrega",
    "lines": "los productos, las cantidades o los precios",
}


def tell(problem: NeedsPerson) -> str:
    """El motivo, en criollo. Viaja como un código con sus datos, y la frase se arma recién acá."""
    facts = {
        name: fact if isinstance(fact, str) else ", ".join(ODD.get(word, word) for word in fact)
        for name, fact in problem.facts.items()
    }
    return SENTENCES[problem.reason].format(**facts)


def cross(order_id: int, shop: ShopClient, odoo: OdooClient) -> tuple[int, str]:
    """Con qué termina el programa, y qué dice."""
    try:
        order = shop.order(order_id)
        if not ready(order):
            return 1, f"El pedido {order_id} está en «{order.status}»: solo se llevan los pagados."
        crossed = carry(order, odoo)
    except NeedsPerson as problem:
        return 2, f"Lo tiene que mirar una persona. El pedido {order_id} {tell(problem)}"
    except NoAnswer as trouble:
        return 1, f"{NAMES[trouble.system]} no contesta. Se prende con start.py."
    except Failed as trouble:
        return 1, f"{NAMES[trouble.system]} falló ({trouble.message}). Más tarde puede andar."
    except Refused as trouble:
        if (trouble.system, trouble.status) == ("warehouse", 401):
            return (
                1,
                "El depósito ya no acepta la clave del hub, que dura 90 días. start.py saca otra.",
            )
        return 1, f"{NAMES[trouble.system]} dijo que no ({trouble.message}). Insistir no sirve."
    said = f"El pedido {order_id} de la tienda está en el depósito como {crossed.name}."
    if crossed.short:
        said += f"\nOjo: no alcanza el stock de {', '.join(crossed.short)} para despacharlo."
    return 0, said


def address(variable: str, port: str) -> str:
    """Por dónde se llega. No es `localhost`, que en Windows pierde dos segundos en cada conexión."""
    return f"http://127.0.0.1:{os.environ.get(variable, port)}"


def shop_url() -> str:
    return address("SHOP_PORT", "8080")


def clients() -> tuple[ShopClient, OdooClient]:
    """Los dos sistemas, con las claves que dejaron `make_keys.py` y `start.py`."""
    keys, http = read_keys(HERE / ".env"), httpx.Client()
    if "SHOP_API_KEY" not in keys:
        raise StartProblem("El circuito no está armado: corré antes make_keys.py y start.py.")
    public_url = shop_url().replace("127.0.0.1", "localhost")  # como se llama la tienda a sí misma
    return (
        ShopClient(shop_url(), public_url, keys["SHOP_API_KEY"], keys["SHOP_API_SECRET"], http),
        OdooClient(address("WAREHOUSE_PORT", "8069"), "odoo", warehouse_key(keys_path()), http),
    )


def buy_a_sample() -> int:
    """Dos productos al azar, uno de cada uno, de los que tienen stock."""
    http = httpx.Client()
    asked = {"stock_status": "instock", "per_page": 100}
    products = ask("shop", http, "GET", f"{shop_url()}/wp-json/wc/store/v1/products", params=asked)
    items = {product["sku"]: 1 for product in random.sample(products, 2)}
    order_id = buy(shop_url(), items, "cod", SAMPLE_BUYER, http)
    print(f"Compré {' y '.join(items)}: es el pedido {order_id} de la tienda.")
    return order_id


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Lleva un pedido de la tienda al depósito.")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("order", nargs="?", type=int, help="el número del pedido en la tienda")
    which.add_argument("--new", action="store_true", help="compra uno de muestra y lo lleva")
    args = parser.parse_args(argv)
    try:
        shop, odoo = clients()
        order_id = buy_a_sample() if args.new else args.order
    except StartProblem as problem:
        raise SystemExit(str(problem)) from None
    except Trouble as trouble:
        raise SystemExit(f"No pude comprar: {trouble}. ¿Corriste start.py?") from None
    code, said = cross(order_id, shop, odoo)
    print(said)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
