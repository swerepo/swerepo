"""Hygiene rule (SWERepo, hygiene/charts@1): CI still checks every Helm chart, and `ci-ok` still depends on it, so a
chart's limits, probes and non-root user can't quietly stop being required.

- `.swerepo.toml`: every project (the listed ones that aren't shared, and the root's) has a chart
  under `[deploy.charts]` or is in `[deploy] not_deployed`, and every chart has `enforce = true`.
- `.github/workflows/swerepo-ci.yml`: the `charts` job checks each of those charts as recorded, as one that fails the
  job, with its own values and then with each other values file: `helm lint --strict`, `kubeconform -strict` and
  `kube-linter lint` with SWERepo's settings, each reporting its failure, and the script ends with the result. Neither
  the job nor the step is switched off or allowed to fail, no `set +e`, no other shell, and `ci-ok`'s `needs:` names
  the job (`hygiene/ci-tests` holds `ci-ok` to failing when a job fails).
- `.github/swerepo/kube-linter.yaml` includes each required check, with no `exclude` and no `ignorePaths`.

It guards the check and doesn't render the charts: Helm may not be installed where this runs. Read as text, not
parsed as YAML: action pins, tool versions, comments and the order of jobs don't matter. Standard library and pytest
only.
"""

import re
import tomllib
from pathlib import Path

# The repository root holds .seamspec/config.toml, wherever SeamSpec keeps this file (.seamspec/proposed/<id>/ while
# proposed, .seamspec/tests/ once locked, or a copy of the staged tree).
ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".seamspec" / "config.toml").is_file())

# --- the reading, the same as SWERepo's own (swerepo/chartrule.py) ----------------------------------------------------

WORKFLOW = ".github/workflows/swerepo-ci.yml"
LINTER = ".github/swerepo/kube-linter.yaml"
JOB = re.compile(r"^  (?P<name>[A-Za-z0-9_-]+):\s*(?:#.*)?$")
OFF = re.compile(r"^\s*if:\s*(?:\$\{\{\s*)?[\'\"]?false[\'\"]?\s*(?:\}\})?\s*(?:#.*)?$", re.IGNORECASE)
ERREXIT_OFF = re.compile(r"\bset\b[^;&|]*(?:\s\+[A-Za-z]*e|\+o\s+errexit)")  # `set +e`, `set +eu`, `set +o errexit`
READ_ONLY = re.compile(r"\bset\b[^;&|]*(?:\s-[A-Za-z]*n|-o\s+noexec)")  # `set -n`: the shell reads and runs nothing
PIPEFAIL = re.compile(r"^set\s(?:[^;&|]*\s)?-\w*o\s+pipefail(?=[\s;]|$)")
SHELL = re.compile(r"^\s*shell:\s*(?P<shell>.*?)\s*(?:#.*)?$")
NEEDS_INLINE = re.compile(r"^    needs:\s*\[(?P<items>[^\]]*)\]")
NEEDS_BLOCK = re.compile(r"^    needs:\s*(?:#.*)?$")
NEEDS_ITEM = re.compile(r"^      -\s+(?P<name>[A-Za-z0-9_-]+)\s*(?:#.*)?$")
STEP = re.compile(r"^      - ")
MAY_FAIL = re.compile(r"^\s*continue-on-error:(?!\s*(?:\$\{\{\s*)?[\'\"]?false[\'\"]?\s*(?:\}\})?\s*(?:#.*)?$)",
                      re.IGNORECASE)  # fmt: skip
