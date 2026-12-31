"""Rule (ADR-20261226-1e88, change C): a package listed from an npm or pnpm workspace is checked with the workspace's
packages it uses built first, each after the ones it uses itself. The jobs as written are read."""

import json
import re
import subprocess
from pathlib import Path

from typer.testing import CliRunner

from swerepo.cli import app

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t",
       "-c", "user.email=t@example.com"]  # fmt: skip
WORKFLOW = ".github/workflows/swerepo-ci.yml"


def _repository(root: Path, files: dict[str, str], *, history: bool = True) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    if history:
        subprocess.run([*GIT, "-C", str(root), "add", "-A"], check=True)
        subprocess.run([*GIT, "-C", str(root), "commit", "-qm", "work"], check=True)
    return root


def _init(root: Path, *args: str) -> str:
    done = CliRunner().invoke(app, ["init", "--path", str(root), "--only", "ci", "--yes", *args])
    assert done.exit_code == 0, done.output
    return (root / WORKFLOW).read_text()


def _job(text: str, name: str) -> str:
    rest = text[text.index(f"\n  {name}:\n") + 1 :]
    end = rest.find("\n\n  ")
    return rest[:end] if end > 0 else rest


def _workspace(manager: str = "npm", root: dict | None = None, **members: dict) -> dict[str, str]:
    """An npm or pnpm workspace whose packages are in `packages/`, each named after its folder and with code."""
    patterns = {"workspaces": ["packages/*"]} if manager == "npm" else {"packageManager": "pnpm@11.2.0"}
    files = {"package.json": json.dumps({**patterns, **(root or {})})}
    if manager == "pnpm":
        files["pnpm-workspace.yaml"] = "packages:\n  - packages/*\n"
    for name, fields in members.items():
        files[f"packages/{name}/package.json"] = json.dumps({"name": name, **fields})
        files[f"packages/{name}/src/a.ts"] = "export {}\n"
    return files


def _steps(job: str) -> list[tuple[str, str]]:
    """(folder, command) of each one-line step; the job's own folder when a step names none."""
    own = re.search(r"^        working-directory: (\S+)$", job.partition("    steps:")[0], re.MULTILINE)
    found = []
    for step in re.split(r"^      - ", job, flags=re.MULTILINE)[1:]:
        run = re.search(r"^(?: {8})?run: ([^|\n]+)$", step, re.MULTILINE)
        where = re.search(r"^        working-directory: (\S+)$", step, re.MULTILINE)
        if run:
            found.append((where[1] if where else own[1] if own else ".", run[1]))
    return found


INSTALL = {"npm": "npm install", "pnpm": "pnpm install --no-frozen-lockfile"}


BUILD = {"npm": "npm run build --if-present", "pnpm": "pnpm run --if-present build"}  # passed over without a script


def test_the_packages_a_listed_member_uses_are_built_first_in_order(tmp_path: Path):
    order = ["extra", "base", "zod-types", "api"]
    for manager in ("npm", "pnpm"):
        uses = "workspace:*" if manager == "pnpm" else "*"
        members = {
            "web": {"scripts": {"test": "vitest run", "lint": "eslint ."}, "dependencies": {"api": uses, "x": "1"}},
            # zod-types is used only through api, and sorted after it; api alone has a build script
            "api": {"scripts": {"build": "tsc"}, "devDependencies": {"zod-types": uses}},
            "zod-types": {"peerDependencies": {"base": uses}},
            "base": {"optionalDependencies": {"extra": uses}},
            "extra": {},
            "unused": {"dependencies": {"web": uses}},
        }
        first = [(".", INSTALL[manager]), *((f"packages/{one}", BUILD[manager]) for one in order)]
        for listed in (["web"], list(members)):  # alone, and with every other one, when it has a macOS job too
            root = _repository(tmp_path / f"{manager}{len(listed)}", _workspace(manager, **members))
            text = _init(root, "--projects", ",".join(f"packages/{one}" for one in listed))
            jobs = re.findall(r"^  (\S+)-packages-web:$", text, re.MULTILINE)
            assert jobs == ["lint", "test", *(["test-macos"] if len(listed) > 1 else [])]
            for name in jobs:
                check = f"{manager} run lint" if name == "lint" else f"{manager} test"
                assert _steps(_job(text, f"{name}-packages-web")) == [*first, ("packages/web", check)], name
        within = {f"shop/{name}": text for name, text in _workspace(manager, **members).items()}
        root = _repository(tmp_path / f"{manager}-within", within)  # a workspace that isn't the repository's root
        text = _init(root, "--projects", "shop/packages/web")
        moved = [("shop" if folder == "." else f"shop/{folder}", run) for folder, run in first]
        assert _steps(_job(text, "test-shop-packages-web")) == [*moved, ("shop/packages/web", f"{manager} test")]
