"""Las tres formas de fallar al hablar con la tienda o con el depósito.

Importa distinguirlas porque cada una pide algo distinto: si no contestan, esperar a que vuelvan; si
fallaron, probar más tarde; si dicen que no, insistir no sirve y tiene que mirarlo una persona.
"""

from typing import Any

import httpx

TIMEOUT = httpx.Timeout(30, connect=10)  # segundos: 10 para conectar y 30 para contestar


class Trouble(Exception):
    """Algo salió mal al hablar con un sistema (`"shop"` o `"warehouse"`)."""

    def __init__(self, system: str, message: str):
        super().__init__(f"{system}: {message}")
        self.system = system
        self.message = message


class NoAnswer(Trouble):
    """Está caído, o no se lo encuentra. Puede haber hecho el trabajo y que se perdiera la respuesta."""


class Failed(Trouble):
    """Contestó, pero se rompió adentro o está saturado. Más tarde puede andar."""


class Refused(Trouble):
    """Entendió y dijo que no. Con los mismos datos va a volver a decir que no."""

    def __init__(self, system: str, message: str, status: int):
        super().__init__(system, message)
        self.status = status


def reason(response: httpx.Response) -> str:
    """Lo que explica el sistema, si lo explica. Los dos lo ponen en `message`."""
    try:
        said = response.json()["message"]
    except (ValueError, KeyError, TypeError):
        said = ""
    return f"HTTP {response.status_code} {said}".strip()[:300]


def check(system: str, response: httpx.Response) -> httpx.Response:
    """La misma respuesta si salió bien. Si no, el error que corresponde."""
    status = response.status_code
    if response.is_success:
        return response
    if status in (502, 503, 504):
        raise NoAnswer(system, reason(response))
    if status == 429 or status >= 500:
        raise Failed(system, reason(response))
    raise Refused(system, reason(response), status)


def send(system: str, http: httpx.Client, method: str, url: str, **request: Any) -> httpx.Response:
    """Pregunta y devuelve la respuesta, si salió bien. Todo lo que falle sale como `Trouble`."""
    try:
        response = http.request(method, url, timeout=TIMEOUT, **request)
    except httpx.RequestError as error:
        # Solo el tipo de error: el texto completo podría traer la dirección con la firma.
        raise NoAnswer(system, type(error).__name__) from None
    return check(system, response)


def ask(system: str, http: httpx.Client, method: str, url: str, **request: Any) -> Any:
    """Lo mismo, pero devuelve el JSON que contestaron."""
    return read(system, send(system, http, method, url, **request))


def read(system: str, response: httpx.Response) -> Any:
    """Los datos de una respuesta."""
    try:
        return response.json()
    except ValueError:  # una página en vez de datos: algo se rompió del otro lado
        raise Failed(system, "contestó algo que no es JSON") from None
