"""Takes parts of main.py for the offline checks: the whole file cannot be imported without .env."""
from __future__ import annotations

import ast
import logging
from pathlib import Path
from typing import Any

MAIN_PY = Path(__file__).resolve().parent.parent / "main.py"


def _defines(node: ast.stmt) -> list[str]:
    """Names that a top-level statement gives to main.py."""
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return [(alias.asname or alias.name).split(".")[0] for alias in node.names]
    targets = getattr(node, "targets", None) or [getattr(node, "target", None)]
    return [getattr(node, "name", ""), *(t.id for t in targets if isinstance(t, ast.Name))]


def load(*wanted: str, **given: Any) -> dict[str, Any]:
    """Run the wanted definitions with everything they use; given stands in for settings and the network."""
    body = ast.parse(MAIN_PY.read_text(encoding="utf-8")).body
    nodes = {name: node for node in body for name in _defines(node)}
    log = logging.getLogger("test")
    log.disabled = True
    given = {"logger": log, **given}
    needed: list[ast.stmt] = []
    names = list(wanted)
    while names:
        name = names.pop()
        if name in given or name not in nodes or nodes[name] in needed:
            continue
        needed.append(nodes[name])
        names += [n.id for n in ast.walk(nodes[name]) if isinstance(n, ast.Name)]
    ns = dict(given)
    exec(compile(ast.Module(sorted(needed, key=body.index), []), str(MAIN_PY), "exec"), ns)
    return ns | given
