"""Dos a la vez sobre el mismo cuaderno. Lo garantiza Postgres, así que se prueba con Postgres.

Corre si `P08_TEST_DB` dice cuál usar; en GitHub, siempre.
"""

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from hub.notebook import Base, Notebook, Visit

URL = os.environ.get("P08_TEST_DB")
pytestmark = pytest.mark.skipif(not URL, reason="hace falta P08_TEST_DB")
LOADED = Visit("loaded", sale=(7, "S00007"))


def test_two_workers_never_share_an_order(notebook, clock):
    for order_id in range(1, 41):
        notebook.notice(order_id, "order.created")
    working, done, shared = set(), [], []

    def worker(_):
        own = Notebook(URL, clock)
        while True:
            with own.take() as job:
                if job is None:
                    break
                if job.order_id in working:
                    shared.append(job.order_id)
                working.add(job.order_id)
                time.sleep(0.01)
                done.append(job.order_id)
                working.discard(job.order_id)
                job.done(LOADED)
        own.shut()

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(worker, range(4)))
    assert not shared
    assert sorted(done) == list(range(1, 41))


def test_a_notice_does_not_wait_for_the_work(notebook):
    notebook.notice(42, "order.created")
    with notebook.take() as job:
        began = time.monotonic()
        notebook.notice(42, "order.updated")
        assert time.monotonic() - began < 1
        with notebook.take() as another:
            assert another is None  # el pedido sigue siendo de quien lo tomó
        job.done(LOADED)
    with notebook.take() as job:
        assert job.order_id == 42


def test_a_notice_saved_late_is_not_swallowed(notebook):
    """Dos avisos casi juntos: el que sacó el número más bajo termina de guardarse último."""
    from hub.notebook import PendingRow

    notebook.notice(42, "order.created")
    with notebook.engine.connect() as slow:
        late = PendingRow.__table__.insert().values(
            order_id=42, due=notebook.now(), asked=notebook.now(), why="notice"
        )
        slow.execute(late)
        notebook.notice(42, "order.updated")
        with notebook.take() as job:
            slow.commit()
            job.done(LOADED)
    with notebook.take() as job:
        assert job is not None and job.order_id == 42


def test_a_killed_worker_frees_its_order(notebook):
    notebook.notice(42, "order.created")
    code = (
        "import sys, time; from hub.notebook import Notebook\n"
        "with Notebook(sys.argv[1]).take() as job:\n"
        "    print(job.order_id, flush=True); time.sleep(60)"
    )
    # Con el reloj de verdad, que va después del reloj del test: el aviso ya le toca.
    here = Path(__file__).parent.parent
    victim = subprocess.Popen(
        [sys.executable, "-c", code, URL], cwd=here, stdout=subprocess.PIPE, text=True
    )
    try:
        assert victim.stdout.readline().strip() == "42"
        with notebook.take() as job:
            assert job is None
    finally:
        victim.kill()
        victim.wait()
    until = time.monotonic() + 10
    while time.monotonic() < until:
        with notebook.take() as job:
            if job:
                assert job.order_id == 42
                return
        time.sleep(0.05)
    raise AssertionError("el pedido quedó tomado por un proceso que ya no está")


def test_a_stage_2_notebook_keeps_everything(notebook, clock):
    """El hub nuevo abre un cuaderno viejo: suma lo que falta, sin tocar lo que hay."""
    engine = create_engine(URL)
    Base.metadata.drop_all(engine)
    with engine.begin() as connection:
        connection.execute(text(Path(__file__).with_name("stage_2.sql").read_text("utf-8")))
    engine.dispose()

    with ThreadPoolExecutor(2) as pool:  # el hub y el que trabaja arrancan a la vez
        opened = list(pool.map(lambda _: Notebook(URL, clock), range(2)))
    board = opened[0].board()
    assert [(row["order"], row["state"], row["sale"]) for row in board["orders"]] == [
        (43, "new", None),
        (42, "loaded", "S00007"),
    ]
    [case] = board["cases"]
    assert (case["order"], case["product"], case["facts"]) == (43, None, {"codes": ["LAMP-X"]})
    assert [row["order"] for row in board["waiting"]] == [43]
    assert [(row["order"], row["what"]) for row in board["recent"]] == [(42, "loaded")]
    # Y ya sabe hacer lo nuevo, con las mismas reglas que uno recién creado.
    opened[1].product_problems({"SPK-001": ("no_price", {})}, night=False)
    assert opened[0].moved({42: "full"}) == 1
    assert sorted(shape(opened[0].engine)) == sorted(shape(notebook_from_zero(clock).engine))


def test_a_stage_4_notebook_keeps_everything(notebook, clock):
    """Le falta una sola columna: la de qué se compró."""
    notebook.notice(42, "order.created", "TNT-101")
    with notebook.take() as job:
        job.done(LOADED)
    with notebook.engine.begin() as connection:
        connection.execute(text("ALTER TABLE orders DROP COLUMN item"))
    with ThreadPoolExecutor(2) as pool:
        opened = list(pool.map(lambda _: Notebook(URL, clock), range(2)))
    [row] = opened[0].board()["orders"]
    assert (row["order"], row["sale"], row["item"]) == (42, "S00007", None)
    opened[1].notice(43, "order.created", "SPK-001")
    assert opened[0].board()["orders"][0]["item"] == "SPK-001"
    assert sorted(shape(opened[0].engine)) == sorted(shape(notebook_from_zero(clock).engine))


def notebook_from_zero(clock) -> Notebook:
    engine = create_engine(URL)
    Base.metadata.drop_all(engine)
    engine.dispose()
    return Notebook(URL, clock)


def shape(engine) -> list[tuple]:
    """Las columnas, los índices y las reglas de cada tabla, según la base."""
    questions = (
        """SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns
           WHERE table_schema = 'public'""",
        "SELECT tablename, indexname, indexdef, '' FROM pg_indexes WHERE schemaname = 'public'",
        """SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid), '' FROM pg_constraint
           WHERE connamespace = 'public'::regnamespace AND contype <> 'n'""",
    )
    with engine.connect() as connection:
        return [tuple(row) for one in questions for row in connection.execute(text(one))]
