"""Armar los dos sistemas: en orden, sin repetir lo hecho, y sin mostrar nunca una clave."""

import importlib.util
import json
import re
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

import start
from start import (
    StartProblem,
    docker_compose,
    main,
    prepare_shop,
    prepare_warehouse,
    warehouse_key,
)

HERE = Path(__file__).parent.parent
TODAY = date(2026, 12, 28)
SECRET = "n0-me-muestres"


class FakeDocker:
    """Docker de mentira: se acuerda de qué se instaló y sabe cortarse después de cada comando."""

    def __init__(self):
        self.modules: set[str] = set()
        self.done: list[str] = []  # lo que se hizo, en criollo
        self.up: set[str] = set()
        self.wordpress = False
        self.half_a_wordpress = False  # con sus tablas, pero sin quien la administre
        self.commands = 0
        self.cut_after: int | None = None
        self.keys_made = 0

    def __call__(self, *args: str) -> str:
        answer = self._run(args)
        self.commands += 1
        if self.commands == self.cut_after:
            raise StartProblem("se cortó la luz")
        return answer

    def _run(self, args: tuple[str, ...]) -> str:
        line = " ".join(args)
        if args[0] == "up":
            self.up.add(args[-1])
            return ""
        if args[0] == "stop":
            self.up.discard(args[-1])
            return ""
        if "psql" in args:
            assert "db" in self.up
            if "to_regclass" in line:
                return "t\n" if self.modules else "f\n"
            return "\n".join(sorted(self.modules)) + "\n"
        if "warehouse" in args:
            assert "db" in self.up
            return self._odoo(args, line)
        assert "shop" in args and "shop" in self.up, line
        return self._wordpress(line)

    def _odoo(self, args: tuple[str, ...], line: str) -> str:
        if "-i" in args:
            assert "warehouse" not in self.up, "se instala con Odoo apagado"
            names = args[args.index("-i") + 1].split(",")
            assert names == ["base"] or "base" in self.modules
            assert names == ["base"] or "company" in self.done, "primero el país, después ventas"
            self.modules |= set(names)
            self.done.append("install " + ",".join(names))
            return "muchos renglones de Odoo"
        if "company.py" in line:
            assert "base" in self.modules
            self.done.append("company")
            return ""
        assert "setup.py" in line and "shop_link" in self.modules, line
        self.done.append("warehouse data")
        self.keys_made += 1
        until = TODAY + timedelta(days=90)
        key = {"key": f"{SECRET}-{self.keys_made}", "expires": until.isoformat()}
        return f"algo\nHUB_KEY {json.dumps(key)}\nmás"

    def _wordpress(self, line: str) -> str:
        if "is-installed" in line:
            return "yes\n" if self.wordpress or self.half_a_wordpress else ""
        if "user get admin" in line:
            return "administrator\n" if self.wordpress else ""
        if "install.php" in line:
            assert not self.wordpress
            self.wordpress = True
            self.done.append("wordpress")
        elif "plugin activate" in line:
            assert self.wordpress
            self.done.append("woocommerce")
        else:
            assert "setup.php" in line and "woocommerce" in self.done, line
            self.done.append("shop data")
        return ""


@pytest.fixture
def keys(tmp_path) -> Path:
    return tmp_path / "keys" / "odoo.json"


def save(keys: Path, days: int) -> None:
    keys.parent.mkdir(exist_ok=True)
    until = (TODAY + timedelta(days=days)).isoformat()
    keys.write_text(json.dumps({"key": SECRET, "expires": until}), "utf-8")


# --- El orden, y qué se saltea


def test_first_start_does_everything_in_order(keys):
    docker = FakeDocker()
    prepare_warehouse(docker, keys, TODAY)
    assert docker.done == [
        "install base",
        "company",
        "install sale_management,stock,shop_link",
        "warehouse data",
    ]
    assert "warehouse" in docker.up
    assert warehouse_key(keys) == f"{SECRET}-1"
    docker.done.clear()
    prepare_shop(docker)
    assert docker.done == ["wordpress", "woocommerce", "shop data"]


