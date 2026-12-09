"""Which branch SWERepo's work starts from and which branches it protects, and the setup branch `init` writes on
(SWEREPO-SPEC §10, §12; review P8-S, changes 6 and 7).

- **One resolver for the default branch** (review P8-S08): the recorded `[values] default_branch`, else GitHub's
  default branch when `gh` can read it and the name is plain, else what the clone says (`ci.default_branch`). The
  integration branch (where setup work starts) and the protected branches come from it: the default branch alone
  in v0.1; Phase 9 adds `develop` and `release` here, and nowhere else.
- **The setup branch** `swerepo-setup` is cut from the integration branch, freshly fetched, never from the branch
  checked out. `init` never commits, never stashes, and never repeats git's own messages, which can name folders on
  the person's machine (review P8-S03).
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from swerepo import ci

SETUP_BRANCH = "swerepo-setup"
FETCH_TIMEOUT = 60
# What git keeps while an operation is half done, found through `git rev-parse --git-path`, so a linked worktree
# (where `.git` is a file) is covered too (review P8-S03 point 3). A rebase keeps lowercase folders, one per backend:
# `rebase-merge` (`rebase -i`, the default) and `rebase-apply` (`--apply`, `git am`); names compared exactly, since
# some disks ignore case (Copilot on PR #26)
IN_PROGRESS = ("MERGE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "REVERT_HEAD")


class BranchError(RuntimeError):
    """The setup branch couldn't be made or left: a fixed phrase, never git's own output."""


def _git(root: Path, *args: str, timeout: int = 60) -> subprocess.CompletedProcess[str] | None:
    """git with the repository's hooks off: a switch, a fetch or a rollback never runs project code (Copilot on PR
    #26), and never asks for a password."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "SSH_ASKPASS": ""}
    try:
        return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", str(root), *args], capture_output=True,
                              text=True, check=False, timeout=timeout, env=env)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None


def _out(root: Path, *args: str) -> str | None:
    done = _git(root, *args)
    return done.stdout.strip() if done is not None and done.returncode == 0 else None


def plain(name: object) -> bool:
    """A branch name SWERepo writes into a workflow or a refspec: the test a recorded default branch always had
    (`ci.valid_folder`: plain characters, no empty, `.` or `..` part), now also for GitHub's answer (P8-S08)."""
    return isinstance(name, str) and ci.valid_folder(name)


# --- the default, integration and protected branches (change 7) -----------------------------------------------------


@dataclass(frozen=True)
class DefaultBranch:
    name: str
    source: str  # "recorded", "github" or "clone"
    note: str = ""  # said in the plan when the recorded name and GitHub's differ


def default_branch(root: Path, recorded: object = None, github_name: object = None) -> DefaultBranch:
    """The repository's default branch (review P8-S08): in a repository with no commit yet, the branch it is on, which
    the first push makes GitHub's default (an empty repository on GitHub reports its organisation's default name, such
    as `master`, for a branch that doesn't exist: the work repository trial, 2026-12-09); else `recorded` (`[values]
    default_branch`), noting GitHub's when it differs; else GitHub's (`repo()["default_branch"]`) when it is a plain
    name; else the clone's."""
    here = current_branch(root) if never_committed(root) else None
    if plain(here):
        start = f"this repository has no commit yet, on {here}: SWERepo uses {here}"
        note = ""
        if plain(github_name) and github_name != here:
            note = (
                f"GitHub's default branch is {github_name}, and {start}, which the first push to an empty repository "
            )
            note += "makes GitHub's default"
        elif plain(recorded) and recorded != here:
            note = f"{recorded} is recorded in .swerepo.toml, and {start}"
        return DefaultBranch(str(here), "clone", note)
    if plain(recorded):
        note = ""
        if plain(github_name) and github_name != recorded:
            note = (f"GitHub's default branch is {github_name}, and {recorded} is recorded in .swerepo.toml: "
                    f"SWERepo keeps {recorded}")  # fmt: skip
        return DefaultBranch(str(recorded), "recorded", note)
    if plain(github_name):
        return DefaultBranch(str(github_name), "github")
    return DefaultBranch(ci.default_branch(root), "clone")


