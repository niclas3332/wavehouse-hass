"""Fixtures: custom integrations on, a fake wavehouse server, a config entry."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wavehouse.const import CONF_KEY, DOMAIN

from .fake_wavehouse import KEY, FakeWavehouse


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components/ in every test."""
    yield


@pytest.fixture
async def wavehouse(socket_enabled):
    """A running fake wavehouse (on 127.0.0.1, so sockets are allowed)."""
    fake = FakeWavehouse()
    await fake.start()
    yield fake
    await fake.close()


@pytest.fixture
def entry(hass, wavehouse) -> MockConfigEntry:
    """A config entry for the fake server (not set up yet)."""
    e = MockConfigEntry(
        domain=DOMAIN,
        title="wavehouse (tester)",
        unique_id=f"{wavehouse.url}|u1",
        data={"url": wavehouse.url, CONF_KEY: KEY},
    )
    e.add_to_hass(hass)
    return e
