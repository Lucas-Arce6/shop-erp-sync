"""Un día de ventas en un circuito de verdad: compra, vende, despacha, rompe cosas y mira cómo quedó.

Corre con las variables de `environment` puestas, que dicen cuál es el circuito (ver `run_exam.py`). Cada uno
se arma de cero y se borra al terminar. Al conector no se le pregunta nada: se lo mira desde afuera.
"""

import json
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from itertools import count as numbers
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

import start
from buy import buy
from exam.count import Count, Ending, count, look
from exam.day import CounterSale, Day, Fault, Purchase, Setup, make_day
from hub.check import due
from hub.errors import Trouble
from hub.mirror import kept
from hub.odoo import OdooClient
from hub.orders import REFERENCE
from hub.shop import NOTICES, ORDERS, ShopClient
from hub.worker import Config
from local import as_admin, clients, deliveries, dispatch, hub_url, sell_at_the_counter, shop_url

EXAM = "shop-erp-sync-exam-"
BUYERS = 6  # cuántos compran a la vez
LOOK_EVERY = 5
TRY_AGAIN = 3  # segundos hasta volver a probar algo que todavía no se puede
GIVE_UP = 3  # cuántas veces Odoo puede decir que no
SLACK = 3  # segundos de diferencia que se le perdonan a dos relojes
ON_THE_WAY = 10  # segundos que puede tardar un aviso de la tienda
HOLD = 90  # en cuánto tienen que quedar apagados los avisos. Más de lo que la tienda espera una respuesta
TLS = httpx.create_ssl_context()  # se arma una sola vez: tarda, y acá no hace falta

Run = Callable[..., str]


@dataclass(frozen=True)
class Connector:
    title: str
    services: tuple[str, ...]  # sus programas: los que se cortan
    ports: int  # con qué número empiezan los suyos
    env: dict[str, str] = field(default_factory=dict)
    helpers: tuple[str, ...] = ()


CONNECTORS = {
    "direct": Connector("Direct", ("simple",), 280),
    "retries": Connector("Direct with retries", ("simple",), 281, {"RETRIES": "1"}),
    "hub": Connector(
        "**This hub**",
        ("receiver", "carrier"),
        282,
        {"CONNECTOR_URL": "http://receiver:8090"},
        helpers=("mail",),
    ),
}


# --- El circuito ------------------------------------------------------------------------------


def environment(
    name: str, seed: int, calm: bool = False, short: bool = False, whole_job: bool = False
) -> dict[str, str]:
    """Las variables de un circuito del examen. Con ellas, `start.py` y `local.py` hablan con ese.

    Van todas siempre, vacías las que no son de este: así una ronda no deja puestas las de otro conector.
    """
    connector = CONNECTORS[name]
    nobodys = {variable: "" for other in CONNECTORS.values() for variable in other.env}
    return (
        nobodys
        | {
            "COMPOSE_PROJECT_NAME": EXAM + name,
            "COMPOSE_FILE": os.pathsep.join(("compose.yaml", "exam/compose.yaml")),
            "SHOP_PORT": f"{connector.ports}80",
            "WAREHOUSE_PORT": f"{connector.ports}69",
            "HUB_PORT": f"{connector.ports}90",
            "MAIL_PORT": f"{connector.ports}25",
            "EXAM_SEED": str(seed),
            "EXAM_CALM": "1" if calm else "",
            "EXAM_SHORT": "1" if short else "",
            "WHOLE_JOB": "1" if whole_job else "",
        }
        | connector.env
    )


def wipe(run: Run) -> None:
    """Borra el circuito con sus bases. Solo si es uno del examen: el de siempre tiene pedidos."""
    project = os.environ.get("COMPOSE_PROJECT_NAME", "")
    if project not in {EXAM + name for name in CONNECTORS}:
        raise SystemExit(f"No borro {project or 'el circuito de siempre'}: no es del examen.")
    run("down", "-v", "--remove-orphans")