def integration_branch(default: str, protected: list[str] | tuple[str, ...] = ()) -> str:
    """Where setup work starts and where pull requests merge: the first name `--protected-branches` gives (which may
    be the default branch itself), else the default branch (Phase 9, review P9-D06 point 4)."""
    return protected[0] if protected else default


def protected_branches(default: str, protected: list[str] | tuple[str, ...] = ()) -> list[str]:
    """The branches SWERepo protects, each once `swerepo-ci.yml` is on it: the default branch, then the branches
    `--protected-branches` names, once each (Phase 9)."""
    return list(dict.fromkeys([default, *protected]))


@dataclass(frozen=True)
class Roles:
    """Which ruleset protects which branch (review P9-D, change 1 option B; P9-D06, P9-D08, P9-D11). `squash`: the
    `swerepo` ruleset's branches, squash merges only; `merge`: `swerepo-release`'s, merge commits only. Each holds
    the default branch's name where it goes, written as `~DEFAULT_BRANCH` in the ruleset."""

    default: str
    integration: str
    squash: tuple[str, ...]
    merge: tuple[str, ...]

    @property
    def protected(self) -> list[str]:
        return [*self.squash, *self.merge]

    @property
    def others(self) -> list[str]:
        """The protected branches besides the default branch, in order: what workflows name next to it."""
        return [name for name in self.protected if name != self.default]


def roles(default: str, protected: list[str] | tuple[str, ...] = ()) -> Roles:
    """The first name is the integration branch, in `swerepo` with the default branch; the others are release
    branches, in `swerepo-release`. The default branch named after the first (GitFlow's `develop,main`) moves to
    `swerepo-release` (P9-D11 point 1). Without names: the default branch alone, as in v0.1."""
    if not protected:
        return Roles(default, default, (default,), ())
    first, rest = protected[0], [name for name in protected[1:] if name != protected[0]]
    squash = tuple(dict.fromkeys([*([] if default in rest else [default]), first]))
    return Roles(default, first, squash, tuple(dict.fromkeys(rest)))


SETUP_REFUSED = "it's the branch init writes on"


def protected_problem(names: list[str]) -> str | None:
    """Why `--protected-branches` can't be used as given, or None (P9-D11 point 2): every name plain, none empty or
    twice, and never the setup branch. No names at all is the default branch alone (`none`, review P9-F05)."""
    for name in names:
        if not name:
            return "an empty name"
        if not plain(name):
            return f"{name!r} isn't a plain branch name"
        if name == SETUP_BRANCH:
            return f"{name}: {SETUP_REFUSED}"
    doubled = sorted({name for name in names if names.count(name) > 1})
    return f"{', '.join(doubled)} named twice" if doubled else None


def wording(default: str, protected: list[str] | tuple[str, ...] = ()) -> dict[str, str]:
    """What the agents' files say about branches (review P9-D06 points 2 and 3): the same words as v0.1 without
    protected branches, so their renders don't change."""
    if not protected:
        return {
            "branch_rule": "Never push to the default branch: one branch and one pull request per piece of work.",
            "pr_branch": "never on the default branch",
            "pr_base": "<default branch>",
        }
    names = protected_branches(default, protected)
    quoted = [f"`{name}`" for name in names]
    listed = quoted[0] if len(quoted) == 1 else ", ".join(quoted[:-1]) + " or " + quoted[-1]
    first = f"`{integration_branch(default, protected)}`"
    return {
        "branch_rule": (
            f"Never push to {listed}: one branch and one pull request per piece of work, branched from "
            f"{first} and merged into it."
        ),  # fmt: skip
        "pr_branch": f"branched from {first}, never on {listed}",
        "pr_base": integration_branch(default, protected),
    }


# --- the setup branch (change 6) -------------------------------------------------------------------------------------


def has_commits(root: Path) -> bool:
    return _out(root, "rev-parse", "--verify", "--quiet", "HEAD") is not None


def never_committed(root: Path) -> bool:
    """No commit on any branch, tag or remote branch, not only HEAD: an orphan branch (`git switch --orphan docs`) in a
    repository with commits elsewhere isn't a new repository (Copilot on PR #54)."""
    return _out(root, "rev-list", "-n", "1", "--all") == ""


