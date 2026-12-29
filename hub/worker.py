"""El que trabaja: toma un pedido del cuaderno, mira cómo está de los dos lados y los deja iguales.

Lo que se compra o se cancela en la tienda va a Odoo, y lo que sale del depósito se completa en la tienda.

Cuando algo falla, lo primero es saber de quién es el problema. Se le hace una consulta simple al mismo
sistema: si tampoco anda, está caído, y se espera a que vuelva sin gastarle un intento a nadie. Si anda,
el problema es de ese pedido: se prueba de nuevo más tarde, o lo mira una persona, y los demás siguen.
"""

import hashlib
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from hub.check import check, due
from hub.errors import Refused, Trouble
from hub.mirror import mirror
from hub.notebook import IN_THE_WAREHOUSE, Job, Notebook, Visit
from hub.odoo import OdooClient
from hub.orders import NeedsPerson, cancel, carry, look_for_sale, ready
from hub.shop import ShopClient, ShopOrder
from hub.sweep import sweep
from hub.words import LANGUAGES

log = logging.getLogger("hub")
GONE = "trash"  # en la papelera, o borrado del todo: para el hub es lo mismo
UNPAID = {  # en qué queda un pedido sin pagar que nunca se cargó
    "on-hold": "waiting_payment",  # espera la transferencia
    "pending": "nothing",
    "failed": "nothing",
    "checkout-draft": "nothing",
    "cancelled": "nothing",
    "refunded": "nothing",
    GONE: "nothing",
}
IN_ODOO = {  # estos motivos dicen que el pedido está en Odoo, aunque el cuaderno no lo supiera
    "changed_after_loading": "loaded",
    "already_shipped": "loaded",
    "cancelled_in_warehouse": "cancelled",
}
ERROR_LENGTH = 300


@dataclass(frozen=True)
class Config:
    """Los tiempos, en segundos (`first_days`, en días), y en qué idioma se escribe a una persona."""

    sweep: float = 300  # cada cuánto se repasa la tienda
    margin: float = 600  # cuánto antes del último repaso empieza el siguiente
    first_days: float = 30  # hasta dónde mira para atrás el primero
    probe: float = 15  # cada cuánto se prueba un sistema caído
    look: float = 15  # cada cuánto se miran los dos lados, para publicar el stock
    check_hour: int = 3  # a qué hora se hace el control de la noche
    zone: str = "America/Argentina/Buenos_Aires"
    tell_after: float = 300  # cuánto tiene que durar un corte para avisar por mail
    gather: float = 60  # cuánto se espera para juntar en un mail lo que necesita una persona
    waits: tuple[float, ...] = (
        10,
        60,
        300,
        1200,
        3600,
        10800,
        25200,
        43200,
    )  # casi un día en total
    beat: float = 10  # cada cuánto avisa que está vivo
    lang: str = "es"  # el de los mails
    page: str = "http://localhost:8090"  # dónde se ve el tablero: va en los mails

    def __post_init__(self) -> None:
        if self.lang not in LANGUAGES:
            raise ValueError(f"HUB_LANG tiene que ser {' o '.join(LANGUAGES)}, y no {self.lang}")


def mark(order: ShopOrder | None) -> str:
    """Una huella de lo que le importa al depósito. Que pase de pagado a completado no la cambia."""
    if order is None:
        return GONE
    status = "paid" if ready(order) else order.status
    content = (status, order.total, order.shipping, order.email, order.address, order.lines)
    return hashlib.sha256(repr((*content, order.odd)).encode()).hexdigest()[:16]


# --- Qué se hace con un pedido ----------------------------------------------------------------


def visit(job: Job, shop: ShopClient, odoo: OdooClient) -> Visit:
    """Deja a Odoo como dice la tienda, o explica por qué lo tiene que mirar una persona."""
    order = read(job.order_id, shop)
    status, now = order.status if order else GONE, mark(order)
    item = order.lines[0].sku if order and order.lines else None
    job.saw(status, order.modified if order else None, now, item)
    if job.state == "by_hand":  # lo resolvió una persona: no se toca más
        if now == job.closed_mark:
            return Visit("by_hand")
        return Visit("by_hand", reason="changed_after_closing")
    try:
        if order and ready(order):
            return load(job, order, shop, odoo)
        return let_go(job, status, now, odoo)
    except NeedsPerson as problem:
        state = IN_ODOO.get(problem.reason) or so_far(job)
        return Visit(
            in_the_warehouse(job) if state == "loaded" else state,
            None,
            problem.reason,
            problem.facts,
        )


def so_far(job: Job) -> str:
    """El estado de un pedido que no se pudo resolver: si ya estaba en Odoo, sigue estando."""
    return job.state if job.state in IN_THE_WAREHOUSE else "new"


