"""Graba la demo: un corte de verdad, con lo que contestó el hub en cada momento.

    python make_keys.py     (una sola vez)
    python record_demo.py

Arma un circuito aparte, de cero, y al final lo borra: no toca el de `start.py`, que puede estar prendido.
Tarda unos ocho minutos. Deja la grabación en `web/src/demo.json`, y solo si al terminar las dos partes
coinciden: si se perdió o se repitió un pedido, no hay demo, hay un error para buscar.
"""

import json
import os
import shlex
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import httpx

import start
from buy import buy
from exam.count import Count, count, look
from exam.day import Purchase, Setup, make_day
from hub.orders import PAID
from local import as_admin, clients, dispatch, hub_url, sell_at_the_counter, shop_url

PROJECT = "shop-erp-sync-demo"
CIRCUIT = {
    "COMPOSE_PROJECT_NAME": PROJECT,
    "SHOP_PORT": "28080",
    "WAREHOUSE_PORT": "28069",
    "HUB_PORT": "28090",
    "MAIL_PORT": "28025",
}
OUT = start.HERE / "web" / "src" / "demo.json"
NEW_CODE, NEW_NAME, NEW_PRICE = "COK-410", "Titanium spork", 12900  # está solo en la tienda


@dataclass(frozen=True)
class Story:
    """Lo que pasa, y a los cuántos segundos."""

    seed: int = 5  # qué se compra y quién
    calm: tuple[float, ...] = (4, 14, 23, 46)
    counter: float = 30  # una venta en el mostrador
    ship: float = 36  # sale la primera compra
    off: float = 56
    cut: tuple[float, ...] = (62, 71, 79, 94, 103, 118, 127, 141, 156, 163, 178, 190, 204, 215)
    odd: int = 5  # cuál de las del corte trae el producto que el depósito no conoce
    called_off: int = 2  # y cuál cancela el cliente
    call_off: float = 158
    on: float = 250  # que el hub lo cuente como tres minutos: lo nota unos segundos después
    patience: float = 180  # hasta cuándo se espera que se ponga al día
    # Desde que se puso al día, lo que tarda una persona en cargar el producto y pedir que lo pruebe de nuevo
    person: float = 15
    ending: float = 20
    look_every: float = 0.3


@contextmanager
def own_circuit() -> Iterator[None]:
    """Todo lo que se haga adentro va al circuito de la demo, que después se borra."""
    before = {name: os.environ.get(name) for name in CIRCUIT}
    os.environ.update(CIRCUIT)
    try:
        start.docker_compose("down", "-v")  # por si quedó uno de una corrida cortada
        yield
    finally:
        try:
            os.environ.update(CIRCUIT)
            start.docker_compose("down", "-v")
        finally:
            for name, value in before.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


# --- Lo que se guarda -------------------------------------------------------------------------


# De cada cosa, solo lo que la página dibuja. Lo demás que contesta el hub no sale de esta compu.
ROWS = {
    "orders": ("order", "state", "item", "sale", "shop_status", "noted"),
    "waiting": ("order", "state", "item", "since", "tries"),
    "cases": ("order", "product", "state", "item", "reason", "again", "text"),
    "recent": ("id", "moment", "order", "what", "text"),
    "alerts": ("what", "text"),
}
GROWS = {"orders": "order", "recent": "id"}  # de estos, solo los renglones nuevos o cambiados


def slim(board: dict) -> dict:
    """El tablero sin lo que la página no usa. Que un sistema no anda ya lo dice `down`, y la página cuenta
    el rato con su reloj."""
    rows = {
        name: [{key: row[key] for key in keys} for row in board[name]]
        for name, keys in ROWS.items()
    }
    check = board["last_check"]
    return rows | {
        "alerts": [alert for alert in rows["alerts"] if alert["what"] != "system_down"],
        "counts": board["counts"],
        "down": {name: {"since": cut["since"]} for name, cut in board["down"].items()},
        "last_check": check and {"made": check["made"], "text": check["text"]},
    }