# a step's `if:` that never leaves it out of a job that runs: a skipped job fails `ci-ok`, a skipped step doesn't
ALWAYS = re.compile(
    r"^\s*if:\s*[\'\"]?(?:\$\{\{\s*)?(?:always\(\)|!\s*cancelled\(\)|success\(\)|true)\s*(?:\}\})?[\'\"]?\s*(?:#.*)?$"
)
# what the step's script must still hold: each tool with a failure that counts, and how a failure reaches the result
TOOLS = {
    "helm lint --strict": re.compile(r"^helm lint (?:.* )?--strict .*\|\| report \S"),
    "kubeconform -strict": re.compile(r"^kubeconform (?:.* )?-strict .*\|\| valid=0$"),
    "kube-linter lint": re.compile(rf"^kube-linter lint .*--config {re.escape(LINTER)} .*\|\| report \S"),
}
REPORT, CHECK, ENFORCED = "report() {", "check() {", 'if [ "$enforce" = enforce ]; then'
LOOP, FILES = "while read -r chart kind enforce files; do", 'for file in "$chart"/values-*.yaml $files; do'
RESULT = 'exit "$failed"'
# and what each of these lines is inside of: the same line in a condition, a function or quoted text may never run
KEPT = {
    REPORT: (),
    ENFORCED: (REPORT,),
    "failed=1": (REPORT, ENFORCED),
    CHECK: (),
    'elif [ "$valid" = 0 ]; then': (CHECK,),
    LOOP: (),
    "check values.yaml": (LOOP,),
    FILES: (LOOP,),
    'check "$file" --values "$file"': (LOOP, FILES),
    'done <<< "$CHARTS"': (),
    RESULT: (),
}
RENDER = re.compile(r"^if ! helm template .*; then$")
# a tool's own failure is what's reported: nothing after it answers first, but for a pipe under `set -o pipefail`
_ALONE = r"(?:[^;&|]|[<>]&|&>|(?<!\|)\|(?!\|)&?)*"
GUARDED = re.compile(rf"^(?P<tool>{_ALONE})(?:\|\| (?:report\b|valid=0$)|; then$)")
# where a chart or its rest may be left out, each only after a report
LEFT_OUT = ('if [ ! -f "$chart/Chart.yaml" ]; then', "if ! dependencies; then")
AT_START = r"(?:^|[;&|({]\s*|\b(?:then|else|do)\s+)"
CUT_SHORT = re.compile(rf"{AT_START}(?:return|continue|break|exit|exec)\b")
A_LOOP = re.compile(r"\b(?:while|until|for|select)\b.*?\bdo\b")
REPLACED = re.compile(rf"{AT_START}(?:alias|trap|eval)\b")
# a command's first word, after `if`, `while`, `!` and the like
FIRST = rf"(?:{AT_START}|\)\s*)(?:(?:while|until|if|elif|time|command|builtin|!)\s+)*"
_VALUE = r"\w+\+?=[^\s;&|]*\s+"
FOR_ONE = re.compile(rf"({FIRST})(?:{_VALUE})+(?!\w+\+?=)(?=[^\s;&|<>])")  # `chart=x command`: only for that command
READ = "CHARTS|chart|kind|enforce|files|failed|valid|probes"  # what the loop and its result are read from
CHANGED = re.compile(
    rf"{FIRST}(?:(?:{_VALUE})*(?P<set>{READ})(?:\[[^\]]*\])?\+?="
    rf"|(?:read|unset|local|declare|typeset|mapfile|readarray|printf\s+-v|for(?=(?P<each>\s+\w+)))\b(?P<named>[^;&|<>]*)"
    rf"|(?:export|readonly)\b(?P<given>[^;&|<>]*))"
)
COUNTED = re.compile(rf"\b({READ})\s*(?:(?:[-+*/%&^|]|<<|>>)?=(?!=)|\+\+|--)|(?:\+\+|--)\s*({READ})\b")
HERE_TEXT, HERE_COUNTS = "<<'", "<<"  # a here-document whose `$(( ))` is only text (`<<'EOF'`), and one where it counts
LET = re.compile(rf"{FIRST}let\b")
TO_FAIL = re.compile(rf"({FIRST})(?:failed=1|valid=0)(?=[\s;&|]|$)")  # may only fail the job, so anyone may
FUNCTION = re.compile(r"^(?:function\s+([\w-]+)|([\w-]+)\s*\(\s*\))")
# the probes, and nothing else, left out for scheduled jobs, and asked of the next chart again
_PROBE = r"no-(?:liveness|readiness)-probe"
CRON_ONLY = re.compile(rf"^\[ \"\$kind\" != cron \] \|\| probes=([\"\']?){_PROBE}(?:,{_PROBE})*\1$")
NO_PROBES = re.compile(r"^probes=(?:\"\"|\'\')?$")
LEAVES_OUT = re.compile(r"\$\{probes:\+--exclude[ =]\"?\$probes\"?\}")
# `report` in a pipe or in the background runs in a shell of its own, and what it finds is lost with it
_REPORTS = r"report(?=[\s;]|$)"
_REST = r"(?:[^;&|]|[<>]&|&>)*(?:\|(?!\|)|(?<![<>])&(?![&>]))"  # the rest of a command that a pipe or `&` follows
_INTO = r"(?<!\|)\|(?!\|)&?\s*"
_BLOCK = r"(?:(?:while|until|for|if|case)\b|\{(?=\s|$))"
REPORTS = re.compile(FIRST + _REPORTS)
PIPED = re.compile(
    rf"{FIRST}{_REPORTS}{_REST}|{_INTO}{_REPORTS}|{_INTO}{_BLOCK}(?:(?!\bdone\b|\s\}}).)*{FIRST}{_REPORTS}"
    rf"|{FIRST}{_REPORTS}.*(?:\b(?:done|fi|esac)\b|\s\}}){_REST}"
)
PIPED_BLOCK = re.compile(_INTO + _BLOCK)
PIPED_END = re.compile(rf"^(?:done\b|fi\b|esac\b|\}}){_REST}")
REQUIRED = ("cpu-requests-and-limits", "memory-requests-and-limits", "no-liveness-probe", "no-readiness-probe",
            "run-as-non-root")  # fmt: skip
