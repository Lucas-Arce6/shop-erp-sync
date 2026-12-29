"""El programa del examen: qué deja correr, qué guarda y qué muestra."""

import json
import re
import subprocess
import sys
from dataclasses import fields
from pathlib import Path

import pytest

import run_exam
from exam.count import Count
from exam.play import CONNECTORS

HERE = Path(__file__).parent.parent


def result(connector: str = "direct", seed: int = 101, calm: bool = False, **more) -> dict:
    empty = {"lost": [], "repeated": [], "wrong_total": [], "wrong_state": [], "stock": []}
    base = {"connector": connector, "seed": seed, "calm": calm, "doubts": [], "caught_up": 12.0}
    counted = empty | {"oversold": 0} | more.pop("count", {})
    return base | {"orders": 200, "count": counted} | more


class Lab:
    """Un examen de mentira: se acuerda de qué se corrió."""

    def __init__(self, folder: Path):
        self.folder, self.dirty, self.version = folder, "", "abc1234"
        self.played: list[tuple[int, bool, tuple[str, ...]]] = []
        self.bad: list[str] = []  # los conectores cuya próxima corrida no vale
        self.cut_after: int | None = None
        self.after_first: dict[str, str] = {}  # lo que alguien toca durante la primera ronda

    def git(self, *args: str) -> str:
        """La versión es la de esta carpeta (`HEAD:./`). La del repo entero (`HEAD`) cambia por cualquier cosa."""
        if args[0] == "status":
            return self.dirty
        return {"HEAD": "otro número\n", "HEAD:./": self.version + "\n"}[args[-1]]

    def play(self, folder: Path, seed: int, calm: bool, names: list[str]) -> dict[str, dict]:
        if len(self.played) == self.cut_after:
            raise KeyboardInterrupt
        self.played.append((seed, calm, tuple(names)))
        vars(self).update(self.after_first)
        found = {}
        for name in names:
            reasons = ["se trabó"] if name in self.bad else []
            if reasons:
                self.bad.remove(name)
            found[name] = result(name, seed, calm, doubts=reasons)
        return found

    def final(self) -> None:
        run_exam.final(self.folder / "final.json", self.folder / "runs", self.play, self.git)

    def saved(self) -> dict:
        return json.loads((self.folder / "final.json").read_text("utf-8"))


@pytest.fixture
def lab(tmp_path) -> Lab:
    return Lab(tmp_path)


ALL = tuple(CONNECTORS)
WHOLE = [(101, True, ALL), (101, False, ALL), (102, False, ALL), (103, False, ALL)]


def test_the_final_has_a_calm_round_and_three_with_faults(lab):
    lab.final()
    assert lab.played == WHOLE
    saved = lab.saved()
    assert saved["version"] == "abc1234"
    assert len(saved["runs"]) == 12
    assert saved["discarded"] == []


def test_the_final_is_taken_once(lab):
    lab.final()
    before = (lab.folder / "final.json").read_text("utf-8")
    with pytest.raises(SystemExit, match="ya se rindió"):
        lab.final()
    assert (lab.folder / "final.json").read_text("utf-8") == before
    assert len(lab.played) == 4


def test_the_final_needs_everything_saved_in_git(lab):
    """Así queda dicho con qué versión se corrió, y nadie ajusta algo después de ver el resultado."""
    lab.dirty = " M exam/count.py\n"
    with pytest.raises(SystemExit, match="sin guardar en git"):
        lab.final()
    assert lab.played == []


@pytest.mark.parametrize("change", ["dirty", "version"])
def test_touching_something_halfway_stops_the_final(lab, change):
    """Los programas se leen de la carpeta cada vez que arrancan: un cambio en el medio entraría en el examen."""
    lab.after_first = {change: " M exam/count.py\n" if change == "dirty" else "otra"}
    with pytest.raises(SystemExit, match="git"):
        lab.final()
    assert lab.played == WHOLE[:1]
    assert not (lab.folder / "final.json").exists()


def test_a_final_that_was_cut_goes_on(lab):
    lab.cut_after = 2
    with pytest.raises(KeyboardInterrupt):
        lab.final()
    assert not (lab.folder / "final.json").exists()
    lab.cut_after = None
    lab.final()
    assert lab.played == WHOLE
    assert len(lab.saved()["runs"]) == 12


def test_changing_something_does_not_give_another_chance(lab):
    """Ver una parte, tocar el código y empezar de nuevo con los mismos días sería elegir el resultado."""
    lab.cut_after = 2
    with pytest.raises(KeyboardInterrupt):
        lab.final()
    lab.cut_after, lab.version = None, "def5678"
    with pytest.raises(SystemExit, match="abc1234"):
        lab.final()
    assert lab.played == WHOLE[:2]


