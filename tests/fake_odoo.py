"""Un Odoo de mentira, en memoria, que contesta por el mismo camino que el de verdad (JSON-2).

Hace solo lo que usa el hub, pero con las reglas medidas en el Odoo 20 real: `shop_key` no se repite, un
campo mal escrito da 500, confirmar dos veces da 422, y deja cancelar lo que ya se despachó. Además sabe
fallar a propósito: perder la respuesta de una llamada después de guardar, o no recibirla nunca.
"""

import json
from collections.abc import Callable
from typing import Any

import httpx

FIELDS = {
    "res.partner": {
        "name", "email", "phone", "street", "city", "zip", "state_id", "country_id", "parent_id",
        "type", "shop_key", "active", "email_normalized",
    },
    "product.product": {"default_code", "name", "list_price", "free_qty", "active"},
    "sale.order": {
        "name", "partner_id", "partner_shipping_id", "client_order_ref", "shop_key", "order_line",
        "state", "amount_total", "currency_id", "note",
    },
    "sale.order.line": {
        "order_id", "product_id", "product_uom_qty", "price_unit", "display_type",
    },
    "stock.move": {
        "product_id", "state", "sale_line_id.order_id", "quantity", "location_dest_usage",
    },
    "res.country.state": {"code", "country_id", "country_id.code"},
}  # fmt: skip
LINKS = {"partner_id", "partner_shipping_id", "parent_id", "product_id", "state_id", "country_id"}
LINKS |= {"order_id"}
OF_ORDER = "sale_line_id.order_id"


class OdooError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


def matches(row: dict, domain: list) -> bool:
    """Si la fila cumple. Un dominio de Odoo es notación polaca, con "&" cuando no dice nada."""

    def one(terms: list) -> bool:
        term = terms.pop(0)
        if term in ("&", "|"):
            left, right = one(terms), one(terms)
            return left and right if term == "&" else left or right
        field, operator, value = term
        have = row.get(field, False)
        return {"=": lambda: have == value, "in": lambda: have in value}[operator]()

    terms, result = list(domain), True
    while terms:
        found = one(terms)
        result = result and found
    return result


