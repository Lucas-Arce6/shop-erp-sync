"""La grabación de la demo: qué circuito toca, qué guarda, y que lo guardado sea lo que contesta el hub."""

import json
import os
import re

import pytest

import record_demo
import start
from exam.count import Count
from hub.notebook import RECENT, Visit
from hub.screen import screen

FINE = Count(lost=(), repeated=(), wrong_total=(), wrong_state=(), stock=(), oversold=0)
LOADED = Visit("loaded", sale=(7, "S00007"))


@pytest.fixture
def docker(monkeypatch) -> list[tuple[str, tuple[str, ...]]]:
    """Docker de mentira: anota a qué circuito se le pide cada cosa."""
    asked = []

    def compose(*args: str) -> str:
        asked.append((os.environ.get("COMPOSE_PROJECT_NAME", start.PROJECT), args))
        return ""

    monkeypatch.setattr(start, "docker_compose", compose)
    return asked


@pytest.mark.parametrize("before", [None, "shop-erp-sync", "otro"])
def test_the_recorder_only_touches_its_own_circuit(docker, monkeypatch, before):
    """El de la persona tiene sus pedidos, y este al final se borra."""
    monkeypatch.delenv("COMPOSE_PROJECT_NAME", raising=False)
    monkeypatch.setenv("HUB_PORT", "8090")
    if before:
        monkeypatch.setenv("COMPOSE_PROJECT_NAME", before)
    with pytest.raises(RuntimeError, match="algo falló"), record_demo.own_circuit():
        assert start.port_of("HUB_PORT") == "28090"
        assert start.port_of("SHOP_PORT") not in ("8080", "18080")
        assert start.keys_path().parent.name == record_demo.PROJECT
        start.docker_compose("stop", "warehouse")
        raise RuntimeError("algo falló")
    assert {project for project, _ in docker} == {"shop-erp-sync-demo"}
    assert docker[0][1] == docker[-1][1] == ("down", "-v")  # antes, por si quedó uno, y después
    assert os.environ.get("COMPOSE_PROJECT_NAME") == before
    assert os.environ["HUB_PORT"] == "8090"


def test_it_does_not_save_a_bad_count(tmp_path):
    path = tmp_path / "demo.json"
    path.write_text("la anterior", "utf-8")
    for bad in (
        {"lost": (7,)},
        {"repeated": (7,)},
        {"wrong_total": (7,)},
        {"wrong_state": (7,)},
        {"stock": ("TNT-101",)},
        {"oversold": 1},
    ):
        with pytest.raises(SystemExit, match="No se guarda"):
            record_demo.save({"changes": []}, Count(**(vars(FINE) | bad)), path)
    assert path.read_text("utf-8") == "la anterior"
    record_demo.save({"changes": []}, FINE, path)
    assert json.loads(path.read_text("utf-8")) == {"changes": []}


def unpack(recording: dict) -> list[tuple[float, dict]]:
    """Lo mismo que hace la página (web/src/recorded.ts): los tableros, enteros."""
    board = recording["board"]
    boards = [(0, board)]
    for at, changes in recording["changes"]:
        rows = {row["order"]: row for row in board["orders"]}
        rows |= {row["order"]: row for row in changes.get("orders", [])}
        orders = sorted(rows.values(), key=lambda row: -row["order"])[:RECENT]
        recent = [*changes.get("recent", []), *board["recent"]][:RECENT]
        board = board | changes | {"orders": orders, "recent": recent}
        boards.append((at, board))
    return boards


