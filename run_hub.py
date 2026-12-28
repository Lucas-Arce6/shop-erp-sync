"""Prende una de las dos partes del hub. Lo corre Docker, adentro de su caja (ver compose.yaml).

    python run_hub.py receive     recibe los avisos de la tienda y los anota
    python run_hub.py work        toma cada pedido anotado y deja a Odoo igual que la tienda

Son dos programas para que uno no dependa del otro: si el que trabaja se cuelga, los avisos se siguen
anotando. Se hablan solo por la base.
"""

import json
import logging
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Never

import httpx
import uvicorn

from hub.app import create_app
from hub.errors import NoAnswer
from hub.notebook import Notebook
from hub.odoo import OdooClient
from hub.shop import ShopClient
from hub.worker import Config, Worker

KEY = Path("/keys/odoo.json")
IDLE = 1  # segundos entre una vuelta y la siguiente, cuando no hay nada que hacer
AFTER_ERROR = 5
log = logging.getLogger("hub")


def open_notebook() -> Notebook:
    password = os.environ["HUB_DB_PASSWORD"]  # la inventa make_keys.py, solo con letras y números
    return Notebook(f"postgresql+psycopg://hub:{password}@db:5432/hub")


def warehouse_key(file: Path = KEY) -> str:
    """La clave de Odoo. Se lee cada vez: `start.py` la cambia antes de que venza."""
    try:
        return json.loads(file.read_text("utf-8"))["key"]
    except (OSError, ValueError, KeyError):
        raise NoAnswer("warehouse", "falta la clave de Odoo: la saca start.py") from None


def receive() -> None:
    app = create_app(open_notebook(), os.environ["SHOP_HOOK_SECRET"])
    # Adentro de la caja hay que escuchar en 0.0.0.0. Quién llega desde afuera lo decide compose.yaml.
    uvicorn.run(app, host="0.0.0.0", port=8090, server_header=False, proxy_headers=False)


def work() -> Never:
    env, http = os.environ, httpx.Client()
    key, secret = env["SHOP_API_KEY"], env["SHOP_API_SECRET"]
    shop = ShopClient("http://shop", env["SHOP_PUBLIC_URL"], key, secret, http)
    odoo = OdooClient("http://warehouse:8069", "odoo", warehouse_key, http)
    config = Config(sweep=float(env.get("SWEEP_SECONDS") or Config.sweep))
    keep_working(Worker(open_notebook(), shop, odoo, config))


def keep_working(worker: Worker, sleep: Callable[[float], None] = time.sleep) -> Never:
    """Vuelta tras vuelta, pase lo que pase. Si falla la base, no se pierde nada: lo que estaba a medias
    queda como antes, y se vuelve a empezar por el repaso."""
    while True:
        try:
            busy = worker.step()
        except Exception as error:  # noqa: BLE001 (que ninguna falla lo apague)
            log.error("se cortó la vuelta: %s: %.300s", type(error).__name__, error)
            worker.start_over()
            sleep(AFTER_ERROR)
        else:
            if not busy:
                sleep(IDLE)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(
        logging.WARNING
    )  # anota las direcciones, que llevan la firma
    {"receive": receive, "work": work}[sys.argv[1]]()
