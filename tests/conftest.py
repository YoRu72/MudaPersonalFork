"""Shared pytest setup.

Each test gets its own empty account-state store (mudafork_account_state.json):
the running bot keeps small per-account records there (Fast setup marks, the
detected roll-reset minute, ...), and a fake client must neither write that file
into the project folder nor read a record another test left behind.
"""

import itertools
import sys

import pytest

_counter = itertools.count()


@pytest.fixture(autouse=True)
def _isolated_account_state(tmp_path_factory, monkeypatch):
    bot = sys.modules.get("mudae_bot")
    if bot is not None and hasattr(bot, "_account_state_store"):
        from mudae_core.account_state import AccountStateStore

        folder = tmp_path_factory.getbasetemp()
        monkeypatch.setattr(bot, "_account_state_store",
                            AccountStateStore(str(folder / "account-state-{}.json".format(next(_counter)))))
    yield
