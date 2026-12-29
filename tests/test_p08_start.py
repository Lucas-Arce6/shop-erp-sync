"""Armar los dos sistemas: en orden, sin repetir lo hecho, y sin mostrar nunca una clave."""

import importlib.util
import json
import re
import subprocess
import threading
from datetime import date, timedelta
from pathlib import Path

import pytest

import start
from start import (
    StartProblem,
    build,
    docker_compose,
    keys_path,
    main,
    prepare_hub,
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
            names = [name for name in args[1:] if not name.startswith("-")]
            if "hub" in names:
                assert "shop data" in self.done and "warehouse" in self.up, "el hub va último"
            self.up |= set(names)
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
    key = {"key": SECRET, "expires": until, "setup": start.SETUP}
    keys.write_text(json.dumps(key), "utf-8")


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
    prepare_hub(docker)
    assert {"hub", "worker", "clock", "mail"} <= docker.up


def test_builds_both_systems_without_the_hub(keys, monkeypatch):
    """El examen arma la tienda y el depósito, y les pone otro conector."""
    monkeypatch.setattr(start, "keys_path", lambda: keys)
    docker = FakeDocker()
    docker_lock = threading.Lock()  # los dos se arman a la vez

    def run(*args: str) -> str:
        with docker_lock:
            return docker(*args)

    build(run)
    assert docker.up == {"db", "warehouse", "shop"}


def test_building_says_everything_that_went_wrong(keys, monkeypatch):
    monkeypatch.setattr(start, "keys_path", lambda: keys)

    def broken(*args: str) -> str:
        raise StartProblem(f"falló {args[-1]}")

    with pytest.raises(StartProblem, match=r"(?s)falló db.*falló shop"):
        build(broken)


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
    prepare_hub(whole)
    assert whole.commands > 8
    for step in range(1, whole.commands + 1):
        docker, keys = FakeDocker(), tmp_path / f"{step}.json"
        docker.cut_after = step
        with pytest.raises(StartProblem):
            prepare_warehouse(docker, keys, TODAY)
            prepare_shop(docker)
            prepare_hub(docker)
        prepare_warehouse(docker, keys, TODAY)
        prepare_shop(docker)
        prepare_hub(docker)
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


@pytest.mark.parametrize("setup", [{}, {"setup": start.SETUP - 1}])
def test_an_old_setup_runs_again(keys, setup):
    """Un depósito armado con una versión anterior: se completa lo que falta, sin instalar nada."""
    docker = FakeDocker()
    prepare_warehouse(docker, keys, TODAY)
    docker.done.clear()
    old = {"key": SECRET, "expires": (TODAY + timedelta(days=80)).isoformat()}
    keys.write_text(json.dumps(old | setup), "utf-8")
    prepare_warehouse(docker, keys, TODAY)
    assert docker.done == ["warehouse data"]
    prepare_warehouse(docker, keys, TODAY)
    assert docker.done == ["warehouse data"]  # y una sola vez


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
            "failed to bind host port 127.0.0.1:8080/tcp: address already in use",
            r"puerto 8080.*SHOP_PORT",
        ),
        (
            "Bind for 127.0.0.1:8090 failed: port is already allocated",
            r"puerto 8090.*HUB_PORT",
        ),
        (
            "Bind for 127.0.0.1:8025 failed: port is already allocated",
            r"puerto 8025.*MAIL_PORT",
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
    (tmp_path / ".env.example").write_text("DB_PASSWORD=\n", "utf-8")
    with pytest.raises(SystemExit) as caught:
        main()
    assert "make_keys.py" in str(caught.value)


def test_new_keys_missing_say_what_to_run(monkeypatch, tmp_path):
    """Un circuito de la etapa 1 no tiene el secreto de los avisos."""
    (tmp_path / ".env.example").write_text("OLD=\nNEW=\n", "utf-8")
    (tmp_path / ".env").write_text("OLD=abc\n", "utf-8")
    monkeypatch.setattr(start, "HERE", tmp_path)
    with pytest.raises(SystemExit, match=r"NEW.*make_keys\.py"):
        main()


def test_each_circuit_keeps_its_own_key(monkeypatch, tmp_path):
    """El hub ve la carpeta de su circuito y nada más. La clave que ya estaba se muda sola."""
    monkeypatch.setattr(start, "HERE", tmp_path)
    monkeypatch.delenv("COMPOSE_PROJECT_NAME", raising=False)
    old = tmp_path / "keys" / "odoo.json"
    old.parent.mkdir()
    old.write_text("la de antes", "utf-8")
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "otro")
    assert keys_path() == tmp_path / "keys" / "otro" / "odoo.json"
    assert old.exists()
    monkeypatch.delenv("COMPOSE_PROJECT_NAME")
    (tmp_path / "keys" / "shop-erp-sync").mkdir()  # Docker la crea si se prende sin `start.py`
    assert keys_path() == tmp_path / "keys" / "shop-erp-sync" / "odoo.json"
    assert keys_path().read_text("utf-8") == "la de antes"
    assert not old.exists()


# --- Cómo se arma el circuito


def names_in(example: str) -> set[str]:
    return set(re.findall(r"^(\w+)=", example, re.MULTILINE))


