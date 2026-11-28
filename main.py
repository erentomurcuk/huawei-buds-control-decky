# SPDX-License-Identifier: GPL-3.0-only
"""Decky plugin backend for Huawei Buds Control.

The heavy lifting lives in ``py_modules/huawei_buds``: a port of the Huawei SPP
control protocol (derived from OpenFreebuds, GPL-3.0) that talks to the
earbuds over an RFCOMM socket and exposes a JSON-ready snapshot. This file only
wires it to the Decky loader: settings storage, the RPC surface the frontend
calls, and the ``buds_state`` event the backend pushes after every change.

Settings are the plugin's own JSON file under ``DECKY_PLUGIN_SETTINGS_DIR``
(the loader provides the directory, not a settings API), written atomically
and debounced so the poll-interval slider does not hammer the filesystem.
"""

import asyncio
import json
import os
import sys

import decky

# The loader exposes plugin-local modules through py_modules; make the import
# robust in case the path setup differs (e.g. running outside the loader).
_PLUGIN_DIR = getattr(decky, "DECKY_PLUGIN_DIR", None) or os.path.dirname(os.path.realpath(__file__))
if _PLUGIN_DIR not in sys.path:
    sys.path.insert(0, _PLUGIN_DIR)

from py_modules.huawei_buds import profiles  # noqa: E402
from py_modules.huawei_buds.service import BudsService  # noqa: E402


class PluginSettings:
    """JSON settings in DECKY_PLUGIN_SETTINGS_DIR.

    The loader creates the directory and passes it via env/constant. Writes
    go to a temp file first (a crashed process must not corrupt settings),
    and repeated writes are coalesced so a slider drag is one flush.
    """

    FLUSH_DELAY = 0.5

    def __init__(self):
        settings_dir = getattr(decky, "DECKY_PLUGIN_SETTINGS_DIR", None) \
            or os.environ.get("DECKY_PLUGIN_SETTINGS_DIR", _PLUGIN_DIR)
        os.makedirs(settings_dir, exist_ok=True)
        self._path = os.path.join(settings_dir, "settings.json")
        self._data: dict = {}
        self._flush_task: asyncio.Task | None = None
        try:
            with open(self._path, encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                self._data = loaded
        except (OSError, ValueError):
            decky.logger.warning("settings.json unreadable, starting fresh")

    async def get(self, key, default=None):
        return self._data.get(key, default)

    async def set(self, key, value):
        self._data[key] = value
        if self._flush_task is not None:
            self._flush_task.cancel()
        self._flush_task = asyncio.get_running_loop().create_task(self._flush_soon())

    async def _flush_soon(self):
        try:
            await asyncio.sleep(self.FLUSH_DELAY)
        except asyncio.CancelledError:
            return  # a newer write replaced this one
        self.flush_now()

    def flush_now(self):
        tmp = self._path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=1)
            os.replace(tmp, self._path)
        except OSError:
            decky.logger.exception("could not persist settings")


class Plugin:
    async def _main(self):
        self.loop = asyncio.get_event_loop()
        self.settings = PluginSettings()

        async def emit(snapshot):
            await decky.emit("buds_state", snapshot)

        self.service = BudsService(
            get_setting=self.settings.get,
            set_setting=self.settings.set,
            logger=decky.logger,
            emit=emit,
        )
        await self.service.start()
        decky.logger.info("Huawei Buds Control backend started")

    async def _unload(self):
        await self._teardown("unloading")

    async def _uninstall(self):
        await self._teardown("uninstalling")

    async def _teardown(self, why: str):
        service = getattr(self, "service", None)
        if service is not None:
            decky.logger.info("Huawei Buds Control backend %s", why)
            await service.stop()
        settings = getattr(self, "settings", None)
        if settings is not None:
            settings.flush_now()

    # -- State ------------------------------------------------------------

    async def get_state(self) -> dict:
        """Full snapshot; the frontend also receives pushed updates."""
        return await self.service.get_state()

    async def refresh(self) -> dict:
        return await self.service.refresh()

    async def list_devices(self) -> list:
        """Paired/known Bluetooth devices for the picker."""
        return await self.service.list_devices()

    async def select_device(self, address: str | None):
        """Pick a device explicitly, or pass None to go back to automatic."""
        await self.service.select_device(address)

    # -- Device controls ----------------------------------------------------

    async def set_noise(self, mode: str, level: str | None = None) -> dict:
        return await self.service.set_noise(mode, level)

    async def select_preset(self, preset_id: int) -> dict:
        return await self.service.select_preset(preset_id)

    async def set_gesture(self, control: str, side: str | None, action: str) -> dict:
        return await self.service.set_gesture(control, side, action)

    async def set_auto_pause(self, enabled: bool) -> dict:
        return await self.service.set_auto_pause(enabled)

    async def set_low_latency(self, enabled: bool) -> dict:
        return await self.service.set_low_latency(enabled)

    async def set_sound_pref(self, preference: str) -> dict:
        return await self.service.set_sound_pref(preference)

    async def control_connect(self):
        await self.service.control_connect()

    async def control_disconnect(self):
        await self.service.control_disconnect()

    # -- Settings -----------------------------------------------------------

    async def get_settings(self) -> dict:
        return await self.service.settings_summary()

    async def set_profile_override(self, profile_id: str):
        await self.service.set_profile_override(profile_id)

    async def set_poll_interval(self, seconds: int):
        await self.service.set_poll_interval(seconds)

    async def get_supported_profiles(self) -> list:
        return [{"id": profiles.DeviceProfile.AUTOMATIC_ID, "title": "Automatic (detect)"}] + [
            {"id": p.id, "title": p.title} for p in profiles.ALL_PROFILES
        ]