def pack(frames: list[tuple[float, dict]]) -> dict:
    """El primer tablero, y después solo lo que cambió, con su segundo."""
    before, changes = slim(frames[0][1]), []
    for at, board in frames[1:]:
        now = slim(board)
        change = {name: value for name, value in now.items() if value != before[name]}
        for name in GROWS.keys() & change.keys():
            change[name] = [row for row in now[name] if row not in before[name]]
        if change:
            changes.append([round(at, 1), change])
        before = now
    return {"board": slim(frames[0][1]), "changes": changes}


def save(recording: dict, found: Count, path: Path = OUT) -> None:
    if not found.clean or found.oversold:
        raise SystemExit(f"No se guarda: las dos partes no coinciden. {found}")
    path.write_text(json.dumps(recording, ensure_ascii=False, separators=(",", ":")), "utf-8")


# --- La grabación -----------------------------------------------------------------------------


class Watcher:
    """Mira el tablero todo el tiempo. Las horas son las del hub, así todo está en el mismo reloj."""

    def __init__(self, every: float):
        self.every, self.frames = every, []
        self.problem: Exception | None = None
        self._http, self._over = httpx.Client(timeout=10), threading.Event()
        self._thread = threading.Thread(target=self._watch, daemon=True)

    def board(self) -> dict:
        return self._http.get(f"{hub_url()}/api/board").raise_for_status().json()

    def _watch(self) -> None:
        try:
            while not self._over.is_set():
                self.frames.append(self.board())
                self._over.wait(self.every)
        except Exception as problem:  # noqa: BLE001 (lo cuenta `stop`, que está del otro lado)
            self.problem = problem

    def begin(self) -> None:
        self._thread.start()
        while not self.frames and not self.problem:
            time.sleep(0.05)

    def stop(self) -> list[tuple[float, dict]]:
        self._over.set()
        self._thread.join()
        if self.problem:
            raise self.problem
        return [(self.second(board), board) for board in self.frames]

    def second(self, board: dict) -> float:
        began, now = (datetime.fromisoformat(one["now"]) for one in (self.frames[0], board))
        return (now - began).total_seconds()

    def now(self) -> float:
        return self.second(self.board())

    def until(self, ready, seconds: float, what: str) -> float:
        limit = time.monotonic() + seconds
        while time.monotonic() < limit:
            if ready(board := self.board()):
                return self.second(board) if self.frames else 0
            time.sleep(self.every)
        raise SystemExit(f"En {seconds:.0f} s, {what}. Así no sirve.")


def in_wordpress(code: str) -> None:
    wp = "php -d memory_limit=512M /usr/local/bin/wp"
    start.docker_compose(*start.in_shop(f"{wp} eval {shlex.quote(code)}"))


def new_in_the_shop() -> None:
    """Alguien lo carga en la tienda y se olvida del depósito."""
    in_wordpress(
        f"$p = new WC_Product_Simple(); $p->set_name('{NEW_NAME}'); $p->set_sku('{NEW_CODE}');"
        f" $p->set_regular_price('{NEW_PRICE}'); $p->save();"
    )


def new_in_the_warehouse() -> None:
    """La persona lo carga en Odoo, con los mismos impuestos que un producto que ya estaba."""
    [other] = as_admin(
        "product.product", "search_read", [["default_code", "=", "COK-405"]], ["taxes_id"]
    )
    product = {
        "default_code": NEW_CODE,
        "name": NEW_NAME,
        "type": "consu",
        "is_storable": True,
        "list_price": NEW_PRICE,
        "taxes_id": [[6, 0, other["taxes_id"]]],
    }
    [created] = as_admin("product.product", "create", [product])
    [warehouse] = as_admin("stock.warehouse", "search_read", [], ["lot_stock_id"])
    counted = {
        "product_id": created,
        "location_id": warehouse["lot_stock_id"][0],
        "inventory_quantity": 20,
    }
    quants = as_admin("stock.quant", "create", [counted], inventory_mode=True)
    as_admin("stock.quant", "action_apply_inventory", quants)