CUSTOM = {
    "cpu-requests-and-limits": ("template: cpu-requirements", "lowerBoundMillis: 0", "upperBoundMillis: 0"),
    "memory-requests-and-limits": ("template: memory-requirements", "lowerBoundMB: 0", "upperBoundMB: 0"),
}
OPT_OUT = re.compile(r"^\s*(?:-\s+)?[\'\"]?(exclude|ignorePaths)[\'\"]?\s*:")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _jobs(text: str) -> dict[str, list[str]]:
    """Each job's lines, by name: the jobs under `jobs:`, at two spaces."""
    jobs: dict[str, list[str]] = {}
    current, inside = None, False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" "):
            inside, current = line.rstrip().startswith("jobs:"), None
            continue
        match = JOB.match(line) if inside else None
        if match:
            current = match["name"]
            jobs[current] = []
        elif current is not None:
            jobs[current].append(line)
    return jobs


def _defaults(lines: list[str], indent: int) -> list[str]:
    """The lines of a `defaults:` key at `indent` spaces: the workflow's (0) or a job's (4)."""
    found: list[str] = []
    inside = False
    for line in lines:
        if line.strip() and _indent(line) <= indent:
            inside = _indent(line) == indent and line.strip().startswith("defaults:")
        elif inside:
            found.append(line)
    return found


def _job_keys(lines: list[str]) -> list[str]:
    """The job's own keys (four spaces), not those of its steps."""
    return [line for line in lines if _indent(line) == 4]


def _steps(lines: list[str]) -> list[list[str]]:
    """The job's steps: each from its `- ` at six spaces to the next one, or the end of `steps:`."""
    steps: list[list[str]] = []
    inside = False
    for line in lines:
        if _indent(line) <= 4:
            inside = line.strip().startswith("steps:")
            continue
        if inside and STEP.match(line):
            steps.append(["        " + line[8:]])  # `- key: value` read as the step's first key, at eight spaces
        elif inside and steps:
            steps[-1].append(line)
    return steps


def _commands(step: list[str]) -> list[str]:
    """The shell commands a step runs, without their comments: `run: …`, or a `run: |` block's lines; a folded `run: >`
    block is one command."""
    commands: list[str] = []
    for i, line in enumerate(step):
        key = line.strip()
        if _indent(line) != 8 or not key.startswith("run:"):
            continue
        value = key[4:].strip()
        if value and value[0] not in "|>":
            commands += _whole([value])
            continue
        block = []
        for later in step[i + 1 :]:
            if _indent(later) <= 8:
                break
            block.append(later.strip())
        if value.startswith(">"):
            block = [" ".join(block)]
        commands += _whole(block)
    return commands


def _whole(lines: list[str]) -> list[str]:
    """Each command on one line, without its comment: a line ending in `\\` goes on with the next, but not when the
    `\\` is in a comment or in single quotes."""
    commands: list[str] = []
    text: list[str] = []
    begun = ending = ""
    for line in lines:
        if ending:
            commands.append(line)
            ending = "" if line == ending else ending
            continue
        line = f"{begun} {line}" if begun else line
        now = list(text)
        bare, end = _outside_text(line, now)
        if end == len(line) and (len(line) - len(line.rstrip("\\"))) % 2 and now[-1:] != ["'"]:
            begun = line[:-1].rstrip()
            continue
        text, begun, ending = now, "", _here_document(line, bare)
        commands.append(line[:end].rstrip())
    return [*commands, begun] if begun else commands


def _here_document(line: str, bare: str) -> str:
    """The word that ends the here-document `line` starts, or ""."""
    here = re.search(r"(?<!<)<<-?(?!<)\s*(\S+)", line if "<<" in bare else "")
    return here[1].strip("'\"\\") if here else ""