def in_the_warehouse(job: Job) -> str:
    """El de uno que está en Odoo. Lo que ya salió, salió: aunque después lo devuelvan."""
    return "shipped" if job.state == "shipped" else "loaded"


def read(order_id: int, shop: ShopClient) -> ShopOrder | None:
    """El pedido como está ahora en la tienda, o `None` si ella ya no lo tiene."""
    try:
        return shop.order(order_id)
    except Refused as error:
        if error.status != 404:
            raise
        shop.alive()  # ¿no está el pedido, o está rota la tienda?
        return None


def load(job: Job, order: ShopOrder, shop: ShopClient, odoo: OdooClient) -> Visit:
    """Uno que está pagado: tiene que estar en Odoo y, si ya salió, completado en la tienda."""
    crossed = carry(order, odoo)
    sale = (crossed.order_id, crossed.name)
    if crossed.sent == "all":
        # Se mira otra vez justo antes: si lo cancelaron recién, ese cambio no se puede pisar.
        if order.status != "completed" and shop.order(order.id).status == order.status:
            shop.complete(order.id)
        return Visit("shipped", sale)
    if job.state == "shipped":
        return Visit("shipped", sale)
    facts = {"order": crossed.name, "codes": list(crossed.short)}
    if crossed.sent == "stopped":
        return Visit("loaded", sale, reason="delivery_cancelled", facts={"order": crossed.name})
    if crossed.sent == "short":
        return Visit("loaded", sale, reason="shipped_short", facts=facts)
    if crossed.short:
        return Visit("loaded", sale, reason="short_of_stock", facts=facts)
    return Visit("loaded", sale)


def redone(job: Job, now: str) -> bool:
    """Uno que en Odoo ya estaba cancelado: si una persona puede haberlo rehecho a mano, y después
    cambió en la tienda. Lo que canceló el hub no cuenta."""
    if job.closed_mark in (None, now):
        return False
    by_a_person = ("cancelled_in_warehouse", "changed_after_closing")
    return job.state == "loaded" or job.closed_reason in by_a_person


def let_go(job: Job, status: str, now: str, odoo: OdooClient) -> Visit:
    """Uno que no está pagado. Si está cargado, solo se cancela solo lo que se canceló en la tienda.

    Se le pregunta a Odoo, y no al cuaderno: una respuesta perdida puede haber dejado ahí un pedido que
    nunca supimos que entró.
    """
    sales = look_for_sale(job.order_id, odoo)
    if not sales:
        if status not in UNPAID:
            raise NeedsPerson("unknown_status", status=status)
        return Visit(UNPAID[status])
    [sale] = sales
    found = (sale["id"], sale["name"])
    if status == "cancelled" or sale["state"] == "cancel":
        cancel(job.order_id, odoo)
        asks = sale["state"] == "cancel" and redone(job, now)
        return Visit("cancelled", found, reason="changed_after_closing" if asks else None)
    state, facts = in_the_warehouse(job), {"order": sale["name"]}
    if status == "refunded":
        return Visit(state, found, reason="refunded", facts=facts)
    if status == GONE:
        return Visit(state, found, reason="gone_from_shop", facts=facts)
    if status not in UNPAID:
        return Visit(state, found, reason="unknown_status", facts={"status": status})
    return Visit(state, found, reason="unpaid_after_loading", facts=facts | {"status": status})


# --- El que trabaja ---------------------------------------------------------------------------