def test_what_is_not_valid_is_repeated_and_told(lab):
    lab.bad = ["hub"]
    lab.final()
    assert lab.played == [WHOLE[0], (101, True, ("hub",)), *WHOLE[1:]]
    saved = lab.saved()
    assert len(saved["runs"]) == 12
    [discarded] = saved["discarded"]
    assert (discarded["connector"], discarded["doubts"]) == ("hub", ["se trabó"])


def test_what_never_is_valid_stops_the_final(lab):
    lab.bad = ["hub"] * 10
    with pytest.raises(SystemExit, match="hub"):
        lab.final()
    assert not (lab.folder / "final.json").exists()


def test_one_that_breaks_does_not_take_the_others_with_it(tmp_path):
    """Volver a correr también a los que terminaron sería tirar sus dados dos veces."""
    write = "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[2])"
    children = {}
    for name, code in (
        ("direct", write),
        ("retries", "raise SystemExit('se rompió')"),
        ("hub", ""),
    ):
        file, good = tmp_path / f"{name}.json", json.dumps(result(name))
        code = code or "import time; time.sleep(60)"
        with file.with_suffix(".txt").open("w") as said:
            children[name] = subprocess.Popen(
                [sys.executable, "-X", "utf8", "-c", code, str(file), good], stderr=said
            )
    found = run_exam.collect(tmp_path, children, 101, False, patience=3)
    assert found["direct"] == result("direct")
    assert "se rompió" in found["retries"]["doubts"][0]
    assert "no terminó" in found["hub"]["doubts"][0]
    assert (found["hub"]["connector"], found["hub"]["seed"]) == ("hub", 101)
    assert children["hub"].poll() is not None
    assert "no terminó" in run_exam.explain(found["hub"])
    assert run_exam.table([found["hub"]]).count("\n") == 1  # solo el encabezado


def test_what_was_discarded_is_told():
    """Un conector que falla por su culpa también se descarta: tiene que saberse cuántas veces pasó."""
    assert run_exam.told([]) == "No se descartó ninguna corrida."
    told = run_exam.told([result("hub", 102, doubts=["no contestó"])])
    assert all(word in told for word in ("hub", "102", "no contestó"))


@pytest.mark.parametrize("seed", [101, 102, 103, 201, 202, 203])
def test_practice_refuses_the_final_seeds(seed):
    """Practicar con el día del final sería ver el examen antes."""
    with pytest.raises(SystemExit, match="final"):
        run_exam.practice_seed(str(seed))
    assert run_exam.practice_seed("1") == 1


# --- La tabla


def test_every_failure_has_a_column():
    assert {field.name for field in fields(Count)} == set(run_exam.COLUMNS)


def test_the_table_adds_the_rounds_with_faults():
    runs = [
        result("direct", 101, calm=True),
        result("direct", 101, count={"lost": [1, 2], "oversold": 3}, caught_up=None),
        result("direct", 102, count={"lost": [5]}, caught_up=40),
        result("hub", 101, calm=True),
        result("hub", 101, caught_up=70.4),
        result("hub", 102, caught_up=151),
    ]
    _, _, direct, hub = run_exam.table(runs).splitlines()
    assert [cell.strip() for cell in direct.strip("|").split("|")] == [
        CONNECTORS["direct"].title, "400", "3", "0", "0", "0", "0", "3", "never in 1 of 2",
    ]  # fmt: skip
    assert hub.strip("| ").endswith("2 min 31 s")


def test_the_calm_table_is_apart():
    runs = [result("direct", 101, calm=True, count={"oversold": 2}), result("direct", 101)]
    assert "| 2 |" in run_exam.table(runs, calm=True)
    assert "| 2 |" not in run_exam.table(runs)


# --- El circuito


def test_the_exam_listens_only_on_this_computer():
    compose = (HERE / "exam" / "compose.yaml").read_text("utf-8")
    ports = re.findall(r"ports: (.+)", compose)
    assert ports == ['["127.0.0.1:${HUB_PORT:-8090}:8090"]']
    assert "network_mode" not in compose


def test_the_simple_ones_get_what_the_hub_gets_and_no_more():
    compose = (HERE / "exam" / "compose.yaml").read_text("utf-8")

    def keys_of(service: str) -> set[str]:
        block = re.search(rf"^  {service}:.*?(?=^  \S|\Z)", compose, re.MULTILINE | re.DOTALL)[0]
        return set(re.findall(r"\$\{(\w+(?:PASSWORD|KEY|SECRET))\}", block))

    assert keys_of("wire") == set()
    assert keys_of("simple") == {"SHOP_API_KEY", "SHOP_API_SECRET", "SHOP_HOOK_SECRET"}
    assert keys_of("receiver") == {"HUB_DB_PASSWORD", "SHOP_HOOK_SECRET"}
    assert keys_of("carrier") == {"HUB_DB_PASSWORD", "SHOP_API_KEY", "SHOP_API_SECRET"}
