"""La ventanilla: recibe los avisos de la tienda, los anota y contesta en el acto.

- De la tienda: `POST /shop/notices`. Tiene que venir firmado con el secreto que comparten.
- De la persona, desde esta compu: `GET /`, la página, que usa `GET /api/board`,
  `POST /api/orders/{id}/again` y `/close`, y `POST /api/products/{code}/close`. Y `POST /api/check`.
- `GET /healthz`, para saber si anda.

El pedido lo mira después el que trabaja (`worker.py`). Del aviso se usa el número, y el código de lo
que se compró, solo para mostrarlo mientras espera: cómo está el pedido se le pregunta a la tienda. Por eso
repetir un aviso viejo no engaña a nadie.
"""

import base64
import hashlib
import hmac
import json
import re
from collections.abc import Sequence
from pathlib import Path as FilePath
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Path, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints
from sqlalchemy.exc import DBAPIError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from hub.notebook import ByHand, Notebook
from hub.screen import screen
from hub.words import plain

MAX_BODY = 1_000_000  # un aviso pesa 4 KB
MAX_ID = 2**31 - 1
MAX_CODE = 200
HOSTS = ("127.0.0.1", "localhost", "hub")  # "hub" es el nombre con que lo llama la tienda
RULES = "default-src 'none'; frame-ancestors 'none'"
# La página usa solo sus archivos y habla solo con el hub: ni los códigos ni los nombres que escribió un
# cliente pueden traer algo de afuera.
PAGE_RULES = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self';"
    " connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
PAGE = FilePath(__file__).parent.parent / "web" / "dist"
KEPT = "public, max-age=31536000, immutable"
TEST_MESSAGE = re.compile(rb"webhook_id=\d+")


def one_line(text: str) -> str:
    """Lo que se pega de una planilla trae tabulaciones y espacios raros: se acomoda, no se rechaza."""
    if not (clean := plain(text)):
        raise ValueError("nothing to read")
    return clean


Limits = StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
OrderId = Annotated[int, Path(ge=1, le=MAX_ID)]
Code = Annotated[str, Path(max_length=MAX_CODE)]


class Closing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: Annotated[str, Limits, AfterValidator(one_line)]


class Retry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    load: bool = False  # que lo cargue el hub, aunque lo haya resuelto una persona


def signed(body: bytes, signature: str, secret: str) -> bool:
    """Si lo mandó alguien que sabe el secreto. Rehace la firma y compara."""
    good = base64.b64encode(hmac.digest(secret.encode(), body, hashlib.sha256))
    return hmac.compare_digest(good, signature.encode())


def read_notice(body: bytes) -> tuple[int, str | None] | None:
    """De qué pedido habla un aviso, y el código de lo primero que se compró, si se entiende."""
    try:
        order = json.loads(body)
        number = order["id"]
    except (ValueError, KeyError, TypeError):
        return None
    if type(number) is not int or not 1 <= number <= MAX_ID:
        return None
    try:
        item = order["line_items"][0]["sku"]
    except (KeyError, IndexError, TypeError):
        return number, None
    good = isinstance(item, str) and item.isprintable() and 0 < len(item) <= MAX_CODE
    return number, item if good else None


def create_app(
    notebook: Notebook, secret: str, hosts: Sequence[str] = HOSTS, page: FilePath = PAGE
) -> FastAPI:
    if len(secret) < 20:
        raise ValueError(
            "el secreto de los avisos es muy corto: hay que generarlo con make_keys.py"
        )
    app = FastAPI(
        title="shop-erp-sync",
        summary="Every paid order in the shop, once and only once in the warehouse.",
        docs_url=None,
        redoc_url=None,
        max_body_size=MAX_BODY,
    )

    @app.middleware("http")
    async def guard(request: Request, call_next):
        """Otra página abierta en el navegador no puede usar esto."""
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).hostname not in hosts:
            return JSONResponse({"detail": "other_site"}, 403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        path = request.url.path
        ours = not path.startswith(("/api/", "/shop/"))
        response.headers["Content-Security-Policy"] = PAGE_RULES if ours else RULES
        # El nombre de estos archivos cambia cuando cambia lo que tienen adentro.
        kept = path.startswith("/assets/") and response.status_code == 200
        response.headers["Cache-Control"] = KEPT if kept else "no-store"
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(hosts))

    @app.exception_handler(DBAPIError)
    def no_notebook(request: Request, error: DBAPIError) -> JSONResponse:
        """Sin la base no se puede anotar: se dice que no, y el repaso lo encuentra más tarde."""
        return JSONResponse({"detail": "no_notebook"}, 503)

    @app.post("/shop/notices")
    async def notices(request: Request) -> dict:
        body = await request.body()
        signature = request.headers.get("x-wc-webhook-signature", "")
        if not signature and TEST_MESSAGE.fullmatch(body):
            return {"noted": False}  # la prueba que hace la tienda al dar de alta un aviso
        if not signed(body, signature, secret):
            raise HTTPException(401, "not_signed")
        notice = read_notice(body)
        if notice is None:
            raise HTTPException(400, "no_order")
        order_id, item = notice
        topic = request.headers.get("x-wc-webhook-topic", "")[:60]
        await run_in_threadpool(notebook.notice, order_id, topic, item)
        return {"noted": True}

    @app.get("/api/board")
    def board() -> dict:
        return screen(notebook.board())

    @app.post("/api/orders/{order_id}/again")
    def again(order_id: OrderId, asked: Retry | None = None) -> dict:
        """Mirarlo de nuevo ahora: ya arreglé lo que faltaba."""
        try:
            known = notebook.again(order_id, load=bool(asked and asked.load))
        except ByHand:
            raise HTTPException(409, "by_hand") from None
        if not known:
            raise HTTPException(404, "unknown_order")
        return {"order": order_id}

    @app.post("/api/orders/{order_id}/close")
    def close(order_id: OrderId, closing: Closing) -> dict:
        """Ya lo resolví a mano, y de esta manera."""
        if not notebook.close(order_id, closing.note):
            raise HTTPException(404, "nothing_open")
        return {"order": order_id}

    @app.post("/api/products/{code:path}/close")  # un código puede traer una barra
    def close_product(code: Code, closing: Closing) -> dict:
        if not notebook.close_product(code, closing.note):
            raise HTTPException(404, "nothing_open")
        return {"product": code}

    @app.post("/api/check")
    def check() -> dict:
        """Hacer ahora el control de la noche. Lo hace el que trabaja, apenas se desocupa."""
        notebook.want_check()
        return {"asked": True}

    @app.get("/healthz")
    def healthz() -> dict:
        return {"down": sorted(notebook.systems_down())}

    if page.is_dir():  # se arma con Node (ver Dockerfile): sin ella, lo demás anda igual
        app.mount("/", StaticFiles(directory=page, html=True), name="page")

    return app