class FakeOdoo:
    def __init__(self):
        self.tables: dict[str, dict[int, dict]] = {model: {} for model in FIELDS}
        self.calls: list[tuple[str, str]] = []
        self.requests: list[httpx.Request] = []
        self.lose_answer: int | None = None  # guarda, pero la respuesta de la llamada N se pierde
        self.unplug_at: int | None = None  # la llamada N ni siquiera llega
        self.down: int | None = None  # 0, apagado. Otro número, lo que contesta a todo
        self.guard: Callable[[str, str, dict], Any] | None = None  # una queja propia de cada test
        self.currency = "ARS"
        self.before: dict[tuple[str, str], Callable[[], Any]] = {}  # algo que pasa justo antes
        for code in ("S", "X", "C"):
            self.add("res.country.state", {"code": code, "country_id": 10, "country_id.code": "AR"})

    # --- Lo que carga cada test

    def add(self, model: str, values: dict) -> int:
        table = self.tables[model]
        row = {"id": len(table) + 1} | values
        table[row["id"]] = row
        return row["id"]

    def product(self, code: str, price: float = 0.0, free: float = 100) -> int:
        values = {"default_code": code, "name": code, "list_price": price, "free_qty": free}
        return self.add("product.product", values | {"active": True})

    def partner(self, **values) -> int:
        return self._create_partner({"parent_id": False, "shop_key": False} | values)

    def rows(self, model: str) -> list[dict]:
        if model == "sale.order.line":  # viven adentro de cada pedido
            orders = self.tables["sale.order"].values()
            return [
                {"id": 0, "order_id": order["id"], "display_type": False} | line
                for order in orders
                for line in order["order_line"]
            ]
        return list(self.tables[model].values())

    def ship(self, order_id: int, only: int | None = None) -> None:
        """El depósito lo despacha. Con `only`, salen los primeros renglones y el resto espera."""
        moves = [move for move in self.rows("stock.move") if move[OF_ORDER] == order_id]
        for move in moves[:only]:
            move["state"] = "done"

    # --- La puerta de entrada

    def http(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self._answer))

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        _, prefix, version, model, method = request.url.path.split("/")
        assert (request.method, prefix, version) == ("POST", "json", "2")
        self.calls.append((model, method))
        if len(self.calls) == self.unplug_at or self.down == 0:
            raise httpx.ConnectError("apagado", request=request)
        if self.down:
            return httpx.Response(self.down, json={"message": "Not Found"})
        try:
            if self.guard:
                self.guard(model, method, json.loads(request.content))
            if action := self.before.pop((model, method), None):
                action()
            answer = self._run(model, method, json.loads(request.content))
        except OdooError as error:
            body = {"name": "odoo.exceptions", "message": error.message, "debug": "Traceback ..."}
            return httpx.Response(error.status, json=body)
        if len(self.calls) == self.lose_answer:
            raise httpx.ReadTimeout("se perdió la respuesta", request=request)
        return httpx.Response(200, json=answer)

    def _run(self, model: str, method: str, body: dict) -> Any:
        context = body.pop("context", {})
        if method == "search_read":
            return self._search_read(model, context, **body)
        if method == "create":
            create = {
                "res.partner": self._create_partner,
                "sale.order": self._create_order,
            }[model]
            return [create(values) for values in body["vals_list"]]
        if (model, method) == ("sale.order", "action_confirm"):
            for order_id in body["ids"]:
                self._confirm(self.tables[model][order_id])
            return True
        if (model, method) == ("sale.order", "action_cancel"):
            for order_id in body["ids"]:
                self._cancel(self.tables[model][order_id])
            return True
        raise OdooError(404, f"{model}.{method} no existe")

    def _search_read(
        self, model: str, context: dict, domain: list, fields: list, limit: int | None = None
    ) -> list[dict]:
        used = [term[0] for term in domain if isinstance(term, list)]
        self._known(model, [*used, *fields])
        hide = context.get("active_test", True) and "active" not in used
        rows = [row for row in self.rows(model) if row.get("active", True) or not hide]
        return [
            {"id": row["id"]} | {name: self._shown(row, name) for name in fields}
            for row in rows
            if matches(row, domain)
        ][:limit]

    def _shown(self, row: dict, field: str) -> Any:
        value = row.get(field, False)
        if field == "currency_id":
            return [1, value]
        return [value, f"#{value}"] if field in LINKS and value else value

    # --- Las reglas

    def _known(self, model: str, names) -> None:
        if unknown := set(names) - FIELDS[model]:
            raise OdooError(500, f"Invalid field {unknown} on '{model}'")

    def _unique(self, model: str, values: dict) -> None:
        key = values.get("shop_key")
        if key and any(row["shop_key"] == key for row in self.rows(model)):
            raise OdooError(422, "The shop already sent this one.")

    def _create_partner(self, values: dict) -> int:
        self._known("res.partner", values)
        self._unique("res.partner", values)
        email = (values.get("email") or "").strip().lower() or False
        base = {"parent_id": False, "shop_key": False, "active": True, "email_normalized": email}
        return self.add("res.partner", base | values)

    def _create_order(self, values: dict) -> int:
        self._known("sale.order", values)
        self._unique("sale.order", values)
        lines = [line for _, _, line in values["order_line"]]
        for line in lines:
            product = self.tables["product.product"][line["product_id"]]
            line.setdefault("price_unit", product["list_price"])  # como Odoo: el precio de hoy
        total = round(sum(line["price_unit"] * line["product_uom_qty"] for line in lines), 2)
        number = len(self.tables["sale.order"]) + 1
        computed = {"name": f"S{number:05}", "state": "draft", "amount_total": total}
        computed["currency_id"] = self.currency
        return self.add("sale.order", values | computed | {"order_line": lines})

    def _confirm(self, order: dict) -> None:
        if order["state"] not in ("draft", "sent"):
            raise OdooError(422, "Some orders are not in a state requiring confirmation.")
        order["state"] = "sale"
        for line in order["order_line"]:
            product = self.tables["product.product"][line["product_id"]]
            if product["default_code"] == "SHIPPING":  # un servicio no mueve stock
                continue
            wanted, free = line["product_uom_qty"], product["free_qty"]
            taken = min(wanted, max(free, 0))
            product["free_qty"] = free - wanted  # Odoo lo deja en negativo: vendió lo que no tiene
            state = (
                "assigned" if taken == wanted else "partially_available" if taken else "confirmed"
            )
            move = {"product_id": product["id"], "state": state, "quantity": taken}
            move |= {"wanted": wanted, "location_dest_usage": "customer"}
            self.add("stock.move", move | {OF_ORDER: order["id"]})

    def _cancel(self, order: dict) -> None:
        """No se queja aunque ya esté cancelado o despachado. Lo que no salió vuelve a estar libre."""
        order["state"] = "cancel"
        for move in self.rows("stock.move"):
            if move[OF_ORDER] == order["id"] and move["state"] not in ("done", "cancel"):
                move["state"] = "cancel"
                self.tables["product.product"][move["product_id"]]["free_qty"] += move["wanted"]
