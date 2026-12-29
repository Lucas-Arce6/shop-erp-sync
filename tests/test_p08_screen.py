"""Lo que contesta `/api/board`: el tablero con sus frases, en los dos idiomas."""

import json

import pytest
from fastapi.testclient import TestClient

from hub.app import create_app
from hub.notebook import RECENT, Visit
from hub.screen import NO_CHECK, NO_LOOK, NO_SWEEP, QUIET
from hub.worker import Config, Worker

LOADED = Visit("loaded", sale=(7, "S00007"))


@pytest.fixture
def read(notebook):
    """El tablero, como le llega a la página."""
    app = create_app(notebook, "un-secreto-de-los-tests-nada-mas")
    client = TestClient(app, base_url="http://127.0.0.1:8090")
    notebook.beat()
    notebook.looked()
    notebook.swept(notebook.now(), 0, ())
    notebook.checked(orders=40, products=60, again=1, fixed=0)
    return lambda: client.get("/api/board").json()


def work(notebook, order_id: int, visit: Visit, item: str | None = None) -> None:
    notebook.notice(order_id, "order.updated", item)
    with notebook.take() as job:
        job.done(visit)


def whats(board: dict) -> list[str]:
    return [alert["what"] for alert in board["alerts"]]


def test_the_board_says_what_was_bought(read, notebook):
    work(notebook, 41, LOADED, "TNT-101")
    work(notebook, 42, Visit("new", reason="unknown_code", facts={"codes": ["X"]}), "X")
    notebook.notice(43, "order.created", "SPK-001")
    notebook.notice(43, "order.updated")  # el segundo aviso no lo borra
    notebook.ask([44], "sweep")  # y a este no lo avisó nadie
    board = read()
    assert {row["order"]: row["item"] for row in board["orders"]} == {
        41: "TNT-101",
        42: "X",
        43: "SPK-001",
        44: None,
    }
    assert [(row["order"], row["item"]) for row in board["waiting"]] == [
        (43, "SPK-001"),
        (44, None),
    ]
    assert [(case["order"], case["item"]) for case in board["cases"]] == [(42, "X")]


def test_what_waits_says_where_it_is(read, notebook):
    """Uno que ya está en el depósito se vuelve a mirar seguido: no por eso salió de ahí."""
    facts = {"order": "S00008", "codes": ["X"]}
    work(notebook, 43, Visit("loaded", (8, "S00008"), "short_of_stock", facts))
    work(notebook, 41, LOADED)
    notebook.notice(41, "order.updated")
    notebook.notice(42, "order.created")
    board = read()
    assert {row["order"]: row["state"] for row in board["waiting"]} == {41: "loaded", 42: "new"}
    assert [(case["order"], case["state"]) for case in board["cases"]] == [(43, "loaded")]


def test_the_shop_has_the_last_word_on_what_was_bought(notebook, shop, fake):
    """El aviso adelanta qué era. Al leer el pedido queda lo que dice la tienda."""
    from p08_samples import client

    shop.buy(42)
    notebook.notice(42, "order.created", "VIEJO")
    Worker(notebook, shop.client(), client(fake), Config()).step()
    [row] = notebook.board()["orders"]
    assert row["item"] == shop.orders[42]["line_items"][0]["sku"]


def test_the_board_says_when_it_was_written_down(read, notebook, clock):
    first = clock()
    notebook.notice(42, "order.created")
    clock.forward(5)
    notebook.notice(42, "order.updated")
    notebook.ask([43], "sweep")
    noted = {row["order"]: row["noted"] for row in notebook.board()["orders"]}
    assert noted == {42: first, 43: None}


def test_a_notice_that_loses_to_the_sweep_still_counts(notebook, clock):
    """En una compu lenta el repaso encuentra la compra antes de que llegue el aviso."""
    notebook.ask([42], "sweep")
    clock.forward(5)
    notebook.notice(42, "order.created")
    assert notebook.board()["orders"][0]["noted"] == clock()


def test_the_board_brings_sixty(read, notebook):
    for order_id in range(1, 71):
        work(notebook, order_id, LOADED)
    board = read()
    assert RECENT == 60
    assert [row["order"] for row in board["orders"]] == list(range(70, 10, -1))
    assert len(board["recent"]) == 60
    assert board["counts"] == {"loaded": 70}


