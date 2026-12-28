"""Prende la tienda y el depósito, y la primera vez los arma: instala, configura y carga los productos.

    python make_keys.py     (una sola vez)
    python start.py

La primera vez tarda unos minutos. Después, segundos. Si se corta en el medio, se corre de nuevo: cada
paso se fija antes qué ya está hecho. Hace falta Docker.
"""

import json
import os
import re
import subprocess
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

HERE = Path(__file__).parent
PROJECT = "shop-erp-sync"
MODULES = ("sale_management", "stock", "shop_link")
RENEW_DAYS = 10  # una clave de Odoo dura 90 días: con menos que esto, se saca otra
KEY_MARK = "HUB_KEY "  # el renglón con que setup.py entrega la clave. Nunca se muestra
PORT_TAKEN = re.compile(
    r"already allocated|ports are not available|address already in use", re.IGNORECASE
)
DOCKER_OFF = re.compile(
    r"cannot connect to the docker|failed to connect to the docker|error during connect",
    re.IGNORECASE,
)

Run = Callable[..., str]


START_OVER = (
    "\nSe puede correr de nuevo: sigue desde donde quedó. Si falla siempre en el mismo paso, se empieza de"
    " cero con\n`docker compose down -v` en la carpeta de este programa. Eso borra las dos bases, con sus"
    " pedidos."
)


class StartProblem(Exception):
    """Algo que hay que arreglar para poder seguir, dicho para que se entienda."""


# --- Docker -----------------------------------------------------------------------------------


