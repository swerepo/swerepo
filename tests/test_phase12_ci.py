"""Phase 12's CI (ADR-20261208-4d3b, change B): Go and Rust jobs in workflow@6, beside Python's, with the same names
and the same ci-ok. A Python-only workflow stays on workflow@5, so its render never changes."""

import json

import pytest

from swerepo import ci, rebuild
from swerepo.render import TemplateError, TemplateStore

STORE = TemplateStore()
UV = "uv sync --locked"


def _rust(folder: str = "cli", **values) -> ci.Project:
    return ci.Project(folder, "", [], values.pop("lint", "strict"), stack="rust", **values)


def _go(folder: str = "services/api", **values) -> ci.Project:
    return ci.Project(folder, "", [], values.pop("lint", "strict"), stack="go", **values)


def _rootless(*projects: ci.Project) -> ci.Inputs:
    return ci.Inputs("main", "", [], "ruff", projects=list(projects), root=False)


def _job(text: str, name: str) -> str:
    """One job's text, up to the next job."""
    start = text.index(f"\n  {name}:\n") + 1
    rest = text[start:]
    ends = [i for i in (rest.find("\n\n  "),) if i > 0]
    return rest[: ends[0]] if ends else rest


# --- which version ---------------------------------------------------------------------------------------------


def test_a_python_only_workflow_stays_on_workflow_5():
    inputs = ci.Inputs("main", UV, ["3.12", "3.13"], "ruff", projects=[ci.Project("svc", UV, ["3.12"])])
    assert ci.render_workflow(STORE, inputs)[0] == "ci/workflow@5"


@pytest.mark.parametrize("project", [_rust(), _go()])
def test_a_go_or_rust_project_brings_workflow_6(project: ci.Project):
    assert ci.render_workflow(STORE, _rootless(project))[0] == "ci/workflow@6"


def test_workflow_5_refuses_go_and_rust_jobs():
    with pytest.raises(TemplateError, match="come with ci/workflow@6"):
        ci.render_workflow(STORE, _rootless(_rust()), 5)


def test_python_jobs_render_the_same_in_workflow_6():
    inputs = ci.Inputs("main", UV, ["3.12", "3.13"], "ruff", projects=[ci.Project("svc", UV, ["3.12"])])
    assert ci.render_workflow(STORE, inputs, 5)[1] == ci.render_workflow(STORE, inputs, 6)[1]


# --- Go ----------------------------------------------------------------------------------------------------------


def test_go_jobs_run_gofmt_golangci_lint_and_go_test_in_the_folder():
    text = ci.render_workflow(STORE, _rootless(_go(locked=True)))[1]
    lint = _job(text, "lint-services-api")
    assert "working-directory: services/api" in lint and "gofmt -l ." in lint
    assert "golangci/golangci-lint-action@" in lint and lint.endswith("working-directory: services/api")  # in `with:`
    assert "go-version-file: services/api/go.mod" in lint  # a `uses:` step sees the repository's root
    assert "cache-dependency-path: services/api/go.sum" in lint
    assert "- run: go test ./..." in _job(text, "test-services-api")
    assert "runs-on: macos-latest" in _job(text, "test-macos-services-api")


def test_go_without_go_sum_turns_setup_go_cache_off():
    text = ci.render_workflow(STORE, _rootless(_go()))[1]
    assert "cache: false" in text and "go.sum" not in text


def test_gradual_go_lint_checks_only_what_changed_against_a_base():
    lint = _job(ci.render_workflow(STORE, _rootless(_go(lint="gradual")))[1], "lint-services-api")
    assert "fetch-depth: 0" in lint and "--diff-filter=ACMR" in lint and "'*.go'" in lint
    # the base reaches the action through an output, never a shell variable (P12-D15)
    assert 'echo "base=$(git rev-parse "$base")" >> "$GITHUB_OUTPUT"' in lint
    assert "if: steps.changed.outputs.base != ''" in lint
    assert "args: --new-from-rev=${{ steps.changed.outputs.base }}" in lint


def test_a_go_root_has_the_root_jobs_and_no_working_directory():
    inputs = ci.Inputs("main", "", [], "ruff", root_other=_go("."))
    text = ci.render_workflow(STORE, inputs)[1]
    assert "go-version-file: go.mod" in text and "defaults:" not in text  # the root's jobs run where they start
    assert inputs.job_names()[:3] == ["lint", "test", "test-macos"]


# --- Rust --------------------------------------------------------------------------------------------------------


def test_rust_installs_the_pinned_toolchain_with_rustup_and_tests_the_msrv_too():
    text = ci.render_workflow(STORE, _rootless(_rust(msrv="1.75", locked=True)))[1]
    lint = _job(text, "lint-cli")
    assert f'RUST: "{ci.RUST_PIN}"' in lint and "--component clippy,rustfmt" in lint
    assert "cargo fmt --all --check" in lint
    assert "cargo clippy --workspace --all-targets --locked -- -D warnings" in lint
    test = _job(text, "test-cli")
    assert f'rust: ["1.75", "{ci.RUST_PIN}"]' in test and "cargo test --workspace --locked" in test
    assert 'RUST: "1.75"' not in text  # the MSRV is in the matrix, quoted: never a YAML number


