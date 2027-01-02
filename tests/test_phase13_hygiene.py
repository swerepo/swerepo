"""Phase 13's hygiene rules (ADR-20261223-8c26, changes B.4 and D.9): `service-boundaries` and `charts` pass on what
SWERepo writes, fail on what they guard, and are proposed only where they pass."""

import ast
import importlib.util
import json
import re
from pathlib import Path

import pytest
from fake_seamspec import FakeSeamspec
from repo_helpers import commit, git_init, make

from swerepo import boundaries, chartrule, deploy
from swerepo import seamspec_component as ssc
from swerepo.check import MISSING, OK, run_check
from swerepo.detect import list_files
from swerepo.init import apply, make_plan
from swerepo.render import TemplateStore
from swerepo.standard import CI_WORKFLOW

API, NIGHTLY, OLD = "services/api", "services/nightly", "services/old"
PYPROJECT = '[project]\nname = "{}"\nrequires-python = ">=3.12"\n[dependency-groups]\ndev = ["pytest", "ruff"]\n'
OURS = ["docs", "ci", "deploy"]


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    root = make(git_init(tmp_path / "shop"), {
        f"{API}/pyproject.toml": PYPROJECT.format("api"),
        f"{NIGHTLY}/go.mod": "module example.com/nightly\n\ngo 1.27\n",
        ".seamspec/config.toml": 'mode = "enforced"\n\n[runners.pytest]\nharness_dir = ".seamspec/tests"\n',
    })  # fmt: skip
    apply(make_plan(root, only=OURS, projects=[API, NIGHTLY], charts={API: "service", NIGHTLY: "cron"}), root)
    commit(root, "set up")
    return root


def rule(root: Path, name: str):
    """The rule's test as a module that reads `root`, where SeamSpec keeps it once locked."""
    path = root / ".seamspec/tests" / f"test_{name.replace('-', '_')}.py"
    make(root, {path.relative_to(root).as_posix(): TemplateStore().get(ssc.HYGIENE[name].template).render({})})
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[path.stem] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


# --- service-boundaries ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "start"), [
    ("service-boundaries", "# --- the reading"), ("ci-tests", "# --- the reading"), ("charts", "# --- what holds"),
])  # fmt: skip
def test_the_rule_reads_as_swerepo_does(name, start):
    """The bundled test carries the package's own code word for word, so `check` and the locked rule always agree:
    swerepo/boundaries.py's, and what the rules take from globs.py, detect.py and node.py (ADR-20261226-1e88)."""
    code = TemplateStore().get(ssc.HYGIENE[name].template).render({})
    if name == "service-boundaries":
        own = Path(boundaries.__file__).read_text()
        assert own[own.index("MANIFESTS = (") :].rstrip("\n") in code
    reading = code[code.index(start) : code.index("# --- the rule ---")]
    sources = [Path(boundaries.__file__).with_name(f"{module}.py").read_text()
               for module in ("globs", "detect", "node", "boundaries")]  # fmt: skip
    pieces = ast.parse(reading).body
    assert len(pieces) > 20
    for piece in pieces:
        text = ast.get_source_segment(reading, piece)
        assert any(text in source for source in sources), text.splitlines()[0]


WORKSPACE = '[tool.uv.workspace]\nmembers = ["services/*"]\n'


@pytest.mark.parametrize(("files", "at_root"), [
    ({}, False),
    ({"pyproject.toml": WORKSPACE}, False),  # review P13-F04
    ({"pyproject.toml": "[tool.ruff]\n"}, False),
    ({"package.json": "{}\n"}, False),
    ({"pyproject.toml": WORKSPACE + PYPROJECT.format("root")}, True),
    ({"pyproject.toml": '[tool.poetry]\nname = "root"\n'}, True),
    ({"requirements.txt": "requests\n"}, True),
    ({"setup.py": "from setuptools import setup\nsetup()\n"}, True),
    ({"go.mod": "module example.com/root\n"}, True),
    ({"Cargo.toml": '[workspace]\nmembers = ["services/api"]\n'}, False),
    ({"Cargo.toml": '[workspace]\nmembers = ["services/*"]\n'}, True),  # a member nobody listed
    ({"Cargo.toml": '[package]\nname = "root"\n'}, True),
])  # fmt: skip
def test_when_the_root_holds_a_project(tmp_path: Path, files, at_root):
    """`check`, `init` and both rules count the root the same way."""
    crate = '[package]\nname = "{}"\n'
    root = make(git_init(tmp_path / "ws"), {
        f"{API}/Cargo.toml": crate.format("api"), f"{OLD}/Cargo.toml": crate.format("old"), **files,
        ".seamspec/config.toml": "",
    })  # fmt: skip
    assert deploy.root_is_project(root, [API], list_files(root)) is at_root
    for name in ("service-boundaries", "charts"):
        assert (rule(root, name)._root_project(root, [API]) is not None) is at_root, name