def test_second_start_installs_nothing(keys):
    docker = FakeDocker()
    prepare_warehouse(docker, keys, TODAY)
    prepare_shop(docker)
    docker.done.clear()
    prepare_warehouse(docker, keys, TODAY)
    assert docker.done == []
    prepare_shop(docker)
    assert "wordpress" not in docker.done
    assert docker.up == {"db", "warehouse", "shop"}


def test_start_after_a_cut_only_does_what_is_missing(tmp_path):
    whole = FakeDocker()
    prepare_warehouse(whole, tmp_path / "whole.json", TODAY)
    prepare_shop(whole)
    assert whole.commands > 8
    for step in range(1, whole.commands + 1):
        docker, keys = FakeDocker(), tmp_path / f"{step}.json"
        docker.cut_after = step
        with pytest.raises(StartProblem):
            prepare_warehouse(docker, keys, TODAY)
            prepare_shop(docker)
        prepare_warehouse(docker, keys, TODAY)
        prepare_shop(docker)
        assert docker.modules == whole.modules and docker.up == whole.up, step
        for once in ("install base", "install sale_management,stock,shop_link", "wordpress"):
            assert docker.done.count(once) == 1, (step, once)
        assert warehouse_key(keys) == f"{SECRET}-{docker.keys_made}", step


def test_a_wordpress_cut_halfway_is_installed_again():
    """WordPress dice que está instalado antes de crear a su administrador."""
    docker = FakeDocker()
    docker.half_a_wordpress = True
    prepare_shop(docker)
    assert docker.done[0] == "wordpress"


def test_a_key_from_a_deleted_warehouse_is_not_trusted(keys):
    """Borraron la base pero quedó el archivo con la clave: hay que cargar todo y sacar otra."""
    save(keys, days=80)
    docker = FakeDocker()
    prepare_warehouse(docker, keys, TODAY)
    assert "warehouse data" in docker.done
    assert warehouse_key(keys) == f"{SECRET}-1"


@pytest.mark.parametrize(("days", "renewed"), [(9, True), (11, False), (-3, True)])
def test_key_about_to_expire_is_renewed(keys, days, renewed):
    docker = FakeDocker()
    prepare_warehouse(docker, keys, TODAY)
    docker.done.clear()
    save(keys, days)
    prepare_warehouse(docker, keys, TODAY)
    assert docker.done == (["warehouse data"] if renewed else [])
    assert warehouse_key(keys) == (f"{SECRET}-2" if renewed else SECRET)


def test_asking_for_the_key_too_early_says_what_to_do(keys):
    with pytest.raises(StartProblem, match=r"start\.py"):
        warehouse_key(keys)


# --- Lo que se ve


def docker_says(monkeypatch, output: str, code: int = 1) -> None:
    def answer(command, **_):
        return subprocess.CompletedProcess(command, code, output)

    monkeypatch.setattr(start.subprocess, "run", answer)


def test_key_is_never_shown(keys, capsys, monkeypatch):
    prepare_warehouse(FakeDocker(), keys, TODAY)
    # El comando falla después de haber impreso la clave.
    printed = f'HUB_KEY {{"key": "{SECRET}"}}\nTraceback\nValueError: no pude guardar'
    docker_says(monkeypatch, printed)
    with pytest.raises(StartProblem) as caught:
        docker_compose("run", "warehouse")
    assert "no pude guardar" in str(caught.value)
    shown = capsys.readouterr()
    assert SECRET not in f"{caught.value!r} {caught.value} {shown.out} {shown.err}"
    assert caught.value.__cause__ is None


