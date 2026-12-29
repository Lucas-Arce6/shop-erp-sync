"""La ventanilla: recibe los avisos de la tienda, los anota y contesta en el acto.

- De la tienda: `POST /shop/notices`. Tiene que venir firmado con el secreto que comparten.
- De la persona, desde esta compu: `GET /api/board`, `POST /api/orders/{id}/again` y `/close`,
  `POST /api/products/{code}/close` y `POST /api/check`.
- `GET /healthz`, para saber si anda.

El pedido lo mira después el que trabaja (`worker.py`). Del aviso se usa solo el número: cómo está el
pedido se le pregunta a la tienda. Por eso repetir un aviso viejo no engaña a nadie.
"""

import base64
import hashlib
import hmac
import json
import re
from collections.abc import Sequence
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Path, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints
from sqlalchemy.exc import DBAPIError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from hub.notebook import ByHand, Notebook

MAX_BODY = 1_000_000  # un aviso pesa 4 KB
MAX_ID = 2**31 - 1
HOSTS = ("127.0.0.1", "localhost", "hub")  # "hub" es el nombre con que lo llama la tienda
TEST_MESSAGE = re.compile(rb"webhook_id=\d+")


def printable(text: str) -> str:
    if not text.isprintable():
        raise ValueError("only printable characters, in one line")
    return text


Limits = StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
OrderId = Annotated[int, Path(ge=1, le=MAX_ID)]
Code = Annotated[str, Path(max_length=200)]


class Closing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: Annotated[str, Limits, AfterValidator(printable)]


class Retry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    load: bool = False  # que lo cargue el hub, aunque lo haya resuelto una persona


def signed(body: bytes, signature: str, secret: str) -> bool:
    """Si lo mandó alguien que sabe el secreto. Rehace la firma y compara."""
    good = base64.b64encode(hmac.digest(secret.encode(), body, hashlib.sha256))
    return hmac.compare_digest(good, signature.encode())


def order_number(body: bytes) -> int | None:
    try:
        number = json.loads(body)["id"]
    except (ValueError, KeyError, TypeError):
        return None
    return number if type(number) is int and 1 <= number <= MAX_ID else None


def create_app(notebook: Notebook, secret: str, hosts: Sequence[str] = HOSTS) -> FastAPI:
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
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        response.headers["Cache-Control"] = "no-store"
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
        order_id = order_number(body)
        if order_id is None:
            raise HTTPException(400, "no_order")
        topic = request.headers.get("x-wc-webhook-topic", "")[:60]
        await run_in_threadpool(notebook.notice, order_id, topic)
        return {"noted": True}

    @app.get("/api/board")
    def board() -> dict:
        return notebook.board()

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

    return app
