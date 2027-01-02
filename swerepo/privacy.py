"""The privacy scan (spec §6.4; ADR-20261122-a48e): personal email addresses, home-folder paths and obvious
secrets in a repository's files: tracked ones, and untracked ones git would add.

The allowances are those of this repository's locked privacy rule (inv_62d51113), plus `[privacy] allow_paths`.
Findings name the kind, the file and the line, never the text that matched: `check` output reaches CI logs and
pull-request annotations, and printing a leaked address would publish it again (inv_5e3b5ef3). Read-only:
`git ls-files` doesn't write git's index.
"""

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from swerepo.globs import compile_all

MARKER = "swerepo: allow-privacy"
MAX_BYTES = 2_000_000  # larger files are data, not text a person wrote
EMAIL = re.compile(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})\b")
NOREPLY_DOMAINS = ("users.noreply.github.com", "noreply.github.com")
EXAMPLE_DOMAIN = re.compile(r"(^|\.)example(\.(com|org|net))?$")
# Backslashes may be escaped (JSON, TOML, Python strings); a user name starts with a letter, digit or "_".
HOME = re.compile(r"(?:/Users/|/home/|[A-Za-z]:\\+Users\\+)([A-Za-z0-9_][A-Za-z0-9._-]*)")
PLACEHOLDER_USERS = frozenset({"me", "user", "you", "username", "name", "runner", "runneradmin", "Shared"})
# Well-known secret formats: specific prefixes and lengths, so ordinary text doesn't match.
SECRETS = (
    ("private key", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b")),
    ("Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("Stripe live key", re.compile(r"\b[sr]k_live_[A-Za-z0-9]{20,}\b")),
    # Not `\b` at the end: a key may end in "-", which isn't a word character (review: Copilot on PR #8).
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}(?![0-9A-Za-z_-])")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    # Project, service-account and admin keys, and the legacy format with its fixed middle (review P4-F08).
    ("OpenAI API key", re.compile(r"\bsk-(?:(?:proj|svcacct|admin)-[A-Za-z0-9_-]{40,}|[A-Za-z0-9]{20}T3BlbkFJ)")),
    ("PyPI token", re.compile(r"\bpypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{50,}")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{34,}\b")),
)
# npm's and pnpm's own settings for signing in, for one registry (`//host/:_authToken`) or all. ini reads a value to the
# first unescaped `;` or `#`, or whole when it is in quotes. `${NPM_TOKEN}` names a variable; a default in it
# (`${NPM_TOKEN:-...}`, and pnpm's `${NPM_TOKEN-...}`) is a real value.
NPM_LOGIN = re.compile(
    r"^\s*[\"']?(?://[^=]*:)?(_authToken|_auth|_password)[\"']?\s*=\s*(\".*\"\s*$|'.*'\s*$|(?:\\.|[^;#\\])*)"
)
NPM_VARIABLE = re.compile(r"\$\{[^}:?-]+(?:\?|:?-)?\}")
NPM_KINDS = {"_authToken": "npm token", "_auth": "npm password", "_password": "npm password"}
# npm and pnpm copy a package's deprecation message into the lock file, its author's address included: nobody here wrote
# it, and it can't be edited out (found by the trial on GitHub: jest brings glob's).
LOCK_NOTE = re.compile(r"^\s*[\"']?deprecated[\"']?:\s")
NODE_LOCKS = frozenset({"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml"})
# Where a project publishes its security contact on purpose (detection's SECURITY.md places, P4-F05).
POLICY_PATHS = frozenset({"security.md", ".github/security.md", "docs/security.md"})
# Never the repository's own content, if the walk without git meets them.
SKIP_DIRS = frozenset(
    {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", "target"}
)  # Cargo's build folder lists home-folder paths on every line (review P12-D09)


@dataclass(frozen=True)
class Hit:
    kind: str  # "email address", "home-folder path", or a secret's name
    path: str  # repository-relative, POSIX
    line: int

    @property
    def where(self) -> str:
        return f"{self.path}:{self.line}"


def _git_files(root: Path, *which: str) -> set[str] | None:
    try:
        done = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), "ls-files", "-z", *which],
            capture_output=True, check=False, timeout=60,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    return {name for name in done.stdout.decode("utf-8", errors="surrogateescape").split("\0") if name}


def _tracked(root: Path, skip_untracked: frozenset[str] = frozenset()) -> list[str]:
    """Tracked files and those git would add (untracked, not ignored), as detection lists them; or every file
    outside tool folders when the folder isn't a repository. `skip_untracked`: folder names whose untracked files
    are left out, as a `.gitignore` about to be written will ignore them (Cargo's `target/`, review P12-D09)."""
    found = _git_files(root, "--cached", "--others", "--exclude-standard")
    if found is not None:
        if skip_untracked:
            tracked = _git_files(root, "--cached") or set()
            found = {name for name in found
                     if name in tracked or not skip_untracked.intersection(name.split("/")[:-1])}  # fmt: skip
        return sorted(found)
    files = []
    for path in root.rglob("*"):
        parts = path.relative_to(root).parts
        if not SKIP_DIRS.intersection(parts) and path.is_file() and not path.is_symlink():
            files.append(path.relative_to(root).as_posix())
    return sorted(files)


def _text(path: Path) -> str | None:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
            return None
        data = path.read_bytes()
    except OSError:  # listed by git, but deleted or unreadable in the working tree
        return None
    if b"\0" in data[:8192]:
        return None  # binary
    return data.decode("utf-8", errors="replace")


def _toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}


