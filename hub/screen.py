"""El tablero, listo para mostrar: lo que anota el cuaderno más las frases, en los dos idiomas.

Lo usan la página y la terminal. Acá se decide también qué anda mal y qué se puede volver a probar: así
las dos dicen lo mismo.
"""

from collections.abc import Callable, Iterator
from datetime import datetime

from hub.notebook import SYSTEMS
from hub.words import LANGUAGES, tell, tell_alert, tell_compared, tell_event, tell_product

QUIET = 120  # segundos sin una señal del que trabaja, para decir que no hay nadie
NO_SWEEP = 900  # lo mismo con el repaso, que va cada 5 minutos
NO_LOOK = 120  # con el stock, que se mira cada 15 segundos
NO_CHECK = 26 * 3600  # y con el control, que va una vez por noche


def screen(board: dict) -> dict:
    """Lo que devuelve `Notebook.board()`, con cada cosa dicha en los dos idiomas."""
    check = board["last_check"]
    return board | {
        "alerts": [
            {"what": what, "facts": facts, "text": both(tell_alert, what, facts)}
            for what, facts in alerts(board)
        ],
        "cases": [
            case | {"again": can_retry(case), "text": explain(case)} for case in board["cases"]
        ],
        "recent": [
            row | {"text": both(tell_event, row["what"], row["facts"])} for row in board["recent"]
        ],
        "last_check": check and check | {"text": both(tell_compared, check)},
    }


def both(say: Callable[..., str], *args: object) -> dict[str, str]:
    return {lang: say(*args, lang=lang) for lang in LANGUAGES}


def explain(case: dict) -> dict[str, str]:
    if case["product"]:
        return both(tell_product, case["product"], case["reason"], case["facts"])
    return both(tell, case["reason"], case["facts"])


def can_retry(case: dict) -> bool:
    """De un producto, si se arregló el hub se da cuenta solo. Y el otro ya es de una persona."""
    return bool(case["order"]) and case["reason"] != "changed_after_closing"


def last_back(board: dict, default: datetime) -> datetime:
    """Cuándo volvió la tienda, o el depósito. Lo que se atrasó por ese corte se cuenta desde ahí."""
    back = (
        row["moment"]
        for row in board["recent"]
        if row["what"] == "system_up" and row["facts"]["system"] in SYSTEMS
    )
    return max(back, default=default)


def alerts(board: dict) -> Iterator[tuple[str, dict]]:
    """Lo que no anda. Un tablero que solo muestra lo último parecería que está todo bien."""

    def ago(moment) -> float:
        return (board["now"] - moment).total_seconds()

    seen, down = board["worker_seen"], board["down"]
    if seen is None:
        yield "never_worked", {}
    elif ago(seen) > QUIET:
        yield "nobody_works", {"seconds": ago(seen)}
    for name, cut in down.items():
        facts = {"system": name, "detail": cut["detail"], "seconds": ago(cut["since"])}
        yield "system_down", facts
        if name == "warehouse" and "401" in cut["detail"]:
            yield "key_expired", {}
    swept = board["last_sweep"]
    if seen and swept is None:
        yield "never_swept", {}
    elif seen and ago(swept) > NO_SWEEP:
        yield "not_swept", {"seconds": ago(swept)}
    if not seen or down:  # ya se sabe por qué no se hace lo que sigue
        return
    failing = [row["due"] for row in board["waiting"] if row["tries"]]
    if failing and ago(seen) <= QUIET:
        yield "failing", {"orders": len(failing), "seconds": max(0, -ago(min(failing)))}
    looked, check = board["looked"], board["last_check"]
    if looked is None:
        yield "stock_never", {}
    elif ago(max(looked, last_back(board, looked))) > NO_LOOK:
        yield "stock_stopped", {"seconds": ago(looked)}
    if check is None:
        yield "never_checked", {}
    elif ago(check["made"]) > NO_CHECK:
        yield "not_checked", {"seconds": ago(check["made"])}
