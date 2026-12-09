"""Rule: Dependabot covers Go modules and Rust crates as it covers Python, and every version update waits a week
(ADR-20261208-4d3b, change C; SWEREPO-SPEC §6.1; the cooldown of ADR-20261123-cc8d). With a uv project at the root and
a Go and a Rust service listed below it, `.github/dependabot.yml` holds exactly four entries, `github-actions`, `uv`,
`gomod` and `cargo`, each with exactly one `cooldown:` holding `default-days: 7` and nothing else; `gomod` covers the Go
service's folder and `cargo` the Rust service's, and settings turn auto-merge off. A Cargo workspace whose members
are listed has one `cargo` entry, its own folder, where its Cargo.lock is (review P12-F07)."""

import json
import re
import subprocess
from pathlib import Path

from typer.testing import CliRunner

from swerepo.cli import app

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t"]
FILES = {
    "pyproject.toml": '[project]\nname = "shop"\nversion = "0.1.0"\nrequires-python = ">=3.12"\n',
    "uv.lock": "version = 1\n",
    "services/api/go.mod": "module example.com/api\n\ngo 1.24\n",
    "services/billing/Cargo.toml": '[package]\nname = "billing"\nversion = "0.1.0"\nedition = "2021"\n',
    "services/billing/src/main.rs": "fn main() {}\n",
}


def test_go_and_rust_entries_wait_a_week_like_every_other(tmp_path: Path):
    for name, text in FILES.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(tmp_path)], check=True)
    args = ["--yes", "--only", "github", "--code-owner", "none", "--no-copilot-review"]
    done = CliRunner().invoke(
        app, ["init", "--path", str(tmp_path), *args, "--projects", "services/api,services/billing"]
    )
    assert done.exit_code == 0, done.output
    text = (tmp_path / ".github/dependabot.yml").read_text()
    entries = re.split(r"^  - package-ecosystem: ", text.split("\nupdates:\n", 1)[1], flags=re.MULTILINE)[1:]
    assert [entry.split("\n", 1)[0] for entry in entries] == ["github-actions", "uv", "gomod", "cargo"]
    for entry in entries:
        assert entry.count("cooldown:") == 1
        cooldown = entry.split("    cooldown:\n", 1)[1]
        assert re.match(r"      default-days: 7\n(?!      )", cooldown), entry
    gomod, cargo = entries[2], entries[3]
    assert '"/services/api"' in gomod and "billing" not in gomod
    assert '"/services/billing"' in cargo and "services/api" not in cargo
    settings = json.loads((tmp_path / ".github/swerepo/repo-settings.json").read_text())
    assert settings["allow_auto_merge"] is False


def test_a_cargo_workspace_with_listed_members_has_one_cargo_entry_at_its_lock(tmp_path: Path):
    files = {"Cargo.toml": '[workspace]\nmembers = ["crates/*"]\nresolver = "2"\n', "Cargo.lock": "version = 4\n",
             "crates/api/Cargo.toml": '[package]\nname = "api"\nversion = "0.1.0"\nedition = "2021"\n',
             "crates/api/src/main.rs": "fn main() {}\n",
             "crates/core/Cargo.toml": '[package]\nname = "core"\nversion = "0.1.0"\nedition = "2021"\n',
             "crates/core/src/lib.rs": "\n"}  # fmt: skip
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(tmp_path)], check=True)
    args = ["--yes", "--only", "github", "--code-owner", "none", "--no-copilot-review"]
    done = CliRunner().invoke(app, ["init", "--path", str(tmp_path), *args, "--projects", "crates/api,crates/core"])
    assert done.exit_code == 0, done.output
    text = (tmp_path / ".github/dependabot.yml").read_text()
    entries = re.split(r"^  - package-ecosystem: ", text.split("\nupdates:\n", 1)[1], flags=re.MULTILINE)[1:]
    assert [entry.split("\n", 1)[0] for entry in entries] == ["github-actions", "cargo"]
    cargo = entries[1]
    assert re.search(r"^    directory: /$", cargo, flags=re.MULTILINE) and "crates" not in cargo, cargo
    assert cargo.count("cooldown:") == 1 and re.search(r"    cooldown:\n      default-days: 7\n(?!      )", cargo)