def _shell_ok(lines: list[str]) -> bool:
    """No `shell:` other than GitHub's own `bash` or `sh` (both stop at the first failing command)."""
    return all(m["shell"].strip("'\"") in ("bash", "sh") for line in lines if (m := SHELL.match(line)))


def _needs(lines: list[str]) -> list[str]:
    for i, line in enumerate(lines):
        if match := NEEDS_INLINE.match(line):
            return [item.strip().strip("'\"") for item in match["items"].split(",") if item.strip()]
        if NEEDS_BLOCK.match(line):
            names = []
            for later in lines[i + 1 :]:  # the list ends where `needs:` ends
                item = NEEDS_ITEM.match(later)
                if item is None:
                    break
                names.append(item["name"])
            return names
    return []


def _listed_charts(step: list[str]) -> dict[str, list[str]]:
    """The charts the step checks, by folder: the words after it on its line of `CHARTS: |`."""
    found: dict[str, list[str]] = {}
    for i, line in enumerate(step):
        if re.match(r"^\s*CHARTS:\s*\|", line):
            for later in step[i + 1 :]:
                if _indent(later) <= _indent(line):
                    break
                path, *words = later.split()
                found[path] = words
    return found


def _outside_text(line: str, text: list[str]) -> tuple[str, int]:
    """`line` without what is in quotes, parentheses or a comment, and where its comment starts (else its length);
    `text`, those still open, is kept up to date."""
    found, i = "", 0
    while i < len(line):
        char, inside = line[i], text[-1] if text else ""
        if char == "\\" and inside != "'":
            i += 2
            continue
        if not text:
            found += char
        if inside in ("'", '"') and char == inside or (inside == "(" and char == ")"):
            text.pop()
            found += "" if text else char
        elif inside == "'":
            pass
        elif inside == '"':
            if line.startswith("$(", i):
                text.append("(")
                i += 1
        elif char in "'\"(":
            text.append(char)
        elif char == "#" and (i == 0 or line[i - 1].isspace()):
            return (found.rstrip("#").rstrip() if not text else found), i
        i += 1
    return found.strip(), len(line)


def _places(commands: list[str]) -> list[tuple[str, tuple[str, ...]]]:
    """Each command outside quoted text, with what is open around it: the lines that start the loops, conditions and
    functions it is in, and any text (its open quotes and parentheses), here-document or `&&` that takes it in."""
    found: list[tuple[str, tuple[str, ...]]] = []
    blocks: list[str] = []
    text: list[str] = []
    ending = waiting = here = ""
    for line in commands:
        if ending:
            found.append(("", (*blocks, here)))
            ending = "" if line == ending else ending
            continue
        around = [*(["".join(text)] if text else []), *([waiting] if waiting else [])]
        first = not text  # whether the next word is a command's first
        bare, _ = _outside_text(line, text)
        place = None
        for word in re.findall(r"[;&|]+|[^\s;&|]+", bare):
            closes = first and word in ("fi", "done", "esac", "}", "elif", "else")
            if closes and blocks:
                blocks.pop()
            if place is None and (not closes or word in ("elif", "else")):
                place = (*blocks, *around)
            if first and word in ("if", "while", "until", "for", "case", "select", "{", "elif", "else"):
                blocks.append(line)
            first = word[0] in ";&|" or word in ("then", "do", "else", "elif", "if", "while", "until", "{", "!") or (
                word.endswith(")"))  # fmt: skip
        found.append((bare, (*blocks, *around) if place is None else place))
        waiting = bare[-2:].strip() if not text and bare.endswith(("&&", "|")) else ""
        ending = _here_document(line, bare)
        here = HERE_TEXT if re.search(r"(?<!<)<<-?(?!<)\s*[\\'\"]", line) else HERE_COUNTS
    return found


def _counted(commands: list[str], placed: list[tuple[str, tuple[str, ...]]]) -> list[set[str]]:
    """For each line, which of the names in READ it gives another value by counting: in `$(( ))` or `(( ))` where bash
    reads them, over several lines too, or after `let`. In double quotes and in a here-document only `$(( ))` is read,
    in single quotes nothing is, and what `$( )` or `( )` counts stays in there."""
    counted = []
    text, depth = "", 0  # of the arithmetic still open, and its open parentheses
    for line, (bare, place) in zip(commands, placed, strict=True):
        texts = [line] if LET.search(bare) else []
        opened = next((around for around in place if around and not around.strip("'\"(")), "")
        start = at = 0
        if depth:
            at, depth = _closed(line, 0, depth)
            start, text, opened = at, f"{text}\n{line[:at]}", opened.removesuffix("((")
            texts.append(text)
        for match in re.finditer(r"\$?\(\(", line):
            if depth or HERE_TEXT in place or match.start() < at:
                continue
            inside, before = list(opened), re.sub(r"(?<=\w=)\(", " ", line[start : match.start()])  # not in an array's
            _, end = _outside_text(before, inside)
            if end < len(before):
                break  # the rest is a comment
            dollar = match[0][0] == "$" and (len(before) - len(before.rstrip("\\"))) % 2 == 0
            if not dollar if HERE_COUNTS in place else {"'", "("} & set(inside) or (inside and not dollar):
                continue
            at, depth = _closed(line, match.end(), 2)
            text = line[match.end() : at]
            texts.append(text)
        counted.append({match[1] or match[2] for text in texts for match in COUNTED.finditer(text)})
    return counted