def docker_compose(*args: str) -> str:
    """Corre `docker compose ...` y devuelve lo que imprimió. Si falla, explica por qué."""
    try:
        done = subprocess.run(
            ["docker", "compose", *args],
            cwd=HERE,
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        raise StartProblem("No encuentro Docker: hay que instalar Docker Desktop.") from None
    if done.returncode == 0:
        return done.stdout
    raise StartProblem(explain((done.stdout or "") + (done.stderr or "")))


def read_keys(path: Path) -> dict[str, str]:
    """Las claves de un archivo `.env`, sin los comentarios ni las que están vacías."""
    lines = path.read_text("utf-8").splitlines() if path.exists() else []
    pairs = (line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    return {name.strip(): value.strip() for name, value in pairs if value.strip()}


def explain(output: str) -> str:
    if DOCKER_OFF.search(output):
        return "Docker no está prendido: abrí Docker Desktop y probá de nuevo."
    if PORT_TAKEN.search(output) and (port := re.search(r"127\.0\.0\.1:([1-9]\d+)", output)):
        warehouse = port[1] == os.environ.get("WAREHOUSE_PORT", "8069")
        name = "WAREHOUSE_PORT" if warehouse else "SHOP_PORT"
        return f"El puerto {port[1]} ya lo usa otro programa. Cerralo, o elegí otro con {name}."
    for secret in read_keys(HERE / ".env").values():  # un programa puede repetir la que recibió
        output = output.replace(secret, "***")
    lines = [line for line in output.splitlines() if line.strip() and KEY_MARK not in line]
    return "Falló un paso. Lo último que dijo:\n  " + "\n  ".join(lines[-12:]) + START_OVER


# --- El depósito (Odoo) -----------------------------------------------------------------------


def installed(run: Run) -> set[str]:
    """Qué módulos ya están. Se le pregunta a la base, que anda aunque Odoo esté apagado."""

    def query(sql: str) -> list[str]:
        psql = ("exec", "-T", "db", "psql", "-U", "postgres", "-d", "odoo", "-tAc")
        return run(*psql, sql).split()

    if query("SELECT to_regclass('ir_module_module') IS NOT NULL") != ["t"]:
        return set()
    return set(query("SELECT name FROM ir_module_module WHERE state = 'installed'"))


def odoo(run: Run, *args: str) -> str:
    """Un Odoo aparte, que hace una sola cosa y se va."""
    return run("run", "--rm", "-T", "warehouse", *args)


def install(run: Run, *modules: str) -> None:
    options = ("-d", "odoo", "--stop-after-init", "--no-http")
    odoo(run, "odoo", "-i", ",".join(modules), *options)


def odoo_script(run: Run, name: str) -> str:
    """Corre un archivo de `circuit/odoo/` adentro de Odoo."""
    shell = "odoo shell -d odoo --no-http --log-level=warn"
    return odoo(run, "sh", "-c", f"{shell} < /circuit/odoo/{name}")


def prepare_warehouse(run: Run, keys: Path, today: date) -> None:
    run("up", "-d", "--wait", "db")
    ready = installed(run)
    if not {"base", *MODULES} <= ready:
        keys.unlink(missing_ok=True)  # si quedó una clave, es de otra base: ya no abre nada
        run("stop", "warehouse")
        if "base" not in ready:
            print("Depósito: instalando Odoo (medio minuto)...")
            install(run, "base")
        print("Depósito: instalando ventas y stock (un minuto)...")
        odoo_script(run, "company.py")  # antes: el IVA que instala ventas depende del país
        install(run, *MODULES)
    if days_left(keys, today) < RENEW_DAYS:
        print("Depósito: productos, clientes y la clave del hub...")
        save_key(keys, odoo_script(run, "setup.py"))
    run("up", "-d", "--wait", "warehouse")


def days_left(keys: Path, today: date) -> int:
    if not keys.exists():
        return 0
    return (date.fromisoformat(json.loads(keys.read_text("utf-8"))["expires"]) - today).days


def save_key(keys: Path, output: str) -> None:
    found = [line for line in output.splitlines() if line.startswith(KEY_MARK)]
    if not found:
        raise StartProblem("Odoo no entregó la clave del hub.")
    keys.parent.mkdir(parents=True, exist_ok=True)
    fresh = keys.with_suffix(".new")  # entera o nada: un corte no deja media clave
    fresh.write_text(found[-1].removeprefix(KEY_MARK), "utf-8")
    fresh.replace(keys)


def keys_path() -> Path:
    """Dónde se guarda la clave de Odoo. Un circuito aparte tiene la suya."""
    project = os.environ.get("COMPOSE_PROJECT_NAME", PROJECT)
    return HERE / "keys" / ("" if project == PROJECT else project) / "odoo.json"


def warehouse_key(keys: Path) -> str:
    if not keys.exists():
        raise StartProblem("El depósito todavía no está armado: corré antes start.py.")
    return json.loads(keys.read_text("utf-8"))["key"]


# --- La tienda (WooCommerce) ------------------------------------------------------------------


def in_shop(command: str) -> tuple[str, ...]:
    return ("exec", "-T", "-u", "www-data", "shop", "sh", "-c", command)


def prepare_shop(run: Run) -> None:
    print("Tienda: prendiendo WordPress...")
    run("up", "-d", "--build", "--wait", "shop")
    # Con la memoria que trae de fábrica, WooCommerce no entra.
    wp = "php -d memory_limit=512M /usr/local/bin/wp"
    # Con preguntarle si está instalado no alcanza: dice que sí antes de crear a quien lo administra.
    if "administrator" not in run(*in_shop(f"{wp} user get admin --field=roles || true")):
        run(*in_shop("php /circuit/shop/install.php"))
    print("Tienda: productos y configuración...")
    run(*in_shop(f"{wp} plugin activate woocommerce"))
    run(*in_shop(f"{wp} eval-file /circuit/shop/setup.php"))


# --- Los dos a la vez -------------------------------------------------------------------------


def main() -> None:
    if not (HERE / ".env").exists():
        raise SystemExit("Faltan las claves: corré antes make_keys.py, que está al lado de este.")
    began = time.monotonic()
    with ThreadPoolExecutor() as pool:
        jobs = [
            pool.submit(prepare_warehouse, docker_compose, keys_path(), date.today()),
            pool.submit(prepare_shop, docker_compose),
        ]
        problems = [job.exception() for job in jobs]
    for problem in problems:
        if problem and not isinstance(problem, StartProblem):
            raise problem
    if any(problems):
        raise SystemExit("\n".join(dict.fromkeys(str(problem) for problem in problems if problem)))
    shop, warehouse = (
        os.environ.get(*x) for x in (("SHOP_PORT", "8080"), ("WAREHOUSE_PORT", "8069"))
    )
    print(
        f"\nListo en {time.monotonic() - began:.0f} s.\n"
        f"  La tienda:   http://localhost:{shop}\n"
        f"  El depósito: http://localhost:{warehouse}\n"
        "Para administrarlos, el usuario es admin y las claves están en .env: SHOP_ADMIN_PASSWORD\n"
        "(en /wp-admin) y WAREHOUSE_ADMIN_PASSWORD."
    )


if __name__ == "__main__":
    main()
