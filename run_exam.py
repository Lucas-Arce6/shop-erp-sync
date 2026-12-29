"""La prueba de fallas: el mismo día de ventas y las mismas fallas, con tres conectores.

    python make_keys.py                          (una sola vez)
    python run_exam.py practice                  un día, con todo lo que se rompe
    python run_exam.py practice --calm           el mismo, sin que falle nada
    python run_exam.py practice --short --only hub
    python run_exam.py table                     la tabla del examen ya rendido

Cada día tarda unos 20 minutos: arma de cero un circuito por conector, los corre a la vez y los borra. Pide
Docker y unos 3 GB de memoria libre. No toca el circuito de `start.py`, que puede estar prendido.

`final` es el que vale, y se rinde una sola vez: con otras semillas, con todo guardado en git y sin tocar nada
después. Qué se rompe y cómo se cuenta está en `exam/`.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import start
from exam.day import asked
from exam.play import CONNECTORS, environment, play, save

HERE = Path(__file__).parent
RUNS = HERE / "exam" / "runs"  # las prácticas y lo que dijo cada conector: fuera de git
RESULTS = HERE / "exam" / "results" / "final.json"
ROUNDS = ((101, True), (101, False), (102, False), (103, False))  # semilla, y si es sin fallas
RESERVED = {101, 102, 103, 201, 202, 203}  # las segundas, por si hay que rendir de nuevo
PATIENCE = 45 * 60  # segundos: un día normal tarda 15 minutos, y el peor, 25
ATTEMPTS = 3  # cuántas veces se repite una corrida que no vale
COLUMNS = {
    "lost": "Lost",
    "repeated": "Duplicated",
    "wrong_total": "Wrong total",
    "wrong_state": "Wrong status",
    "stock": "Products with wrong stock",
    "oversold": "Units oversold",
}

WIRE = {
    "lost": "se perdió una respuesta de Odoo",
    "caught": "lo cortaron con el pedido recién guardado",
    "repeated": "aviso repetido",
    "delayed": "aviso demorado",
    "refused": "aviso rechazado",
}

Play = Callable[[Path, int, bool, list[str]], dict[str, dict]]


# --- Correr una ronda -------------------------------------------------------------------------


def play_round(
    folder: Path,
    seed: int,
    calm: bool,
    names: list[str],
    short: bool = False,
    whole_job: bool = False,
    keep: bool = False,
) -> dict[str, dict]:
    """El mismo día con cada conector, todos a la vez y cada uno en su propio proceso."""
    os.environ |= environment(names[0], seed)
    start.docker_compose(
        "build", "shop", "wire"
    )  # una sola vez, para que no la armen tres a la vez
    children = {}
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        file = folder / f"{name}.json"
        file.unlink(missing_ok=True)
        env = os.environ | environment(name, seed, calm, short, whole_job)
        env |= {"PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
        command = [sys.executable, str(HERE / "run_exam.py"), "one", name, str(file)]
        with file.with_suffix(".txt").open("w", encoding="utf-8") as said:
            children[name] = subprocess.Popen(
                command + ["--keep"] * keep, env=env, stdout=said, stderr=subprocess.STDOUT
            )
    print(f"Semilla {seed}{', sin fallas' if calm else ''}: corriendo {', '.join(names)}...")
    return collect(folder, children, seed, calm)


def collect(
    folder: Path,
    children: dict[str, subprocess.Popen],
    seed: int,
    calm: bool,
    patience: float = PATIENCE,
) -> dict[str, dict]:
    """Lo que dejó cada uno. El que se rompió no arrastra a los demás: queda como una corrida que no vale."""
    began, found = time.monotonic(), {}
    for name, child in children.items():
        try:
            broken = child.wait(max(began + patience - time.monotonic(), 0))
        except subprocess.TimeoutExpired:
            child.kill()
            broken = child.wait() or True
        if not broken:
            print(f"  {name}: terminó a los {(time.monotonic() - began) / 60:.0f} min")
            found[name] = json.loads((folder / f"{name}.json").read_text("utf-8"))
            continue
        said = (folder / f"{name}.txt").read_text("utf-8", errors="replace").strip()
        why = f"no terminó: {said[-2000:]}"
        print(f"  {name}: {why}")
        found[name] = {
            "connector": name,
            "seed": seed,
            "calm": calm,
            "doubts": [why],
            "count": None,
        }
    return found


def one(name: str, file: Path, keep: bool) -> None:
    """Un día con un conector. Lo llama `play_round`, con las variables del circuito ya puestas."""
    try:
        result, said = play(name, *asked(os.environ), keep)
    except start.StartProblem as problem:
        raise SystemExit(str(problem)) from None
    file.with_suffix(".log").write_text(said, "utf-8", newline="\n")
    save(file, result)


# --- El final ---------------------------------------------------------------------------------


def git(*args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=HERE, check=True, capture_output=True, encoding="utf-8"
    )
    return done.stdout


def saved_version(git: Callable[..., str]) -> str:
    if git("status", "--porcelain", "--", ".").strip():
        raise SystemExit(
            "Hay cambios sin guardar en git: el final se rinde con lo que está guardado."
        )
    return git("rev-parse", "--short", "HEAD:./").strip()  # solo esta carpeta


def final(results: Path, runs: Path, play: Play, git: Callable[..., str]) -> None:
    """Se rinde una vez. Si se corta, sigue con lo que falta, mientras no haya cambiado nada."""
    if results.exists():
        raise SystemExit(f"El final ya se rindió, y no se pisa: está en {results.name}.")
    version = saved_version(git)
    folder = runs / f"final-{version}"
    if others := [other.name for other in runs.glob("final-*") if other != folder]:
        raise SystemExit(
            f"Hay un final empezado con otra versión ({', '.join(others)}): con lo que ya se "
            "vio, empezar de nuevo sería elegir el resultado."
        )
    kept = folder / "kept.json"
    state = {"version": version, "runs": [], "discarded": []}
    if kept.exists():
        state = json.loads(kept.read_text("utf-8"))

    def missing(seed: int, calm: bool) -> list[str]:
        done = {r["connector"] for r in state["runs"] if (r["seed"], r["calm"]) == (seed, calm)}
        return [name for name in CONNECTORS if name not in done]

    for seed, calm in ROUNDS:
        for _ in range(ATTEMPTS):
            if names := missing(seed, calm):
                found = play(folder / f"{seed}{'-calm' * calm}", seed, calm, names)
                if saved_version(git) != version:
                    raise SystemExit(
                        "Cambió la versión en git durante el examen: esta ronda no vale."
                    )
                for result in found.values():
                    state["discarded" if result["doubts"] else "runs"].append(result)
                save(kept, state)
        if names := missing(seed, calm):
            raise SystemExit(f"No hubo una corrida que valga de {', '.join(names)}: mirá {folder}.")
    save(results, state)


def practice_seed(text: str) -> int:
    if int(text) in RESERVED:
        raise SystemExit(f"La semilla {text} es del final: practicar con ella sería ver el examen.")
    return int(text)


# --- Mostrarlo --------------------------------------------------------------------------------


def total(value: list | int) -> int:
    return value if isinstance(value, int) else len(value)


def lasted(seconds: float) -> str:
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} min {rest} s" if minutes else f"{rest} s"


def table(runs: list[dict], calm: bool = False) -> str:
    """La tabla del README: suma las rondas con fallas o, con `calm`, la que no tiene."""
    rows = [["Connector", "Orders", *COLUMNS.values(), "Back in agreement after"]]
    rows.append(["---", *["---:"] * (len(rows[0]) - 1)])
    for name, connector in CONNECTORS.items():
        mine = [
            run for run in runs if (run["connector"], run["calm"]) == (name, calm) and run["count"]
        ]
        if not mine:
            continue
        counts = [str(sum(total(run["count"][column]) for run in mine)) for column in COLUMNS]
        times = [run["caught_up"] for run in mine]
        never = times.count(None)
        # La peor de las rondas: el promedio escondería la que nunca cerró.
        caught_up = f"never in {never} of {len(mine)}" if never else lasted(max(times))
        orders = str(sum(run["orders"] for run in mine))
        rows.append([connector.title, orders, *counts, caught_up])
    return "\n".join(f"| {' | '.join(row)} |" for row in rows)


def told(discarded: list[dict]) -> str:
    """Las corridas que no valieron, con el porqué: si alguien falla por su culpa, acá se ve."""
    if not discarded:
        return "No se descartó ninguna corrida."
    return "\n".join(
        f"Descartada: {run['connector']}, semilla {run['seed']}{', sin fallas' * run['calm']}: "
        f"{'; '.join(run['doubts'])}"
        for run in discarded
    )


def explain(run: dict) -> str:
    """Por qué quedó mal cada cosa, para poder revisarlo."""
    lines = [f"{run['connector']}, semilla {run['seed']}:"]
    lines += [f"  NO VALE: {doubt}" for doubt in run["doubts"]]
    if not run["count"]:
        return "\n".join(lines)
    for wrong in run["wrong"]:
        moments = {"compra": "bought", "cancela": "cancelled", "despacha": "shipped"}
        when = ", ".join(
            f"{k} {wrong[v]:.0f} s" for k, v in moments.items() if wrong[v] is not None
        )
        broken = f"roto: {', '.join(wrong['during'])}" if wrong["during"] else "nada roto"
        wire = [f"{WIRE[event['what']]} a los {event['at']:.0f} s" for event in wrong["wire"]]
        lines.append(f"  {wrong['order']} {wrong['problem']}: {'; '.join([when, broken, *wire])}")
    lines += [f"  stock {code}: {numbers}" for code, numbers in run["stock"].items()]
    lines += [f"  sin hacer: {what}" for what in run["not_done"]]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="La prueba de fallas de los conectores.")
    commands = parser.add_subparsers(dest="command", required=True)
    practice = commands.add_parser("practice", help="un día, para mirar")
    practice.add_argument("--seed", type=practice_seed, default=1)
    practice.add_argument("--calm", action="store_true", help="sin que falle nada")
    practice.add_argument("--short", action="store_true", help="unas pocas compras, para probar")
    practice.add_argument("--only", nargs="+", choices=CONNECTORS, default=list(CONNECTORS))
    practice.add_argument(
        "--whole-job",
        action="store_true",
        help="el de los reintentos repite el trabajo entero, y no solo el paso que falló",
    )
    practice.add_argument("--keep", action="store_true", help="dejar los circuitos para mirarlos")
    commands.add_parser("final", help="el que vale: se rinde una sola vez")
    commands.add_parser("table", help="la tabla del final")
    single = commands.add_parser("one")  # lo usa este mismo programa
    single.add_argument("name", choices=CONNECTORS)
    single.add_argument("file", type=Path)
    single.add_argument("--keep", action="store_true")
    asked_for = parser.parse_args()

    if asked_for.command == "one":
        one(asked_for.name, asked_for.file, asked_for.keep)
        return
    if asked_for.command == "practice":
        start.check_keys()
        kind = (
            "-calm" * asked_for.calm + "-short" * asked_for.short + "-whole" * asked_for.whole_job
        )
        found = play_round(
            RUNS / f"practice-{asked_for.seed}{kind}",
            asked_for.seed,
            asked_for.calm,
            asked_for.only,
            asked_for.short,
            asked_for.whole_job,
            asked_for.keep,
        )
        print(
            "\n".join(map(explain, found.values())),
            table(list(found.values()), asked_for.calm),
            sep="\n\n",
        )
        return
    if asked_for.command == "final":
        start.check_keys()
        final(RESULTS, RUNS, play_round, git)
    if not RESULTS.exists():
        raise SystemExit("Todavía no hay un final: python run_exam.py final")
    saved = json.loads(RESULTS.read_text("utf-8"))
    runs = saved["runs"]
    print(table(runs), table(runs, calm=True), told(saved["discarded"]), sep="\n\n")


if __name__ == "__main__":
    main()