def _closed(line: str, at: int, depth: int) -> tuple[int, int]:
    """Where in `line`, from `at`, the open parentheses close, and how many are open still."""
    while at < len(line) and depth:
        depth += {"(": 1, ")": -1}.get(line[at], 0)
        at += 1
    return at, depth


def _changes(bare: str) -> set[str]:
    """Which of the names in READ a line, outside its text, gives another value than one that can only fail the job."""
    bare = TO_FAIL.sub(r"\1", FOR_ONE.sub(r"\1", bare))
    found: set[str] = set()
    for match in CHANGED.finditer(bare):
        found |= {match["set"]} if match["set"] else set()
        found |= set(re.findall(rf"(?<=\s)({READ})(?=\+?=|\s|$)", match["each"] or match["named"] or ""))
        found |= set(re.findall(rf"(?<=\s)({READ})(?=\+?=)", match["given"] or ""))
    return found


def _reports_lost(commands: list[str], placed: list[tuple[str, tuple[str, ...]]]) -> list[str]:
    """The lines whose `report` runs in a pipe or in the background: its `failed=1` never reaches the result."""
    around = dict(zip(commands, (place for _, place in placed), strict=True))
    lost = []
    for number, (line, (bare, place)) in enumerate(zip(commands, placed, strict=True)):
        if REPORTS.search(bare) or re.search(_INTO + _REPORTS, bare):
            blocks = [block for block in place if block in around]
            into = any(PIPED_BLOCK.search(_outside_text(block, [])[0]) or "|" in around[block] for block in blocks)
            if into or "|" in place or PIPED.search(bare):
                lost.append(line)
        elif PIPED_END.match(bare):
            start = number
            while start and len(placed[start - 1][1]) > len(place):
                start -= 1
            if any(REPORTS.search(inner) for inner, _ in placed[start:number]):
                lost.append(line)
    return lost


def _cut_short(bare: str, place: tuple[str, ...]) -> bool:
    """Whether the line leaves the script, a function or a loop, other than one of the team's own that it is in."""
    for match in CUT_SHORT.finditer(bare):
        before, word = bare[: match.end()], re.split(r"\W+", match[0])[-1]
        if word == "return" and FUNCTION.match(bare):
            continue
        if word in ("break", "continue") and not re.match(r"\s+[^\s;&|}]", bare[match.end() :]):
            loops = [block for block in place if A_LOOP.search(_outside_text(block, [])[0])]
            if len(A_LOOP.findall(before)) > len(re.findall(r"\bdone\b", before)) or (
                loops and loops[-1] not in (LOOP, FILES)
            ):
                continue
        return True
    return False


