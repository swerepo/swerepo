"""Rule: the CI SWERepo writes tests Go and Rust projects with their own tools, through actions pinned to a commit and
rustup, never pip, pipx, Poetry, brew or apt (ADR-20261208-4d3b, change B; SWEREPO-SPEC §6.2). A Go project's test job
sets Go up from its own go.mod and runs `go test ./...`; a Rust project's installs its toolchain with rustup and runs
`cargo test --workspace`, with `--locked` exactly when git lists Cargo.lock (committed, or there and not ignored);
each lints with gofmt and golangci-lint, or rustfmt and clippy, required in a new codebase. At the root or listed below
it, each job (lint, test and macOS test) runs in the project's folder and ci-ok needs it; with no root project there
are no root jobs. A listed member of a Cargo workspace is tested from its workspace with `-p`, and the workspace's own
jobs leave it out (review P12-D23, P12-F07)."""

import re
import subprocess
from pathlib import Path

from typer.testing import CliRunner

from swerepo.cli import app

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t"]
CRATE = '[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n'
GO_MOD = "module example.com/{name}\n\ngo 1.24\n"
ARGS = ["--yes", "--only", "ci", "--no-copilot-review"]


def _repo(root: Path, files: dict[str, str], commit: bool = True) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(root)], check=True)
    if commit:
        subprocess.run([*GIT, "-c", "user.email=t@example.com", "-C", str(root), "add", "-A"], check=True)
        subprocess.run([*GIT, "-c", "user.email=t@example.com", "-C", str(root), "commit", "-qm", "x"], check=True)
    return root


