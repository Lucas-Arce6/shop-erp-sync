"""Los dos conectores simples contra los que se compara el hub en el examen.

No son ningún producto: están escritos para el examen, lo mejor que se pudo **sin las tres cosas que tiene
el hub**: un cuaderno donde anotar cada aviso, una clave que Odoo no deje repetir, y un repaso de la tienda
cada tanto. Pasan los datos con las mismas funciones que el hub, así que si algo sale distinto no es por un
dato mal copiado.

- El **directo** hace el trabajo mientras la tienda espera, y si algo falla contesta que falló.
- El **directo con reintentos** repite tres veces cada paso que falla, con un segundo en el medio, como el
  botón "Retry on fail" de n8n.

Los dos miran si el pedido ya está antes de crearlo, terminan el que quedó por la mitad, y cada 15 segundos
copian a la tienda el stock, los precios y lo despachado. Atienden varios avisos a la vez, como cualquier
servidor web.

    python -m exam.simple       lo corre Docker (ver exam/compose.yaml)
"""

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from itertools import batched
from typing import Any, Never

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from hub.app import MAX_BODY, TEST_MESSAGE, signed
from hub.errors import Trouble
from hub.mirror import AT_ONCE, kept
from hub.odoo import OdooClient
from hub.orders import (
    NOT_CONFIRMED,
    REFERENCE,
    address_in_odoo,
    find_products,
    lines_in_odoo,
    ready,
)
from hub.shelf import Change, left
from hub.shop import ShopClient, ShopOrder, parse_order
from run_hub import warehouse

TRIES = 3  # los de "Retry on fail" de n8n 3.7.6: tres veces en total, con un segundo en el medio
WAIT = 1
COPY_EVERY = 15  # lo mismo que tarda el hub en volver a mirar
log = logging.getLogger("simple")


class Stubborn:
    """El mismo cliente, pero cada llamada que falla se repite. No mira si la anterior llegó a guardar
    algo: el que repite un paso no lo sabe."""

    def __init__(self, client: Any, tries: int, wait: float):
        self._client, self._tries, self._wait = client, tries, wait

    def __getattr__(self, name: str) -> Callable:
        work = getattr(self._client, name)
        return lambda *args, **params: insist(
            lambda: work(*args, **params), self._tries, self._wait
        )


def insist(work: Callable[[], Any], tries: int, wait: float) -> Any:
    for _ in range(tries - 1):
        try:
            return work()
        except Trouble:
            time.sleep(wait)
    return work()


# --- La ida -----------------------------------------------------------------------------------


def load(order: ShopOrder, odoo: OdooClient) -> str:
    """Deja el pedido en Odoo como dice el aviso. Devuelve qué hizo."""
    sales = odoo.call(
        "sale.order",
        "search_read",
        domain=[["client_order_ref", "=", f"{REFERENCE}{order.id}"]],
        fields=["state"],
    )
    if not ready(order):
        alive = [sale["id"] for sale in sales if sale["state"] != "cancel"]
        if alive:
            odoo.call("sale.order", "action_cancel", alive)
        return "cancelled" if alive else "nothing"
    if any(sale["state"] not in NOT_CONFIRMED for sale in sales):
        return "nothing"  # ya está, o ya se canceló: este aviso es viejo
    sale = sales[0]["id"] if sales else create(order, odoo)
    odoo.call("sale.order", "action_confirm", [sale])
    return "finished" if sales else "loaded"


def create(order: ShopOrder, odoo: OdooClient) -> int:
    products = find_products(order, odoo)
    customers = odoo.call(
        "res.partner",
        "search_read",
        domain=[["email_normalized", "=", order.email], ["parent_id", "=", False]],
        fields=["name"],
    )
    customer = (
        customers[0]["id"]
        if customers
        else new(odoo, "res.partner", {"name": order.customer, "email": order.email})
    )
    place = address_in_odoo(order, odoo) | {"parent_id": customer, "type": "delivery"}
    lines = [
        [0, 0, {"product_id": product, "product_uom_qty": count, "price_unit": float(unit)}]
        for product, count, unit in lines_in_odoo(order, products)
    ]
    sale = {
        "partner_id": customer,
        "partner_shipping_id": new(odoo, "res.partner", place),
        "client_order_ref": f"{REFERENCE}{order.id}",
        "order_line": lines,
    }
    return new(odoo, "sale.order", sale)