def test_rust_without_cargo_lock_runs_without_locked():
    assert "--locked" not in ci.render_workflow(STORE, _rootless(_rust()))[1]


def test_a_rust_toolchain_file_is_left_to_rustup():
    text = ci.render_workflow(STORE, _rootless(_rust(toolchain_file=True, msrv="1.80")))[1]
    lint = _job(text, "lint-cli")
    assert "rustup toolchain install\n" in lint and "rustup component add clippy rustfmt" in lint
    assert "RUSTUP_TOOLCHAIN" not in lint  # it would override rust-toolchain.toml (P12-D15)
    test = _job(text, "test-cli")
    assert f'rust: ["1.80", "{ci.TOOLCHAIN_FILE}"]' in test
    assert f'if [ "$RUST" = {ci.TOOLCHAIN_FILE} ]; then' in test  # only the MSRV leg sets RUSTUP_TOOLCHAIN


def test_gradual_rust_lint_is_advisory_and_says_how_to_make_it_required():
    lint = _job(ci.render_workflow(STORE, _rootless(_rust(lint="gradual")))[1], "lint-cli")
    assert lint.count("continue-on-error: true") == 2
    assert "lint = strict in .swerepo.toml, then swerepo update --only ci" in lint


def test_a_listed_workspace_member_runs_with_p_from_its_workspace():
    member = _rust("services/billing", crate="billing", cargo_root=".", locked=True)
    root = _rust(".", exclude=["billing"], fmt_packages=["api", "common"], locked=True)
    text = ci.render_workflow(STORE, ci.Inputs("main", "", [], "ruff", projects=[member], root_other=root))[1]
    billing = _job(text, "lint-services-billing")
    assert "working-directory" not in billing  # its workspace is the repository's root
    assert "cargo fmt --check -p billing" in billing and "cargo clippy -p billing --all-targets --locked" in billing
    assert "cargo test -p billing --locked" in _job(text, "test-services-billing")
    lint = _job(text, "lint")
    assert "cargo fmt --check -p api -p common" in lint  # cargo fmt has no --exclude (P12-D23)
    assert "cargo clippy --workspace --exclude billing --all-targets --locked" in lint


def test_a_member_of_a_workspace_in_a_folder_runs_there():
    text = ci.render_workflow(STORE, _rootless(_rust("cli/crates/tool", crate="tool", cargo_root="cli")))[1]
    assert "working-directory: cli\n" in _job(text, "lint-cli-crates-tool")


# --- the record --------------------------------------------------------------------------------------------------


def test_every_go_and_rust_shape_rebuilds_from_its_record():
    shapes = [
        _rootless(_rust(msrv="1.75", locked=True), _go(lint="gradual", locked=True)),
        ci.Inputs("main", "", [], "ruff", projects=[ci.Project("svc", UV, ["3.12"])], root_other=_go(".")),
        ci.Inputs("main", "", [], "ruff", projects=[_rust("b", crate="b", cargo_root=".")],
                  root_other=_rust(".", exclude=["b"], fmt_packages=["a"], toolchain_file=True)),
    ]  # fmt: skip
    for inputs in shapes:
        version, text = ci.render_workflow(STORE, inputs)
        assert rebuild.rebuild(STORE, version, rebuild.workflow_inputs(inputs)) == text


def test_a_python_projects_record_has_no_stack_so_earlier_records_read_as_before():
    assert "stack" not in ci.Project("svc", UV, ["3.12"]).inputs
    assert "root_project" not in rebuild.workflow_inputs(ci.Inputs("main", UV, ["3.12"], "ruff"))


@pytest.mark.parametrize(
    "values",
    [
        {"stack": "java", "lint": "strict"},
        {"stack": "rust", "lint": "ruff"},
        {"stack": "rust", "lint": "strict", "msrv": "1.75; rm -rf /"},
        {"stack": "rust", "lint": "strict", "crate": "a b", "cargo_root": "."},
        {"stack": "rust", "lint": "strict", "crate": "a"},  # a member names its workspace
        {"stack": "rust", "lint": "strict", "exclude": ["--all"]},
        {"stack": "rust", "lint": "strict", "locked": "yes"},
        {"stack": "go", "lint": "strict", "msrv": "1.22"},
    ],
)
def test_a_record_standard_1_doesnt_write_is_refused(values: dict):
    assert ci.Project.from_inputs("cli", values) is None


def test_a_hand_edited_root_project_record_is_refused():
    inputs = rebuild.workflow_inputs(ci.Inputs("main", "", [], "ruff", root_other=_go(".")))
    inputs["root_project"] = json.dumps({"stack": "python", "lint": "ruff"})
    assert rebuild.rebuild(STORE, "ci/workflow@6", inputs) is None


def test_ci_ok_lists_each_go_and_rust_macos_job_by_name():
    text = ci.render_workflow(STORE, _rootless(_rust(), _go()))[1]
    assert """--argjson macos '["test-macos-cli","test-macos-services-api"]'""" in text