def test_the_rule_itself_counts_a_workspace_manifest_as_no_project(tmp_path: Path):
    """A service that installs from the workspace's root uses no other project."""
    root = make(git_init(tmp_path / "ws"), {
        "pyproject.toml": WORKSPACE, "tools/__init__.py": "", ".seamspec/config.toml": "",
        ".swerepo.toml": f'standard = 1\n[projects]\nlisted = ["{API}"]\n',
        f"{API}/pyproject.toml": PYPROJECT.format("api") + '[tool.pytest.ini_options]\npythonpath = ["../../tools"]\n',
    })  # fmt: skip
    commit(root, "a workspace")
    assert rule(root, "service-boundaries")._crossings(root) == []


def test_boundaries_pass_and_fail(shop: Path):
    module = rule(shop, "service-boundaries")
    assert module._crossings(shop) == []
    make(shop, {f"{API}/requirements.txt": "-e ../nightly\n"})
    commit(shop, "uses nightly")
    assert module._crossings(shop) == [f"{API} uses {NIGHTLY} ({API}/requirements.txt)"]
    # a copy of the staged tree has no .git (SeamSpec's commit hook)
    (shop / ".git").rename(shop.parent / "git")
    assert len(module._crossings(shop)) == 1


# --- charts ---------------------------------------------------------------------------------------------------------


def test_the_charts_rule_reads_as_swerepo_does():
    code = TemplateStore().get(ssc.HYGIENE["charts"].template).render({})
    own = Path(chartrule.__file__).read_text()
    assert own[own.index("WORKFLOW = ") :].rstrip("\n") in code


def test_charts_passes_on_what_swerepo_writes(shop: Path):
    assert rule(shop, "charts")._problems(shop) == []


def weaken(old: str, new: str):
    return lambda job: job.replace(old, new, 1)


def around_the_loop(before: str, after: str, then: str = ""):
    """The job with a line before its loop over the charts, and one after it."""
    start, end = "          while read -r chart kind enforce files; do\n", '          done <<< "$CHARTS"\n'
    lead = "".join(f"          {line}\n" for line in (before, then) if line)
    tail = f"          {after}\n" if after else ""
    return lambda job: job.replace(start, lead + start, 1).replace(end, end + tail, 1)


