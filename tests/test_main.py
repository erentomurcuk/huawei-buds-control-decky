# SPDX-License-Identifier: GPL-3.0-only
"""Tests for main.py's decky integration layer.

main.py is imported against a stub ``decky`` module shaped exactly like the
surface the real loader provides (constants, ``logger``, ``emit`` — the same
list the decky-plugin-template's decky.pyi documents). If main.py ever grows
a dependency on something the loader does not actually provide, these tests
are where it shows up first.

The service loop itself is not started here; it is covered by test_service.py.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
import os
import sys
import tempfile
import types
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _install_decky_stub(settings_dir: str) -> types.ModuleType:
    """A minimal stand-in for the loader's injected decky module."""
    stub = types.ModuleType("decky")
    stub.DECKY_PLUGIN_DIR = str(REPO_ROOT)
    stub.DECKY_PLUGIN_SETTINGS_DIR = settings_dir
    stub.logger = logging.getLogger("decky-stub")
    stub.emitted: list = []

    async def emit(event, *args):
        stub.emitted.append((event, args))

    stub.emit = emit
    sys.modules["decky"] = stub
    return stub


def _import_main() -> types.ModuleType:
    sys.modules.pop("main", None)
    return importlib.import_module("main")


def _fresh_store():
    tmp = tempfile.mkdtemp(prefix="hbc-settings-")
    stub = _install_decky_stub(tmp)
    main = _import_main()
    stub.DECKY_PLUGIN_SETTINGS_DIR = tmp
    return main, stub, tmp


async def test_settings_roundtrip_and_atomic_write():
    main, _, tmp = _fresh_store()
    store = main.PluginSettings()
    assert await store.get("deviceAddress") is None
    assert await store.get("pollInterval", 25) == 25

    await store.set("deviceAddress", "AA:BB:CC:DD:EE:FF")
    await store.set("pollInterval", 40)
    await asyncio.sleep(0.7)  # let the debounced flush land

    path = os.path.join(tmp, "settings.json")
    with open(path, encoding="utf-8") as f:
        on_disk = json.load(f)
    assert on_disk == {"deviceAddress": "AA:BB:CC:DD:EE:FF", "pollInterval": 40}
    # The atomic write leaves no temp file behind.
    assert not os.path.exists(path + ".tmp")

    # A new store instance (next plugin start) reads the same values.
    reopened = main.PluginSettings()
    assert await reopened.get("deviceAddress") == "AA:BB:CC:DD:EE:FF"
    assert await reopened.get("pollInterval") == 40


async def test_settings_debounce_coalesces_rapid_writes():
    main, _, tmp = _fresh_store()
    store = main.PluginSettings()

    flushes = []
    real_flush = store.flush_now
    store.flush_now = lambda: (flushes.append(1), real_flush())  # type: ignore

    for seconds in range(10, 60, 5):
        await store.set("pollInterval", seconds)
    await asyncio.sleep(0.7)

    assert len(flushes) == 1, "a slider drag must produce one flush, not ten"
    with open(os.path.join(tmp, "settings.json"), encoding="utf-8") as f:
        assert json.load(f)["pollInterval"] == 55  # the last value wins


async def test_settings_survive_a_corrupt_file():
    _, _, tmp = _fresh_store()
    path = os.path.join(tmp, "settings.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write("{ not json ]")

    main = _import_main()
    store = main.PluginSettings()
    assert await store.get("deviceAddress") is None  # starts fresh, no crash
    await store.set("deviceAddress", "AA:BB:CC:DD:EE:FF")
    await asyncio.sleep(0.7)
    with open(path, encoding="utf-8") as f:
        assert json.load(f)["deviceAddress"] == "AA:BB:CC:DD:EE:FF"


async def test_main_wires_service_snapshots_to_the_loader_event():
    """Plugin._main must hand the service an emit that reaches the loader
    under the event name the frontend listens for. The service itself is
    faked so the session loop (and bluetoothctl) never starts."""
    main, stub, _ = _fresh_store()

    captured: dict = {}

    class FakeService:
        def __init__(self, *, get_setting, set_setting, logger, emit):
            captured["get_setting"] = get_setting
            captured["set_setting"] = set_setting
            captured["emit"] = emit

        async def start(self):
            captured["started"] = True

        async def stop(self):
            captured["stopped"] = True

    real_service = main.BudsService
    main.BudsService = FakeService  # type: ignore
    try:
        plugin = main.Plugin()
        await plugin._main()
        assert captured["started"] is True
        assert captured["get_setting"] is not None
        assert captured["set_setting"] is not None

        # The emit handed to the service must forward snapshots to the
        # loader under "buds_state".
        await captured["emit"]({"phase": "connected"})
        assert stub.emitted == [("buds_state", ({"phase": "connected"},))]

        # Teardown must stop the service and flush settings.
        await plugin._unload()
        assert captured["stopped"] is True
    finally:
        main.BudsService = real_service  # type: ignore