def _never_reached(commands: list[str]) -> list[str]:
    """What keeps the loop from checking every recorded chart, or a failure from the result (Copilot on PR #64)."""
    problems = []
    placed = _places(commands)
    kept = {(line, place) for line, (_, place) in zip(commands, placed, strict=True)}
    for line, (_, place) in zip(commands, placed, strict=True):
        if line in KEPT and place != KEPT[line] and not (line == "failed=1" and (line, KEPT[line]) in kept):
            problems.append(f"`{line}` is moved, or doesn't always run")
    functions = [match[1] or match[2] for bare, _ in placed if (match := FUNCTION.match(bare))]
    if any(functions.count(name) != 1 for name in ("report", "check")) or {
        "helm", "kubeconform", "kube-linter", "jq", "read", "exit"} & set(functions):  # fmt: skip
        problems.append("the script replaces a command it relies on")
    problems += [f"`{line}` reports in a pipe or in the background, where it is lost"
                 for line in _reports_lost(commands, placed)]  # fmt: skip
    counted = _counted(commands, placed)
    own: dict[str, set[str]] = {}  # the variables each of the team's own functions keeps to itself
    probes = False  # whether they are asked of every chart again before a scheduled job leaves them out
    for number, (line, (bare, place)) in enumerate(zip(commands, placed, strict=True)):
        reports = RENDER.match(line) or line in LEFT_OUT or line == 'elif [ "$valid" = 0 ]; then'
        if reports and not "".join(commands[number + 1 : number + 2]).startswith("report "):
            problems.append(f"`{line}` reports nothing")
        if REPLACED.search(bare):
            problems.append(f"the script has `{line}`")
        if _cut_short(bare, place) and (not place or place[0] in (REPORT, CHECK, LOOP)):
            rendered = place[:1] == (CHECK,) and len(place) == 2 and RENDER.match(place[1]) and line == "return 0"
            skipped = line == "continue" and place in [(LOOP, left_out) for left_out in LEFT_OUT]
            blank = line == '[ -n "$chart" ] || continue' and place == (LOOP,)
            if not (rendered or skipped or blank or line == RESULT):
                problems.append(f"`{line}` leaves something unchecked")
        function = place[0] if place else line
        changed = _changes(bare) | counted[number]
        if FUNCTION.match(function) and function not in (REPORT, CHECK):
            for match in re.finditer(rf"{FIRST}local\s([^;&|]*)", bare):
                own.setdefault(function, set()).update(re.findall(r"(?<![\w=$])\w+", match[1]))
            changed -= own.get(function, set()) - {"CHARTS", "failed"}
        elif function == CHECK and line.startswith("local "):
            changed.discard("valid")
        if "probes" in changed:
            probes = probes or (NO_PROBES.match(line) is not None and place == (LOOP,))
            if not (NO_PROBES.match(line) or (CRON_ONLY.match(line) and place == (LOOP,) and probes)):
                problems.append("the probes are left out for more than scheduled jobs, or more than the probes is")
            changed.discard("probes")
        started = number < commands.index(LOOP) if LOOP in commands else True
        first = line == "failed=0" and not place and started
        if changed and not first and line != LOOP:
            problems.append(f"`{line}` changes what the loop checks, or its result")
    return problems


def _script_problems(commands: list[str]) -> list[str]:
    placed = _places(commands)
    pipefail = any(place == () and PIPEFAIL.match(bare) for bare, place in placed) and not any(
        re.search(r"\+\w*o\s+pipefail", bare) for bare, _ in placed)  # fmt: skip

    def counts(bare: str) -> bool:
        guarded = GUARDED.match(bare)
        return guarded is not None and (pipefail or "|" not in guarded["tool"])

    def whole(line: str) -> bool:
        """kube-linter asks for all of its file's checks, of objects that are there."""
        asked = LEAVES_OUT.sub("", line.partition("|| report")[0])
        return not line.startswith("kube-linter ") or (
            re.search(r"\s--fail-if-no-objects-found(?=\s|$)", asked) is not None
            and asked.count("--config") == 1 and not re.search(r"--(?:exclude|ignore-paths)\b", asked))  # fmt: skip

    problems = [f"{name} is gone, asks for less, or its failure doesn't count" for name, pattern in TOOLS.items()
                if not any(pattern.match(line) and whole(line) and counts(bare) and place == (CHECK,)
                           for line, (bare, place) in zip(commands, placed, strict=True))]  # fmt: skip
    problems += [f"`{line}` hides a failure" for line, (bare, _) in zip(commands, placed, strict=True)
                 if RENDER.match(line) and not counts(bare)]  # fmt: skip
    problems += [f"the script lost `{line}`" for line in KEPT if line not in commands]
    problems += _never_reached(commands)
    exits = [line for line, (bare, _) in zip(commands, placed, strict=True) if re.match(r"^exit\b", bare)]
    if exits != [RESULT] or commands[-1] != RESULT or sum(bare == "failed=0" for bare, _ in placed) != 1:
        problems.append("the script doesn't end with its result")
    if any(ERREXIT_OFF.search(bare) for bare, _ in placed):
        problems.append("the script goes on after a failing command (set +e)")
    if any(READ_ONLY.search(bare) for bare, _ in placed):
        problems.append("the script runs nothing (set -n)")
    return problems