def cargo_authors(manifest: dict[str, Any]) -> set[str]:
    """The addresses in a Cargo.toml's `[package]` and `[workspace.package]` authors, which Cargo lists as strings:
    `"Name <email>"` or a bare address (review P12-D14.3)."""
    workspace = manifest.get("workspace")
    tables = [manifest.get("package"), workspace.get("package") if isinstance(workspace, dict) else None]
    authors = [a for t in tables if isinstance(t, dict) and isinstance(t.get("authors"), list) for a in t["authors"]]
    return {f"{m[1]}@{m[2]}".lower() for a in authors if isinstance(a, str) for m in EMAIL.finditer(a)}


def declared_emails(root: Path, files: list[str] | None = None) -> set[str]:
    """Addresses the project publishes on purpose: `[project]` authors and maintainers in pyproject.toml, and the
    authors of each Cargo.toml among the repository's files (`hygiene/privacy@2`, review P12-D09), and the people each
    package.json names (`@3`, ADR-20261226-1e88)."""
    project = _toml(root / "pyproject.toml").get("project", {})
    project = project if isinstance(project, dict) else {}
    people = [p for key in ("authors", "maintainers") if isinstance(project.get(key), list) for p in project[key]]
    declared = {p["email"].lower() for p in people if isinstance(p, dict) and isinstance(p.get("email"), str)}
    names = _tracked(root) if files is None else files
    return declared | cargo_declared(root, names) | package_declared(root, names)


def cargo_declared(root: Path, files: list[str] | None = None) -> set[str]:
    """The authors' addresses of each Cargo.toml among `files` (the repository's, when None)."""
    names = _tracked(root) if files is None else files
    found: set[str] = set()
    for name in names:
        if name == "Cargo.toml" or name.endswith("/Cargo.toml"):
            found |= cargo_authors(_toml(root / name))
    return found


def package_people(manifest: Any) -> set[str]:
    """The addresses of a package.json's `author`, `contributors` and `maintainers`, which npm publishes: each person
    is text, `"Name <email> (url)"`, or an object with an `email` (ADR-20261226-1e88, change I.4)."""
    if not isinstance(manifest, dict):
        return set()
    people = [manifest.get("author")]
    people += [
        p for key in ("contributors", "maintainers") if isinstance(manifest.get(key), list) for p in manifest[key]
    ]
    texts = [p.get("email") if isinstance(p, dict) else p for p in people]
    return {f"{m[1]}@{m[2]}".lower() for text in texts if isinstance(text, str) for m in EMAIL.finditer(text)}


def package_declared(root: Path, files: list[str] | None = None) -> set[str]:
    """The people's addresses in each package.json among `files` (the repository's, when None)."""
    names = _tracked(root) if files is None else files
    found: set[str] = set()
    for name in names:
        if name == "package.json" or name.endswith("/package.json"):
            try:
                found |= package_people(json.loads(_text(root / name) or "null"))
            except ValueError:  # not JSON: nothing in it is declared
                continue
    return found


def npm_login(path: str, line: str) -> str | None:
    """The kind of npm login an `.npmrc` line holds the value of, or None: `${NPM_TOKEN}` alone holds none."""
    if path.rpartition("/")[2] != ".npmrc" or (match := NPM_LOGIN.match(line)) is None:
        return None
    return NPM_KINDS[match[1]] if NPM_VARIABLE.sub("", match[2]).strip(" \t\"'") else None


def lock_note(path: str, line: str) -> bool:
    """Whether a line of npm's or pnpm's lock file is a package's deprecation message."""
    return path.rpartition("/")[2] in NODE_LOCKS and LOCK_NOTE.match(line) is not None


def lock_noted(root: Path) -> bool:
    """Whether a lock file's deprecation messages hold an address."""
    for name in _tracked(root):
        if name.rpartition("/")[2] in NODE_LOCKS:
            lines = (_text(root / name) or "").splitlines()
            if any(lock_note(name, line) and EMAIL.search(line) for line in lines):
                return True
    return False


def _allowed_email(match: re.Match[str], line: str, declared: set[str]) -> bool:
    local, domain = match[1], match[2].lower()
    if f"{local}@{domain}".lower() in declared:
        return True
    if any(domain == d or domain.endswith("." + d) for d in NOREPLY_DOMAINS) or EXAMPLE_DOMAIN.search(domain):
        return True
    ssh_remote = line[match.end() : match.end() + 1] == ":" or line[: match.start()].endswith("ssh://")
    return local == "git" and ssh_remote