@pytest.mark.parametrize(("change", "says"), [
    (weaken('|| report "kube-linter finds', "|| true  # report \"kube-linter finds"), "kube-linter lint is gone"),
    (weaken("helm lint --strict --kube", "helm lint --kube"), "helm lint --strict is gone"),
    (weaken("kubeconform -strict", "kubeconform"), "kubeconform -strict is gone"),
    (weaken("|| valid=0", "|| true"), "kubeconform -strict is gone"),
    (weaken('exit "$failed"', "exit 0"), "doesn't end with its result"),
    (weaken("          failed=0\n", "          failed=0\n          exit 0\n"), "doesn't end with its result"),
    (weaken("failed=1", "failed=0"), "the script lost `failed=1`"),
    (weaken("set -euo pipefail", "set +e"), "set +e"),
    (weaken("    timeout-minutes: 15", "    continue-on-error: true\n    timeout-minutes: 15"), "allowed to fail"),
    (weaken("    timeout-minutes: 15", "    if: false\n    timeout-minutes: 15"), "switched off"),
    (weaken("check every chart\n", "check every chart\n        if: false\n"), "switched off"),
    (weaken("check every chart\n", "check every chart\n        shell: bash {0}\n"), "another shell"),
    (weaken(f"            {API}/chart service enforce\n", ""), "isn't checked"),
    (weaken(f"{API}/chart service enforce", f"{API}/chart service warn"), "isn't checked as recorded"),
    (weaken(f"{API}/chart service enforce", f"{API}/chart cron enforce"), "isn't checked as recorded"),
    (weaken('[ "$kind" != cron ] || probes=', "probes="), "more than scheduled jobs"),
    (weaken("$files; do", "; do"), "the script lost"),
    (weaken("check every chart\n        env:", "check every chart\n        environment:"), None),
    # every line is still there, but the loop doesn't run, runs over something else, or its failures go nowhere
    # (Copilot on PR #64)
    (around_the_loop("if false; then", "fi"), "doesn't always run"),
    (around_the_loop("if false", "fi", then="then"), "doesn't always run"),
    (around_the_loop("if true; then :; else", "fi"), "doesn't always run"),
    (around_the_loop("if true; then :; fi; if false; then", "fi"), "doesn't always run"),
    (around_the_loop('if false && echo "; fi"; then', "fi"), "doesn't always run"),
    (around_the_loop("while false; do", "done"), "doesn't always run"),
    (around_the_loop("later() {", "}"), "doesn't always run"),
    (around_the_loop("(", ")"), "doesn't always run"),
    (around_the_loop(": '", "'"), "doesn't always run"),
    (around_the_loop("cat <<'EOF'", "EOF"), "doesn't always run"),
    (around_the_loop("false &&", ""), "doesn't always run"),
    (around_the_loop('CHARTS=""', ""), "changes what the loop checks"),
    (around_the_loop("unset CHARTS", ""), "changes what the loop checks"),
    (around_the_loop("read -r CHARTS < /dev/null", ""), "changes what the loop checks"),
    (around_the_loop("", "failed=0"), "changes what the loop checks"),
    (around_the_loop("exec true", ""), "leaves something unchecked"),
    (around_the_loop("trap 'exit 0' EXIT", ""), "the script has `trap"),
    (around_the_loop("set -n", ""), "runs nothing"),
    (around_the_loop("check() { :; }", ""), "replaces a command"),
    (around_the_loop("kube-linter() { :; }", ""), "replaces a command"),
    (weaken('            [ -n "$chart" ] ||', '            continue\n            [ -n "$chart" ] ||'),
     "leaves something unchecked"),
    (weaken('            [ -n "$chart" ] ||', '            enforce=warn\n            [ -n "$chart" ] ||'),
     "changes what the loop checks"),
    (weaken("            shift\n", "            shift\n            return 0\n"), "leaves something unchecked"),
    (weaken('            wrong="$(jq', '            valid=1\n            wrong="$(jq'), "changes what the loop checks"),
    (weaken('              report "kubeconform fails', '              echo "kubeconform fails'), "reports nothing"),
    (weaken('              report "Helm can', '              echo "Helm can'), "reports nothing"),
    # a failure swallowed before it is reported, a step that may be skipped, a result changed in arithmetic (P13-R01)
    (weaken('|| report "kube-linter', '|| true || report "kube-linter'), "kube-linter lint is gone"),
    (weaken('|| report "helm lint', '|| true || report "helm lint'), "helm lint --strict is gone"),
    (weaken("|| valid=0", "|| true || valid=0"), "kubeconform -strict is gone"),
    (weaken("|| valid=0", ";true || valid=0"), "kubeconform -strict is gone"),
    (weaken('objects.yaml"; then', 'objects.yaml" && false; then'), "hides a failure"),
    (lambda job: weaken('|| report "helm lint', '| cat || report "helm lint')(job.replace("-euo pipefail", "-eu")),
     "helm lint --strict is gone"),
    (weaken("check every chart\n", "check every chart\n        if: github.event_name == 'workflow_dispatch'\n"),
     "may be skipped"),
    (weaken("check every chart\n", "check every chart\n        continue-on-error: ${{ github.ref != 'x' }}\n"),
     "allowed to fail"),
    (around_the_loop("", ": $(( failed = 0 ))"), "changes what the loop checks"),
    (around_the_loop("", "(( failed = 0, 1 ))"), "changes what the loop checks"),
    (around_the_loop("", ': "$((failed=0))"'), "changes what the loop checks"),
    (around_the_loop("", 'let "failed = 0"'), "changes what the loop checks"),
    (around_the_loop("", "printf -v failed 0"), "changes what the loop checks"),
    (weaken('            wrong="$(jq', '            (( valid = 1 ))\n            wrong="$(jq'),
     "changes what the loop checks"),
    (around_the_loop("", ": # a comment's end is the line's \\\n          failed=0"), "changes what the loop checks"),
    (around_the_loop('extra() {\n            local chart="$1"; failed=0\n          }', ""),
     "changes what the loop checks"),
    # comments, and a helper's own variables, change nothing (P13-R01)
    (weaken("check values.yaml", "check values.yaml  # the default values"), None),
    (weaken('exit "$failed"', 'exit "$failed"  # it\'s 1 when an enforced chart failed'), None),
    (weaken("|| valid=0", "|| valid=0  # reported below"), None),
    (weaken('they are in this job\'s log"', 'they are in this job\'s log"  # see above'), None),
    (weaken('objects.yaml"; then', 'objects.yaml"; then  # its log says why'), None),
    (weaken("if ! dependencies; then", "if ! dependencies; then  # Chart.lock"), None),
    (around_the_loop('extra() {\n            local chart="$1" files\n            ls "$chart"\n          }', ""), None),
    (around_the_loop('extra() { local chart="$1"; ls "$chart"; }', ""), None),
    (around_the_loop("", "if (( failed == 1 )); then ls; fi"), None),
    (weaken('|| report "helm lint', '2>&1 | tee lint.log || report "helm lint'), None),
    (weaken("check every chart\n", "check every chart\n        if: ${{ !cancelled() }}\n"), None),
    (weaken("check every chart\n", "check every chart\n        continue-on-error: false\n"), None),
    # the team's own additions beside the checks are fine
    (around_the_loop('echo "$CHARTS" | wc -l', 'if [ "$failed" = 1 ]; then\n            ls\n          fi'), None),
    (around_the_loop("ours() {\n            [ -d x ] || return 0\n            ls x\n          }", "ours"), None),
    (weaken("            check values.yaml\n", '            ls "$chart"\n            check values.yaml\n'), None),
])  # fmt: skip
def test_a_weakened_job_fails(shop: Path, change, says):
    module, text = rule(shop, "charts"), (shop / CI_WORKFLOW).read_text()
    job = re.search(r"^  charts:\n(?:(?: {4}.*)?\n)+", text, re.MULTILINE)[0]
    changed = change(job)
    assert changed != job
    problems = module._workflow_problems(text.replace(job, changed), module._expected(shop))
    assert any(says in p for p in problems) if says else problems == [], problems


