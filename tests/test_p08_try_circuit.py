"""Lo de la prueba en vivo que se puede comprobar sin Docker: que su vigía no se distraiga."""

import os
import threading
from unittest import mock

import pytest

with mock.patch.dict(
    os.environ
):  # al importarla elige su circuito: que no lo herede ningún otro test
    import try_circuit


class Clock:
    """Un reloj que avanza solo cuando alguien tarda."""

    def __init__(self):
        self.time = 0.0

    def __call__(self) -> float:
        return self.time


@pytest.mark.parametrize(
    ("takes", "blind"),
    [
        ([1, 1, 1], 1.2),
        ([1, 9, 1], 9.2),  # una mirada trabada: en ese rato no vio nada
        ([9], 9),  # aunque sea la única
    ],
)
def test_the_watcher_says_how_long_it_did_not_look(takes, blind):
    clock, over, left = Clock(), threading.Event(), list(takes)

    def look() -> None:
        clock.time += left.pop(0)
        if not left:
            over.set()

    def wait(seconds: float) -> None:
        clock.time += seconds

    assert try_circuit.keep_looking(look, over, clock, wait) == pytest.approx(blind)


def test_a_wrong_stock_does_not_go_unseen():
    """Lo mal publicado dura hasta la próxima mirada del hub."""
    assert try_circuit.BLIND < try_circuit.Config().look
