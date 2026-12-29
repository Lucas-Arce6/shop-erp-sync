"""El cable: va entre la tienda, el conector y Odoo, y es el que falla a propósito.

Pasa todo como viene. Cada tanto, según los dados, pierde la respuesta de algo que Odoo ya guardó, repite un
aviso de la tienda o lo entrega tarde. Y sabe retener una respuesta para que al conector lo maten justo ahí,
con el pedido creado y sin saberlo.

- `POST /json/2/...`, del conector a Odoo.
- `POST /shop/notices`, de la tienda al conector.
- `/control/...`, para `run_exam.py`.

    python -m exam.wire       lo corre Docker (ver exam/compose.yaml)
"""

import asyncio
import json
import os
import random
import time
from itertools import count
from typing import Annotated, Never

import httpx
import uvicorn
from fastapi import FastAPI, Query, Request, Response

from exam.day import Setup, asked
from hub.app import MAX_BODY

SAVES = ("create", "action_confirm", "action_cancel")  # lo único que un conector guarda en Odoo
OWN = {"connection", "content-length", "transfer-encoding", "accept-encoding"}  # de cada conexión
HOLD = 60  # segundos: el conector se cansa a los 30


class Dice:
    """La suerte sale por orden y por tipo: la quinta vez que se crea un pedido corre la misma en los tres
    conectores, haga lo que haga cada uno en el medio."""

    def __init__(self, seed: int, setup: Setup):
        self._seed, self._setup = seed, setup
        self._kinds: dict[str, random.Random] = {}

    def _of(self, kind: str) -> random.Random:
        return self._kinds.setdefault(kind, random.Random(f"{kind} {self._seed}"))

    def lost(self, kind: str) -> bool:
        """Si se pierde la respuesta de esto que Odoo acaba de guardar."""
        return self._of(kind).random() < self._setup.lost_answer and self._setup.faults

    def notice(self) -> tuple[float, float | None]:
        """Cuántos segundos se demora este aviso, y a los cuántos llega de nuevo, si es que se repite."""
        luck, part, setup = self._of("notice").random(), self._of("notice").random(), self._setup
        if not setup.faults:
            return 0, None
        if luck < setup.delayed:
            return part * setup.delay_up_to, None
        if luck < setup.delayed + setup.repeated:
            return 0, part * setup.repeat_within
        return 0, None