def _workflow_problems(text: str, expected: dict[str, tuple[str, set[str]]]) -> list[str]:
    jobs = _jobs(text)
    lines = jobs.get("charts")
    if lines is None:
        return ["no charts job"]
    problems = [] if "charts" in _needs(jobs.get("ci-ok", [])) else ["ci-ok doesn't need charts"]
    steps = [step for step in _steps(lines) if _listed_charts(step)]
    if len(steps) != 1:
        return [*problems, "no step checks the charts"]
    step = steps[0]
    keys = [*_job_keys(lines), *(line for line in step if _indent(line) == 8)]
    if any(OFF.match(line) for line in keys):
        problems.append("charts is switched off")
    elif any(line.strip().startswith("if:") and not ALWAYS.match(line) for line in step if _indent(line) == 8):
        problems.append("the step that checks the charts may be skipped")
    if any(MAY_FAIL.match(line) for line in keys):
        problems.append("charts is allowed to fail")
    shells = (_defaults(text.splitlines(), 0), _defaults(lines, 4), step)
    if not all(_shell_ok(found) for found in shells):
        problems.append("charts runs in another shell")
    listed = _listed_charts(step)
    for path, (kind, values) in expected.items():
        words = listed.get(path)
        if words is None:
            problems.append(f"{path} isn't checked")
        elif words[:2] != [kind, "enforce"] or not values <= set(words[2:]):
            problems.append(f"{path} isn't checked as recorded")
    return problems + _script_problems(_commands(step))


def _linter_problems(text: str) -> list[str]:
    lines = [line for raw in text.splitlines() if (line := re.sub(r"(?:^|\s)#.*", "", raw).rstrip())]
    problems = [f"{LINTER} has `{match[1]}`" for line in lines if (match := OPT_OUT.match(line))]
    included: set[str] = set()
    blocks: dict[str, list[str]] = {}
    reading, name = False, ""
    for line in (line.strip() for line in lines):
        if line in ("include:", "customChecks:"):
            reading = line == "include:"
        elif reading and (match := re.fullmatch(r"- [\'\"]?([\w-]+)[\'\"]?", line)):
            included.add(match[1])
        elif match := re.fullmatch(r"- name: [\'\"]?([\w-]+)[\'\"]?", line):
            reading, name = False, match[1]
            blocks[name] = []
        elif name:
            blocks[name].append(line)
    problems += [f"{LINTER} doesn't include {check}" for check in REQUIRED if check not in included]
    for check, params in CUSTOM.items():
        wanted = (*params, "requirementsType: any", "- DeploymentLike")
        if not all(line in blocks.get(check, []) for line in wanted):
            problems.append(f"{LINTER} asks less of {check}")
    return problems


# --- the rule ---------------------------------------------------------------------------------------------------------


def _toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}


def _python(folder: Path, *, any_pyproject: bool) -> bool:
    """Whether `folder` holds a Python project: a `[project]` or `[tool.poetry]` table (or, for a listed folder, any
    `pyproject.toml`), a `poetry.lock`, a `requirements.txt` or a `setup.py`."""
    if any_pyproject and (folder / "pyproject.toml").is_file():
        return True
    pyproject = _toml(folder / "pyproject.toml")
    tool = pyproject.get("tool")
    if isinstance(pyproject.get("project"), dict) or (isinstance(tool, dict) and isinstance(tool.get("poetry"), dict)):
        return True
    return any((folder / name).is_file() for name in ("poetry.lock", "requirements.txt", "setup.py"))


def _cargo_members(root: Path) -> list[str]:
    """The folders of the root Cargo workspace's member crates: `[workspace] members` (globs) less `exclude`."""
    workspace = _toml(root / "Cargo.toml").get("workspace")
    if not isinstance(workspace, dict):
        return []

    def folders(key: str) -> set[str]:
        globs = workspace.get(key, [])
        found = set()
        for glob in globs if isinstance(globs, list) else []:
            pattern = glob.strip("/") if isinstance(glob, str) else ""
            if pattern in ("", ".") or ".." in pattern.split("/"):
                continue
            try:
                paths = list(root.glob(pattern))
            except (ValueError, NotImplementedError):  # a pattern Path.glob doesn't take: no member from it
                continue
            for path in paths:
                if (path / "Cargo.toml").is_file() and path != root:
                    found.add(path.relative_to(root).as_posix())
        return found

    return sorted(folders("members") - folders("exclude"))


def _root_project(root: Path, listed: list[str] | None = None) -> str | None:
    """The stack of the project the root holds for CI, or None: a Python project CI installs (a uv workspace's root
    without a `[project]` table holds none), else a Go module, else a Cargo package, or a Cargo workspace with a
    member that isn't listed (a workspace whose members are all listed has no jobs of its own)."""
    if _python(root, any_pyproject=False):
        return "python"
    if (root / "go.mod").is_file():
        return "go"
    manifest = _toml(root / "Cargo.toml")
    if isinstance(manifest.get("package"), dict):
        return "rust"
    if any(member not in (listed or []) for member in _cargo_members(root)):
        return "rust"
    return None


