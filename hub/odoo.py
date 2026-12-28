"""Hablar con el depósito (Odoo) por su API nueva, JSON-2."""

from collections.abc import Callable, Sequence
from typing import Any

import httpx

from hub.errors import ask


class OdooClient:
    """`key` es una función, y se la llama cada vez: la clave vence, y así la nueva se usa sin reiniciar."""

    def __init__(self, base_url: str, database: str, key: Callable[[], str], http: httpx.Client):
        self._url = f"{base_url.rstrip('/')}/json/2"
        self._database, self._key, self._http = database, key, http

    def alive(self) -> None:
        """No hace nada si el depósito anda, y si no, tira el error. Necesita su base y la clave."""
        self.call("sale.order", "search_read", domain=[], fields=["name"], limit=1)

    def call(self, model: str, method: str, ids: Sequence[int] = (), **params: Any) -> Any:
        """Corre un método de un modelo, por ejemplo `call("sale.order", "action_confirm", [7])`."""
        # `ids` va solo si hay: Odoo rechaza ese dato en un método que no trabaja sobre registros.
        body = {"ids": list(ids)} | params if ids else params
        url = f"{self._url}/{model}/{method}"
        headers = {"Authorization": f"bearer {self._key()}", "X-Odoo-Database": self._database}
        return ask("warehouse", self._http, "POST", url, headers=headers, json=body)