def play(name: str, seed: int, setup: Setup, keep: bool = False) -> tuple[dict, str]:
    """Arma el circuito, juega el día y lo borra. Devuelve el resultado, y lo que dijo el conector."""
    connector, run = CONNECTORS[name], start.docker_compose
    wipe(run)
    try:
        start.build(run)
        run("up", "-d", "--wait", "wire", "clock", *connector.services, *connector.helpers)
        circuit = start.HERE / "circuit"
        catalog, customers = (
            json.loads((circuit / file).read_text("utf-8"))
            for file in ("catalog.json", "customers.json")
        )
        day = make_day(seed, setup, catalog, customers)
        found = Game(connector, day, setup, *clients(), run).play()
        said = run("logs", "--no-color", "--timestamps", *connector.services)
    finally:
        if not keep:
            wipe(run)
    return {"connector": name, "seed": seed, "calm": not setup.faults} | found, said


def checked_at_night(start: datetime, end: datetime) -> bool:
    """Si en el medio el hub hizo su control de la noche. Es una ayuda de una vez por día, y las otras rondas
    no la tendrían."""
    hub = Config()
    return due(end, start, hub.check_hour, ZoneInfo(hub.zone))


# --- Quien mira el reloj ----------------------------------------------------------------------


@dataclass(frozen=True)
class Window:
    """Desde cuándo y hasta cuándo algo estuvo roto."""

    kind: str
    start: float
    end: float


def during(moments: list[float | None], windows: list[Window]) -> list[str]:
    """Qué estaba roto cuando salió, o cuando tenía que llegar, el aviso de alguno de esos momentos."""
    return [
        window.kind
        for window in windows
        if any(at is not None and window.start - ON_THE_WAY <= at <= window.end for at in moments)
    ]


class Operator:
    """La persona que se da cuenta de que la tienda dejó de avisar, y prende los avisos."""

    def __init__(self, patience: float):
        self._patience = patience
        self._since: float | None = None  # desde cuándo están apagados
        self._counting: float = 0  # y desde cuándo cuenta para darse cuenta
        self._before: list[Window] = []

    def look(self, on: bool, now: float) -> bool:
        """Mira si están prendidos. Dice si ya es hora de prenderlos."""
        if on:
            self._before = self.windows(now)
            self._since = None
            return False
        if self._since is None:
            self._since = self._counting = now
        return now - self._counting >= self._patience

    def went_off(self, now: float) -> None:
        """Los apagó una falla del examen: cuenta desde acá, aunque ya estuvieran apagados."""
        self.look(False, now)
        self._counting = now

    def windows(self, now: float) -> list[Window]:
        still = [] if self._since is None else [Window("notices_off", self._since, now)]
        return self._before + still


class Errands:
    """Lo que tiene que hacer una persona, y desde qué hora. Lo que todavía no se puede, queda para
    después: `work` dice si ya está."""

    def __init__(self, now: Callable[[], float]):
        self._now = now
        self._waiting: dict[int, tuple[float, Callable[[], bool]]] = {}
        self._numbers = numbers()
        self._lock = threading.Lock()

    def add(self, due: float, work: Callable[[], bool]) -> None:
        with self._lock:
            self._waiting[next(self._numbers)] = (due, work)

    @property
    def pending(self) -> int:
        return len(self._waiting)

    def step(self) -> None:
        with self._lock:
            due = [(n, work) for n, (at, work) in self._waiting.items() if at <= self._now()]
        for number, work in due:
            done = work()
            with self._lock:
                if done:
                    del self._waiting[number]
                else:
                    self._waiting[number] = (self._now() + TRY_AGAIN, work)


