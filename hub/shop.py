"""Hablar con la tienda (WooCommerce): firmar cada consulta y entender una compra."""

import base64
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

import httpx

from hub.errors import read, send

CURRENCY = "ARS"
ORDERS = "/wp-json/wc/v3/orders"
NOTICES = "/wp-json/wc/v3/webhooks"
NOTICES_URL = "http://hub:8090/shop/notices"  # adónde avisa la tienda. La misma está en setup.php
CENT = Decimal("0.01")


@dataclass(frozen=True)
class Line:
    sku: str
    quantity: int
    unit: Decimal  # lo que pagó el cliente por cada uno, con el IVA adentro


@dataclass(frozen=True)
class Address:
    name: str
    street: str
    city: str
    state: str  # la letra de la provincia: la misma en los dos sistemas
    postcode: str
    country: str
    phone: str


@dataclass(frozen=True)
class ShopOrder:
    id: int
    status: str
    total: Decimal
    shipping: Decimal
    email: str
    customer: str
    address: Address
    lines: tuple[Line, ...]
    modified: datetime  # en UTC
    odd: tuple[str, ...]  # lo que no sabemos pasar solos. Vacío, es una compra común
    note: str  # lo que escribió el cliente al comprar: "el timbre no anda"


@dataclass(frozen=True)
class Changes:
    """Los pedidos que cambiaron, con la fecha del cambio, y qué hora era en la tienda al preguntar."""

    orders: list[tuple[int, datetime]]
    now: datetime


# --- La firma ---------------------------------------------------------------------------------


def encode(text: str) -> str:
    return quote(text, safe="")


def sign(
    method: str,
    url: str,
    params: dict[str, str],
    key: str,
    secret: str,
    nonce: str,
    timestamp: int,
) -> dict[str, str]:
    """Los parámetros con la firma OAuth 1.0a agregada.

    Sin HTTPS la tienda no acepta la clave a la vista. En su lugar, se arma un texto con todo lo que se
    pide y se lo sella con el secreto: la tienda, que también lo sabe, rehace el sello y compara.
    """
    signed = params | {
        "oauth_consumer_key": key,
        "oauth_nonce": nonce,
        "oauth_signature_method": "HMAC-SHA256",
        "oauth_timestamp": str(timestamp),
    }
    pairs = sorted((encode(name), encode(value)) for name, value in signed.items())
    query = "&".join(f"{name}={value}" for name, value in pairs)
    # Acá se codifica todo por segunda vez: así lo pide la norma (RFC 5849).
    text = "&".join(encode(part) for part in (method.upper(), url, query))
    seal = hmac.new(f"{encode(secret)}&".encode(), text.encode(), hashlib.sha256).digest()
    return signed | {"oauth_signature": base64.b64encode(seal).decode()}


# --- Entender una compra ----------------------------------------------------------------------


def full_name(contact: dict) -> str:
    return f"{contact['first_name']} {contact['last_name']}".strip()


def parse_address(data: dict) -> Address:
    billing, shipping = data["billing"], data["shipping"]
    place = shipping if shipping["address_1"].strip() else billing
    return Address(
        name=full_name(place),
        street=", ".join(part for part in (place["address_1"], place["address_2"]) if part),
        city=place["city"],
        state=place["state"],
        postcode=place["postcode"],
        country=place["country"],
        phone=place.get("phone") or billing["phone"],
    )


def parse_line(item: dict) -> tuple[Line, tuple[str, ...]]:
    """El renglón, y lo que tenga de raro."""
    sku, quantity, total = item["sku"] or "", item["quantity"], Decimal(item["total"])
    odd = () if sku else ("no_code",)
    unit = (total / quantity).quantize(CENT) if quantity > 0 else Decimal(0)
    if quantity <= 0 or unit * quantity != total:
        odd += ("uneven_price",)  # 100 pesos entre 3: no hay un precio por unidad que dé justo
    return Line(sku, quantity, unit), odd


