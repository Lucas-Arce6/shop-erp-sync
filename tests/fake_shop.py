"""Una tienda de mentira que contesta como WooCommerce: los pedidos, de a uno o en lista, y los avisos.

Con las reglas medidas en la 11.4.1: la firma tiene que dar bien, la lista no trae lo que está en la
papelera, "cambiados después de" no incluye ese mismo segundo, y cada respuesta dice qué hora es ahí.
"""

import copy
import json
from collections.abc import Callable
from datetime import datetime
from email.utils import format_datetime
from pathlib import Path

import httpx

from hub.shop import ShopClient, sign

SAMPLE = json.loads(Path(__file__).with_name("shop_order.json").read_text("utf-8"))
API = "/wp-json/wc/v3"
URL = "http://shop.test"


class FakeShop:
    def __init__(self, clock: Callable[[], datetime]):
        self.clock = clock
        self.orders: dict[int, dict] = {}
        self.hooks: list[dict] = []
        self.down: int | None = None  # 0, apagada. Otro número, lo que contesta a todo
        self.broken: str | None = None  # la única dirección que no anda
        self.requests: list[httpx.Request] = []

    def buy(self, order_id: int, **changes) -> None:
        """Una compra: dos SPK-001 y el envío."""
        order = copy.deepcopy(SAMPLE) | {"id": order_id}
        order["line_items"][0]["sku"] = "SPK-001"
        self.orders[order_id] = order
        self.change(order_id, **changes)

    def change(self, order_id: int, **changes) -> None:
        modified = self.clock().replace(tzinfo=None, microsecond=0).isoformat()
        self.orders[order_id] |= {"date_modified_gmt": modified} | changes

    def client(self) -> ShopClient:
        http = httpx.Client(transport=httpx.MockTransport(self._answer))
        return ShopClient(URL, URL, "ck", "cs", http)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down == 0:
            raise httpx.ConnectError("apagada", request=request)
        path = request.url.path.removeprefix(API)
        if self.down or path == self.broken:
            return httpx.Response(self.down or 500, json={"message": "roto"})
        asked = self._signed(request)
        status, answer, headers = self._run(request.method, path, asked, request.content)
        headers |= {"Date": format_datetime(self.clock(), usegmt=True)}
        return httpx.Response(status, json=answer, headers=headers)

    def _signed(self, request: httpx.Request) -> dict[str, str]:
        """Lo que se pide, si la firma da bien."""
        sent = dict(request.url.params)
        asked = {name: value for name, value in sent.items() if not name.startswith("oauth_")}
        nonce, timestamp = sent["oauth_nonce"], int(sent["oauth_timestamp"])
        url = URL + request.url.path
        assert sent == sign(request.method, url, asked, "ck", "cs", nonce, timestamp)
        return asked

    def _run(self, method: str, path: str, asked: dict, body: bytes) -> tuple[int, object, dict]:
        if path == "/orders":
            return self._list(asked)
        if path == "/webhooks":
            return 200, self.hooks, {}
        kind, number = path.removeprefix("/").split("/")
        if kind == "webhooks":
            assert method == "PUT"
            [hook] = [hook for hook in self.hooks if hook["id"] == int(number)]
            hook |= json.loads(body)
            return 200, hook, {}
        order = self.orders.get(int(number))
        return (200, order, {}) if order else (404, {"message": "Invalid ID."}, {})

    def _list(self, asked: dict) -> tuple[int, object, dict]:
        size, page = int(asked["per_page"]), int(asked.get("page", 1))
        since = asked.get("modified_after", "")
        if since:
            assert (asked["dates_are_gmt"], asked["orderby"], asked["order"]) == (
                "true",
                "id",
                "asc",
            )
        found = [
            {"id": order_id, "date_modified_gmt": order["date_modified_gmt"]}
            for order_id, order in sorted(self.orders.items())
            if (order["status"] == "trash") == (asked.get("status") == "trash")
            and order["date_modified_gmt"] > since
        ]
        pages = -(-len(found) // size)
        return 200, found[(page - 1) * size : page * size], {"X-WP-TotalPages": str(pages)}