DEFAULTS, LINT, WRONG = "            check values.yaml\n", "            kube-linter lint", '            wrong="$(jq'
LINTED, PROBES = 'log"\n          }', 'no-readiness-probe"'
EACH = 'while IFS= read -r line; do report "$line (with $label)"; done <<< "$wrong"'


def before(anchor: str, *lines: str):
    """The job with these lines added before the one that starts with `anchor`."""
    return weaken(anchor, "".join(f"            {line}\n" for line in lines) + anchor)


HARMLESS = [
    # what is printed changes nothing, whatever it says
    before(DEFAULTS, 'echo "#$((number + 1)): chart=$chart kind=$kind"'),
    before(DEFAULTS, 'echo "((info)) chart=$chart"', 'echo "((chart=$chart))"', "echo 'x (( failed = 0 ))'"),
    before(DEFAULTS, 'echo "let us check chart=$chart"', "echo looking for chart $chart", 'echo "a; failed=0"'),
    before(DEFAULTS, 'echo "probes=$probes"', 'echo "neither set -n nor set +e"'),
    before(DEFAULTS, "cat <<EOF", "failed=0", "chart=x", "EOF"),
    before(DEFAULTS, "# chart=x; probes=y; report | cat"),
    before(DEFAULTS, 'echo "one', "((failed=0)) failed=0", 'chart=$chart $((number + 1))"'),
    before(DEFAULTS, "cat <<'EOF'", "$((failed=0))", "EOF"),
    before(DEFAULTS, "number=$((", "number + 1", "))", 'echo "chart=$chart failed=$failed"'),
    before(DEFAULTS, "jq -r '", "((.chart = 1))", "' x.json"),
    before(DEFAULTS, """helm show chart "$chart" | awk '{ files = $1; print files }'"""),
    before(WRONG, "echo valid=$valid"),
    before(DEFAULTS, 'for sub in files templates chart; do echo "$sub"; done'),  # only its first word is set (P13-R08)
    around_the_loop("", 'echo "$chart failed=$failed" >> "$GITHUB_STEP_SUMMARY"'),
    # the names given to a command, or kept to a function of the team's own
    before(DEFAULTS, 'chart="$chart" kind="$kind" ./ours.sh', "export chart kind", "read -r one < files"),
    around_the_loop(
        'extra() {\n            local files\n            files="$(ls)"\n            ((files++))\n          }', "extra"
    ),
    around_the_loop('extra() {\n            local probes="x"\n          }', ""),
    # more that can fail the job
    before(DEFAULTS, "if ! ./ours.sh; then", "failed=1", "fi"),
    around_the_loop("ours() { [ -d x ] || return 0; ls x; }", "ours"),
    before(DEFAULTS, 'for crd in "$chart"/crds/*; do', '[ -f "$crd" ] || continue', 'ls "$crd"', "done"),
    # a loop over several lines, its `do` on one of its own, and words of a command that look like one (review P14-F01)
    before(DEFAULTS, 'for crd in "$chart"/crds/*', "do", '[ -f "$crd" ] || continue', 'ls "$crd"', "done"),
    before(DEFAULTS, "while read -r one", "do", "[ -f x ] || break", "done < x"),
    before(DEFAULTS, 'for name in a b; do echo done; [ -f "$name" ] || continue; ls; done'),
    before(DEFAULTS, 'for a in b; do ls; done; for name in a b; do [ -f "$name" ] || continue; ls; done'),
    before(DEFAULTS, 'if [ -f x ]; then for name in a b; do [ -f "$name" ] || continue; ls; done; fi'),
    # a pattern with `|`, what follows `$( )`, and a function of the team's own in the loop (review P14-F12, F13)
    before(DEFAULTS, 'case "$kind" in', "cron|service) ls ;;", "done | x ) ls ;;", "( fi | for ) ls ;;", "esac"),
    before(DEFAULTS, 'case "$kind" in', "cron|*)", "for a in x; do [ -f $a ] || continue; ls; done", ";;", "esac"),
    before(DEFAULTS, "echo $(date) chart=$chart", "echo $(date +%T) kind=$kind"),
    before(DEFAULTS, "one() {", '[ -d "$1" ] || return 0', 'ls "$1"', "}", 'one "$chart"'),
    before(DEFAULTS, "function one {", 'if [ -z "$1" ]; then', "return", "fi", "}", 'one "$chart"'),
    before(LINT, "one() {", "[ -d x ] || return 0", "ls", "}"),
    before(DEFAULTS, "name=${chart/a b/c} ls", "name=${chart#* } && ls", "chart=$kind ls"),
    # words that are no command of their own, and a `case` inside the team's own loop (review P14-F10)
    before(DEFAULTS, "echo nothing to do if exit fails", "echo $(date) exit", "echo skip or eval later", "exit-note x"),
    before(DEFAULTS, "echo function check exit"),
    before(DEFAULTS, "for a in x; do", "ls", "done; for a in y; do [ -f $a ] || continue; ls; done"),
    before(DEFAULTS, "for a in x; do case $a in y) continue ;; esac; done"),
    before(DEFAULTS, "for a in x; do", "case $a in", "y)continue;;", "esac", "done"),
    before(DEFAULTS, "function one { ls; }", "function two {", "ls", "}", "function three() { ls; }"),
    before(DEFAULTS, 'case "$chart" in', "a)if [ -f x ]; then", "ls", "fi ;;", "esac"),
    before(DEFAULTS, "echo nothing to do if x is empty", 'echo while we wait for "$chart" to do it'),
    before(LINT, 'for name in a b; do [ -f "$name" ] || break; ls "$name"; done'),
    before(DEFAULTS, "./ours.sh || failed=1", './ours.sh "$chart" || report "ours fails"'),
    before(LINT, 'conftest test "$work/objects.yaml" || report "conftest fails" 2>&1', '[ -s x ] || report "no" >&2'),
    before(LINT, 'if grep x y | sort | grep -q z; then report "x"; fi'),
    before(LINT, 'ls | while read -r x; do echo "$x"; done; [ -f x ] || report "y"'),
    before(LINT, "ls | while read -r x; do", 'echo "$x"', "done", '[ -f x ] || report "y"'),
    weaken(LINTED, 'log"; echo\n          }'),
    weaken(LINTED, 'log" || true\n          }'),
    # the tools asked the same in other words, or for more
    lambda job: weaken('|| report "helm lint', '2>&1 | tee x || report "helm lint')(job.replace("-euo", "-eu -o")),
    weaken('|| report "helm lint', '|& tee x || report "helm lint'),
    weaken("--fail-if-no-objects-found", "--include latest-tag --fail-if-no-objects-found --format plain"),
    before(LINT, 'kube-linter lint --exclude x - < "$work/objects.yaml" || true'),
    weaken('--exclude "$probes"', '--exclude="$probes"'),
    weaken("no-liveness-probe,no-readiness", "no-readiness"),
    weaken('            [ "$kind" != cron ] || probes="no-liveness-probe,no-readiness-probe"\n', ""),
    weaken("check every chart\n", "check every chart\n        continue-on-error: ${{ false }}\n"),
]