def utc(text: str) -> datetime:
    """Las fechas `_gmt` de la tienda, que no dicen que son en hora universal."""
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def parse_order(data: dict) -> ShopOrder:
    lines = [parse_line(item) for item in data["line_items"]]
    odd = [name for _, names in lines for name in names]
    odd += [
        name
        for name, found in (
            ("coupon", data["coupon_lines"]),
            ("refund", data["refunds"]),
            ("fee", data["fee_lines"]),
            ("currency", data["currency"] != CURRENCY),
        )
        if found
    ]
    billing = data["billing"]
    email = billing["email"].strip().lower()
    return ShopOrder(
        id=data["id"],
        status=data["status"],
        total=Decimal(data["total"]),
        shipping=Decimal(data["shipping_total"]),
        email=email,
        customer=full_name(billing) or email,
        address=parse_address(data),
        lines=tuple(line for line, _ in lines),
        modified=utc(data["date_modified_gmt"]),
        odd=tuple(dict.fromkeys(odd)),  # sin repetir y en el mismo orden
        note=data["customer_note"].strip(),
    )


class ShopClient:
    """La tienda, vista desde afuera.

    `base_url` es por dónde se llega y `public_url`, cómo se llama la tienda a sí misma. Desde adentro
    de Docker no son iguales, y la firma siempre va con la segunda.
    """

    def __init__(self, base_url: str, public_url: str, key: str, secret: str, http: httpx.Client):
        self.base_url, self.public_url = base_url.rstrip("/"), public_url.rstrip("/")
        self._key, self._secret, self._http = key, secret, http

    def order(self, order_id: int) -> ShopOrder:
        return parse_order(self.get(f"{ORDERS}/{order_id}"))

    def alive(self) -> None:
        """No hace nada si la tienda anda, y si no, tira el error. Lee pedidos, como el trabajo de verdad."""
        self.get(ORDERS, per_page="1", _fields="id")

    def changed_since(self, since: datetime) -> Changes:
        """Lo que cambió después de `since`, incluido lo que fue a parar a la papelera."""
        asked = {
            "modified_after": f"{since.astimezone(UTC):%Y-%m-%dT%H:%M:%S}",
            "dates_are_gmt": "true",
            "orderby": "id",  # por número, que no cambia: si uno se modifica mientras tanto, no se mueve
            "order": "asc",
            "per_page": "100",
            "_fields": "id,date_modified_gmt",
        }
        orders, now = [], None
        for status in ("any", "trash"):  # "any" son todos menos la papelera
            page, pages = 0, 1
            while page < pages:
                page += 1
                wanted = asked | {"status": status, "page": str(page)}
                response = self._send("GET", ORDERS, wanted)
                now = now or parsedate_to_datetime(response.headers["Date"])
                pages = int(response.headers["X-WP-TotalPages"])
                rows = read("shop", response)
                orders += [(row["id"], utc(row["date_modified_gmt"])) for row in rows]
        return Changes(orders, now)

    def turn_on_notices(self) -> tuple[str, ...]:
        """Prende los avisos que la tienda apagó sola. Los que pausó una persona quedan como están."""
        turned_on = []
        for notice in self.get(NOTICES, per_page="100"):
            if (notice["status"], notice["delivery_url"]) == ("disabled", NOTICES_URL):
                self._send("PUT", f"{NOTICES}/{notice['id']}", json={"status": "active"})
                turned_on.append(notice["topic"])
        return tuple(turned_on)

    def get(self, path: str, **params: str) -> Any:
        """Una lectura de la API de la tienda."""
        return read("shop", self._send("GET", path, params))

    def _send(
        self, method: str, path: str, params: dict[str, str] | None = None, **request: Any
    ) -> httpx.Response:
        """Un pedido a la tienda, firmado."""
        signed = sign(
            method,
            self.public_url + path,
            params or {},
            self._key,
            self._secret,
            secrets.token_hex(16),
            int(time.time()),
        )
        url = self.base_url + path
        return send("shop", self._http, method, url, params=signed, **request)
