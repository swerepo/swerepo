"""Hygiene rule (SWERepo, hygiene/privacy@3): no personal email addresses, home-folder paths or npm logins in tracked
files.

Allowed (SWERepo spec §6.4): GitHub noreply addresses, reserved example domains, `git@` in SSH remotes, emails in
pyproject.toml's [project] authors and maintainers, emails in the authors of a tracked Cargo.toml's [package] or
[workspace.package] (`"Name <email>"` or a bare address), emails of the author, contributors and maintainers of a
tracked package.json (as text or as an object), emails in a package's deprecation message, which npm and pnpm copy into
their lock files, emails in the security policy (SECURITY.md,
.github/SECURITY.md or docs/SECURITY.md: the reporting contact), placeholder home folders such as /Users/me or
/home/user, any line marked with `swerepo: allow-privacy`, and the files or folders
listed under `[privacy] allow_paths` in `.swerepo.toml` (git's glob rules: `*` within a folder, `**` across folders).
An npm login is an `_authToken`, `_auth` or `_password` with its value in an `.npmrc`: `${NPM_TOKEN}` names a variable
and is fine, a default written into it (`${NPM_TOKEN:-value}`) isn't.
A finding names the file, the line and the kind, never what was found. Standard library and pytest only.
"""

import fnmatch
import json
import re
import subprocess
import tomllib
from pathlib import Path

# The repository root holds .seamspec/config.toml, wherever SeamSpec keeps this file (.seamspec/proposed/<id>/ while
# proposed, .seamspec/tests/ once locked, or a copy of the staged tree).
ROOT = next(p for p in Path(__file__).resolve().parents if (p / ".seamspec" / "config.toml").is_file())

MARKER = "swerepo: allow-privacy"
EMAIL = re.compile(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})\b")
NOREPLY_DOMAINS = ("users.noreply.github.com", "noreply.github.com")
EXAMPLE_DOMAIN = re.compile(r"(^|\.)example(\.(com|org|net))?$")
# Backslashes may be escaped (JSON, TOML, Python strings); a user name starts with a letter, digit or "_".
HOME = re.compile(r"(?:/Users/|/home/|[A-Za-z]:\\+Users\\+)([A-Za-z0-9_][A-Za-z0-9._-]*)")
PLACEHOLDER_USERS = {"me", "user", "you", "username", "name", "runner", "runneradmin", "Shared"}
POLICY_PATHS = {"security.md", ".github/security.md", "docs/security.md"}  # where GitHub reads a security policy
NPM_LOGIN = re.compile(
    r"^\s*[\"']?(?://[^=]*:)?(_authToken|_auth|_password)[\"']?\s*=\s*(\".*\"\s*$|'.*'\s*$|(?:\\.|[^;#\\])*)"
)
NPM_VARIABLE = re.compile(r"\$\{[^}:?-]+(?:\?|:?-)?\}")
# npm and pnpm copy a package's deprecation message into the lock file, its author's address included: nobody here wrote
# it, and it can't be edited out (found by the trial on GitHub: jest brings glob's).
LOCK_NOTE = re.compile(r"^\s*[\"']?deprecated[\"']?:\s")
NODE_LOCKS = frozenset({"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml"})
MAX_BYTES = 2_000_000  # larger files are data, not text a person wrote
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache"}


def _parts(glob: str) -> list[str]:
    parts: list[str] = []
    for part in glob.replace("\\", "/").split("/"):
        if part in ("", ".") or (part == "**" and parts[-1:] == ["**"]):
            continue
        parts.append(part)
    return parts


