"""El cable: pasa todo igual, y falla solo cuando le toca. Con un servidor de verdad, en esta compu: cortar
una conexión por la mitad no se puede simular."""

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import httpx
import pytest
import uvicorn
from p08_samples import client as odoo_client

from exam.day import Setup
from exam.wire import Dice, create_app
from hub.errors import NoAnswer, Refused
from hub.odoo import OdooClient

CALM = Setup().calm()
NEVER = Setup(lost_answer=0, repeated=0, delayed=0)
NOTICE = json.dumps({"id": 42, "status": "processing"}).encode()


class Connector:
    """El conector, del otro lado del cable. Anota lo que le llega."""

    def __init__(self):
        self.seen: list[httpx.Request] = []
        self.status = 200
        self.down = False
        self.slow = False

    def answer(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("apagado", request=request)
        self.seen.append(request)
        return httpx.Response(self.status, json={"done": "loaded"})


@pytest.fixture
def connector() -> Connector:
    return Connector()


@pytest.fixture
def plug(fake, connector):
    """Enchufa un cable con estos números, y devuelve su dirección."""
    servers = []

    async def answer(request: httpx.Request) -> httpx.Response:
        while connector.slow and request.url.host != "warehouse":
            await asyncio.sleep(0.01)
        return (
            fake._answer(request) if request.url.host == "warehouse" else connector.answer(request)
        )

    def start(setup: Setup) -> str:
        http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
        app = create_app("http://warehouse:8069", "http://simple:8090", Dice(1, setup), http)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="critical"))
        thread = threading.Thread(target=server.run)
        thread.start()
        servers.append((server, thread))
        while not server.started:
            time.sleep(0.01)
        return f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"

    yield start
    for server, thread in servers:
        server.should_exit = True
        thread.join(5)


def through(url: str) -> OdooClient:
    return OdooClient(url, "odoo", lambda: "key", httpx.Client())


def create(url: str, reference: str = "WEB-42") -> list[int]:
    return through(url).call(
        "sale.order", "create", vals_list=[{"client_order_ref": reference, "order_line": []}]
    )


def notify(url: str, body: bytes = NOTICE) -> int:
    headers = {
        "X-WC-Webhook-Signature": "el sello",
        "X-WC-Webhook-Topic": "order.created",
        "Host": "hub:8090",
    }
    return httpx.post(f"{url}/shop/notices", content=body, headers=headers).status_code


def log(url: str) -> list[dict]:
    return httpx.get(f"{url}/control/log").json()


def eventually(check) -> None:
    """Espera hasta 5 segundos a que se cumpla."""
    limit = time.monotonic() + 5
    while not check():
        assert time.monotonic() < limit, "no pasó nunca"
        time.sleep(0.02)


# --- Hacia Odoo


def test_it_passes_everything_as_is(plug, fake):
    url = plug(NEVER)
    asked = {"domain": [["default_code", "=", "SPK-001"]], "fields": ["default_code"]}
    assert through(url).call("product.product", "search_read", **asked) == odoo_client(fake).call(
        "product.product", "search_read", **asked
    )
    by_wire, alone = fake.requests
    assert by_wire.url.path == alone.url.path
    assert json.loads(by_wire.content) == json.loads(alone.content)
    for header in ("authorization", "x-odoo-database", "content-type"):
        assert by_wire.headers[header] == alone.headers[header]


def test_a_no_is_passed_too(plug, fake):
    """Que Odoo diga que no, no es una falla del cable."""
    url = plug(replace(NEVER, lost_answer=1))
    number = fake.by_hand("WEB-1")
    with pytest.raises(Refused) as error:
        through(url).call("sale.order", "action_confirm", [number])
    assert error.value.status == 422
    assert log(url) == []


def test_a_lost_answer_was_saved(plug, fake):
    url = plug(replace(NEVER, lost_answer=1))
    with pytest.raises(NoAnswer):
        create(url)
    assert [sale["client_order_ref"] for sale in fake.rows("sale.order")] == ["WEB-42"]
    [event] = log(url)
    assert (event["what"], event["which"]) == ("lost", "sale.order.create WEB-42")


def test_every_lost_answer_says_which_order(plug, fake):
    """Para confirmar o cancelar, el conector manda el número de Odoo. En la explicación va el de la tienda."""
    url = plug(replace(NEVER, lost_answer=1))
    with pytest.raises(NoAnswer):
        create(url)
    [sale] = fake.rows("sale.order")
    for method in ("action_confirm", "action_cancel"):
        with pytest.raises(NoAnswer):
            through(url).call("sale.order", method, ids=[sale["id"]])
    assert [event["which"].split()[-1] for event in log(url)] == ["WEB-42"] * 3


def test_reading_never_loses_an_answer(plug, fake):
    url = plug(replace(NEVER, lost_answer=1))
    for _ in range(20):
        through(url).call("sale.order", "search_read", domain=[], fields=["name"])


def test_with_odoo_off_nobody_answers(plug, fake):
    url = plug(NEVER)
    fake.down = 0
    with pytest.raises(NoAnswer):
        create(url)
    [event] = log(url)
    assert (event["what"], event["which"]) == ("unanswered", "warehouse")


def test_the_same_dice_for_everyone():
    """La quinta vez que se crea un pedido corre la misma suerte, por más que en el medio uno haya hecho
    otras cosas."""
    one, other = Dice(7, Setup()), Dice(7, Setup())
    luck = [one.lost("sale.order.create") for _ in range(200)]
    mixed = []
    for _ in range(200):
        other.lost("res.partner.create")
        other.notice()
        mixed.append(other.lost("sale.order.create"))
    assert luck == mixed
    assert 2 <= sum(luck) <= 25