class Worker:
    def __init__(self, notebook: Notebook, shop: ShopClient, odoo: OdooClient, config: Config):
        self.notebook, self.config, self.now = notebook, config, notebook.now
        self._shop, self._odoo = shop, odoo
        self._systems = {"shop": shop, "warehouse": odoo}
        self._beat: datetime | None = None
        self._probed: dict[str, datetime] = {}
        self._zone = ZoneInfo(config.zone)
        self.start_over()

    def start_over(self) -> None:
        """Como recién prendido: lo próximo es repasar y mirar. No se sabe qué se perdió en el medio."""
        self._swept: datetime | None = None
        self._looked: datetime | None = None
        self._checked: datetime | None = None

    def step(self) -> bool:
        """Una vuelta. Dice si había algo para hacer."""
        if self._beat is None or self._passed(self._beat, self.config.beat):
            self.notebook.beat()
            self._beat = self.now()
        self._probe()
        if "shop" not in self.notebook.systems_down():
            self._sweep()
        if not self.notebook.systems_down():
            self._look()
        if self.notebook.systems_down():
            return False
        return self._work() or self._check()

    def _passed(self, since: datetime, seconds: float) -> bool:
        return self.now() >= since + timedelta(seconds=seconds)

    def _probe(self) -> None:
        """Se fija si volvió lo que estaba caído, cada tanto."""
        for name in self.notebook.systems_down():
            if name in self._probed and not self._passed(self._probed[name], self.config.probe):
                continue
            if broken := self._broken(name):
                self.notebook.down(name, broken)  # puede ser que ahora le pase otra cosa
            else:
                self.notebook.up(name)
                log.info("%s: volvió", name)
                if name == "shop":
                    self.start_over()

    def _broken(self, name: str) -> str | None:
        """Qué le pasa a un sistema, o `None` si anda."""
        self._probed[name] = self.now()
        try:
            self._systems[name].alive()
        except Trouble as trouble:
            return trouble.message or type(trouble).__name__
        return None

    def _is_down(self, trouble: Trouble) -> bool:
        """Si la falla es porque el sistema no anda. En ese caso, lo anota."""
        broken = self._broken(trouble.system)
        if broken is None:
            return False
        log.warning("%s: no anda (%s)", trouble.system, broken)
        self.notebook.down(trouble.system, broken)
        return True

    def _sweep(self) -> None:
        """Repasa la tienda, si ya toca. Si falla, no frena a los pedidos que esperan."""
        if self._swept and not self._passed(self._swept, self.config.sweep):
            return
        self._swept = self.now()
        with self._without_stopping("sweep"):
            found = sweep(self.notebook, self._shop, self.config.first_days, self.config.margin)
            log.info("repaso de la tienda: %s sin aviso", found)

    def _look(self) -> None:
        """Mira los dos lados, si ya toca: el stock y los precios, y lo que se movió en Odoo."""
        if self._looked and not self._passed(self._looked, self.config.look):
            return
        self._looked = self.now()
        with self._without_stopping("mirror"):
            if changed := mirror(self.notebook, self._shop, self._odoo):
                log.info("productos al día: %s cambiados en la tienda", changed)

    def _check(self) -> bool:
        """El control, si ya toca o si lo pidieron. Dice si encontró algo para revisar.

        Se hace con la fila vacía: lo que está por cargarse no es una diferencia. Si falla, se prueba de
        nuevo en unos minutos.
        """
        wanted = self.notebook.check_wanted()
        if self._checked and not self._passed(self._checked, self.config.sweep):
            if not wanted or wanted <= self._checked:  # el que pidieron ya se probó, y falló
                return False
        elif not wanted and not due(
            self.now(), self.notebook.last_check(), self.config.check_hour, self._zone
        ):
            return False
        self._checked = self.now()
        with self._without_stopping("check"):
            found = check(self.notebook, self._shop, self._odoo)
            log.info("control: %s", found)
            return bool(found.again)
        return False

    @contextmanager
    def _without_stopping(self, chore: str) -> Iterator[None]:
        """Si falla, se anota y se sigue: que no frene a los pedidos que esperan. Si los sistemas andan y
        esto falla siempre, no es un corte: queda anotado aparte, y a los minutos sale un mail."""
        try:
            yield
        except Trouble as trouble:
            if not self._is_down(trouble):
                log.warning("%s: %s", chore, trouble)
                self.notebook.down(chore, str(trouble)[:ERROR_LENGTH])
        except Exception as error:  # un error nuestro
            log.exception(chore)
            self.notebook.down(chore, type(error).__name__)
        else:
            self.notebook.up(chore)

    def _work(self) -> bool:
        """Trabaja el pedido que espera hace más."""
        with self.notebook.take() as job:
            if job is None:
                return False
            log.info("pedido %s", job.order_id)
            try:
                result = visit(job, self._shop, self._odoo)
            except Trouble as trouble:
                if not self._is_down(trouble):  # si lo está, el pedido queda como estaba, esperando
                    self._failed(job, trouble)
            except Exception as error:  # un error nuestro: que no frene a los demás
                log.exception("pedido %s", job.order_id)
                self._later(job, f"{type(error).__name__}: {error}")
            else:
                job.done(result)
        return True

    def _failed(self, job: Job, trouble: Trouble) -> None:
        """El sistema anda: el problema es de este pedido."""
        if isinstance(trouble, Refused):
            facts = {"system": trouble.system, "message": trouble.message}
            job.done(Visit(so_far(job), reason="refused", facts=facts))
        else:
            self._later(job, str(trouble))

    def _later(self, job: Job, error: str) -> None:
        error = error[:ERROR_LENGTH]
        if job.tries < len(self.config.waits):
            job.later(self.config.waits[job.tries], error)
        else:
            job.done(Visit(so_far(job), reason="gave_up", facts={"error": error}))
