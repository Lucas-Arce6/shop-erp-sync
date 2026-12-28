"""Configuración de pytest para el Proyecto 8.

Que este archivo exista hace que pytest agregue esta carpeta al path: así los tests pueden hacer
`import hub`.
"""

import pytest


@pytest.fixture(autouse=True)
def run_in_a_scratch_folder(tmp_path, monkeypatch):
    """Cada test corre parado en su propia carpeta temporal: nunca pisa las claves de verdad."""
    monkeypatch.chdir(tmp_path)