class Cut(Response):
    """Corta la conexión sin contestar. Del otro lado se ve como un cable que se desenchufa."""

    async def __call__(self, scope, receive, send) -> Never:
        # Promete un byte que no manda: así el servidor no puede hacer otra cosa que cortar.
        await send(
            {"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"1")]}
        )
        raise ConnectionAbortedError("a propósito")


class Trap:
    """Lo que retiene la respuesta del próximo pedido que se cree."""

    def __init__(self):
        self.armed = False
        self.caught = asyncio.Event()
        self.released = asyncio.Event()
        self.reference: str | None = None

    async def wait(self, patience: float) -> str | None:
        """Espera a que caiga uno, y dice cuál. `None` si en este rato no se creó ninguno."""
        self.caught.clear()
        self.released.clear()
        self.armed, self.reference = True, None
        try:
            await asyncio.wait_for(self.caught.wait(), patience)
        except TimeoutError:
            self.armed = False
        return self.reference

    async def hold(self, reference: str) -> None:
        self.armed, self.reference = False, reference
        self.caught.set()
        try:
            await asyncio.wait_for(self.released.wait(), HOLD)
        except TimeoutError:
            pass


def reference_of(asked: dict, orders: dict[int, str]) -> str:
    """De qué pedido se trata, para poder explicar después qué le pasó. `orders` dice cuál es cada número de
    Odoo."""
    if "vals_list" in asked:
        values = asked["vals_list"][0]
        return str(values.get("client_order_ref") or values.get("name"))
    return " ".join(orders.get(number, str(number)) for number in asked["ids"])


def order_of(notice: bytes) -> str | None:
    """`None` si no es un aviso: la tienda manda una prueba al empezar."""
    try:
        return str(json.loads(notice)["id"])
    except (ValueError, KeyError, TypeError):
        return None


def create_app(
    warehouse_url: str, connector_url: str, dice: Dice, http: httpx.AsyncClient | None = None
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, max_body_size=MAX_BODY)
    # Una conexión nueva cada vez: una guardada puede estar muerta, y esa falla no sería a propósito. Sin
    # límite de tiempo: los que se cansan de esperar son la tienda y el conector.
    http = http or httpx.AsyncClient(
        limits=httpx.Limits(max_keepalive_connections=0), timeout=httpx.Timeout(None, connect=10)
    )
    events: list[dict] = []
    trap = Trap()
    orders: dict[int, str] = {}  # el número de Odoo de cada pedido, y el de la tienda
    waiting: list[int] = []  # los avisos que la tienda mandó y todavía no le contestaron
    numbers = count()
    later: set[asyncio.Task] = set()  # si nadie los guarda, Python los puede tirar

    def note(what: str, which: str, **more: float) -> None:
        events.append({"at": time.time(), "what": what, "which": which} | more)

    async def forward(side: str, url: str, headers: dict, body: bytes) -> Response:
        began = time.monotonic()
        try:
            answer = await http.post(url, headers=headers, content=body)
        except httpx.RequestError:
            note("unanswered", side, took=round(time.monotonic() - began, 1))
            return Cut()
        kind = answer.headers.get("content-type")
        return Response(answer.content, answer.status_code, media_type=kind)

    @app.post("/json/2/{model}/{method}")
    async def to_warehouse(model: str, method: str, request: Request) -> Response:
        body = await request.body()
        headers = {k: v for k, v in request.headers.items() if k not in OWN | {"host"}}
        answer = await forward("warehouse", warehouse_url + request.url.path, headers, body)
        if method not in SAVES or isinstance(answer, Cut) or answer.status_code != 200:
            return answer
        kind, reference = f"{model}.{method}", reference_of(json.loads(body), orders)
        if kind == "sale.order.create":
            orders.update(dict.fromkeys(json.loads(answer.body), reference))
        lost = dice.lost(kind)
        if trap.armed and kind == "sale.order.create":
            note("caught", reference)
            await trap.hold(reference)
            return Cut()
        if lost:
            note("lost", f"{kind} {reference}")
            return Cut()
        return answer

    @app.post("/shop/notices")
    async def to_connector(request: Request) -> Response:
        body = await request.body()
        headers = {k: v for k, v in request.headers.items() if k not in OWN}
        url, which = connector_url + request.url.path, order_of(body)

        async def deliver(after: float = 0) -> Response:
            await asyncio.sleep(after)
            answer = await forward("connector", url, headers, body)
            if 400 <= answer.status_code < 500:  # fallar puede; no entender a la tienda, no
                note("refused", which or "?")
            return answer

        def soon(after: float) -> None:
            task = asyncio.create_task(deliver(after))
            later.add(task)
            task.add_done_callback(later.discard)

        delay, again = dice.notice() if which else (0, None)
        if delay:
            note("delayed", which)
            soon(delay)  # una sola vez, como hace la tienda: si el conector no está, se pierde
            return Response(status_code=200)
        number = next(numbers)
        waiting.append(number)
        try:
            answer = await deliver()
        finally:
            waiting.remove(number)
        if again is not None:
            note("repeated", which)
            soon(again)
        return answer

    @app.post("/control/arm")
    async def arm(patience: Annotated[float, Query(gt=0, le=HOLD)]) -> dict:
        """Retiene la respuesta del próximo pedido que se cree, y dice cuál es."""
        return {"caught": await trap.wait(patience)}

    @app.get("/control/armed")
    async def armed() -> bool:
        return trap.armed

    @app.post("/control/release")
    async def release() -> dict:
        trap.released.set()
        return {"released": True}

    @app.get("/control/waiting")
    async def still_waiting() -> list[int]:
        return waiting

    @app.get("/control/log")
    async def log() -> list[dict]:
        return events

    return app


def main() -> None:
    dice = Dice(*asked(os.environ))
    app = create_app("http://warehouse:8069", os.environ["CONNECTOR_URL"], dice)
    # Cada corte a propósito es, para el servidor, un error: no hace falta que los cuente.
    uvicorn.run(app, host="0.0.0.0", port=8090, log_level="critical", proxy_headers=False)


if __name__ == "__main__":
    main()