def _glob_matches(glob: str, path: str) -> bool:
    """Whether `path`, or a folder holding it, matches `glob`: `*` and `?` within one folder, `**` across any."""
    parts, names = _parts(glob), [p for p in path.split("/") if p not in ("", ".")]
    if not parts:
        return False
    end = len(parts)

    def closure(states: set[int]) -> set[int]:
        done = set(states)
        for state in sorted(states):
            while state < end and parts[state] == "**":
                state += 1
                done.add(state)
        return done

    states = closure({0})
    for name in names:
        if end in states:
            return True  # a folder that matches: everything inside it too
        moved: set[int] = set()
        for state in states:
            if state == end:
                continue
            if parts[state] == "**":
                moved.add(state)
            elif re.fullmatch(fnmatch.translate(parts[state]), name):
                moved.add(state + 1)
        states = closure(moved)
        if not states:
            return False
    return end in states


def _allow_paths() -> list[str]:
    try:
        state = tomllib.loads((ROOT / ".swerepo.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []
    privacy = state.get("privacy", {})
    globs = privacy.get("allow_paths", []) if isinstance(privacy, dict) else []
    return [g for g in globs if isinstance(g, str)]


def _tracked_files() -> list[Path]:
    """Tracked files. Inside a git checkout ask git; in a copy of the staged tree (no .git) every file is staged."""
    if (ROOT / ".git").exists():
        out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True)
        names = out.stdout.decode("utf-8", errors="surrogateescape").split("\0")
        return [ROOT / name for name in names if name]
    files = []
    for path in ROOT.rglob("*"):
        parts = path.relative_to(ROOT).parts
        if SKIP_DIRS.intersection(parts) or parts[:2] == (".seamspec", ".local") or _cargo_build(path):
            continue
        if path.is_file() and not path.is_symlink():
            files.append(path)
    return files


def _cargo_build(path: Path) -> bool:
    """Whether `path` is inside Cargo's build folder: a `target` folder holding Cargo's `CACHEDIR.TAG`, which a rule
    run in the copy can make. A staged `target/` without it is scanned like any other folder."""
    folder = path.parent
    while folder != ROOT and ROOT in folder.parents:
        if folder.name == "target" and (folder / "CACHEDIR.TAG").is_file():
            return True
        folder = folder.parent
    return False


def _text(path: Path) -> str | None:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
            return None
        data = path.read_bytes()
    except OSError:  # listed by git but deleted in the working tree
        return None
    if b"\0" in data[:8192]:
        return None  # binary
    return data.decode("utf-8", errors="replace")


def _toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}


def _cargo_authors(manifest: dict) -> set[str]:
    """The addresses in a Cargo.toml's [package] and [workspace.package] authors: `"Name <email>"` or an address."""
    workspace = manifest.get("workspace")
    tables = [manifest.get("package"), workspace.get("package") if isinstance(workspace, dict) else None]
    authors = [a for t in tables if isinstance(t, dict) and isinstance(t.get("authors"), list) for a in t["authors"]]
    return {f"{m.group(1)}@{m.group(2)}".lower() for a in authors if isinstance(a, str) for m in EMAIL.finditer(a)}


def _package_people(manifest: object) -> set[str]:
    """The addresses of a package.json's author, contributors and maintainers: `"Name <email> (url)"` or an object."""
    if not isinstance(manifest, dict):
        return set()
    people = [manifest.get("author")]
    people += [
        p for key in ("contributors", "maintainers") if isinstance(manifest.get(key), list) for p in manifest[key]
    ]
    texts = [p.get("email") if isinstance(p, dict) else p for p in people]
    return {f"{m.group(1)}@{m.group(2)}".lower() for t in texts if isinstance(t, str) for m in EMAIL.finditer(t)}


def _json(path: Path) -> object:
    try:
        return json.loads(_text(path) or "null")
    except ValueError:
        return None


