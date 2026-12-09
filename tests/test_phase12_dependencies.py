"""Phase 12's new-dependency rule for Go and Rust (ADR-20261208-4d3b, change D; review P12-D05, P12-D25): a direct
require in go.mod, and a runtime or build dependency in Cargo.toml, each needs an ADR; a workspace's unlisted members
count for the workspace, a listed member for itself."""

import subprocess
from pathlib import Path

from repo_helpers import commit, git_init, make

from swerepo.check import MISSING, OK, UNKNOWN, run_check
from swerepo.init import apply, make_plan

GO_MOD = "module example.com/app\n\ngo 1.24\n"
CRATE = '[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n'


def _branch_with(tmp_path: Path, files: dict[str, str], **options) -> Path:
    root = make(git_init(tmp_path / "repo"), files)
    apply(make_plan(root, only=["docs"], hosts=[], **options), root)
    commit(root, "Set up")
    subprocess.run(["git", "-C", str(root), "checkout", "-q", "-b", "feature"], check=True)
    return root


def _pr(root: Path) -> dict:
    return {f.item: f for f in run_check(root, only=["docs"], base="main").findings if f.component == "pr"}


def _unread(root: Path) -> list[str]:
    return [f.message for f in run_check(root, only=["docs"], base="main").findings if f.status == UNKNOWN]


def _append(root: Path, name: str, text: str) -> None:
    path = root / name
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


# --- go.mod ---------------------------------------------------------------------------------------------------------


def test_a_direct_require_needs_an_adr_and_an_indirect_one_or_a_tool_doesnt(tmp_path):
    root = _branch_with(tmp_path, {"go.mod": GO_MOD + "\nrequire github.com/a/old v1.0.0\n"})
    _append(
        root,
        "go.mod",
        '\nrequire (\n\tgolang.org/x/text v0.3.0 // indirect\n\t"github.com/b/quoted" v1.2.0\n'
        ")\nrequire github.com/c/single v0.1.0 // pinned\ntool golang.org/x/tools/cmd/stringer\n",
    )
    finding = _pr(root)["pr.dependencies"]
    assert finding.status == MISSING
    assert finding.message == "new dependency github.com/b/quoted, github.com/c/single needs an ADR"
    assert finding.path == "go.mod"


def test_only_indirect_and_tool_lines_need_nothing(tmp_path):
    root = _branch_with(tmp_path, {"go.mod": GO_MOD})
    _append(root, "go.mod", "require golang.org/x/text v0.3.0 // indirect\ntool golang.org/x/tools/cmd/stringer\n"
                            "replace example.com/x => ../x\n")  # fmt: skip
    assert "pr.dependencies" not in _pr(root)


def test_a_go_mod_line_it_cant_read_is_named_by_its_number_only(tmp_path):
    root = _branch_with(tmp_path, {"go.mod": GO_MOD})
    _append(root, "go.mod", "require secret.example.com/token-abc\nfrobnicate secret.example.com\n")
    unread = _unread(root)
    assert "can't read dependencies: line 4 of go.mod isn't a module path and a version" in unread
    assert "can't read dependencies: line 5 of go.mod isn't a directive SWERepo reads" in unread
    assert not any("secret" in message for message in unread)  # never the line's text (inv_ab57c6ff)


# --- Cargo.toml -----------------------------------------------------------------------------------------------------


def test_runtime_build_and_target_dependencies_need_an_adr_by_their_real_name(tmp_path):
    root = _branch_with(tmp_path, {"Cargo.toml": CRATE.format(name="tool") + '\n[dependencies]\nanyhow = "1"\n'})
    extra = '\n[build-dependencies]\ncc = "1"\n\n[target.\'cfg(unix)\'.dependencies]\nnix = "0.29"\n'
    _append(root, "Cargo.toml", extra + '\n[dev-dependencies]\nproptest = "1"\n')
    text = (root / "Cargo.toml").read_text(encoding="utf-8").replace(
        'anyhow = "1"', 'anyhow = "1"\nhttp = { package = "reqwest", version = "0.12" }\nlocal = { path = "../local" }'
    )  # fmt: skip
    (root / "Cargo.toml").write_text(text, encoding="utf-8")
    finding = _pr(root)["pr.dependencies"]
    assert finding.message == "new dependency cc, nix, reqwest needs an ADR" and finding.path == "Cargo.toml"


def test_dev_dependencies_and_internal_paths_need_nothing(tmp_path):
    root = _branch_with(tmp_path, {"Cargo.toml": CRATE.format(name="tool")})
    _append(
        root, "Cargo.toml", '\n[dependencies]\nlocal = { path = "../local" }\n\n[dev-dependencies]\nproptest = "1"\n'
    )
    assert "pr.dependencies" not in _pr(root)


WORKSPACE = (
    '[workspace]\nmembers = ["crates/*", "services/billing"]\n\n[workspace.dependencies]\n'
    'common = { path = "crates/common" }\nhttp = { package = "reqwest", version = "0.12" }\n'
)


def _workspace(tmp_path: Path, **options) -> Path:
    return _branch_with(tmp_path, {
        "Cargo.toml": WORKSPACE, "crates/common/Cargo.toml": CRATE.format(name="common"),
        "crates/api/Cargo.toml": CRATE.format(name="api"), "services/billing/Cargo.toml": CRATE.format(name="billing"),
    }, **options)  # fmt: skip


def test_an_unlisted_members_dependency_counts_for_its_workspace(tmp_path):
    root = _workspace(tmp_path)
    _append(root, "crates/api/Cargo.toml", '\n[dependencies]\nserde = "1"\ncommon.workspace = true\n')
    finding = _pr(root)["pr.dependencies"]
    assert finding.message == "new dependency serde needs an ADR"  # the inherited path entry is internal


def test_a_listed_member_has_its_own_rule_and_its_own_adr_is_enough(tmp_path):
    root = _workspace(tmp_path, projects=["services/billing"], service_docs=True)
    _append(root, "services/billing/Cargo.toml", "\n[dependencies]\nhttp.workspace = true\ncommon.workspace = true\n")
    found = _pr(root)
    assert "pr.dependencies" not in found  # the workspace's own rule leaves a listed member out (P12-D25 point 1)
    finding = found["pr.dependencies.services/billing"]
    assert finding.status == MISSING and finding.message == "new dependency reqwest in services/billing needs an ADR"
    make(root, {"services/billing/docs/adr/ADR-20261208-aaaa-use-reqwest.md": "# Use reqwest\n"})
    assert _pr(root)["pr.dependencies.services/billing"].status == OK