def current_branch(root: Path) -> str | None:
    """The branch checked out, or None for a detached HEAD."""
    return _out(root, "branch", "--show-current") or None


def branch_exists(root: Path, name: str) -> bool:
    return _out(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}") is not None


def has_remote(root: Path, name: str = "origin") -> bool:
    return _out(root, "remote", "get-url", name) is not None


def operation_in_progress(root: Path) -> bool:
    """A merge, rebase, cherry-pick or revert half done, in this worktree."""
    for name in IN_PROGRESS:
        path = _out(root, "rev-parse", "--git-path", name)
        if path is not None and (Path(path) if Path(path).is_absolute() else root / path).exists():
            return True
    return False


def tracked_changes(root: Path) -> bool | None:
    """Uncommitted changes to tracked files, staged or not; untracked files don't count. None if git didn't say."""
    # `--no-optional-locks`: `git status` otherwise refreshes git's index, and a dry run writes nothing (inv_1002d669)
    done = _git(root, "--no-optional-locks", "status", "--porcelain", "--untracked-files=no")
    if done is None or done.returncode != 0:
        return None
    return bool(done.stdout.strip())


@dataclass(frozen=True)
class Decision:
    """What `init` does about the setup branch before it writes (the table in review P8-S, change 6)."""

    kind: str  # "stay" (a new repository), "here" (already on the setup branch), "stop", or "offer"
    message: str = ""  # why it stops, as a fixed phrase


def decide(root: Path, name: str = SETUP_BRANCH, *, only_from: list[str] | None = None) -> Decision:
    """Where this run writes: `name` is the branch it offers (`swerepo-setup`, or `add-service-<name>`). `only_from`:
    offer it only from these branches or a detached HEAD, else stay on the branch checked out (`swerepo add service`,
    review P12-D19.2)."""
    if not has_commits(root):
        return Decision("stay")  # a new repository: its first commit goes straight to the default branch (§12)
    current = current_branch(root)
    if current == name:
        return Decision("here")  # a setup in stages carries on where it is
    if only_from is not None and current is not None and current not in only_from:
        return Decision("here")  # a feature branch already: the work goes on it
    if branch_exists(root, name):
        return Decision("stop", f"{name} already exists: git switch {name} to carry on, or delete it")
    if operation_in_progress(root):
        return Decision("stop", "a merge, rebase, cherry-pick or revert is in progress: finish or abort it, then run "
                                "swerepo init again (SWERepo never stashes)")  # fmt: skip
    changes = tracked_changes(root)
    if changes is None:
        return Decision("stop", "git didn't say whether there are uncommitted changes: nothing written")
    if changes:
        return Decision("stop", "there are uncommitted changes: SWERepo won't switch branches over them. Commit or "
                                "stash them yourself, then run swerepo init again")  # fmt: skip
    return Decision("offer")


@dataclass(frozen=True)
class Base:
    ref: str  # what the setup branch is cut from: `origin/<branch>`, or `<branch>`
    fetched: bool
    note: str = ""


def base(root: Path, branch: str, *, named: bool = False) -> Base:
    """Fetch the integration branch and say what to cut from (review P8-S03 points 1 and 4). The refspec is explicit,
    so a single-branch or shallow clone gets `origin/<branch>` too. Offline: the local copy, said so."""
    if not plain(branch):
        raise BranchError(f"{branch!r} isn't a plain branch name: name the default branch in .swerepo.toml")
    remote = has_remote(root)
    if remote:
        spec = f"+refs/heads/{branch}:refs/remotes/origin/{branch}"
        done = _git(root, "fetch", "--quiet", "--no-tags", "origin", spec, timeout=FETCH_TIMEOUT)
        if done is not None and done.returncode == 0:
            return Base(f"origin/{branch}", True)
        if _out(root, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}^{{commit}}"):
            return Base(f"origin/{branch}", False, f"couldn't fetch origin/{branch}: from your local copy")
    if _out(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}"):
        note = f"couldn't fetch origin/{branch}: from your local {branch}" if remote else ""
        return Base(branch, False, note)
    where = f"origin/{branch}" if remote else branch
    if named:  # P9-D06 point 5: a branch --protected-branches named, not there yet
        raise BranchError(
            f"{where} not found: create and push {branch} first (SWERepo never creates branches on GitHub)"
        )
    raise BranchError(f"{where} not found: fetch it, or name the default branch in .swerepo.toml")