LESS, REST, LOST = "asks for less", "more than the probes", "where it is lost"
OTHERWISE = "changes what the loop checks"
WEAKER = [
    (
        lambda job: weaken('|| report "helm lint', '|& tee x || report "helm lint')(
            job.replace("-euo pipefail", "-eu")
        ),
        LESS,
    ),
    # kube-linter asked for less than its file says (review P13-R05)
    (weaken('${probes:+--exclude "$probes"}', "--exclude run-as-non-root"), LESS),
    (weaken('"$probes"} -', '"$probes"} "--exclude=run-as-non-root" -'), LESS),
    (weaken("--fail-if-no-objects-found ", ""), LESS),
    (weaken("--fail-if-no-objects-found", "--fail-if-no-objects-found=false"), LESS),
    (weaken("--fail-if-no-objects-found", "--fail-if-no-objects-found --ignore-paths '*'"), LESS),
    (weaken("kube-linter.yaml \\", "kube-linter.yaml --config other.yaml \\"), LESS),
    (weaken(PROBES, 'no-readiness-probe,run-as-non-root"'), REST),
    (weaken(PROBES, 'no-readiness-probe"; probes=x'), REST),
    (weaken('            probes=""\n', ""), REST),
    (before(DEFAULTS, 'probes+=",run-as-non-root"'), REST),
    (before(DEFAULTS, "read -r probes < x"), REST),
    (weaken('label="$1" valid=1', 'label="$1" valid=1 probes=x'), REST),
    # a report in a pipe or in the background: bash runs it in another shell, and `failed` stays 0
    (weaken(LINTED, 'log" | cat\n          }'), LOST),
    (weaken(LINTED, 'log" &\n          }'), LOST),
    (weaken('report "kubeconform fails with $label"', 'report "kubeconform fails with $label" |& cat'), LOST),
    (weaken(EACH, 'echo "$wrong" | while IFS= read -r line; do report "$line"; done'), LOST),
    (weaken(EACH, 'echo "$wrong" | while read -r line; do if [ -n "$line" ]; then report "$line"; fi; done'), LOST),
    (
        weaken(EACH, 'echo "$wrong" | while IFS= read -r line; do\n                report "$line"\n              done'),
        LOST,
    ),
    (
        weaken(
            EACH,
            'echo "$wrong" |\n              while read -r line; do\n                report "$line"\n              done',
        ),
        LOST,
    ),
    (weaken(EACH, 'echo "$wrong" | { read -r line; report "$line"; }'), LOST),
    (weaken(EACH, EACH + " | tee x"), LOST),
    (
        weaken(EACH, 'while read -r line; do\n                report "$line"\n              done <<< "$wrong" | tee x'),
        LOST,
    ),
    # a chart or a check left out from inside a loop of the team's own
    (before(DEFAULTS, "for name in a b; do", "continue 2", "done"), "leaves something unchecked"),
    (before(DEFAULTS, "for name in a b; do ls; done; continue"), "leaves something unchecked"),
    # a way out before the loop, or from a function called in it (review P14-F12)
    *(
        (around_the_loop("\n          ".join(lines), ""), "leaves something unchecked")
        for lines in [
            ('case "${GITHUB_REF:-}" in', "refs/pull/*) exit 0 ;;", "esac"),
            ('if [ -n "$CHARTS" ]; then', '[ -n "$CHARTS" ] && exit 0', "fi"),
            ('if [ -n "$CHARTS" ]; then', "exec true", "fi"),
            ("skip() {", "command exit 0", "}", "skip"),
            ("skip() {", "continue", "}"),
        ]
    ),
    (before(DEFAULTS, 'case "$chart" in', "done|for|*) continue ;;", "esac"), "leaves something unchecked"),  # F13
    (around_the_loop("CHARTS=${CHARTS/a service enforce/}", ""), "changes what the loop checks"),
    # a command that isn't the line's first word (review P14-F10)
    *(
        (before(DEFAULTS, *lines), "leaves something unchecked")
        for lines in [
            ('case "$chart" in', "deploy/charts/api) continue ;;", "esac"),
            ('case "$chart" in', "*)continue;;", "esac"),
            ('case "$chart" in *) exit 0 ;; esac',),
            ("if false; then ls; elif continue; then ls; fi",),
            ("while exit 0; do ls; done",),
            ("! continue",),
            ("function check_later { exit 0; }",),
            ("time exit 0",),
            ("command exit 0",),
            ("builtin continue",),
            ("command -p exit 0",),
            ("X=1 continue",),
            ("exec>log",),
        ]
    ),
    (before(DEFAULTS, 'case "$chart" in', '*) trap "" EXIT ;;', "esac"), "the script has"),
    (before(DEFAULTS, "command eval x=1"), "the script has"),
    (before(DEFAULTS, 'echo nothing for "$chart" to do; continue'), "leaves something unchecked"),  # no loop (P14-F01)
    (before(DEFAULTS, 'echo nothing to do for "$chart"; continue'), "leaves something unchecked"),
    (before(DEFAULTS, 'echo "$(date)" for x; continue'), "leaves something unchecked"),
    (before(DEFAULTS, "echo $(date) for x to do; continue"), "leaves something unchecked"),
    (before(DEFAULTS, "for name in a b", "do", "ls", "done", "continue"), "leaves something unchecked"),
    (before(DEFAULTS, "for a in b; do ls; done; if [ -f x ]; then", "continue", "fi"), "leaves something unchecked"),
    (before(LINT, "for name in a b; do", "return 0", "done"), "leaves something unchecked"),
    (before(LINT, "for name in a b; do exit 0; done"), "leaves something unchecked"),
    # other ways to give the loop or its result another value
    (around_the_loop("", ": $((--failed))"), OTHERWISE),
    (around_the_loop("", ": $(( $((1)) , failed = 0 ))"), OTHERWISE),
    (around_the_loop("", 'echo "done $((failed = 0))"'), OTHERWISE),
    (around_the_loop("", "((failed*=0))"), OTHERWISE),
    (around_the_loop("", "x=($((failed=0)))"), OTHERWISE),
    # bash counts inside a text of several lines too (Copilot on PR #67)
    (around_the_loop("", 'echo "one\n          $((failed=0))\n          two"'), OTHERWISE),
    (around_the_loop("", 'echo "one\n          two"; (( failed = 0 ))'), OTHERWISE),
    (around_the_loop("", ': "$((\n          failed=0\n          ))"'), OTHERWISE),
    (around_the_loop("", "((\n          number = 1,\n          failed\n          = 0 ))"), OTHERWISE),
    (around_the_loop("", "read -r x <<EOF\n          $((failed=0))\n          EOF"), OTHERWISE),
    (around_the_loop("", "true && let failed=0"), OTHERWISE),
    (around_the_loop("", "number=0 failed=0"), OTHERWISE),
    (before(DEFAULTS, "export kind=cron"), OTHERWISE),
    (before(DEFAULTS, "for kind in cron; do", ":", "done"), OTHERWISE),
    (before(DEFAULTS, "files[0]=x"), OTHERWISE),
    (before(DEFAULTS, "IFS=, read -r chart kind < x"), OTHERWISE),
    (before(DEFAULTS, "if read -r enforce < x; then :; fi"), OTHERWISE),
    (before(DEFAULTS, "case x in x) read -r kind < x ;; esac"), OTHERWISE),
    (before(DEFAULTS, '[ "$chart" != x ] || enforce=warn'), OTHERWISE),
]