def test_no_key_of_the_circuit_is_shown_when_something_fails(monkeypatch, tmp_path):
    """Un programa puede repetir en su error la clave que recibió."""
    (tmp_path / ".env").write_text("# nota\nA_PORT=\nSHOP_ADMIN_PASSWORD=abc123xyz\n", "utf-8")
    monkeypatch.setattr(start, "HERE", tmp_path)
    docker_says(monkeypatch, "Error: no pude instalar con --admin_password='abc123xyz'")
    with pytest.raises(StartProblem) as caught:
        docker_compose("exec", "shop")
    assert "no pude instalar" in str(caught.value)
    assert "abc123xyz" not in str(caught.value)


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        (
            "failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine",
            "Docker no está prendido",
        ),
        ("Cannot connect to the Docker daemon at unix:///var/run/docker.sock.", "Docker no está"),
        (
            "Bind for 127.0.0.1:8080 failed: port is already allocated",
            r"puerto 8080.*SHOP_PORT",
        ),
        (
            "ports are not available: exposing port TCP 127.0.0.1:8069 -> 127.0.0.1:0: listen tcp4 ...",
            r"puerto 8069.*WAREHOUSE_PORT",
        ),
        (
            "failed to bind host port 127.0.0.1:18080/tcp: address already in use",
            r"puerto 18080.*SHOP_PORT",
        ),
        ("algo que nunca vimos", "algo que nunca vimos"),
    ],
)
def test_clear_message_when_docker_fails(monkeypatch, output, expected):
    docker_says(monkeypatch, output)
    with pytest.raises(StartProblem, match=expected):
        docker_compose("up")


def test_a_step_that_fails_says_how_to_start_over(monkeypatch):
    """Una base cortada en su primer arranque no se recupera sola, y recién armada no hay qué perder."""
    docker_says(monkeypatch, 'FATAL: database "odoo" does not exist')
    with pytest.raises(StartProblem, match=r'(?s)"odoo" does not exist.*docker compose down -v'):
        docker_compose("up")


def test_clear_message_without_docker_or_keys(monkeypatch, tmp_path):
    def missing(*_, **__):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(start.subprocess, "run", missing)
    with pytest.raises(StartProblem, match="Docker"):
        docker_compose("up")
    monkeypatch.setattr(start, "HERE", tmp_path)  # una carpeta sin .env
    with pytest.raises(SystemExit) as caught:
        main()
    assert "make_keys.py" in str(caught.value)


# --- Cómo se arma el circuito


def names_in(example: str) -> set[str]:
    return set(re.findall(r"^(\w+)=", example, re.MULTILINE))


def test_circuit_listens_only_on_this_computer_with_fixed_versions():
    compose = (HERE / "compose.yaml").read_text("utf-8")
    ports = re.findall(r'ports: \["(.+?)"\]', compose)
    assert len(ports) == 2 and all(port.startswith("127.0.0.1:") for port in ports)
    assert "network_mode" not in compose
    images = re.findall(r"^\s+image: (\S+)", compose, re.MULTILINE)
    images.remove("shop-erp-sync-shop")  # la que se arma acá
    dockerfile = (HERE / "circuit" / "shop" / "Dockerfile").read_text("utf-8")
    images += re.findall(r"^FROM (\S+)", dockerfile, re.MULTILINE)
    assert len(images) == 5
    assert all(re.search(r":\D*\d+\.\d+", image) for image in images), images


def test_every_variable_is_in_the_example_or_has_a_value():
    names = names_in((HERE / ".env.example").read_text("utf-8"))
    compose = (HERE / "compose.yaml").read_text("utf-8")
    for name, rest in re.findall(r"\$\{(\w+)([^}]*)\}", compose):
        assert name in names or rest.startswith(":-"), name


def test_keys_are_random_all_different_and_fit(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("p08_make_keys", HERE / "make_keys.py")
    make_keys = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(make_keys)
    example = (HERE / ".env.example").read_text("utf-8")
    assert not re.findall(r"^\w+=\S+", example, re.MULTILINE)  # el ejemplo no trae ninguna
    monkeypatch.setattr(make_keys, "KEYS", tmp_path / "keys.env")
    make_keys.main()
    made = (tmp_path / "keys.env").read_text("utf-8")
    values = re.findall(r"^\w+=(.*)$", made, re.MULTILINE)
    assert len(values) == len(names_in(example)) == len(set(values))
    assert all(re.fullmatch(r"[A-Za-z0-9]{32}", value) for value in values)  # WooCommerce: hasta 43
    with pytest.raises(SystemExit):
        make_keys.main()  # si ya hay, no las pisa
    assert (tmp_path / "keys.env").read_text("utf-8") == made
    shown = capsys.readouterr().out
    assert shown and not any(value in shown for value in values)
