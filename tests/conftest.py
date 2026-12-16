"""Shared test setup."""
import pytest


@pytest.fixture(autouse=True)
def no_live_simulator(monkeypatch):
    """Never spawn the real live crowd simulator from an app lifespan; tests that need a child set their own cmd."""
    monkeypatch.setenv("LOCUSCONNECT_SIM_CMD", "off")
