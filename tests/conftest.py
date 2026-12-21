"""pytest automatically loads conftest.py and shares its fixtures with every
test file in this folder -- no import needed."""

import pytest

from skycart import auth, client


@pytest.fixture(autouse=True)
def fake_credentials(monkeypatch):
    """Every test gets a pretend token and subscription key, so nothing tries
    to read a real .env or token file."""
    monkeypatch.setenv("BB_SUBSCRIPTION_KEY", "test-subscription-key")
    # If you have SKYCART_API_URL set for Sky Mock, tests still act like the real API.
    monkeypatch.delenv("SKYCART_API_URL", raising=False)
    monkeypatch.setattr(auth, "get_valid_access_token", lambda: "test-access-token")
    monkeypatch.setattr(client.time, "sleep", lambda seconds: None)  # don't actually wait