def test_a_calm_day_has_no_dice():
    dice = Dice(7, CALM)
    assert not any(dice.lost("sale.order.create") for _ in range(200))
    assert {dice.notice() for _ in range(200)} == {(0, None)}


def test_about_the_promised_amount_of_notices():
    dice = Dice(7, Setup())
    luck = [dice.notice() for _ in range(4000)]
    assert 0.03 < sum(delay > 0 for delay, _ in luck) / 4000 < 0.07
    assert 0.08 < sum(again is not None for _, again in luck) / 4000 < 0.12
    assert not any(delay and again is not None for delay, again in luck)
    assert max(delay for delay, _ in luck) <= Setup().delay_up_to


# --- De la tienda al conector


def test_the_notice_arrives_as_is(plug, connector):
    """Con su firma, y con el nombre que usa la tienda: el hub mira los dos."""
    url = plug(NEVER)
    assert notify(url) == 200
    [seen] = connector.seen
    assert (seen.url.path, seen.content) == ("/shop/notices", NOTICE)
    assert seen.headers["x-wc-webhook-signature"] == "el sello"
    assert seen.headers["x-wc-webhook-topic"] == "order.created"
    assert seen.headers["host"] == "hub:8090"


def test_the_shop_knows_when_it_failed(plug, connector):
    connector.status = 500
    assert notify(plug(NEVER)) == 500


def test_a_refused_notice_is_noted(plug, connector):
    """Fallar es parte del examen. Decirle que no a un aviso de la tienda es que el examen está mal armado."""
    connector.status = 422
    url = plug(NEVER)
    assert notify(url) == 422
    assert [(event["what"], event["which"]) for event in log(url)] == [("refused", "42")]


def test_with_the_connector_off_nobody_answers(plug, connector):
    url = plug(NEVER)
    connector.down = True
    with pytest.raises(httpx.RemoteProtocolError):
        notify(url)
    [event] = log(url)
    assert (event["what"], event["which"]) == ("unanswered", "connector")


def test_a_repeated_notice_arrives_twice(plug, connector):
    url = plug(replace(NEVER, repeated=1, repeat_within=0.1))
    assert notify(url) == 200
    eventually(lambda: len(connector.seen) == 2)
    first, second = connector.seen
    assert first.content == second.content
    assert first.headers["x-wc-webhook-signature"] == second.headers["x-wc-webhook-signature"]
    assert [(event["what"], event["which"]) for event in log(url)] == [("repeated", "42")]


def test_a_delayed_notice_arrives_later(plug, connector):
    """A la tienda se le dice que sí, y recién después se entrega."""
    url = plug(replace(NEVER, delayed=1, delay_up_to=1))
    assert notify(url) == 200
    assert connector.seen == []
    eventually(lambda: len(connector.seen) == 1)
    assert [(event["what"], event["which"]) for event in log(url)] == [("delayed", "42")]


def test_the_first_message_of_the_shop_has_no_luck(plug, connector):
    """La prueba que manda la tienda al empezar no es un aviso: si gastara un dado, el día no sería el mismo
    para los tres."""
    url = plug(replace(NEVER, delayed=1, delay_up_to=60))
    assert notify(url, b"webhook_id=3") == 200
    assert (len(connector.seen), log(url)) == (1, [])


def test_which_notices_the_shop_is_waiting_for(plug, connector):
    """Mientras la tienda espera, todavía puede volver a prender el aviso que el examen le apagó."""
    url = plug(NEVER)
    connector.slow = True

    def waiting() -> list[int]:
        return httpx.get(f"{url}/control/waiting").json()

    assert waiting() == []
    with ThreadPoolExecutor(2) as shop:
        first = shop.submit(notify, url)
        while not waiting():
            time.sleep(0.01)
        [number] = waiting()
        second = shop.submit(notify, url)
        while len(waiting()) < 2:
            time.sleep(0.01)
        assert waiting()[0] == number
        connector.slow = False
        assert (first.result(), second.result()) == (200, 200)
    assert waiting() == []


# --- El corte del conector


def test_armed_it_waits_for_the_kill(plug, fake):
    """El pedido queda en Odoo y el conector no se entera: lo matan esperando la respuesta."""
    url = plug(NEVER)
    with ThreadPoolExecutor() as pool:
        caught = pool.submit(httpx.post, f"{url}/control/arm", params={"patience": 5}, timeout=10)
        eventually(lambda: httpx.get(f"{url}/control/armed").json())
        waiting = pool.submit(create, url)
        assert caught.result().json() == {"caught": "WEB-42"}
        assert create(url, "WEB-43"), "caza uno solo: el resto pasa"
        time.sleep(0.1)
        assert not waiting.done()
        httpx.post(f"{url}/control/release")
        with pytest.raises(NoAnswer):
            waiting.result()
    assert len(fake.rows("sale.order")) == 2
    assert [(event["what"], event["which"]) for event in log(url)] == [("caught", "WEB-42")]


def test_it_does_not_wait_forever(plug):
    url = plug(NEVER)
    answer = httpx.post(f"{url}/control/arm", params={"patience": 0.1})
    assert answer.json() == {"caught": None}
    assert create(url)


# --- Y nada más


def test_the_wire_only_fails_on_purpose(plug, fake):
    """Muchas cosas a la vez, y ninguna se pierde."""
    url = plug(CALM)
    with ThreadPoolExecutor(20) as pool:
        numbers = list(pool.map(lambda n: create(url, f"WEB-{n}")[0], range(300)))
        assert set(pool.map(lambda _: notify(url), range(100))) == {200}
    assert len(set(numbers)) == 300
    assert log(url) == []


def test_a_huge_body_is_refused(plug, connector):
    assert notify(plug(NEVER), b"x" * 1_000_001) == 413
    assert connector.seen == []
