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

from hub.notebook import Notebook, Visit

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
