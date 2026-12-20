"""La versión del traductor y su entrada en CHANGELOG.md."""

import re
from pathlib import Path

import traductor

RAIZ = Path(__file__).resolve().parent.parent


def test_la_version_tiene_el_formato_x_y_z():
    assert re.fullmatch(r"\d+\.\d+\.\d+", traductor.__version__)


def test_el_changelog_tiene_la_version_actual():
    # Al subir la versión hay que contar qué cambió.
    changelog = (RAIZ / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## {traductor.__version__} " in changelog
