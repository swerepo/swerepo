"""No message promises a version that has already come (review P11-D09): a "comes in v0.4" left in 0.4 is a promise
broken. Read from every string SWERepo can print or write (its code's strings other than docstrings, and its
templates), against the running version."""

import ast
import re
from pathlib import Path

from packaging.version import Version

import swerepo

PACKAGE = Path(swerepo.__file__).parent
PROMISE = re.compile(
    r"\b(?:comes?|coming|arrives?|until|from|planned for|waits? for)\s+(?:in\s+)?v(\d+)\.(\d+)\b", re.IGNORECASE
)


def _strings(path: Path) -> list[str]:
    """A module's string constants, docstrings left out: they explain history, they don't promise."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                  if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                  and node.body and isinstance(node.body[0], ast.Expr)
                  and isinstance(node.body[0].value, ast.Constant)}  # fmt: skip
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and id(node) not in docstrings]  # fmt: skip


def _promises() -> list[tuple[str, tuple[int, int], str]]:
    found = []
    for path in sorted(PACKAGE.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        if path.suffix == ".py" and "templates" not in path.parts:
            texts = _strings(path)
        elif "templates" in path.parts and path.name != "README.md":
            texts = [path.read_text(encoding="utf-8")]
        else:
            continue
        for text in texts:
            for match in PROMISE.finditer(text):
                found.append((path.relative_to(PACKAGE).as_posix(), (int(match[1]), int(match[2])), match[0]))
    return found


def test_no_message_promises_a_version_that_has_come():
    running = Version(swerepo.__version__).release[:2]
    broken = [(where, said) for where, version, said in _promises() if version <= running]
    assert broken == []


def test_the_promises_are_found():
    said = [text for _, _, text in _promises()]
    assert "comes in v0.7" in said  # TypeScript's, in init's plan
    assert PROMISE.search("a listed project gets no gradual move to ruff until v0.4")