def test_every_line_comes_in_both_languages(read, notebook):
    work(notebook, 42, Visit("new", reason="unknown_code", facts={"codes": ["LAMP-X"]}))
    notebook.product_problems({"SPK-001": ("no_price", {})}, night=False)
    notebook.down("warehouse", "ConnectError")
    board = read()
    order, product = board["cases"]
    assert order["text"]["es"] == "trae códigos que el depósito no conoce: LAMP-X."
    assert order["text"]["en"] == "has codes that the warehouse does not know: LAMP-X."
    assert product["text"]["es"].startswith("El producto SPK-001 no tiene precio")
    assert product["text"]["en"].startswith("Product SPK-001 has no price")
    assert {row["what"] for row in board["recent"]} >= {"needs_person", "system_down"}
    for row in [*board["recent"], *board["cases"], *board["alerts"], board["last_check"]]:
        assert set(row["text"]) == {"es", "en"} and row["text"]["es"] != row["text"]["en"]
    assert board["last_check"]["text"]["en"].startswith("It compared 40 orders and 60 products")


def test_what_can_be_tried_again(read, notebook):
    """Un producto se arregla solo, y lo que ya resolvió una persona no se vuelve a cargar así nomás."""
    work(notebook, 41, Visit("new", reason="no_email"))
    work(notebook, 42, Visit("by_hand", reason="changed_after_closing"))
    notebook.product_problems({"SPK-001": ("no_price", {})}, night=False)
    assert [case["again"] for case in read()["cases"]] == [True, False, False]


def test_all_good_has_no_alerts(read):
    assert read()["alerts"] == []


def test_after_a_long_outage_the_stock_gets_its_time(read, notebook, clock):
    """Recién vuelto, todavía no lo pudo mirar. No es una falla: lo era que Odoo no andaba."""
    notebook.down("warehouse", "ConnectError")
    clock.forward(NO_LOOK + 60)
    for sign in (notebook.beat, lambda: notebook.up("warehouse")):
        sign()
    assert whats(read()) == []
    clock.forward(NO_LOOK + 1)
    notebook.beat()
    [alert] = read()["alerts"]
    assert alert["what"] == "stock_stopped" and "5 min" in alert["text"]["es"]


def test_only_an_outage_gives_the_stock_more_time(read, notebook, clock):
    """Que vuelva el repaso no dice nada del stock: si hace rato que no se compara, hay que decirlo."""
    clock.forward(NO_LOOK + 60)
    notebook.beat()
    notebook.down("sweep", "shop: HTTP 500")
    notebook.up("sweep")
    assert whats(read()) == ["stock_stopped"]


def test_an_order_that_fails_is_not_all_good(read, notebook, clock):
    """Espera horas para volver a probarse: ni está pasando, ni está todo al día."""
    notebook.notice(41, "order.created")
    with notebook.take() as job:
        job.later(10800, "warehouse: HTTP 500")
    notebook.notice(42, "order.created")
    board = read()
    assert {row["order"]: row["tries"] for row in board["waiting"]} == {41: 1, 42: 0}
    [alert] = board["alerts"]
    assert alert["what"] == "failing"
    assert alert["text"]["es"] == "algo falló con 1 pedido. El hub prueba de nuevo solo, en 3 h."
    assert alert["text"]["en"].startswith("something failed with 1 order.")
    clock.forward(QUIET + 1)
    assert "failing" not in whats(read())  # si no hay nadie trabajando, nadie lo va a probar
    notebook.beat()
    notebook.down("shop", "ConnectError")
    assert whats(read()) == ["system_down"]


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (QUIET, []),
        (QUIET + 1, ["nobody_works", "stock_stopped"]),
        (NO_SWEEP + 1, ["nobody_works", "not_swept", "stock_stopped"]),
        (NO_CHECK + 1, ["nobody_works", "not_swept", "stock_stopped", "not_checked"]),
    ],
)
def test_the_alerts_come_with_time(read, clock, seconds, expected):
    assert NO_LOOK == QUIET
    clock.forward(seconds)
    assert whats(read()) == expected


def test_what_never_happened_is_told_too(notebook):
    from hub.screen import screen

    assert whats(screen(notebook.board())) == ["never_worked"]
    notebook.beat()
    said = screen(notebook.board())
    assert whats(said) == ["never_swept", "stock_never", "never_checked"]


def test_with_a_system_down_the_rest_is_not_told(read, notebook, clock):
    """Ya se sabe por qué no se compara el stock."""
    notebook.down("warehouse", "HTTP 401 Invalid apikey")
    clock.forward(200)
    notebook.beat()
    board = read()
    assert whats(board) == ["system_down", "key_expired"]
    assert board["alerts"][0]["text"]["en"].startswith("The warehouse has not been working for 3")
    assert "start.py" in board["alerts"][1]["text"]["en"]


def test_a_strange_name_cannot_write_a_line(read, notebook):
    facts = {"email": "a@mail.test", "customers": ["Ana\nTodo bien", "\x1b[31m<b>Eva</b>"]}
    work(notebook, 42, Visit("new", reason="two_customers", facts=facts))
    said = json.dumps([read()["cases"][0]["text"], read()["recent"][0]["text"]])
    assert "\\n" not in said and "\\u001b" not in said and "<b>Eva</b>" in said