@dataclass
class Switched:
    """Where the person was, and the setup branch made: enough to go back and remove it while nothing is written."""

    was_branch: str | None  # None: a detached HEAD
    was_commit: str
    base_commit: str
    base: Base
    name: str = SETUP_BRANCH

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "from": self.base.ref, "fetched": self.base.fetched}


def _tracked(root: Path, commit: str) -> set[str] | None:
    done = _git(root, "ls-tree", "-r", "-z", "--name-only", commit)
    if done is None or done.returncode != 0:
        return None
    return {name for name in done.stdout.split("\0") if name}


def overwrites(root: Path, going_to: str) -> bool:
    """Whether checking out `going_to` would replace a file here that git doesn't track: one `going_to` tracks and the
    commit checked out doesn't. git refuses that for an untracked file, but replaces an ignored one silently (Copilot
    on PR #26). Can't tell counts as yes."""
    there, here = _tracked(root, going_to), _tracked(root, "HEAD")
    if there is None or here is None:
        return True
    return any(os.path.lexists(root / name) for name in there - here)


def switch(root: Path, cut_from: Base, name: str = SETUP_BRANCH) -> Switched:
    """Create `name` (`swerepo-setup` by default) from `cut_from` and switch to it. Git's own messages are never
    repeated: one names a worktree's absolute path (review P8-S03 point 3)."""
    was_commit = _out(root, "rev-parse", "HEAD")
    target = _out(root, "rev-parse", "--verify", "--quiet", f"{cut_from.ref}^{{commit}}")
    if was_commit is None or target is None:
        raise BranchError(f"{cut_from.ref} not found: nothing written")
    if overwrites(root, target):  # an ignored file would be replaced without a word (Copilot on PR #26)
        raise BranchError(f"couldn't create {name}: a file here that git doesn't track is tracked on "
                          f"{cut_from.ref} (git status --ignored shows it): move it aside first")  # fmt: skip
    was_branch = current_branch(root)
    done = _git(root, "switch", "--quiet", "--no-track", "-c", name, target)
    if done is not None and done.returncode != 0 and current_branch(root) == name:
        # git switched, then reported a failure: undone at once, so the person is never left on it (Copilot on PR #26)
        switch_back(root, Switched(was_branch, was_commit, target, cut_from, name))
        raise BranchError(f"couldn't create {name}: git switched, then reported a failure; switched back")
    if done is None or done.returncode != 0:
        stderr = done.stderr if done is not None else ""
        if "untracked working tree files would be overwritten" in stderr:
            why = f"an untracked file here is tracked on {cut_from.ref} (git status shows it)"
        elif "already used by worktree" in stderr or "is already checked out" in stderr:
            why = f"{name} is checked out in another worktree"
        else:
            why = f"git refused: run git switch --no-track -c {name} {cut_from.ref} to see why"
        raise BranchError(f"couldn't create {name}: {why}")
    return Switched(was_branch, was_commit, target, cut_from, name)


def switch_back(root: Path, switched: Switched) -> str:
    """Before anything is written: back where the person was, and the setup branch removed if nothing moved it
    (`update-ref -d` with its base: a compare-and-delete, review P8-S03 point 2). Returns one line saying so."""
    where = switched.was_branch or "the commit you were on"
    if overwrites(root, switched.was_commit):  # a file made while the prompt waited stays (Copilot on PR #26)
        return (
            f"kept {switched.name}: going back to {where} would replace a file here that it tracks; nothing was written"
        )
    if switched.was_branch is not None:
        done = _git(root, "switch", "--quiet", switched.was_branch)
    else:
        done = _git(root, "switch", "--quiet", "--detach", switched.was_commit)
    if done is None or done.returncode != 0:
        return f"couldn't switch back: you're on {switched.name}; nothing was written"
    removed = _git(root, "update-ref", "-d", f"refs/heads/{switched.name}", switched.base_commit)
    if removed is None or removed.returncode != 0:
        return f"back on {where}; {switched.name} has moved, so it's kept"
    return f"back on {where}; the empty {switched.name} branch removed"
