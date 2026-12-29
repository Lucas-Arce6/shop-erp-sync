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
    notebook.looked()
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


def test_board_says_when_the_stock_is_not_moving(hub, notebook, clock, capsys):
    clock.forward(119)
    notebook.beat()
    assert "stock" not in said(capsys)
    clock.forward(2)
    notebook.beat()
    assert "2 min que no se puede llevar el stock" in said(capsys)
    notebook.down("shop", "ConnectError")  # con un sistema caído, ya se sabe por qué
    shown = said(capsys)
    assert "La tienda no anda" in shown and "stock" not in shown


def test_board_says_when_there_was_no_check(hub, notebook, clock, capsys):
    assert "todavía no se hizo el control" in said(capsys)
    notebook.checked(orders=40, products=60, again=0, fixed=0)
    clock.forward(5 * 3600)
    notebook.beat()
    shown = said(capsys)
    assert "Último control" in shown and "5 h" in shown
    assert "40 pedidos" in shown and "60 productos" in shown
    clock.forward(22 * 3600)
    notebook.beat()
    assert "27 h que no se hace el control" in said(capsys)


def test_an_expired_key_says_how_to_get_another(hub, notebook, capsys):
    """La clave de Odoo dura 90 días, y Docker puede quedar prendido más que eso."""
    notebook.down("warehouse", "HTTP 401 Invalid apikey")
    shown = said(capsys)
    assert "clave" in shown and "start.py" in shown


def test_the_terminal_still_shows_twelve(hub, notebook, capsys):
    """El hub manda más, para la página. En la terminal taparían lo que importa."""
    for order_id in range(101, 131):
        work(notebook, order_id, LOADED)
    shown = said(capsys)
    orders, last = shown.split("Los últimos pedidos")[1].split("Lo último")
    assert orders.count("#1") == last.count("#1") == 12
    assert "#130" in orders and "#118" not in orders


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


@pytest.mark.parametrize("code", ["SPK-001", "7790001", "A/B 1?"])
def test_closing_a_product(hub, notebook, capsys, code):
    """Un código puede ser un número, como un pedido, o traer una barra."""
    notebook.product_problems({code: ("no_price", {})}, night=False)
    shown = said(capsys)
    assert f"El producto {code} no tiene precio" in shown
    assert f'close "{code}"' in shown and "again" not in shown
    assert code in said(capsys, "close", code, "Le puse precio")
    assert notebook.board()["cases"] == []
    with pytest.raises(SystemExit, match="nada para cerrar"):
        board.main(["close", code, "otra vez"])


def test_somebody_asks_for_a_check(hub, notebook, clock, monkeypatch, capsys):
    """Lo hace el que trabaja: el tablero lo pide, y espera a que esté."""

    def sleep(seconds: float) -> None:
        assert notebook.check_wanted()
        clock.forward(seconds)
        notebook.checked(orders=40, products=60, again=2, fixed=1)

    monkeypatch.setattr(board.time, "sleep", sleep)
    shown = said(capsys, "check")
    assert "40 pedidos" in shown and "2 pedidos" in shown and "1 producto " in shown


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
    notebook.checked(0, 0, 0, 0)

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


# --- La vuelta


def test_the_way_back_shows_both_changes(hub, notebook, clock, monkeypatch, capsys):
    """Odoo de mentira: despachar completa el pedido, y vender por mostrador baja el stock."""
    notebook.swept(clock(), 0, ())
    notebook.checked(0, 0, 0, 0)
    asked = []

    def buy_a_sample() -> int:
        work(notebook, 100, LOADED)
        return 100

    def dispatch(sale: str) -> None:
        asked.append(sale)
        work(notebook, 100, Visit("shipped", sale=(7, "S00007")))

    def sell_at_the_counter() -> str:
        notebook.changed_product("SPK-001", "new_stock", "40", "39")
        return "SPK-001"

    monkeypatch.setattr(board, "buy_a_sample", buy_a_sample)
    monkeypatch.setattr(board, "dispatch", dispatch)
    monkeypatch.setattr(board, "sell_at_the_counter", sell_at_the_counter)
    monkeypatch.setattr(board.time, "sleep", clock.forward)
    shown = said(capsys, "way-back")
    assert asked == ["S00007"]
    assert shown.index("ya salió del depósito") < shown.index("había 40 y ahora hay 39")
