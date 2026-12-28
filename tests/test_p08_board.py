"""El tablero: lo que ve y lo que puede pedir una persona desde la terminal."""

import httpx
import pytest
from fastapi.testclient import TestClient

import board
from hub.app import create_app
from hub.notebook import Visit

LOADED = Visit("loaded", sale=(7, "S00007"))


@pytest.fixture
def hub(notebook, monkeypatch) -> TestClient:
    """El hub de verdad, sin Docker."""
    app = create_app(notebook, "un-secreto-de-los-tests-nada-mas")
    client = TestClient(app, base_url="http://127.0.0.1:8090")

    def forward(request: httpx.Request) -> httpx.Response:
        sent = {"content": request.content, "headers": dict(request.headers)}
        answer = client.request(request.method, str(request.url), **sent)
        return httpx.Response(answer.status_code, content=answer.content)

    monkeypatch.setattr(board, "http", httpx.Client(transport=httpx.MockTransport(forward)))
    notebook.beat()
    return client


def work(notebook, order_id: int, visit: Visit) -> None:
    notebook.notice(order_id, "order.updated")
    with notebook.take() as job:
        job.saw("processing", None, "a")
        job.done(visit)


def said(capsys, *args: str) -> str:
    board.main(list(args))
    return capsys.readouterr().out


def test_board_shows_waiting_and_cases(hub, notebook, clock, capsys):
    work(notebook, 41, LOADED)
    work(notebook, 42, Visit("new", reason="unknown_code", facts={"codes": ["LAMP-X"]}))
    notebook.down("warehouse", "ConnectError")
    notebook.notice(43, "order.created")
    clock.forward(200)
    notebook.beat()
    shown = said(capsys)
    assert "S00007" in shown and "#43" in shown
    assert "LAMP-X" in shown and "again 42" in shown and "close 42" in shown
    assert "El depósito no anda" in shown and "3 min" in shown
    assert "nadie está trabajando" not in shown


def test_board_says_when_nobody_is_working(hub, notebook, clock, capsys):
    clock.forward(119)
    assert "nadie está trabajando" not in said(capsys)
    clock.forward(2)
    shown = said(capsys)
    assert "nadie está trabajando" in shown and "start.py" in shown


def test_board_says_when_the_shop_is_not_being_swept(hub, notebook, clock, capsys):
    notebook.swept(clock(), 0, ())
    clock.forward(901)
    notebook.beat()
    assert "15 min que no se puede repasar" in said(capsys)


def test_board_says_when_the_shop_was_never_swept(hub, capsys):
    assert "todavía no se pudo repasar" in said(capsys)


def test_an_expired_key_says_how_to_get_another(hub, notebook, capsys):
    """La clave de Odoo dura 90 días, y Docker puede quedar prendido más que eso."""
    notebook.down("warehouse", "HTTP 401 Invalid apikey")
    shown = said(capsys)
    assert "clave" in shown and "start.py" in shown


@pytest.mark.parametrize("answer", [None, 503])
def test_board_without_the_hub_says_how_to_start_it(monkeypatch, answer):
    def handle(request: httpx.Request) -> httpx.Response:
        if answer is None:
            raise httpx.ConnectError("apagado", request=request)
        return httpx.Response(answer, json={"detail": "no_notebook"})

    monkeypatch.setattr(board, "http", httpx.Client(transport=httpx.MockTransport(handle)))
    with pytest.raises(SystemExit, match=r"start\.py"):
        board.main([])


def test_a_person_asks_again_and_closes(hub, notebook, capsys):
    work(notebook, 42, Visit("new", reason="no_email"))
    assert "42" in said(capsys, "close", "42", "Lo cargué a mano")
    assert notebook.board()["cases"] == []
    with pytest.raises(SystemExit, match="again 42 --load"):  # puede estar en Odoo, cargado a mano
        board.main(["again", "42"])
    assert "42" in said(capsys, "again", "42", "--load")
    assert [row["order"] for row in notebook.board()["waiting"]] == [42]
    for args in (("again", "99"), ("close", "42", "de nuevo")):
        with pytest.raises(SystemExit, match=args[1]):
            board.main(list(args))


def test_what_was_solved_by_hand_is_not_offered_to_load(hub, notebook, capsys):
    work(notebook, 42, Visit("by_hand", reason="changed_after_closing"))
    shown = said(capsys)
    assert "close 42" in shown and "again 42" not in shown


def test_every_event_is_told(hub, notebook, clock, capsys):
    work(notebook, 42, Visit("new", reason="no_email"))
    work(notebook, 42, LOADED)
    notebook.again(42)
    with notebook.take() as job:
        job.later(300, "warehouse: HTTP 500")
    notebook.up("warehouse")
    notebook.down("shop", "ConnectError")
    clock.forward(7300)
    notebook.up("shop")
    notebook.swept(clock(), 3, ["order.updated"])
    shown = said(capsys)
    for piece in ("mail", "S00007", "HTTP 500", "5 min", "La tienda volvió", "2 h", "encontró 3"):
        assert piece in shown, piece


# --- El corte


@pytest.fixture
def outage(hub, notebook, clock, monkeypatch):
    """Docker y la tienda, de mentira: comprar avisa al hub, y prender Odoo lo hace andar."""
    ran, bought = [], []
    notebook.swept(clock(), 0, ())

    def run(*args: str) -> str:
        ran.append(args)
        if args[0] == "up":
            notebook.up("warehouse")
            for order_id in bought:
                work(notebook, order_id, Visit("loaded", sale=(order_id, f"S{order_id:05}")))
        return ""

    def buy_a_sample() -> int:
        bought.append(100 + len(bought))
        notebook.notice(bought[-1], "order.created")
        notebook.down("warehouse", "ConnectError")
        return bought[-1]

    monkeypatch.setattr(board, "docker_compose", run)
    monkeypatch.setattr(board, "buy_a_sample", buy_a_sample)
    monkeypatch.setattr(board.time, "sleep", clock.forward)
    return ran


def test_outage_shows_the_line_and_the_way_back(outage, capsys):
    shown = said(capsys, "outage")
    assert [args[0] for args in outage] == ["stop", "up"]
    assert shown.index("Apago") < shown.index("esperan") < shown.index("S00100")
    assert "S00104" in shown


@pytest.mark.parametrize("cut", [KeyboardInterrupt, httpx.ReadTimeout("x")])
def test_outage_turns_it_on_again_after_a_cut(outage, monkeypatch, cut):
    def fails() -> int:
        raise cut

    monkeypatch.setattr(board, "buy_a_sample", fails)
    with pytest.raises((SystemExit, KeyboardInterrupt, httpx.ReadTimeout)):
        board.main(["outage"])
    assert outage[-1][0] == "up" and outage[-1][-1] == "warehouse"


def test_no_outage_on_top_of_another(outage, notebook):
    notebook.down("shop", "ConnectError")
    with pytest.raises(SystemExit, match="tienda"):
        board.main(["outage"])
    assert outage == []