def film(story: Story, purchases: tuple[Purchase, ...], watcher: Watcher) -> dict[str, float]:
    """Hace pasar todo, a su hora. Devuelve los momentos que la demo nombra."""
    shop, _ = clients()
    http, orders = httpx.Client(timeout=60), []

    def at(second: float) -> None:
        time.sleep(max(0, second - watcher.now()))

    def purchase(items: dict[str, int] | None = None) -> None:
        one = purchases[len(orders)]
        order = buy(shop_url(), items or one.items, "cod", one.buyer, http, skip_sold_out=True)
        if order is None:
            raise SystemExit("La tienda no le vendió nada a uno: con esta semilla no sirve.")
        orders.append(order)
        print(f"{watcher.now():5.0f} s  compra {order}", flush=True)

    def say(what: str) -> None:
        print(f"{watcher.now():5.0f} s  {what}", flush=True)

    def before_the_cut() -> None:
        for second in story.calm[:-1]:
            at(second)
            purchase()
        at(story.counter)
        say(f"mostrador: {sell_at_the_counter('COK-406')}")
        at(story.ship)
        [sale] = [row["sale"] for row in watcher.board()["orders"] if row["order"] == orders[0]]
        dispatch(sale)
        say(f"sale {sale}")
        at(story.calm[-1])
        purchase()

    before_the_cut()
    at(story.off)
    say("se apaga Odoo")
    start.docker_compose("stop", "warehouse")
    cut, called_off = len(orders), False
    for number, second in enumerate(story.cut):
        if second > story.call_off and not called_off:
            at(story.call_off)
            called_off = True
            path = f"/wp-json/wc/v3/orders/{orders[cut + story.called_off]}"
            shop._send("PUT", path, json={"status": "cancelled"})
            say("un cliente cancela")
        at(second)
        purchase({NEW_CODE: 1, "COK-405": 2} if number == story.odd else None)
    at(story.on)
    say("vuelve Odoo")
    start.docker_compose("up", "-d", "--wait", "warehouse")

    def caught_up(board: dict) -> bool:
        return not board["down"] and not board["waiting"] and bool(board["cases"])

    ready = watcher.until(caught_up, story.patience, "no se puso al día")
    say("se puso al día")
    at(ready + story.person)
    new_in_the_warehouse()
    moments = {"again": round(watcher.now(), 1)}
    order = orders[cut + story.odd]
    http.post(f"{hub_url()}/api/orders/{order}/again").raise_for_status()
    say("probar de nuevo")
    moments["done"] = watcher.until(lambda board: not board["cases"], 60, "no entró")
    at(moments["done"] + story.ending)
    return moments


def record(story: Story) -> tuple[dict, Count]:
    catalog, customers = (
        json.loads((start.HERE / "circuit" / name).read_text("utf-8"))
        for name in ("catalog.json", "customers.json")
    )
    setup = Setup(purchases=20, selling=240, cancelled=0, shipped=0, faults=False)
    purchases = make_day(story.seed, setup, catalog, customers).purchases
    watcher = Watcher(story.look_every)

    # Con la primera comparación ya hecha: si no, el producto nuevo aparecería enseguida como un caso.
    def quiet(board: dict) -> bool:
        return bool(board["last_check"]) and not board["alerts"] and not board["cases"]

    watcher.until(quiet, 120, "el circuito no quedó en paz")
    new_in_the_shop()
    watcher.begin()
    moments = film(story, purchases, watcher)
    frames = watcher.stop()

    down = [second for second, board in frames if board["down"]]
    moments["off"] = round(down[0], 1)
    moments["on"] = round(next(at for at, board in frames if at > down[0] and not board["down"]), 1)
    ending = look(*clients(), {item["sku"]: item["stock"] for item in catalog})
    entered = {sale.shop_order for sale in ending.sales if sale.state != "cancel"}
    totals = {
        "orders": len(ending.orders),
        "loaded": len(entered),
        "cancelled": sum(order.status not in PAID for order in ending.orders),
    }
    recording = {"began": frames[0][1]["now"], "length": round(frames[-1][0], 1)}
    return recording | {"moments": moments, "count": totals} | pack(frames), count(ending)


def main() -> None:
    with own_circuit():
        start.main()
        recording, found = record(Story())
    save(recording, found)
    print(f"\nGrabado: {recording['count']}, {OUT.stat().st_size / 1000:.0f} KB en {OUT.name}.")


if __name__ == "__main__":
    main()
