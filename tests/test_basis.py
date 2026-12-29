"""Every numeric constant has to say where it comes from, in docs/basis.md."""

import ast
import importlib
import pkgutil
from decimal import Decimal
from pathlib import Path

import strategy_engine

BASIS = (Path(__file__).parents[1] / "docs" / "basis.md").read_text()


def numbers(module):
    """Numeric constants a module defines itself, not ones it imports."""
    for node in ast.parse(Path(module.__file__).read_text()).body:
        if isinstance(node, ast.Assign):
            for name in (
                n.id for target in node.targets for n in ast.walk(target) if isinstance(n, ast.Name)
            ):
                if name.isupper() and isinstance(getattr(module, name), int | float | Decimal):
                    yield name


def test_every_number_has_a_basis():
    modules = [
        importlib.import_module(m.name)
        for m in pkgutil.walk_packages(strategy_engine.__path__, "strategy_engine.")
    ]
    names = [f"{m.__name__.rsplit('.', 1)[1]}.{n}" for m in modules for n in numbers(m)]
    assert len(names) > 20
    assert [n for n in names if f"`{n}`" not in BASIS] == []
