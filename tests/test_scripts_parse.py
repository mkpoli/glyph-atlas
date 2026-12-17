"""Every script compiles: CI imports only some of them, so a syntax error in the rest would go unseen."""
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.mark.parametrize("path", sorted(SCRIPTS.rglob("*.py")), ids=lambda p: p.relative_to(SCRIPTS).as_posix())
def test_script_compiles(path):
    compile(path.read_bytes(), str(path), "exec", dont_inherit=True)
