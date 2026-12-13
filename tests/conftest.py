"""The fake Jira site for the commands' tests: the site fixture stands it in for api.send and
api.upload, and replaces the settings and the credential store too. And no test's git sees the
variables a git hook sets."""

import pytest
from cli_kit import credentials

from jira_tools import api, config
from jira_tools.config import Config
from jira_tools.memory_site import FakeSite

GIT_HOOK_VARIABLES = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_PREFIX",
    "GIT_EDITOR",
    "GIT_AUTHOR_NAME",
    "GIT_AUTHOR_EMAIL",
    "GIT_AUTHOR_DATE",
    "GIT_COMMITTER_NAME",
    "GIT_COMMITTER_EMAIL",
    "GIT_COMMITTER_DATE",
)


@pytest.fixture(autouse=True)
def no_git_hook_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """A git hook runs with variables that point git at the repository being committed, and fix
    the commit's author and date. Inside the hook they would reach the tests' own repositories."""
    for name in GIT_HOOK_VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> FakeSite:
    site = FakeSite()

    def read(_: credentials.Token) -> credentials.Credential:
        site.tokens_read += 1
        return credentials.Credential("me@example.com", "the-token")

    def load(*_: object) -> Config:
        return site.settings

    monkeypatch.setattr(config, "load", load)
    monkeypatch.setattr(credentials.Token, "read", read)
    monkeypatch.setattr(api, "send", site.send)
    monkeypatch.setattr(api, "upload", site.upload)
    return site
