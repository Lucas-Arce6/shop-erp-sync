"""Inventa las claves del circuito y las guarda en `.env`, al lado de este archivo.

    python make_keys.py

Son contraseñas al azar que solo sirven en esta compu: no hay que registrarse en ningún lado. El
archivo queda fuera de git. Si ya existe, le agrega solo las que falten: los sistemas ya armados usan las
otras.
"""

import secrets
import string
from pathlib import Path

HERE = Path(__file__).parent
EXAMPLE, KEYS = HERE / ".env.example", HERE / ".env"
LETTERS = string.ascii_letters + string.digits  # sin signos: van adentro de direcciones y archivos


def random_key(length: int = 32) -> str:
    """Una clave al azar. La tienda guarda hasta 43 letras de un secreto: 32 entran seguro."""
    return "".join(secrets.choice(LETTERS) for _ in range(length))


def fill(example: str) -> str:
    """El ejemplo con una clave distinta en cada renglón que termina en `=`."""
    lines = example.splitlines()
    return "\n".join(line + random_key() if line.endswith("=") else line for line in lines) + "\n"


def missing(example: str, made: str) -> list[str]:
    """Los renglones del ejemplo que el archivo todavía no tiene."""
    have = {line.split("=", 1)[0] for line in made.splitlines()}
    return [line for line in example.splitlines() if line.endswith("=") and line[:-1] not in have]


def main() -> None:
    example = EXAMPLE.read_text("utf-8")
    made = KEYS.read_text("utf-8") if KEYS.exists() else example
    full = fill("\n".join([*made.splitlines(), *missing(example, made)]))
    if KEYS.exists() and full.splitlines() == made.splitlines():
        print(f"Las claves ya están en {KEYS}: no toco nada.")
        return
    new = KEYS.with_name(KEYS.name + ".new")  # si se corta, el archivo de antes queda entero
    new.write_text(full, "utf-8", newline="\n")
    new.replace(KEYS)
    print(f"Guardé las claves en {KEYS}. Lo que sigue: python start.py")


if __name__ == "__main__":
    main()
