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
from datetime import date, datetime
from pathlib import Path
from typing import Never

import httpx
import uvicorn

from hub.app import create_app
from hub.errors import NoAnswer
from hub.mail import Mailer, Send, envelope, mailbox
from hub.notebook import Notebook, clock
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


def key_expires(file: Path = KEY) -> date | None:
    """Hasta cuándo sirve. `None` si no está: de eso avisa el corte."""
    try:
        return date.fromisoformat(json.loads(file.read_text("utf-8"))["expires"])
    except (OSError, ValueError, KeyError):
        return None


def warehouse(http: httpx.Client) -> OdooClient:
    """El depósito. El examen de fallas lo pone del otro lado de un intermediario (ver `exam/`)."""
    url = os.environ.get("WAREHOUSE_URL") or "http://warehouse:8069"
    return OdooClient(url, "odoo", warehouse_key, http)


def receive() -> None:
    app = create_app(open_notebook(), os.environ["SHOP_HOOK_SECRET"])
    # Adentro de la caja hay que escuchar en 0.0.0.0. Quién llega desde afuera lo decide compose.yaml.
    uvicorn.run(app, host="0.0.0.0", port=8090, server_header=False, proxy_headers=False)


def work() -> Never:
    env, http = os.environ, httpx.Client()
    key, secret = env["SHOP_API_KEY"], env["SHOP_API_SECRET"]
    shop = ShopClient("http://shop", env["SHOP_PUBLIC_URL"], key, secret, http)
    odoo = warehouse(http)
    config = Config(
        sweep=float(env.get("SWEEP_SECONDS") or Config.sweep),
        tell_after=float(env.get("TELL_AFTER_SECONDS") or Config.tell_after),
        lang=env.get("HUB_LANG") or Config.lang,
        page=env.get("HUB_PUBLIC_URL") or Config.page,
    )
    send = mailbox("mail", 1025, "hub@shop-erp-sync.test", "deposito@shop-erp-sync.test")
    alarm = Alarm(send, config)
    notebook = insist(open_notebook, alarm)
    mailer = Mailer(notebook, send, config, key_expires)
    keep_working(Worker(notebook, shop, odoo, config), mailer, alarm)


class Alarm:
    """El mail para cuando no hay cuaderno donde anotarlo. Uno solo, si las vueltas fallan hace rato."""

    def __init__(self, send: Send, config: Config, now: Callable[[], datetime] = clock):
        self._send, self._config, self._now = send, config, now
        self.fine()

    def fine(self) -> None:
        self._since: datetime | None = None
        self._told = False

    def failed(self, error: Exception) -> None:
        self._since = self._since or self._now()
        lasted = (self._now() - self._since).total_seconds()
        if self._told or lasted < self._config.tell_after:
            return
        since = self._since.isoformat()
        facts = {"since": since, "detail": type(error).__name__}  # el texto puede traer datos
        try:
            self._send(envelope(f"no_notebook:{since}", "no_notebook", facts, self._config))
        except Exception as problem:  # noqa: BLE001 (se insiste en la próxima vuelta)
            log.warning("tampoco sale el mail: %s: %.200s", type(problem).__name__, problem)
        else:
            self._told = True


def insist(
    start: Callable[[], Notebook], alarm: Alarm, sleep: Callable[[float], None] = time.sleep
) -> Notebook:
    """Abre el cuaderno. Si la base no anda, espera a que vuelva."""
    while True:
        try:
            return start()
        except Exception as error:  # noqa: BLE001
            log.error("no pude abrir el cuaderno: %s: %.300s", type(error).__name__, error)
            alarm.failed(error)
            sleep(AFTER_ERROR)


def keep_working(
    worker: Worker, mailer: Mailer, alarm: Alarm, sleep: Callable[[float], None] = time.sleep
) -> Never:
    """Vuelta tras vuelta, pase lo que pase. Si falla la base, no se pierde nada: lo que estaba a medias
    queda como antes, y se vuelve a empezar por el repaso."""
    while True:
        try:
            busy = worker.step()
        except Exception as error:  # noqa: BLE001 (que ninguna falla lo apague)
            log.error("se cortó la vuelta: %s: %.300s", type(error).__name__, error)
            worker.start_over()
            alarm.failed(error)
            sleep(AFTER_ERROR)
        else:
            alarm.fine()
            mailer.step()
            if not busy:
                sleep(IDLE)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(
        logging.WARNING
    )  # anota las direcciones, que llevan la firma
    {"receive": receive, "work": work}[sys.argv[1]]()