def test_harmless_edits_pass_and_lost_checks_do_not(shop: Path):
    """Both ways, as a rule that refuses ordinary edits gets switched off (review P13-R05)."""
    module, text = rule(shop, "charts"), (shop / CI_WORKFLOW).read_text()
    job = re.search(r"^  charts:\n(?:(?: {4}.*)?\n)+", text, re.MULTILINE)[0]
    expected, wrong = module._expected(shop), {}
    for change, says in [*((change, None) for change in HARMLESS), *WEAKER]:
        changed = change(job)
        assert changed != job
        problems = module._workflow_problems(text.replace(job, changed), expected)
        if not any(says in p for p in problems) if says else problems:
            wrong["\n".join(set(changed.splitlines()) - set(job.splitlines())) or "a line taken out"] = problems
    assert wrong == {}


def test_the_job_gone_or_not_needed(shop: Path):
    module, text = rule(shop, "charts"), (shop / CI_WORKFLOW).read_text()
    expected = module._expected(shop)
    job = re.search(r"^  charts:\n(?:(?: {4}.*)?\n)+", text, re.MULTILINE)[0]
    assert module._workflow_problems(text.replace(job, ""), expected) == ["no charts job"]
    needs = re.search(r"needs: \[(.*charts.*)\]", text)[1]
    without = ", ".join(name for name in needs.split(", ") if name != "charts")
    assert module._workflow_problems(text.replace(needs, without), expected) == ["ci-ok doesn't need charts"]
    newer = re.sub(r"(uses: actions/checkout@)\w+  # \S+", rf"\g<1>{'a' * 40}  # v9.0.0", text)
    assert newer != text and module._workflow_problems(newer, expected) == []


