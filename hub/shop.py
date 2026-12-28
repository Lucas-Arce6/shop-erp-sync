"""Hablar con la tienda (WooCommerce): firmar cada consulta y entender una compra."""

import base64
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import quote

import httpx

from hub.errors import ask

CURRENCY = "ARS"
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
        modified=datetime.fromisoformat(data["date_modified_gmt"]).replace(tzinfo=UTC),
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
        return parse_order(self.get(f"/wp-json/wc/v3/orders/{order_id}"))

    def get(self, path: str, **params: str) -> Any:
        """Una lectura de la API de la tienda, firmada."""
        signed = sign(
            "GET",
            self.public_url + path,
            params,
            self._key,
            self._secret,
            secrets.token_hex(16),
            int(time.time()),
        )
        return ask("shop", self._http, "GET", self.base_url + path, params=signed)
