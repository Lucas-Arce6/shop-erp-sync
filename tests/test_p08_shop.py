"""Hablar con la tienda: la firma de cada pedido de datos y la lectura de una compra."""

import copy
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from hub.errors import Failed, NoAnswer, Refused, Trouble
from hub.shop import Address, Line, ShopClient, parse_order, sign

# La forma con que contesta WooCommerce 11.4.1 en /wp-json/wc/v3/orders/<id>.
ORDER = json.loads(Path(__file__).with_name("shop_order.json").read_text("utf-8"))
ORDERS = "http://localhost:8080/wp-json/wc/v3/orders/42"
PRODUCTS = "http://localhost:8080/wp-json/wc/v3/products"


def order(**changes) -> dict:
    return copy.deepcopy(ORDER) | changes


def line(**changes) -> dict:
    return ORDER["line_items"][0] | changes


def client(answer, base_url="http://localhost:8080") -> ShopClient:
    http = httpx.Client(transport=httpx.MockTransport(answer))
    return ShopClient(base_url, "http://localhost:8080", "ck_test", "cs_test", http)


# --- La firma


def test_signature_matches_a_known_one():
    # Calculada aparte, con openssl, sobre el texto que arma la norma (RFC 5849, 3.4.1):
    #   printf '%s' 'GET&http%3A%2F%2Flocalhost%3A8080%2Fwp-json%2Fwc%2Fv3%2Forders%2F42&'\
    #     'oauth_consumer_key%3Dck_test%26oauth_nonce%3Dabc123%26'\
    #     'oauth_signature_method%3DHMAC-SHA256%26oauth_timestamp%3D1766890800' \
    #     | openssl dgst -sha256 -hmac 'cs_test&' -binary | openssl base64
    signed = sign("GET", ORDERS, {}, "ck_test", "cs_test", "abc123", 1766890800)
    assert signed == {
        "oauth_consumer_key": "ck_test",
        "oauth_nonce": "abc123",
        "oauth_signature_method": "HMAC-SHA256",
        "oauth_timestamp": "1766890800",
        "oauth_signature": "vKAHCEGfXOk1OzR0rKxYqGW/uD4XpWeau0cie9jdh/k=",
    }


def test_signature_with_accents_and_spaces():
    # Igual que arriba. El valor va codificado dos veces: "Bolsa ñandú 2" es
    # "Bolsa%20%C3%B1and%C3%BA%202", y adentro del texto que se firma, "Bolsa%2520%25C3%25B1and...".
    signed = sign(
        "GET", PRODUCTS, {"search": "Bolsa ñandú 2"}, "ck_test", "cs_test", "abc123", 1766890800
    )
    assert signed["oauth_signature"] == "1NZ7ys0LNm0If1qivGXvgojbq6VPow/FT4zSm49gB6M="
    assert signed["search"] == "Bolsa ñandú 2"


def test_signs_with_the_public_address():
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=ORDER)

    assert client(answer, base_url="http://shop").order(42).id == 42
    [request] = seen
    assert request.url.host == "shop" and request.url.path == "/wp-json/wc/v3/orders/42"
    sent = dict(request.url.params)
    nonce, timestamp = sent["oauth_nonce"], int(sent["oauth_timestamp"])
    assert sent == sign("GET", ORDERS, {}, "ck_test", "cs_test", nonce, timestamp)


def test_every_request_is_signed_differently():
    """La tienda rechaza una firma que ya vio: dos consultas seguidas no pueden llevar la misma."""
    nonces = []

    def answer(request: httpx.Request) -> httpx.Response:
        nonces.append(request.url.params["oauth_nonce"])
        return httpx.Response(200, json=ORDER)

    shop = client(answer)
    shop.order(42)
    shop.order(42)
    assert len(set(nonces)) == 2


# --- Leer una compra


