"""Dónde está cada cosa del circuito en esta compu, y con qué clave se entra."""

import os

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
