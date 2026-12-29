"""Configuración de pytest para el Proyecto 8.

Que este archivo exista hace que pytest agregue esta carpeta al path: así los tests pueden hacer
`import hub`.
"""

import os
from datetime import UTC, datetime, timedelta

import pytest


@pytest.fixture(autouse=True)
def run_in_a_scratch_folder(tmp_path, monkeypatch):
    """Cada test corre parado en su propia carpeta temporal: nunca pisa las claves de verdad."""
    monkeypatch.chdir(tmp_path)


class Clock:
    """Una hora que se mueve sola solo cuando el test lo dice: un día de corte dura un renglón."""

    def __init__(self):
        self.now = datetime(2026, 12, 28, 15, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def forward(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def notebook(tmp_path, clock):
    """Un cuaderno vacío: un archivo SQLite o, si `P08_TEST_DB` dice cuál, un Postgres de verdad.

    Ojo: en ese Postgres borra las tablas del proyecto. Tiene que ser uno solo para los tests.
    """
    from sqlalchemy import create_engine, event
    from sqlalchemy.engine import Engine

    from hub.notebook import Base, Notebook

    def hurry(connection, _):
        """Que no espere al disco en cada guardado: es una base que se tira al terminar el test."""
        if type(connection).__module__.startswith("sqlite3"):
            connection.execute("PRAGMA synchronous = OFF")

    event.listen(Engine, "connect", hurry)
    url = os.environ.get("P08_TEST_DB")
    if url:
        engine = create_engine(url)
        Base.metadata.drop_all(engine)
        engine.dispose()
    opened = Notebook(url or f"sqlite:///{(tmp_path / 'hub.db').as_posix()}", clock)
    yield opened
    opened.shut()
    event.remove(Engine, "connect", hurry)


@pytest.fixture
def fake():
    """Un Odoo de mentira con mercadería."""
    from p08_samples import stocked

    return stocked()


@pytest.fixture
def shop(clock):
    """Una tienda de mentira que vende eso mismo, y al mismo precio."""
    from fake_shop import FakeShop

    opened = FakeShop(clock)
    opened.sells("SPK-001", 100, "1500.00")
    opened.sells("LMP-001", 100, "999.00")
    return opened