def _declared_emails(files: list[Path]) -> set[str]:
    """Emails the project publishes on purpose: pyproject.toml's [project] authors and maintainers, and the authors
    of each tracked Cargo.toml and the people of each tracked package.json (published manifests)."""
    project = _toml(ROOT / "pyproject.toml").get("project", {})
    project = project if isinstance(project, dict) else {}
    people = [p for key in ("authors", "maintainers") if isinstance(project.get(key), list) for p in project[key]]
    declared = {p["email"].lower() for p in people if isinstance(p, dict) and isinstance(p.get("email"), str)}
    for path in files:
        if path.name == "Cargo.toml":
            declared |= _cargo_authors(_toml(path))
        elif path.name == "package.json":
            declared |= _package_people(_json(path))
    return declared


def _npm_login(rel: str, line: str) -> bool:
    """Whether an `.npmrc` line holds the value of a login, not only the name of a variable."""
    match = NPM_LOGIN.match(line) if rel.rpartition("/")[2] == ".npmrc" else None
    return match is not None and bool(NPM_VARIABLE.sub("", match.group(2)).strip(" \t\"'"))


def _lock_note(rel: str, line: str) -> bool:
    """Whether a line of npm's or pnpm's lock file is a package's deprecation message."""
    return rel.rpartition("/")[2] in NODE_LOCKS and LOCK_NOTE.match(line) is not None


def _allowed_email(match: re.Match[str], line: str, declared: set[str]) -> bool:
    local, domain = match.group(1), match.group(2).lower()
    if f"{local}@{domain}".lower() in declared:
        return True
    if any(domain == d or domain.endswith("." + d) for d in NOREPLY_DOMAINS) or EXAMPLE_DOMAIN.search(domain):
        return True
    ssh_remote = line[match.end() : match.end() + 1] == ":" or line[: match.start()].endswith("ssh://")
    return local == "git" and ssh_remote


def _line_kinds(rel: str, line: str, declared: set[str]) -> list[str]:
    if MARKER in line:
        return []
    kinds = []
    if rel.lower() not in POLICY_PATHS and not _lock_note(rel, line):
        kinds += ["email address" for m in EMAIL.finditer(line) if not _allowed_email(m, line, declared)]
    kinds += ["home-folder path" for user in HOME.findall(line) if user.rstrip(".") not in PLACEHOLDER_USERS]
    if _npm_login(rel, line):
        kinds.append("npm login")
    return kinds


def _findings() -> list[str]:
    files, allowed = _tracked_files(), _allow_paths()
    declared, found = _declared_emails(files), []
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        if any(_glob_matches(glob, rel) for glob in allowed):
            continue
        text = _text(path)
        if text is None:
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            found += [f"{rel}:{number}: {kind}" for kind in _line_kinds(rel, line, declared)]
    return found


def test_no_personal_data_or_npm_logins_in_tracked_files():
    assert _findings() == []  # where and what kind only, never the text itself


def test_the_scan_flags_personal_data_and_allows_the_exceptions():
    # Samples are assembled at run time, so this file never contains them literally.
    at, users, home = "@", "/" + "Users/", "/" + "home/"
    flagged = [
        "alice" + at + "mail.test.com",
        "contact: alice" + at + "evilnoreply.github.com",
        "git" + at + "mail.test.com wrote",
        users + "alice/project",
        home + "alice/.config",
        '"C:\\\\' + 'Users\\\\alice\\\\project"',
    ]
    allowed = [
        "someone" + at + "users.noreply.github.com",
        "you" + at + "example.org",
        "git" + at + "github.com:owner/repo.git",
        "ssh://git" + at + "github.com/owner/repo",
        users + "me/code",
        "see " + home + "user.",
        "alice" + at + "mail.test.com  # " + MARKER,
        "maintainer" + at + "declared.test.com",
    ]
    declared = {"maintainer" + at + "declared.test.com"}
    for line in flagged:
        assert _line_kinds("README.md", line, declared), line
    for line in allowed:
        assert not _line_kinds("README.md", line, declared), line
    for policy in ("SECURITY.md", ".github/SECURITY.md", "docs/SECURITY.md"):
        assert not _line_kinds(policy, "report to alice" + at + "mail.test.com", declared)
        assert _line_kinds(policy, users + "alice", declared)
    assert _line_kinds("docs/notes/SECURITY.md", "alice" + at + "mail.test.com", declared)