def line_kinds(path: str, line: str, declared: set[str]) -> list[str]:
    """What a line holds that shouldn't be published, by kind."""
    if MARKER in line:
        return []
    kinds = []
    # the security contact is published on purpose
    if path.lower() not in POLICY_PATHS and not lock_note(path, line):
        kinds += ["email address" for m in EMAIL.finditer(line) if not _allowed_email(m, line, declared)]
    kinds += ["home-folder path" for user in HOME.findall(line) if user.rstrip(".") not in PLACEHOLDER_USERS]
    kinds += [name for name, pattern in SECRETS if pattern.search(line)]
    if npm := npm_login(path, line):
        kinds.append(npm)
    return kinds


def allowed_path(path: str, globs: list[str]) -> bool:
    """Whether `[privacy] allow_paths` names this file or a folder holding it (git's glob rules, `globs.Glob`)."""
    return any(glob.matches(path, contents=True) for glob in compile_all(globs))


def scan(root: Path, allow_paths: list[str] | None = None, skip_untracked: frozenset[str] = frozenset()) -> list[Hit]:
    """Every finding in the repository's tracked text files, in file and line order. `skip_untracked`: as `_tracked`."""
    root = root.resolve()
    files = _tracked(root, skip_untracked)
    declared = declared_emails(root, files)
    allowed = compile_all(allow_paths or [])  # once, not per file (P4-F11)
    hits = []
    for path in files:
        if any(glob.matches(path, contents=True) for glob in allowed):
            continue
        text = _text(root / path)
        if text is None:
            continue
        for number, line in enumerate(re.split(r"\r\n|\r|\n", text), start=1):
            hits += [Hit(kind, path, number) for kind in line_kinds(path, line, declared)]
    return hits


def _plural(kind: str, count: int) -> str:
    if count == 1:
        return f"1 {kind}"
    return f"{count} {kind}es" if kind.endswith("ss") else f"{count} {kind}s"


# How to clear a finding that isn't personal data, such as a placeholder in a test (ADR-20261125-5f22). Offered only
# when every finding is an address or a path: the marker and `allow_paths` would let a key through too, so with a key
# among the findings the advice is to remove it, never to allow it (review P8-G04).
NOT_PERSONAL = (
    "placeholders, as in tests? use a reserved domain such as example.com, add `swerepo: allow-privacy` to the "
    "line, or list the file under [privacy] allow_paths in .swerepo.toml"
)
PERSONAL_KINDS = ("email address", "home-folder path")


def how_to_clear(hits: list[Any]) -> str:
    """NOT_PERSONAL when every one of `hits` is an address or a path, else "" (with a key among them, no way out)."""
    return NOT_PERSONAL if hits and all(hit.kind in PERSONAL_KINDS for hit in hits) else ""


def kinds(hits: list[Any]) -> str:
    """How many of each kind, never what (`1 AWS access key, 2 home-folder paths`)."""
    counts: dict[str, int] = {}
    for hit in hits:
        counts[hit.kind] = counts.get(hit.kind, 0) + 1
    return ", ".join(_plural(kind, n) for kind, n in counts.items())


# Test files, for the offer to skip them (review P8-S, change 2): a `tests`, `test` or `testing` folder anywhere in the
# path (the folders detection never treats as projects, ADR-20261120-25b5), jest's `__tests__`, or a test file's name.
# Not pytest's `testpaths`, which can name `.` or `src` (review P8-S04).
TEST_FOLDERS = frozenset({"tests", "test", "testing", "__tests__"})
TEST_FILE = re.compile(  # Go's are beside its code (P12-D09), and so are TypeScript's and JavaScript's
    r"^(?:(?:test_.*|.*_test|conftest)\.py|.*_test\.go|.*\.(?:test|spec)\.[cm]?[jt]sx?)$"
)
# What `[privacy] allow_paths` would read as a glob, or can't hold: such a path is never offered (review P8-S04)
NOT_LITERAL = re.compile(r"[*?\[\]\\\x00-\x1f\x7f]")


def test_path(path: str) -> bool:
    parts = path.split("/")
    return bool(TEST_FOLDERS.intersection(parts[:-1])) or bool(TEST_FILE.match(parts[-1]))


def literal_path(path: str) -> bool:
    """A path `[privacy] allow_paths` would match as written: no glob character, control character or undecodable
    byte (`_tracked` keeps those as surrogates, which TOML can't hold)."""
    if NOT_LITERAL.search(path):
        return False
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def summary(hits: list[Any], *, shown: int = 10, place: str = "tracked files") -> str:
    """One line: counts by kind, then where, never what (`2 email addresses, 1 home-folder path …: a.md:3, …`).
    `hits`: anything with a `kind` and a `where` (`Hit`, or the pre-push hook's `PushHit`)."""
    places = list(dict.fromkeys(hit.where for hit in hits))
    more = f", and {len(places) - shown} more" if len(places) > shown else ""
    return f"{kinds(hits)} in {place} ({', '.join(places[:shown])}{more})"
