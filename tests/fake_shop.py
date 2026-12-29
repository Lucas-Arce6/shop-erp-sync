"""Una tienda de mentira que contesta como WooCommerce: los pedidos, los avisos y los productos.

Con las reglas medidas en la 11.4.1: la firma tiene que dar bien, la lista no trae lo que está en la
papelera, "cambiados después de" no incluye ese mismo segundo, y cada respuesta dice qué hora es ahí. En
los productos: comprar descuenta y cancelar devuelve, y en una tanda el que falla no frena a los demás, pero
la respuesta igual dice que salió bien.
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
HOLDING = ("on-hold", "processing", "completed")  # con el pedido así, la mercadería está descontada


class FakeShop:
    def __init__(self, clock: Callable[[], datetime]):
        self.clock = clock
        self.orders: dict[int, dict] = {}
        self.hooks: list[dict] = []
        self.down: int | None = None  # 0, apagada. Otro número, lo que contesta a todo
        self.broken: str | None = None  # la única dirección que no anda
        self.requests: list[httpx.Request] = []
        self.products: dict[int, dict] = {}
        self.refuses: dict[str, str] = {}  # los códigos que no deja cambiar, y qué contesta
        self.lose_answer: tuple[str, str] | None = None  # guarda, pero la próxima se pierde
        self.watch: Callable[[], None] = lambda: None  # algo que pasa justo antes de cada pregunta
        self._taken: set[int] = set()  # los pedidos con la mercadería descontada

    def sells(self, code: str, stock: int | None, price: str = "1500.00", **more) -> int:
        """Pone un producto a la venta."""
        number = len(self.products) + 1
        product = {"id": number, "sku": code, "type": "simple", "manage_stock": stock is not None}
        product |= {"stock_quantity": stock, "regular_price": price, "sale_price": ""}
        self.products[number] = product | more
        return number

    def product(self, code: str) -> dict:
        [found] = [product for product in self.products.values() if product["sku"] == code]
        return found

    def stock(self, code: str) -> int:
        return self.product(code)["stock_quantity"]

    def _settle_stock(self, order_id: int) -> None:
        order = self.orders[order_id]
        holds, taken = order["status"] in HOLDING, order_id in self._taken
        if holds == taken:
            return
        self._taken ^= {order_id}
        for item in order["line_items"]:
            for product in self.products.values():
                if product["sku"] == item["sku"] and product["manage_stock"]:
                    product["stock_quantity"] += -item["quantity"] if holds else item["quantity"]

    def buy(self, order_id: int, **changes) -> None:
        """Una compra: dos SPK-001 y el envío."""
        placed = self.clock().replace(tzinfo=None, microsecond=0).isoformat()
        order = copy.deepcopy(SAMPLE) | {"id": order_id, "date_created_gmt": placed}
        order["line_items"][0]["sku"] = "SPK-001"
        self.orders[order_id] = order
        self.change(order_id, **changes)

    def change(self, order_id: int, **changes) -> None:
        modified = self.clock().replace(tzinfo=None, microsecond=0).isoformat()
        self.orders[order_id] |= {"date_modified_gmt": modified} | changes
        self._settle_stock(order_id)

    def client(self) -> ShopClient:
        http = httpx.Client(transport=httpx.MockTransport(self._answer))
        return ShopClient(URL, URL, "ck", "cs", http)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.watch()
        if self.down == 0:
            raise httpx.ConnectError("apagada", request=request)
        path = request.url.path.removeprefix(API)
        if self.down or path == self.broken:
            return httpx.Response(self.down or 500, json={"message": "roto"})
        asked = self._signed(request)
        status, answer, headers = self._run(request.method, path, asked, request.content)
        headers |= {"Date": format_datetime(self.clock(), usegmt=True)}
        if (path, request.method) == self.lose_answer:
            self.lose_answer = None
            raise httpx.ReadTimeout("se perdió la respuesta", request=request)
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
        if path == "/products":
            found = [row for row in self.products.values() if row["type"] == asked["type"]]
            return self._page(asked, found)
        if path == "/products/batch":
            assert method == "POST"
            changes = json.loads(body)["update"]
            assert len(changes) <= 100
            return 200, {"update": [self._update(change) for change in changes]}, {}
        kind, number = path.removeprefix("/").split("/")
        if kind == "webhooks":
            assert method == "PUT"
            [hook] = [hook for hook in self.hooks if hook["id"] == int(number)]
            hook |= json.loads(body)
            return 200, hook, {}
        if int(number) not in self.orders:
            return 404, {"message": "Invalid ID."}, {}
        if method == "PUT":
            self.change(int(number), **json.loads(body))
        return 200, self.orders[int(number)], {}

    def _list(self, asked: dict) -> tuple[int, object, dict]:
        since = asked.get("modified_after", "")
        after = asked.get("after", "")
        assert asked["per_page"] == "1" or (asked["orderby"], asked["order"]) == ("id", "asc")
        assert asked.get("dates_are_gmt") == "true" or not (since or after)
        wanted = asked.get("status", "any").split(",")
        only = [int(number) for number in asked.get("include", "").split(",") if number]
        fields = asked.get("_fields", "id").split(",")
        found = [
            {field: order[field] for field in fields}
            for order_id, order in sorted(self.orders.items())
            if (order["status"] in wanted or (wanted == ["any"] and order["status"] != "trash"))
            and order["date_modified_gmt"] > since
            and order["date_created_gmt"] > after
            and (not only or order_id in only)
        ]
        return self._page(asked, found)

    def _page(self, asked: dict, found: list) -> tuple[int, object, dict]:
        size, page = int(asked["per_page"]), int(asked.get("page", 1))
        assert size <= 100
        pages = -(-len(found) // size)
        rows = copy.deepcopy(found[(page - 1) * size : page * size])
        return 200, rows, {"X-WP-TotalPages": str(pages)}

    def _update(self, change: dict) -> dict:
        product = self.products.get(change["id"])
        problem = self.refuses.get(product["sku"]) if product else "Invalid ID."
        if problem:
            return {"id": change["id"], "error": {"code": "no", "message": problem, "data": {}}}
        change = dict(change)
        product["stock_quantity"] = (product["stock_quantity"] or 0) + change.pop(
            "inventory_delta", 0
        )
        product |= change
        return dict(product)