def _jobs(root: Path, *extra: str) -> dict[str, str]:
    done = CliRunner().invoke(app, ["init", "--path", str(root), *ARGS, *extra])
    assert done.exit_code == 0, done.output
    text = (root / ".github/workflows/swerepo-ci.yml").read_text()
    for line in text.splitlines():  # every action pinned to a commit; nothing installed but through uv and rustup
        if re.match(r"\s*-?\s*uses:", line):
            assert re.search(r"@[0-9a-f]{40}\b", line), line
        assert not re.search(r"(?<!uv )\bpip3? install|\bpipx\b|\bpoetry\b(?!@)|\bbrew\b|\bapt(-get)?\b", line), line
    parts = re.split(r"^  ([a-z0-9-]+):\n", text.split("\njobs:\n", 1)[1], flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def _needs(jobs: dict[str, str]) -> set[str]:
    return set(re.search(r"needs: \[([^\]]*)\]", jobs["ci-ok"]).group(1).replace(" ", "").split(","))


def test_a_go_root_sets_go_up_from_its_go_mod_and_runs_go_test(tmp_path: Path):
    jobs = _jobs(_repo(tmp_path, {"go.mod": GO_MOD.format(name="app"), "main.go": "package main\n"}))
    for name in ("test", "test-macos"):
        assert re.search(r"uses: actions/setup-go@[0-9a-f]{40}", jobs[name]) and "go-version-file: go.mod" in jobs[name]
        assert "- run: go test ./..." in jobs[name]
    assert "gofmt -l" in jobs["lint"] and re.search(r"uses: golangci/golangci-lint-action@[0-9a-f]{40}", jobs["lint"])
    assert {"lint", "test", "test-macos"} <= _needs(jobs)


def test_a_rust_root_uses_rustup_and_cargo_locked_only_with_a_lock_git_lists(tmp_path: Path):
    files = {"Cargo.toml": CRATE.format(name="app"), "src/main.rs": "fn main() {}\n", "Cargo.lock": "version = 4\n"}
    jobs = _jobs(_repo(tmp_path / "locked", files, commit=False))  # a new codebase: its lint is required
    assert "continue-on-error" not in jobs["lint"]
    for name in ("test", "test-macos"):
        assert "rustup toolchain install" in jobs[name] and "- run: cargo test --workspace --locked" in jobs[name]
    assert "cargo fmt --all --check" in jobs["lint"]
    assert "cargo clippy --workspace --all-targets --locked -- -D warnings" in jobs["lint"]
    assert {"lint", "test", "test-macos"} <= _needs(jobs)
    del files["Cargo.lock"]
    jobs = _jobs(_repo(tmp_path / "unlocked", files))
    assert "- run: cargo test --workspace\n" in jobs["test"] and "--locked" not in jobs["test"]
    ignored = {**files, "Cargo.lock": "version = 4\n", ".gitignore": "Cargo.lock\n"}
    jobs = _jobs(_repo(tmp_path / "ignored", ignored))  # there, but git ignores it: never --locked
    assert "- run: cargo test --workspace\n" in jobs["test"] and "--locked" not in jobs["test"]


def test_listed_go_and_rust_services_run_in_their_folders_and_ci_ok_needs_each(tmp_path: Path):
    root = _repo(tmp_path, {"services/api/go.mod": GO_MOD.format(name="api"),
                            "services/billing/Cargo.toml": CRATE.format(name="billing"),
                            "services/billing/src/main.rs": "fn main() {}\n"}, commit=False)  # fmt: skip
    jobs = _jobs(root, "--projects", "services/api,services/billing")
    api, billing = jobs["test-services-api"], jobs["test-services-billing"]
    assert "working-directory: services/api" in api and "go-version-file: services/api/go.mod" in api
    assert "- run: go test ./..." in api
    assert "working-directory: services/billing" in billing and "- run: cargo test --workspace\n" in billing
    assert "rustup toolchain install" in billing
    assert not {"lint", "test", "test-macos"} & set(jobs)  # no root project: no root jobs
    lint, mac = jobs["lint-services-api"], jobs["test-macos-services-api"]
    assert "working-directory: services/api" in lint and "go-version-file: services/api/go.mod" in lint
    assert "gofmt -l ." in lint and re.search(r"uses: golangci/golangci-lint-action@[0-9a-f]{40}", lint)
    assert re.search(r"golangci-lint-action@[0-9a-f]{40}.*\n(?:.*\n)*?\s+working-directory: services/api", lint)
    assert "working-directory: services/api" in mac and "go-version-file: services/api/go.mod" in mac
    assert "- run: go test ./..." in mac
    lint, mac = jobs["lint-services-billing"], jobs["test-macos-services-billing"]
    for job in (lint, mac):
        assert "working-directory: services/billing" in job and "rustup toolchain install" in job
    assert (
        "- run: cargo fmt --all --check" in lint
        and "- run: cargo clippy --workspace --all-targets -- -D warnings" in lint
    )
    assert "continue-on-error" not in lint  # a new codebase: its lint is required
    assert "- run: cargo test --workspace\n" in mac
    for service in ("services-api", "services-billing"):
        assert {f"lint-{service}", f"test-{service}", f"test-macos-{service}"} <= _needs(jobs)


def test_a_listed_cargo_member_runs_from_its_workspace_and_the_workspace_leaves_it_out(tmp_path: Path):
    files = {"Cargo.toml": '[workspace]\nmembers = ["crates/*"]\nresolver = "2"\n', "Cargo.lock": "version = 4\n",
             "crates/api/Cargo.toml": CRATE.format(name="api"), "crates/api/src/main.rs": "fn main() {}\n",
             "crates/core/Cargo.toml": CRATE.format(name="core"), "crates/core/src/lib.rs": "\n"}  # fmt: skip
    root = _repo(tmp_path, files, commit=False)  # a new codebase: the strict lint
    jobs = _jobs(root, "--projects", "crates/api")
    assert "- run: cargo test -p api --locked" in jobs["test-crates-api"]
    assert "- run: cargo fmt --check -p api" in jobs["lint-crates-api"]
    assert "cargo clippy -p api --all-targets --locked -- -D warnings" in jobs["lint-crates-api"]
    for name in ("lint-crates-api", "test-crates-api", "test-macos-crates-api"):
        if name in jobs:  # a root with jobs: the member has no macOS job of its own
            assert "working-directory" not in jobs[name] and "rustup toolchain install" in jobs[name]
    for name in ("test", "test-macos"):
        assert "- run: cargo test --workspace --exclude api --locked" in jobs[name]
    assert "- run: cargo fmt --check -p core" in jobs["lint"] and "cargo fmt --all" not in jobs["lint"]
    assert "cargo clippy --workspace --exclude api --all-targets --locked -- -D warnings" in jobs["lint"]
    assert {"lint", "test", "test-macos", "lint-crates-api", "test-crates-api"} <= _needs(jobs)
