"""Default tests must not contact providers or YouTube."""
import socket

import pytest


@pytest.fixture(autouse=True)
def no_network(monkeypatch, tmp_path):
    # Keep persistent evidence caches isolated from the user's files and other tests.
    monkeypatch.setenv("HOME", str(tmp_path))
    def blocked(*args, **kwargs):
        raise AssertionError("Network forbidden in offline tests")
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