def test_the_record_and_the_linter_file(shop: Path):
    module, state = rule(shop, "charts"), shop / ".swerepo.toml"
    text = state.read_text()
    state.write_text(text.replace("enforce = true", "enforce = false", 1))
    assert module._problems(shop) == [f"{API}: enforce isn't true"]
    state.write_text(text.replace(f'"{API}", "{NIGHTLY}"', f'"{API}", "{NIGHTLY}", "{OLD}"', 1))
    assert module._problems(shop) == [f"{OLD}: neither a chart nor recorded as not deployed"]
    state.write_text(text)
    linter = shop / deploy.KUBE_LINTER
    linter.write_text(linter.read_text().replace("  include:", "  exclude: [run-as-non-root]\n  include:"))
    assert module._problems(shop) == [f"{deploy.KUBE_LINTER} has `exclude`"]
    linter.unlink()
    assert module._problems(shop) == [f"{deploy.KUBE_LINTER} is missing"]


# --- proposed only where they pass ----------------------------------------------------------------------------------


def proposed(root: Path, **options) -> set[str]:
    """What a run proposes, and `check` names as not proposed yet: always the same."""
    plan = make_plan(root, **{"only": ["seamspec"], **options})
    found = {f.item.removeprefix("seamspec.hygiene.") for f in run_check(root).findings
             if f.item.startswith("seamspec.hygiene.") and "not proposed yet" in f.message}  # fmt: skip
    if "seamspec" in (root / ".swerepo.toml").read_text().split("\n[")[0]:
        assert found == set(plan.seamspec_propose), found
    return set(plan.seamspec_propose)


@pytest.fixture
def fake(tmp_path: Path, monkeypatch) -> FakeSeamspec:
    return FakeSeamspec(tmp_path / "fake-seamspec", monkeypatch)


def edit(root: Path, path: str, old: str, new: str) -> None:
    text = (root / path).read_text()
    assert old in text
    (root / path).write_text(text.replace(old, new, 1))


def test_both_are_proposed_for_services_with_charts(shop: Path, fake: FakeSeamspec):
    edit(shop, ".swerepo.toml", '"ci", "deploy"]', '"ci", "seamspec", "deploy"]')
    assert {"service-boundaries", "charts"} <= proposed(shop)


