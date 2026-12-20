"""``app.windows_loop``: the event loop MQTT needs on Windows."""

import asyncio
import logging

import pytest
from uvicorn import Config

from app import windows_loop
from tests.platform_support import WINDOWS


def test_the_advertised_uvicorn_option_gives_a_selector_loop():
    option, value = windows_loop.SELECTOR_LOOP_OPTION.split(" ")
    assert option == "--loop"
    factory = Config("app.main:app", loop=value).get_loop_factory()
    assert factory is asyncio.SelectorEventLoop


async def _detected() -> bool:
    return windows_loop.running_on_proactor()


def test_a_selector_loop_is_fine():
    assert asyncio.run(_detected(), loop_factory=asyncio.SelectorEventLoop) is False
    assert windows_loop.running_on_proactor() is False  # no loop at all


@pytest.mark.skipif(not WINDOWS, reason="the Proactor loop is Windows only")
def test_the_default_windows_loop_is_detected():
    assert asyncio.run(_detected(), loop_factory=asyncio.ProactorEventLoop) is True


@pytest.mark.parametrize("proactor", [True, False])
def test_startup_names_the_option_only_when_it_is_needed(monkeypatch, caplog, proactor):
    monkeypatch.setattr(windows_loop, "running_on_proactor", lambda: proactor)
    with caplog.at_level(logging.WARNING, logger=windows_loop.__name__):
        windows_loop.warn_if_mqtt_cannot_run()
    assert (windows_loop.SELECTOR_LOOP_OPTION in caplog.text) is proactor
