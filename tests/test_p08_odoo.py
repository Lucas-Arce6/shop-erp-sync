"""Hablar con Odoo por su API nueva: qué se manda y en qué error termina cada falla."""

import json

import httpx
import pytest

from hub.errors import Failed, NoAnswer, Refused
from hub.odoo import OdooClient


def client(answer) -> OdooClient:
    http = httpx.Client(transport=httpx.MockTransport(answer))
    return OdooClient("http://localhost:8069/", "odoo", lambda: "secret-key", http)


def test_what_travels_in_each_call():
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[7])

    odoo = client(answer)
    assert odoo.call("res.partner", "create", vals_list=[{"name": "Íñigo Ñandú"}]) == [7]
    assert odoo.call("sale.order", "action_confirm", [7]) == [7]
    create, confirm = seen
    assert create.method == "POST"
    assert str(create.url) == "http://localhost:8069/json/2/res.partner/create"
    assert create.headers["Authorization"] == "bearer secret-key"
    assert create.headers["X-Odoo-Database"] == "odoo"
    # Sin registros no se nombra `ids`: Odoo rechaza ese dato en un método que no los usa.
    assert json.loads(create.content) == {"vals_list": [{"name": "Íñigo Ñandú"}]}
    assert json.loads(confirm.content) == {"ids": [7]}


@pytest.mark.parametrize(
    ("status", "kind"), [(503, NoAnswer), (500, Failed), (401, Refused), (422, Refused)]
)
def test_failures_come_from_the_warehouse_and_hide_the_key(status, kind):
    body = {"name": "x", "message": "No se pudo", "debug": "Traceback: bearer secret-key"}
    with pytest.raises(kind) as caught:
        client(lambda request: httpx.Response(status, json=body)).call("sale.order", "read", [1])
    assert caught.value.system == "warehouse"
    assert "No se pudo" in caught.value.message
    assert "secret-key" not in str(caught.value)