def test_order_as_the_shop_sends_it():
    read = parse_order(ORDER)
    assert (read.id, read.status) == (42, "processing")
    assert (read.total, read.shipping) == (Decimal("2920.55"), Decimal("500.55"))
    assert read.lines == (Line("SPK-1", 2, Decimal("1210.00")),)
    assert (read.email, read.customer) == ("ana@mail.test", "Ana Núñez")
    assert read.modified == datetime(2026, 12, 28, 3, 10, 7, tzinfo=UTC)
    assert read.address == Address(
        name="Íñigo D'Angelo",
        street="Av. San Martín 1200, Piso 3",
        city="Córdoba",
        state="X",
        postcode="5000",
        country="AR",
        phone="341 555 0101",  # el envío no trae teléfono: queda el de quien compró
    )
    assert read.odd == () and read.note == ""


def test_the_customer_note_is_read():
    assert parse_order(order(customer_note=" El timbre no anda \n")).note == "El timbre no anda"


def test_address_falls_back_to_billing():
    empty = dict.fromkeys(ORDER["shipping"], "")
    read = parse_order(order(shipping=empty)).address
    assert (read.name, read.street, read.city, read.state) == (
        "Ana Núñez",
        "Belgrano 450",
        "Rosario",
        "S",
    )


@pytest.mark.parametrize(
    ("changes", "name"),
    [
        ({"coupon_lines": [{"id": 9, "code": "summer", "discount": "100.00"}]}, "coupon"),
        ({"refunds": [{"id": 50, "reason": "", "total": "-100.00"}]}, "refund"),
        ({"fee_lines": [{"id": 8, "name": "Gift wrap", "total": "90.00"}]}, "fee"),
        ({"line_items": [line(sku="")]}, "no_code"),
        ({"line_items": [line(sku=None)]}, "no_code"),
        ({"line_items": [line(quantity=3, total="100.00")]}, "uneven_price"),
        ({"line_items": [line(quantity=0, total="0.00")]}, "uneven_price"),
        ({"currency": "USD"}, "currency"),
    ],
)
def test_what_is_not_simple_is_named(changes, name):
    assert parse_order(order(**changes)).odd == (name,)


def test_each_oddity_is_named_once():
    lines = [line(sku=""), line(sku=""), line(quantity=3, total="100.00")]
    assert parse_order(order(line_items=lines, currency="USD")).odd == (
        "no_code",
        "uneven_price",
        "currency",
    )


# --- Las tres formas de fallar


def fails_with(error: type[Exception]):
    def answer(request: httpx.Request) -> httpx.Response:
        raise error("se cortó", request=request)

    return answer


def answers(status: int, **content):
    return lambda request: httpx.Response(status, **content)


@pytest.mark.parametrize(
    ("answer", "kind"),
    [
        (fails_with(httpx.ConnectError), NoAnswer),
        (fails_with(httpx.ReadTimeout), NoAnswer),
        (fails_with(httpx.RemoteProtocolError), NoAnswer),  # se apagó mientras contestaba
        (fails_with(httpx.DecodingError), NoAnswer),  # la respuesta llegó cortada
        (answers(502), NoAnswer),
        (answers(503), NoAnswer),
        (answers(504), NoAnswer),
        (answers(500), Failed),
        (answers(429), Failed),
        (answers(200, text="<html>una página"), Failed),
        (answers(401, json={"code": "x", "message": "Invalid signature"}), Refused),
        (answers(404, json={"code": "x", "message": "Invalid ID."}), Refused),
    ],
)
def test_each_failure_has_its_kind(answer, kind):
    with pytest.raises(Trouble) as caught:
        client(answer).order(42)
    assert type(caught.value) is kind
    assert caught.value.system == "shop"


def test_a_refusal_tells_its_reason_but_not_the_key():
    with pytest.raises(Refused) as caught:
        client(answers(404, json={"code": "x", "message": "Invalid ID."})).order(42)
    assert caught.value.status == 404
    assert "Invalid ID." in caught.value.message
    assert "ck_test" not in f"{caught.value} {caught.value.message}"
