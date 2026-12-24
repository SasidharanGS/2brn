import logging

import aiosqlite
import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

from brn_daemon.db import get_db_path, init_db


class MemoryKeyring(KeyringBackend):
    """A secret store that lives in memory, so tests behave the same on every OS
    and never touch the real keychain."""

    priority = 1  # type: ignore[assignment]

    def __init__(self):
        super().__init__()
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        if self.store.pop((service, username), None) is None:
            raise PasswordDeleteError(username)


@pytest.fixture(autouse=True)
def memory_keyring():
    previous = keyring.get_keyring()
    backend = MemoryKeyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(previous)


@pytest.fixture
def tmp_home(tmp_path, monkeypatch):
    monkeypatch.setenv("BRN_HOME", str(tmp_path))
    root = logging.getLogger()
    handlers = root.handlers[:]
    yield tmp_path
    # A test that starts the daemon's lifespan leaves its log file open.
    for handler in set(root.handlers) - set(handlers):
        handler.close()
    root.handlers[:] = handlers

@pytest.fixture
async def db(tmp_home):
    await init_db()
    path = get_db_path()
    async with aiosqlite.connect(path) as conn:
        await conn.execute("PRAGMA foreign_keys = ON")
        yield conn
