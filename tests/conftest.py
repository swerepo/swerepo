"""Shared test setup."""

import pytest
from fake_seamspec import no_seamspec


@pytest.fixture(autouse=True, scope="session")
def _no_background_git_maintenance():
    """A commit starts `git maintenance run --auto --detach`, whose `.git/objects/maintenance.lock` comes and goes while
    a test lists the repository's files: `snapshot` then failed on macOS in CI. No test's git starts it."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GIT_CONFIG_COUNT", "1")
        patch.setenv("GIT_CONFIG_KEY_0", "maintenance.auto")
        patch.setenv("GIT_CONFIG_VALUE_0", "false")
        yield


@pytest.fixture(autouse=True)
def _no_real_seamspec(monkeypatch):
    """No test reaches a real `seamspec` on PATH (its answers depend on the machine); the SeamSpec tests use
    `FakeSeamspec` instead (ADR-20261124-cd64)."""
    no_seamspec(monkeypatch)


@pytest.fixture(autouse=True)
def _not_in_github_actions(monkeypatch):
    """The suite runs the same on a person's machine and in SWERepo's own CI: no `GITHUB_*` variable of the runner's
    (its pull request's labels among them) reaches `check --ci` (review P11-D14). Tests of that case set their own."""
    for name in ("GITHUB_ACTIONS", "GITHUB_EVENT_PATH", "GITHUB_EVENT_NAME"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def unreleased(monkeypatch):
    """SWERepo as an unreleased build, whatever version the package is now: no `governance` job, no privacy workflow
    without `--with-governance`. Tests of that case ask for it, so a release changes no test (review P8-D03)."""
    import swerepo

    monkeypatch.setattr(swerepo, "__version__", "0.1.0.dev0")