def test_each_change_keeps_only_what_changed(notebook, clock):
    frames, began = [], clock()

    def take() -> None:
        """Como llega del hub: en JSON."""
        board = json.loads(json.dumps(screen(notebook.board()), default=str))
        frames.append(((clock() - began).total_seconds(), board))

    take()
    for order_id in range(1, 70):
        clock.forward(3)
        notebook.notice(order_id, "order.created", "TNT-101")
        take()
        if order_id % 3 == 0:
            notebook.down("warehouse", "ConnectError")
            take()
            notebook.up("warehouse")
        with notebook.take() as job:
            job.done(LOADED if order_id % 7 else Visit("new", reason="no_email"))
        clock.forward(1)
        take()
        take()  # nada cambió: no se guarda
    recording = record_demo.pack(frames)
    same = [(at, record_demo.slim(board)) for at, board in frames]
    for at, board in unpack(recording):
        assert (at, board) in same
    assert len(recording["changes"]) < len(frames) - 60
    assert unpack(recording)[-1][1] == same[-1][1]
    assert all(len(changes.get("orders", [])) <= 1 for _, changes in recording["changes"])


# --- La que está guardada ----------------------------------------------------------------------


@pytest.fixture(scope="module")
def saved() -> dict:
    return json.loads(record_demo.OUT.read_text("utf-8"))


def shape(board: dict) -> dict:
    """Los nombres de todo lo que trae, renglón por renglón."""
    return {
        name: {tuple(sorted(row)) for row in value} if isinstance(value, list) else type(value)
        for name, value in board.items()
    }


def test_the_recording_has_the_shape_of_the_board(saved, notebook, clock):
    """Si el tablero cambia y la demo no se graba de nuevo, dejaría de ser la misma página."""
    notebook.beat()
    notebook.swept(notebook.now(), 0, ())
    notebook.looked()
    notebook.checked(orders=1, products=1, again=0, fixed=0)
    for order_id, visit in enumerate((LOADED, Visit("new", reason="no_email")), 1):
        notebook.notice(order_id, "order.created", "TNT-101")
        with notebook.take() as job:
            job.done(visit)
    notebook.notice(3, "order.created", "TNT-101")
    notebook.down("warehouse", "HTTP 401 Invalid apikey")
    now = json.loads(json.dumps(record_demo.slim(screen(notebook.board())), default=str))
    [alert] = now.pop(
        "alerts"
    )  # la historia grabada no tiene ninguno: se mira contra lo que usa la página
    assert set(alert) == {"what", "text"}
    boards = [board for _, board in unpack(saved)]
    assert not any(board["alerts"] for board in boards)
    assert all(set(board) == {*now, "alerts"} for board in boards)
    for name, rows in shape(now).items():
        if isinstance(rows, set):
            assert {row for board in boards for row in shape(board)[name]} == rows, name


def test_the_recording_tells_the_whole_story(saved):
    boards, moments = unpack(saved), saved["moments"]
    first, last = boards[0][1], boards[-1][1]
    assert not (first["orders"] or first["alerts"] or first["cases"] or first["waiting"])
    assert not (last["alerts"] or last["cases"] or last["waiting"] or last["down"])
    during = [board for at, board in boards if moments["off"] <= at < moments["on"]]
    assert all("warehouse" in board["down"] for board in during)
    assert max(len(board["waiting"]) for board in during) >= 10
    assert moments["off"] < moments["on"] < moments["again"] < moments["done"] < saved["length"]
    # El título de la demo dice cuánto duró el corte, y el historial también: que digan lo mismo.
    [back] = [row for row in last["recent"] if row["what"] == "system_up"]
    assert round((moments["on"] - moments["off"]) / 60) == 3 and "3 min" in back["text"]["es"]
    before = [board for at, board in boards if at < moments["again"]][-1]
    [case] = before["cases"]  # recién ahí se aprieta "Probar de nuevo"
    assert case["again"] and case["reason"] == "unknown_code"
    count = saved["count"]
    assert last["counts"].get("loaded", 0) + last["counts"].get("shipped", 0) == count["loaded"]
    assert (count["loaded"] + count["cancelled"], count["cancelled"]) == (count["orders"], 1)


def test_the_recording_has_no_secrets(saved):
    text = record_demo.OUT.read_text("utf-8")
    assert len(text.encode()) < 150_000
    for never in (
        r"[\w.]+@[\w.]+",
        r"\bc[ks]_\w{8}",
        r"[A-Z]:\\",
        r"/Users/|/home/|/keys",
        "Lucky",
    ):
        assert not re.search(never, text), never