def settle(
    look: Callable[[], Count],
    busy: Callable[[], bool],
    cap: float,
    quiet: float,
    now: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[Count, float | None]:
    """Mira hasta que no queda nada mal, y a los cuántos segundos fue. `None` si nunca.

    Con la primera vez no alcanza: un aviso que venía demorado todavía puede arruinarlo. Tiene que seguir
    bien durante `quiet` segundos. A los `cap` se deja de esperar.
    """
    began, clean_since = now(), None
    while True:
        at = now() - began
        try:
            found = look()
        except Trouble:
            if at >= 2 * cap:
                raise
            sleep(LOOK_EVERY)
            continue
        if not found.clean or busy():
            clean_since = None
        elif clean_since is None:
            clean_since = at
        if at >= cap or (clean_since is not None and at - clean_since >= quiet):
            return found, clean_since
        sleep(LOOK_EVERY)


def stay_off(
    turn_off: Callable[[], bool],
    waiting: Callable[[], set[int]],
    limit: float,
    now: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Apaga los avisos de la tienda y se asegura de que queden así. Dice si pudo.

    Al terminar una entrega, la tienda guarda el aviso entero, con el estado que tenía cuando la empezó. Una
    que estaba en camino los vuelve a prender, y eso le perdonaría la falla justo al conector más lento.
    `turn_off` dice si había algo prendido, y `waiting`, qué entregas están en camino.
    """
    began, times_off = now(), 0
    while times_off < 2:  # la segunda, por la que salió mientras se apagaban
        times_off = 0 if turn_off() else times_off + 1
        on_the_way = waiting()
        while on_the_way & waiting() and now() - began <= limit:
            sleep(1)
        if now() - began > limit:
            return False
        sleep(1)
    return True


def doubts(
    latest: float,
    limit: float,
    failed: list[str],
    windows: list[Window],
    events: list[dict],
    stayed_off: bool = True,
) -> list[str]:
    """Por qué esta corrida no sirve para comparar. Vacío, vale."""
    found = []
    if not stayed_off:
        found.append(
            "los avisos de la tienda no quedaron apagados: esa falla no fue igual para todos"
        )
    if latest > limit:
        found.append(f"una compra salió {latest:.0f} s tarde: no fue el mismo día para todos")
    if failed:
        found.append(f"fallaron {len(failed)} compras en la tienda, por ejemplo: {failed[0]}")
    for event in events:
        if event["what"] == "refused":
            found.append(f"el conector no entendió un aviso de la tienda, el del {event['which']}")
        if event["what"] != "unanswered":
            continue
        kind = {"warehouse": "warehouse_off", "connector": "kill"}[event["which"]]
        planned = [w for w in windows if w.kind == kind]
        began = event["at"] - event["took"]
        if not any(w.start - SLACK <= event["at"] and began <= w.end + SLACK for w in planned):
            found.append(f"a los {event['at']:.0f} s no contestó {event['which']}, y andaba")
    return found


# --- El día -----------------------------------------------------------------------------------


class Game:
    def __init__(
        self,
        connector: Connector,
        day: Day,
        setup: Setup,
        shop: ShopClient,
        odoo: OdooClient,
        run: Run,
    ):
        self.connector, self.day, self.setup = connector, day, setup
        self.shop, self.odoo, self.run = shop, odoo, run
        self.over = threading.Event()
        self.warehouse_off = threading.Event()
        self.turning_off = threading.Event()
        self.operator = Operator(setup.operator)
        self.shop_errands, self.warehouse_errands = Errands(self.now), Errands(self.now)
        self.jobs: list[Future] = []
        self.bought: dict[int, float] = {}
        self.plans: dict[int, Purchase] = {}
        self.delays: list[float] = []
        self.failed: list[str] = []
        self.left_empty = 0
        self.not_done: list[str] = []
        self.refusals: dict[str, int] = {}
        self.windows: list[Window] = []
        self.faults: list[dict] = []
        self.stayed_off = True
        self.ending: Ending | None = None

    def now(self) -> float:
        return time.monotonic() - self.began

    def play(self) -> dict:
        opening = self.opening()
        self.began, began_at = time.monotonic(), datetime.now(UTC)
        for sale in self.day.counter_sales:
            self.warehouse_errands.add(sale.at, lambda sale=sale: self.counter_sale(sale))
        with ThreadPoolExecutor(BUYERS) as buyers, ThreadPoolExecutor(4) as people:
            self.jobs = [
                people.submit(self.keep, self.shop_errands.step, 1),
                people.submit(self.keep, self.warehouse_work, 1),
                people.submit(self.keep, self.watch_the_notices, LOOK_EVERY),
                people.submit(self.break_things),
            ]
            try:
                buying = []
                for purchase in self.day.purchases:
                    time.sleep(max(purchase.at - self.now(), 0))
                    self.check_on_everyone()
                    buying.append(buyers.submit(self.buy, purchase))
                for job in buying:
                    job.result()
                found, caught_up = settle(
                    lambda: self.look(opening),
                    self.busy,
                    self.setup.catch_up,
                    quiet=self.setup.delay_up_to + LOOK_EVERY,
                )
            finally:
                self.over.set()
            for job in self.jobs:
                job.result()
        events = [
            event | {"at": round(event["at"] - began_at.timestamp(), 1)}
            for event in httpx.get(f"{hub_url()}/control/log").json()
        ]
        result = self.result(found, caught_up, events)
        if checked_at_night(began_at, datetime.now(UTC)):
            result["doubts"].append("en el medio el hub hizo el control de la noche")
        return result

    def opening(self) -> dict[str, int]:
        """Cuánto hay de cada cosa antes de vender nada."""
        on_sale = {product.code for product in self.shop.products()}
        return {
            product.code: int(product.free)
            for product in kept(self.odoo)
            if product.counted and product.code in on_sale
        }

    def keep(self, work: Callable[[], None], every: float) -> None:
        while not self.over.wait(every):
            work()

    def check_on_everyone(self) -> None:
        """Si algo del examen se rompió, no se sigue: mejor enterarse ahora."""
        for job in self.jobs:
            if job.done():
                job.result()

    def busy(self) -> bool:
        self.check_on_everyone()
        broken = not self.jobs[-1].done()  # todavía falta alguna falla, o que vuelva algo
        return bool(broken or self.shop_errands.pending or self.warehouse_errands.pending)

    def look(self, opening: dict[str, int]) -> Count:
        self.ending = look(self.shop, self.odoo, opening)
        return count(self.ending)

    # --- La gente

    def buy(self, purchase: Purchase) -> None:
        self.delays.append(self.now() - purchase.at)
        with httpx.Client(verify=TLS) as http:
            try:
                order_id = buy(
                    shop_url(), purchase.items, "cod", purchase.buyer, http, skip_sold_out=True
                )
            except (Trouble, LookupError) as error:
                self.failed.append(str(error))
                return
        if order_id is None:
            self.left_empty += 1
            return
        self.bought[order_id], self.plans[order_id] = round(self.now(), 1), purchase
        if purchase.cancel_at is not None:
            self.shop_errands.add(purchase.cancel_at, lambda: self.cancel(order_id))
        if purchase.ship_at is not None:
            self.warehouse_errands.add(purchase.ship_at, lambda: self.ship(order_id))

    def cancel(self, order_id: int) -> bool:
        try:
            self.shop._send("PUT", f"{ORDERS}/{order_id}", json={"status": "cancelled"})
        except Trouble:
            return False
        return True

    def warehouse_work(self) -> None:
        if not self.warehouse_off.is_set():
            self.warehouse_errands.step()

    def in_the_warehouse(self, what: str, work: Callable[[], bool]) -> bool:
        """Algo que hace una persona en Odoo. Si está apagado, espera; si dice que no, insiste un par de
        veces y lo deja."""
        try:
            return work()
        except (httpx.HTTPError, ValueError):  # apagado, o todavía prendiéndose
            return False
        except start.StartProblem as problem:
            self.refusals[what] = self.refusals.get(what, 0) + 1
            if self.refusals[what] < GIVE_UP:
                return False
            self.not_done.append(f"{what}: {problem}"[:300])
            return True

    def ship(self, order_id: int) -> bool:
        """Despacha lo que ve en Odoo. Si el pedido no llegó, mira más tarde. Si está dos veces, sale uno."""

        def work() -> bool:
            reference = ["client_order_ref", "=", f"{REFERENCE}{order_id}"]
            domain = [reference, ["state", "=", "sale"]]
            sales = as_admin("sale.order", "search_read", domain, ["name"], 0, 1, "id")
            if not sales:
                return False
            if deliveries(sales[0]["name"]):
                dispatch(sales[0]["name"])
            return True

        return self.in_the_warehouse(f"ship {order_id}", work)

    def counter_sale(self, sale: CounterSale) -> bool:
        def work() -> bool:
            enough = [["default_code", "=", sale.code], ["free_qty", ">=", sale.count]]
            if as_admin("product.product", "search", enough):
                sell_at_the_counter(sale.code, sale.count)
            return True  # si no quedaba, el cliente se fue

        return self.in_the_warehouse(f"counter {sale.code} {sale.at:.0f}", work)

    def watch_the_notices(self) -> None:
        if self.turning_off.is_set():
            return
        try:
            notices = self.shop.get(NOTICES, per_page="100")
            if self.operator.look(all(n["status"] == "active" for n in notices), self.now()):
                self.shop.turn_on_notices()
        except Trouble:
            pass  # mira otra vez enseguida

    # --- Lo que se rompe

    def break_things(self) -> None:
        for fault in self.day.faults:
            if self.over.wait(max(fault.at - self.now(), 0)):
                return
            {
                "kill": self.kill,
                "warehouse_off": self.turn_warehouse_off,
                "notices_off": self.turn_notices_off,
            }[fault.kind](fault)

    def back(self, *services: str) -> None:
        self.run("up", "-d", "--wait", "--no-deps", "--no-recreate", *services)

    def kill(self, fault: Fault) -> None:
        """Lo corta cuando Odoo acaba de guardar un pedido y él todavía no lo sabe."""
        patience = self.setup.kill_patience
        armed = f"{hub_url()}/control/arm"
        answer = httpx.post(armed, params={"patience": patience}, timeout=patience + 10)
        began = self.now()
        self.run("kill", *self.connector.services)
        httpx.post(f"{hub_url()}/control/release")
        self.over.wait(fault.lasts)
        self.back(*self.connector.services)
        self.broke(fault, began, caught=answer.json()["caught"])

    def turn_warehouse_off(self, fault: Fault) -> None:
        began = self.now()
        self.warehouse_off.set()
        self.run("stop", "warehouse")
        self.over.wait(max(began + fault.lasts - self.now(), 0))
        self.back("warehouse")
        self.warehouse_off.clear()
        self.broke(fault, began)

    def turn_notices_off(self, fault: Fault) -> None:
        """Los vuelve a prender el operario, o el conector si sabe. De cuánto duró se ocupa el operario."""
        began = self.now()

        def turn_off() -> bool:
            active = [n for n in self.shop.get(NOTICES, per_page="100") if n["status"] == "active"]
            for notice in active:
                self.shop._send("PUT", f"{NOTICES}/{notice['id']}", json={"status": "disabled"})
            return bool(active)

        def waiting() -> set[int]:
            return set(httpx.get(f"{hub_url()}/control/waiting").json())

        self.turning_off.set()
        self.stayed_off = stay_off(turn_off, waiting, HOLD)
        self.operator.went_off(self.now())
        self.turning_off.clear()
        held = round(self.now(), 1)
        self.faults.append({"kind": fault.kind, "start": round(began, 1), "held": held})

    def broke(self, fault: Fault, began: float, **more: object) -> None:
        window = Window(fault.kind, round(began, 1), round(self.now(), 1))
        self.windows.append(window)
        self.faults.append(asdict(window) | more)

    # --- El resultado

    def result(self, found: Count, caught_up: float | None, events: list[dict]) -> dict:
        ending = self.ending
        windows = self.windows + self.operator.windows(self.now())
        wrong = [
            self.what_happened(order_id, problem, windows, events)
            for problem in ("lost", "repeated", "wrong_total", "wrong_state")
            for order_id in getattr(found, problem)
        ]
        stock = {
            code: {
                "opening": ending.start[code],
                "web": ending.web[code],
                "counter": ending.counter[code],
                "shown": ending.shown.get(code),
            }
            for code in found.stock
        }
        latest = max(self.delays)
        return {
            "doubts": doubts(
                latest, self.setup.late, self.failed, windows, events, self.stayed_off
            ),
            "orders": len(self.bought),
            "left_empty": self.left_empty,
            "count": asdict(found),
            "caught_up": None if caught_up is None else round(caught_up, 1),
            "latest": round(latest, 1),
            "wrong": wrong,
            "stock": stock,
            "not_done": self.not_done,
            "faults": self.faults,
            "notices_off": [asdict(w) for w in windows if w.kind == "notices_off"],
            "events": events,
        }

    def what_happened(
        self, order_id: int, problem: str, windows: list[Window], events: list[dict]
    ) -> dict:
        """Todo lo que hace falta para explicar por qué un pedido quedó mal."""
        bought, plan = self.bought.get(order_id), self.plans.get(order_id)
        cancelled, shipped = (plan.cancel_at, plan.ship_at) if plan else (None, None)
        return {
            "order": order_id,
            "problem": problem,
            "bought": bought,
            "cancelled": cancelled and round(cancelled, 1),
            "shipped": shipped and round(shipped, 1),
            "during": during([bought, cancelled, shipped], windows),
            "wire": [e for e in events if e["which"].split()[-1] in about(order_id)],
        }


def about(order_id: int) -> set[str]:
    return {str(order_id), f"{REFERENCE}{order_id}"}


def save(file: Path, data: dict) -> None:
    """Entero o nada: un corte no deja medio resultado."""
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    file.parent.mkdir(parents=True, exist_ok=True)
    fresh = file.with_suffix(".new")
    fresh.write_text(text, "utf-8", newline="\n")
    fresh.replace(file)
