"""The fake Jira site for the commands' tests: the site fixture stands it in for api.send and
api.upload, and replaces the settings and the credential store too."""

import pytest
from cli_kit import credentials

from jira_tools import api, config
from jira_tools.config import Config
from jira_tools.memory_site import FakeSite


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