def test_allow_paths_read_as_git_globs():
    assert _glob_matches("tests/fixtures/**", "tests/fixtures/a/b.txt")
    assert _glob_matches("tests/fixtures", "tests/fixtures/b.txt")  # a folder: everything inside it
    assert _glob_matches("docs/*.md", "docs/notes.md")
    assert not _glob_matches("docs/*.md", "docs/sub/notes.md")  # `*` stays within one folder
    assert _glob_matches("**/*.snap", "a/b/c.snap")
    assert not _glob_matches("", "README.md")


def test_a_crates_published_authors_are_declared():
    at = "@"
    manifest = {
        "package": {"authors": ["Alice <alice" + at + "mail.test.com>", "bob" + at + "Mail.Test.com", "Carol"]},
        "workspace": {"package": {"authors": ["Dan <dan" + at + "mail.test.com>"]}},
    }
    expected = {"alice" + at + "mail.test.com", "bob" + at + "mail.test.com", "dan" + at + "mail.test.com"}
    assert _cargo_authors(manifest) == expected
    assert _cargo_authors({"package": {"authors": {"workspace": True}}}) == set()
    assert _cargo_authors({"package": "not a table"}) == set()


def test_the_people_a_package_names_are_declared():
    at = "@"
    manifest = {
        "author": "Alice <alice" + at + "Mail.Test.com> (https://test.com)",
        "contributors": [{"name": "Bob", "email": "bob" + at + "mail.test.com"}, "Carol", None],
        "maintainers": ["dan" + at + "mail.test.com"],
        "description": "write to erin" + at + "mail.test.com",
    }
    assert _package_people(manifest) == {name + at + "mail.test.com" for name in ("alice", "bob", "dan")}
    assert _package_people({"author": {"email": "bob" + at + "mail.test.com"}}) == {"bob" + at + "mail.test.com"}
    for odd in (None, [], {"author": 3, "contributors": "x"}, {"author": {"email": 3}}):
        assert _package_people(odd) == set(), odd


def test_a_deprecation_message_in_a_lock_file_is_its_packages():
    message = "Please update, or write to ada" + chr(64) + "mail.test.com"
    for rel, line in (
        ("package-lock.json", f'      "deprecated": "{message}",'),
        ("apps/web/npm-shrinkwrap.json", f'  "deprecated": "{message}"'),
        ("pnpm-lock.yaml", f"    deprecated: {message}"),
    ):
        assert not _line_kinds(rel, line, set()), rel
        assert _line_kinds(rel, line.replace("deprecated", "resolved"), set()) == ["email address"], rel
        assert _line_kinds("notes.json", line, set()) == ["email address"], rel


def test_an_npm_login_is_a_value_in_an_npmrc():
    host, secret = "//registry.test.com/:", "abc" + "123"
    flagged = [
        host + "_authToken=" + secret,
        "_auth = " + secret,
        host + '_password="' + secret + '"',
        host + "_authToken=${NPM_TOKEN:-" + secret + "}",
        host + "_authToken=" + secret + "${NPM_TOKEN}",
    ]
    allowed = [
        host + "_authToken=${NPM_TOKEN}",
        host + '_authToken="${NPM_TOKEN?}"  ; from CI',
        host + "_authToken=${NPM_TOKEN:-}",
        "_authToken=",
        "# _authToken=" + secret,
        "registry=https://registry.test.com/",
        host + "_authToken=" + secret + "  # " + MARKER,
    ]
    for line in flagged:
        assert _line_kinds(".npmrc", line, set()) == _line_kinds("apps/web/.npmrc", line, set()) == ["npm login"], line
        assert not _line_kinds("README.md", line, set()), line
    for line in allowed:
        assert not _line_kinds(".npmrc", line, set()), line
