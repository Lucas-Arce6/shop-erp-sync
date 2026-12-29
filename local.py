"""Dónde está cada cosa del circuito en esta compu, con qué clave se entra, y lo que hace en Odoo quien
trabaja en el depósito."""

import os
import random
from functools import lru_cache

import httpx

import start
from hub.odoo import OdooClient
from hub.shop import ShopClient


def address(variable: str, port: str) -> str:
    """Por dónde se llega. No es `localhost`, que en Windows pierde dos segundos en cada conexión."""
    return f"http://127.0.0.1:{os.environ.get(variable, port)}"


def shop_url() -> str:
    return address("SHOP_PORT", "8080")


def hub_url() -> str:
    return address("HUB_PORT", "8090")


def clients() -> tuple[ShopClient, OdooClient]:
    """La tienda y el depósito, con las mismas claves que usa el hub."""
    keys, http = start.read_keys(start.HERE / ".env"), httpx.Client()
    if "SHOP_API_KEY" not in keys:
        raise start.StartProblem("El circuito no está armado: corré antes make_keys.py y start.py.")
    public_url = shop_url().replace("127.0.0.1", "localhost")  # como se llama la tienda a sí misma
    warehouse = address("WAREHOUSE_PORT", "8069")
    return (
        ShopClient(shop_url(), public_url, keys["SHOP_API_KEY"], keys["SHOP_API_SECRET"], http),
        OdooClient(warehouse, "odoo", lambda: start.warehouse_key(start.keys_path()), http),
    )


# --- Odoo, como quien trabaja en el depósito --------------------------------------------------


SESSION_OVER = 100  # el código con que Odoo pide entrar de nuevo


@lru_cache
def admin_page(url: str) -> httpx.Client:
    """La pantalla de Odoo, ya con usuario y clave. Entrar tarda más de un segundo: se entra una vez."""
    password = start.read_keys(start.HERE / ".env")["WAREHOUSE_ADMIN_PASSWORD"]
    web = httpx.Client(timeout=60)
    login = {"params": {"db": "odoo", "login": "admin", "password": password}}
    web.post(f"{url}/web/session/authenticate", json=login).raise_for_status()
    return web


def as_admin(model: str, method: str, *args: object, **context: object) -> object:
    """Lo mismo que apretar un botón en la pantalla de Odoo. El hub no tiene permiso para esto."""
    url = address("WAREHOUSE_PORT", "8069")
    call = {"model": model, "method": method, "args": args, "kwargs": {"context": context}}

    def press() -> dict:
        return admin_page(url).post(f"{url}/web/dataset/call_kw", json={"params": call}).json()

    answer = press()
    if answer.get("error", {}).get("code") == SESSION_OVER:
        admin_page.cache_clear()
        answer = press()
    if "error" in answer:
        said = answer["error"].get("data", {}).get("message") or answer["error"]
        raise start.StartProblem(f"Odoo no quiso ({model}.{method}): {said}")
    return answer["result"]


def deliveries(sale: str) -> list[int]:
    """Los despachos que le quedan a un pedido, por su nombre en Odoo."""
    domain = [["origin", "=", sale], ["state", "not in", ["done", "cancel"]]]
    return as_admin("stock.picking", "search", domain)


def dispatch(sale: str) -> None:
    """Sale todo lo que está preparado."""
    done = as_admin("stock.picking", "button_validate", deliveries(sale))
    if done is not True:  # quedó una pregunta en la pantalla, y nada despachado
        raise start.StartProblem(f"Odoo no despachó {sale}: pregunta algo.")


def sell_at_the_counter(code: str | None = None, count: int = 1) -> str:
    """Vende en el mostrador, sin pasar por la tienda. Sin `code`, uno cualquiera que tenga stock."""
    wanted = ["default_code", "=", code] if code else ["free_qty", ">=", count]
    domain = [["is_storable", "=", True], wanted]
    found = as_admin("product.product", "search_read", domain, ["default_code"])
    product = random.choice(found)
    line = [0, 0, {"product_id": product["id"], "product_uom_qty": count}]
    [walk_in] = as_admin("res.partner", "search", [["email", "=", "zoe.aguirre@sur.test"]])
    sale = as_admin("sale.order", "create", {"partner_id": walk_in, "order_line": [line]})
    as_admin("sale.order", "action_confirm", [sale])
    return product["default_code"]