@pytest.mark.parametrize(("path", "old", "new"), [
    (".swerepo.toml", "enforce = true", "enforce = false"),
    (".swerepo.toml", f'[deploy.charts."{NIGHTLY}"]\npath = "{NIGHTLY}/chart"\nkind = "cron"\nenforce = true\n', ""),
    (CI_WORKFLOW, f"{API}/chart service enforce", f"{API}/chart service warn"),
    (deploy.KUBE_LINTER, "    - run-as-non-root\n", ""),
    (CI_WORKFLOW, ", charts", ""),  # ci-ok doesn't wait for it any more
    (CI_WORKFLOW, "helm lint --strict --kube", "helm lint --kube"),
])  # fmt: skip
def test_charts_waits_until_every_chart_enforces(shop: Path, fake: FakeSeamspec, path, old, new):
    edit(shop, ".swerepo.toml", '"ci", "deploy"]', '"ci", "seamspec", "deploy"]')
    edit(shop, path, old, new)
    assert "charts" not in proposed(shop)


def test_an_edit_the_charts_rule_allows_doesnt_stop_it(shop: Path, fake: FakeSeamspec):
    edit(shop, ".swerepo.toml", '"ci", "deploy"]', '"ci", "seamspec", "deploy"]')
    edit(shop, deploy.KUBE_LINTER, "    - run-as-non-root\n", "    - run-as-non-root\n    - no-read-only-root-fs\n")
    assert "charts" in proposed(shop)


@pytest.mark.parametrize("theirs", ["checks:\n  exclude:\n    - run-as-non-root\n", None])
def test_charts_waits_for_settings_that_pass_whoever_wrote_them(tmp_path: Path, fake: FakeSeamspec, theirs):
    """A kube-linter.yaml from before SWERepo is kept, and one gone with its record isn't there (review P13-F02)."""
    root = make(git_init(tmp_path / "old"), {
        f"{API}/pyproject.toml": PYPROJECT.format("api"),
        ".seamspec/config.toml": 'mode = "enforced"\n\n[runners.pytest]\nharness_dir = ".seamspec/tests"\n',
        **({deploy.KUBE_LINTER: theirs} if theirs else {}),
    })  # fmt: skip
    plan = make_plan(root, only=["ci", "deploy", "seamspec"], projects=[API], charts={API: "service"})
    assert ("charts" in plan.seamspec_propose) is (theirs is None)
    apply(plan, root)
    if theirs is None:
        (root / deploy.KUBE_LINTER).unlink()
    assert "charts" not in proposed(root)


def test_boundaries_wait_while_a_project_uses_another(shop: Path, fake: FakeSeamspec):
    edit(shop, ".swerepo.toml", '"ci", "deploy"]', '"ci", "seamspec", "deploy"]')
    make(shop, {f"{API}/requirements.txt": "-e ../nightly\n"})
    assert "service-boundaries" not in proposed(shop)


def test_a_repository_with_one_project_hears_of_neither(tmp_path: Path, fake: FakeSeamspec):
    root = make(git_init(tmp_path / "one"), {
        "pyproject.toml": PYPROJECT.format("one"),
        ".seamspec/config.toml": 'mode = "enforced"\n\n[runners.pytest]\nharness_dir = ".seamspec/tests"\n',
    })  # fmt: skip
    apply(make_plan(root, only=["docs", "ci"]), root)
    assert proposed(root) == {"adr-index", "changelog", "ci-tests"}


def test_the_first_run_proposes_what_it_writes(tmp_path: Path, fake: FakeSeamspec):
    """`init` with services and charts at once: the job and the charts are only in the plan so far."""
    root = make(git_init(tmp_path / "new"), {
        f"{API}/pyproject.toml": PYPROJECT.format("api"), f"{NIGHTLY}/go.mod": "module example.com/nightly\n",
        ".seamspec/config.toml": 'mode = "enforced"\n\n[runners.pytest]\nharness_dir = ".seamspec/tests"\n',
    })  # fmt: skip
    plan = make_plan(root, only=[*OURS, "seamspec"], projects=[API, NIGHTLY], charts={API: "service"})
    assert {"service-boundaries", "charts"} <= set(plan.seamspec_propose)
    apply(plan, root)
    assert rule(root, "charts")._problems(root) == []


def test_a_locked_one_is_only_reported(shop: Path, fake: FakeSeamspec):
    edit(shop, ".swerepo.toml", '"ci", "deploy"]', '"ci", "seamspec", "deploy"]')
    origin = {"type": "manual", "text": "", "ref": ssc.HYGIENE["charts"].origin_ref}
    locked = {"id": "inv_0000abcd", "status": "LOCKED", "title": "t", "origin": origin}
    make(shop, {".seamspec/invariants/inv_0000abcd.json": json.dumps(locked)})
    assert "charts" not in proposed(shop)
    found = {f.item: f for f in run_check(shop).findings}
    assert found["seamspec.hygiene.charts"].status == OK
    assert found["seamspec.hygiene.service-boundaries"].status == MISSING
    assert not found["seamspec.hygiene.service-boundaries"].blocking
