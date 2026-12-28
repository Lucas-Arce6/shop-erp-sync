"""Hablar con el depósito (Odoo) por su API nueva, JSON-2."""

from collections.abc import Sequence
from typing import Any

import httpx

from hub.errors import ask


class OdooClient:
    def __init__(self, base_url: str, database: str, key: str, http: httpx.Client):
        self._url = f"{base_url.rstrip('/')}/json/2"
        self._headers = {"Authorization": f"bearer {key}", "X-Odoo-Database": database}
        self._http = http

    def call(self, model: str, method: str, ids: Sequence[int] = (), **params: Any) -> Any:
        """Corre un método de un modelo, por ejemplo `call("sale.order", "action_confirm", [7])`."""
        # `ids` va solo si hay: Odoo rechaza ese dato en un método que no trabaja sobre registros.
        body = {"ids": list(ids)} | params if ids else params
        url = f"{self._url}/{model}/{method}"
        return ask("warehouse", self._http, "POST", url, headers=self._headers, json=body)