def test_circuit_listens_only_on_this_computer_with_fixed_versions():
    compose = (HERE / "compose.yaml").read_text("utf-8")
    ports = re.findall(r'ports: \["(.+?)"\]', compose)
    assert len(ports) == 4 and all(port.startswith("127.0.0.1:") for port in ports)
    assert "network_mode" not in compose
    images = re.findall(r"^\s+image: (\S+)", compose, re.MULTILINE)
    images = [image for image in images if not image.startswith("shop-erp-sync-")]  # las de acá
    for dockerfile in (HERE / "circuit" / "shop" / "Dockerfile", HERE / "Dockerfile"):
        images += re.findall(r"^FROM (\S+)", dockerfile.read_text("utf-8"), re.MULTILINE)
    assert len(images) == 8
    assert all(re.search(r":\D*\d+\.\d+", image) for image in images), images


def test_every_variable_is_in_the_example_or_has_a_value():
    names = names_in((HERE / ".env.example").read_text("utf-8"))
    names.add("COMPOSE_PROJECT_NAME")  # la pone Compose
    compose = (HERE / "compose.yaml").read_text("utf-8")
    for name, rest in re.findall(r"\$\{(\w+)([^}]*)\}", compose):
        assert name in names or rest.startswith(":-"), name


def test_each_program_gets_only_the_keys_it_uses():
    """El que atiende la puerta no puede entrar a la tienda ni al depósito."""
    compose = (HERE / "compose.yaml").read_text("utf-8")

    def keys_of(service: str) -> set[str]:
        block = re.search(rf"^  {service}:.*?(?=^  \S|\Z)", compose, re.MULTILINE | re.DOTALL)[0]
        return set(re.findall(r"\$\{(\w+(?:PASSWORD|KEY|SECRET))\}", block))

    assert keys_of("hub") == {"HUB_DB_PASSWORD", "SHOP_HOOK_SECRET"}
    assert keys_of("worker") == {"HUB_DB_PASSWORD", "SHOP_API_KEY", "SHOP_API_SECRET"}
    assert keys_of("mail") == set()


@pytest.fixture
def make_keys(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("p08_make_keys", HERE / "make_keys.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "KEYS", tmp_path / "keys.env")
    return module


def test_old_keys_stay_and_missing_ones_are_added(tmp_path, make_keys):
    """Los sistemas ya armados usan las claves viejas: cambiarlas los dejaría afuera."""
    file = tmp_path / "keys.env"
    file.write_text("# las mías\nDB_PASSWORD=vieja", "utf-8")  # sin fin de línea
    make_keys.main()
    after = start.read_keys(file)
    assert after["DB_PASSWORD"] == "vieja"
    assert set(after) == names_in((HERE / ".env.example").read_text("utf-8"))
    assert file.read_text("utf-8").startswith("# las mías\nDB_PASSWORD=vieja\n")


def test_a_copy_of_the_example_gets_its_keys(tmp_path, make_keys):
    """Copiar `.env.example` como `.env` es costumbre: las claves vacías se llenan."""
    example = (HERE / ".env.example").read_text("utf-8")
    file = tmp_path / "keys.env"
    file.write_text(example.replace("DB_PASSWORD=", "DB_PASSWORD=mía", 1), "utf-8")
    make_keys.main()
    after = start.read_keys(file)
    assert set(after) == names_in(example)
    assert "mía" in after.values()


def test_keys_are_random_all_different_and_fit(tmp_path, make_keys, capsys):
    example = (HERE / ".env.example").read_text("utf-8")
    assert not re.findall(r"^\w+=\S+", example, re.MULTILINE)  # el ejemplo no trae ninguna
    make_keys.main()
    made = (tmp_path / "keys.env").read_text("utf-8")
    values = re.findall(r"^\w+=(.*)$", made, re.MULTILINE)
    assert len(values) == len(names_in(example)) == len(set(values))
    assert all(re.fullmatch(r"[A-Za-z0-9]{32}", value) for value in values)  # WooCommerce: hasta 43
    make_keys.main()  # si ya están todas, no hace nada
    assert (tmp_path / "keys.env").read_text("utf-8") == made
    shown = capsys.readouterr().out
    assert shown and not any(value in shown for value in values)


@pytest.mark.parametrize("where", ["file", "environment"])
def test_an_unknown_language_is_told_before_starting(monkeypatch, tmp_path, where):
    """Si no, los mails dejarían de salir y nadie sabría por qué."""
    chosen = "HUB_LANG=fr\n"
    (tmp_path / ".env.example").write_text("A=\n", "utf-8")
    (tmp_path / ".env").write_text("A=1\n" + (chosen if where == "file" else ""), "utf-8")
    if where == "environment":
        monkeypatch.setenv("HUB_LANG", "fr")
    monkeypatch.setattr(start, "HERE", tmp_path)
    with pytest.raises(SystemExit, match="HUB_LANG tiene que ser es o en"):
        start.check_keys()
    (tmp_path / ".env").write_text("A=1\nHUB_LANG=en\n", "utf-8")
    monkeypatch.delenv("HUB_LANG", raising=False)
    start.check_keys()


def test_it_ends_with_the_link_to_the_page(monkeypatch, capsys):
    monkeypatch.setattr(start, "check_keys", lambda: None)
    monkeypatch.setattr(start, "docker_compose", lambda *args: "")
    monkeypatch.setattr(start, "build", lambda run: None)
    monkeypatch.setenv("HUB_PORT", "18090")
    start.main()
    assert "http://localhost:18090" in capsys.readouterr().out.splitlines()[-1]