def _table(data: object, key: str) -> dict:
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, dict) else {}


def _names(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _record_problems(root: Path) -> list[str]:
    """What `.swerepo.toml` leaves unchecked: a project with no answer, or a chart that only warns."""
    state = _toml(root / ".swerepo.toml")
    projects, deploy = _table(state, "projects"), _table(state, "deploy")
    listed, charts = _names(projects.get("listed")), _table(deploy, "charts")
    decided = {*charts, *_names(projects.get("shared")), *_names(deploy.get("not_deployed"))}
    expected = [*(["."] if _root_project(root, listed) else []), *listed]
    problems = [f"{project}: neither a chart nor recorded as not deployed" for project in expected
                if project not in decided]  # fmt: skip
    return problems + [f"{project}: enforce isn't true" for project in charts
                       if _table(charts, project).get("enforce") is not True]  # fmt: skip


def _expected(root: Path) -> dict[str, tuple[str, set[str]]]:
    """Each recorded chart's folder with its kind (a service when any project using it is one) and values files."""
    found: dict[str, tuple[str, set[str]]] = {}
    charts = _table(_table(_toml(root / ".swerepo.toml"), "deploy"), "charts")
    for project in charts:
        chart = _table(charts, project)
        path, kind = str(chart.get("path")), str(chart.get("kind", "service"))
        before, values = found.get(path, (kind, set()))
        found[path] = ("service" if "service" in (before, kind) else kind, values | set(_names(chart.get("values"))))
    return found


def _problems(root: Path) -> list[str]:
    found = []
    for name in (WORKFLOW, LINTER):
        if not (root / name).is_file():
            found.append(f"{name} is missing")
    if found:
        return found
    workflow, linter = ((root / name).read_text(encoding="utf-8", errors="replace") for name in (WORKFLOW, LINTER))
    return _record_problems(root) + _workflow_problems(workflow, _expected(root)) + _linter_problems(linter)


def test_ci_still_checks_every_chart_and_ci_ok_needs_it():
    assert _problems(ROOT) == []


def test_the_record_covers_every_project(tmp_path: Path):
    def said(text: str) -> list[str]:
        (tmp_path / ".swerepo.toml").write_text(text, encoding="utf-8")
        return _record_problems(tmp_path)

    listed = '[projects]\nlisted = ["api", "common"]\nshared = ["common"]\n'
    chart = '[deploy.charts.api]\npath = "api/chart"\nkind = "service"\nenforce = {}\n'
    assert said(listed + chart.format("true")) == []
    assert said(listed + chart.format("false")) == ["api: enforce isn't true"]
    assert said(listed) == ["api: neither a chart nor recorded as not deployed"]
    assert said(listed + '[deploy]\nnot_deployed = ["api"]\n') == []
    (tmp_path / "go.mod").write_text("module example.com/app\n", encoding="utf-8")
    assert said(listed + chart.format("true")) == [".: neither a chart nor recorded as not deployed"]


def test_the_kube_linter_file_is_read_as_text():
    good = """checks:
  doNotAutoAddDefaults: true
  include:  # each one required
    - cpu-requests-and-limits
    - memory-requests-and-limits
    - no-liveness-probe
    - no-readiness-probe
    - run-as-non-root
customChecks:
  - name: cpu-requests-and-limits
    template: cpu-requirements
    scope:
      objectKinds:
        - DeploymentLike
    params:
      requirementsType: any
      lowerBoundMillis: 0
      upperBoundMillis: 0
  - name: memory-requests-and-limits
    template: memory-requirements
    scope:
      objectKinds:
        - DeploymentLike
    params:
      requirementsType: any
      lowerBoundMB: 0
      upperBoundMB: 0
"""
    assert _linter_problems(good) == []
    for weakened in (
        good.replace("    - run-as-non-root\n", ""),
        good.replace("    - run-as-non-root\n", "    # - run-as-non-root\n"),
        good.replace("  include:", "  exclude: [run-as-non-root]\n  include:"),
        good.replace("  include:", '  "ignorePaths":\n    - "**"\n  include:'),
        good.replace("requirementsType: any", "requirementsType: request", 1),
        good.replace("upperBoundMB: 0", "upperBoundMB: -1"),
    ):
        assert _linter_problems(weakened), weakened
