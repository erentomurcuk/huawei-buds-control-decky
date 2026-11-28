# SPDX-License-Identifier: GPL-3.0-only
"""Decky plugin backend for Huawei Buds Control.

The heavy lifting lives in ``py_modules/huawei_buds``: a port of the Huawei SPP
control protocol (derived from OpenFreebuds, GPL-3.0) that talks to the
earbuds over an RFCOMM socket and exposes a JSON-ready snapshot. This file only
wires it to the Decky loader: settings storage, the RPC surface the frontend
calls, and the ``buds_state`` event the backend pushes after every change.
"""

import asyncio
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


class Plugin:
    async def _main(self):
        self.loop = asyncio.get_event_loop()

        async def get_setting(key, default=None):
            return await decky.get_setting(key, default)

        async def set_setting(key, value):
            await decky.set_setting(key, value)

        async def emit(snapshot):
            await decky.emit("buds_state", snapshot)

        self.service = BudsService(
            get_setting=get_setting,
            set_setting=set_setting,
            logger=decky.logger,
            emit=emit,
        )
        await self.service.start()
        decky.logger.info("Huawei Buds Control backend started")

    async def _unload(self):
        decky.logger.info("Huawei Buds Control backend stopping")
        await self.service.stop()

    async def _uninstall(self):
        await self.service.stop()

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