def new(odoo: OdooClient, model: str, values: dict) -> int:
    [number] = odoo.call(model, "create", vals_list=[values])
    return number


# --- La vuelta --------------------------------------------------------------------------------


def copy_back(shop: ShopClient, odoo: OdooClient) -> None:
    """La tienda queda con el stock y los precios de Odoo, y con lo despachado completado."""
    warehouse = {product.code: product for product in kept(odoo)}
    changes = []
    for product in shop.products():
        if found := warehouse.get(product.code):
            stock = left(found, 0)  # la misma cuenta que hace el hub
            if (product.stock, product.price) != (stock, found.price):
                changes.append(Change(product, None, stock, found.price))
    for some in batched(changes, AT_ONCE, strict=False):
        shop.publish(list(some))

    waiting = {f"{REFERENCE}{order.id}": order.id for order in shop.open_orders()}
    if not waiting:
        return
    for sale in odoo.call(
        "sale.order",
        "search_read",
        domain=[["client_order_ref", "in", list(waiting)], ["state", "!=", "cancel"]],
        fields=["client_order_ref", "delivery_status"],
    ):
        if sale["delivery_status"] == "full":
            shop.complete(waiting[sale["client_order_ref"]])


def keep_copying(shop: ShopClient, odoo: OdooClient) -> Never:
    while True:
        time.sleep(COPY_EVERY)
        try:
            copy_back(shop, odoo)
        except Exception as error:  # noqa: BLE001 (que una falla no lo apague)
            log.warning("no pude copiar: %s: %.200s", type(error).__name__, error)


# --- El programa ------------------------------------------------------------------------------


def create_app(odoo: OdooClient, secret: str, tries: int = 1, wait: float = WAIT) -> FastAPI:
    """Recibe los avisos y hace el trabajo antes de contestar. Con `tries`, si falla empieza de nuevo el
    trabajo entero, y vuelve a mirar si el pedido está: es la otra forma de reintentar."""
    app = FastAPI(docs_url=None, redoc_url=None, max_body_size=MAX_BODY)

    @app.post("/shop/notices")
    async def notices(request: Request) -> dict:
        body = await request.body()
        signature = request.headers.get("x-wc-webhook-signature", "")
        if not signature and TEST_MESSAGE.fullmatch(body):
            return {"done": "nothing"}  # la prueba que hace la tienda al dar de alta un aviso
        if not signed(body, signature, secret):
            raise HTTPException(401, "not_signed")
        data = json.loads(body)
        if "status" not in data:
            return {
                "done": "nothing"
            }  # un pedido borrado: viene solo su número. En el examen no hay
        order = parse_order(data)
        try:
            done = await run_in_threadpool(insist, lambda: load(order, odoo), tries, wait)
        except Exception as error:  # noqa: BLE001 (lo que hace cualquier programa que se rompe)
            log.warning("%s: %s: %.200s", order.id, type(error).__name__, error)
            raise HTTPException(500, "failed") from None
        log.info("%s: %s", order.id, done)
        return {"done": done}

    return app


def main() -> None:
    env, http = os.environ, httpx.Client()
    key, secret = env["SHOP_API_KEY"], env["SHOP_API_SECRET"]
    shop = ShopClient("http://shop", env["SHOP_PUBLIC_URL"], key, secret, http)
    odoo = warehouse(http)
    whole_job = bool(env.get("WHOLE_JOB"))
    if env.get("RETRIES") and not whole_job:
        shop, odoo = Stubborn(shop, TRIES, WAIT), Stubborn(odoo, TRIES, WAIT)
    app = create_app(odoo, env["SHOP_HOOK_SECRET"], TRIES if whole_job else 1)
    threading.Thread(target=keep_copying, args=(shop, odoo), daemon=True).start()
    uvicorn.run(app, host="0.0.0.0", port=8090, server_header=False, proxy_headers=False)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    main()
