# SPDX-License-Identifier: GPL-3.0-only
"""Device discovery, session orchestration and the state snapshot.

The apply/write logic is ported from Huawei Audio Control for Mac
(DeviceState.swift); Bluetooth device handling is adapted to SteamOS, where
the plugin backend runs as root and enumerates devices through
``bluetoothctl``. Protocol data and algorithms derived from OpenFreebuds
(GPL-3.0).
"""

from __future__ import annotations

import asyncio
import re
import time
from copy import deepcopy

from . import profiles as P
from .link import Feature, HuaweiLink, LinkError
from .protocol import Cmd, ControlPacket

DEFAULT_POLL_INTERVAL = 25
MIN_POLL_INTERVAL = 10
MAX_POLL_INTERVAL = 120

GESTURE_CONTROL_TITLES = {
    "double_tap": "Double tap",
    "triple_tap": "Triple tap",
    "long_tap": "Press & hold",
    "noise_cycle": "Noise-control cycle",
    "combined_long_tap": "Press & hold",
    "swipe": "Swipe",
    "power_button": "Power button",
}
SIDE_TITLES = {"left": "Left", "right": "Right", "in_call": "During a call"}

_DEVICE_LINE = re.compile(r"Device\s+([0-9A-Fa-f:]{17})\s*(.*)")
_INFO_FIELD = re.compile(r"^\s*([A-Za-z]+):\s*(.*)$")

# How writes map to protocol fields. Primary key drives the read-back matcher;
# "both" writes the same code to keys 1 and 2 because that handler stores one
# shared action.
_GESTURE_WRITES = {
    ("double_tap", "left"): (Feature.DOUBLE_TAP, (1,), P.CONTROL_DOUBLE_TAP),
    ("double_tap", "right"): (Feature.DOUBLE_TAP, (2,), P.CONTROL_DOUBLE_TAP),
    ("double_tap", "in_call"): (Feature.DOUBLE_TAP, (4,), P.CONTROL_DOUBLE_TAP_IN_CALL),
    ("triple_tap", "left"): (Feature.TRIPLE_TAP, (1,), P.CONTROL_TRIPLE_TAP),
    ("triple_tap", "right"): (Feature.TRIPLE_TAP, (2,), P.CONTROL_TRIPLE_TAP),
    ("long_tap", "left"): (Feature.HOLD, (1,), P.CONTROL_LONG_TAP),
    ("long_tap", "right"): (Feature.HOLD, (2,), P.CONTROL_LONG_TAP),
    ("long_tap", "in_call"): (Feature.HOLD, (4,), P.CONTROL_LONG_TAP_IN_CALL),
    ("noise_cycle", "left"): (Feature.NOISE_CYCLE, (1,), P.CONTROL_NOISE_CYCLE),
    ("noise_cycle", "right"): (Feature.NOISE_CYCLE, (2,), P.CONTROL_NOISE_CYCLE),
    ("swipe", None): (Feature.SWIPE, (1, 2), P.CONTROL_SWIPE),
    ("power_button", None): (Feature.POWER_BUTTON, (1, 2), P.CONTROL_POWER_BUTTON),
    ("combined_long_tap", None): (Feature.HOLD, (1, 2), P.CONTROL_COMBINED_LONG_TAP),
}


def _signed(value: int) -> bytes:
    return (value & 0xFF).to_bytes(1, "big")


class BudsService:
    """Owns one earbud session and the JSON-ready snapshot the UI renders.

    A background loop keeps the session alive: it picks a target device,
    brings the audio link up via ``bluetoothctl`` if needed, opens the control
    channel and polls readings. Writes from the UI go through the same link
    and are confirmed by a read-back before being reported as successful.
    """

    def __init__(self, *, get_setting, set_setting, logger, emit):
        self._get_setting = get_setting
        self._set_setting = set_setting
        self._log = logger
        self._emit_cb = emit  # async callable(dict)

        self.link = HuaweiLink()
        self.link.on_packet = self._apply
        self.link.on_closed = self._on_link_closed

        self.profile: P.DeviceProfile = P.FREEBUDS_6I
        self.phase = "idle"  # idle | connecting | connected
        self.manually_stopped = False
        self.device_name: str | None = None
        self.target_address: str | None = None
        self._presets: dict[int, P.EQPreset] = {}
        # Option lists the firmware itself reported (parameter 3), which can
        # be narrower than the profile table.
        self._reported_options: dict[str, list[str]] = {}

        self.profile_override: str = P.DeviceProfile.AUTOMATIC_ID
        self.poll_interval: int = DEFAULT_POLL_INTERVAL

        self.snapshot: dict = self._empty_snapshot(self.profile)
        self._stopping = False
        self._loop_task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._wake_nonce = 0
        self._last_connect_attempt = 0.0
        self._anc_refresh_task: asyncio.Task | None = None

    # ------------------------------------------------------------------
    # Snapshot plumbing

    def _empty_snapshot(self, profile: P.DeviceProfile) -> dict:
        return {
            "phase": "idle",
            "manual": False,
            "address": None,
            "device_name": None,
            "model_code": None,
            "firmware": None,
            "hardware": None,
            "serial": None,
            "battery": {
                "overall": None, "left": None, "right": None, "case": None,
                "overall_charging": False, "left_charging": False,
                "right_charging": False, "case_charging": False,
            },
            "noise": {"mode": None, "cancelling_level": None, "awareness_mode": None},
            "eq": {"active_id": None, "presets": []},
            "gestures": {key: None for key in self._gesture_keys(profile)},
            "toggles": {"auto_pause": None, "low_latency": None, "sound_preference": None},
            "in_ear": {"left": None, "right": None},
            "error": None,
            "profile": self._profile_section(profile),
        }

    @staticmethod
    def _gesture_keys(profile: P.DeviceProfile) -> list[str]:
        keys: list[str] = []
        if profile.double_tap:
            if profile.double_tap.left: keys.append("double_tap_left")
            if profile.double_tap.right: keys.append("double_tap_right")
            if profile.double_tap.in_call: keys.append("double_tap_in_call")
        if profile.triple_tap:
            if profile.triple_tap.left: keys.append("triple_tap_left")
            if profile.triple_tap.right: keys.append("triple_tap_right")
        if profile.long_tap:
            if profile.long_tap.kind == "combined":
                keys.append("combined_long_tap")
            else:
                if profile.long_tap.left: keys.append("long_tap_left")
                if profile.long_tap.right: keys.append("long_tap_right")
                if profile.long_tap.in_call: keys.append("long_tap_in_call")
        if profile.noise_cycle:
            keys += ["noise_cycle_left", "noise_cycle_right"]
        if profile.swipe: keys.append("swipe")
        if profile.power_button: keys.append("power_button")
        return keys

    def _profile_section(self, profile: P.DeviceProfile) -> dict:
        """Capabilities the UI is allowed to draw controls for."""
        anc = None
        if profile.anc is not None:
            anc = {
                "levels": list(profile.anc.levels),
                "voice_boost": profile.anc.voice_boost,
            }
        eq = None
        if profile.eq is not None:
            eq = {"custom": profile.eq.custom, "reads_state": profile.eq.reads_state}
        return {
            "id": profile.id,
            "title": profile.title,
            "anc": anc,
            "eq": eq,
            "auto_pause": profile.auto_pause,
            "low_latency": profile.low_latency,
            "sound_preference": profile.sound_preference,
            "has_tws_battery": profile.has_tws_battery,
            "has_in_ear": profile.has_in_ear,
            "gestures": self._gesture_controls(profile),
        }

    def _gesture_controls(self, profile: P.DeviceProfile) -> list[dict]:
        controls: list[dict] = []

        def side(side_name: str, options: list[str]) -> dict:
            return {
                "side": side_name,
                "label": SIDE_TITLES.get(side_name, side_name),
                "options": options,
            }

        reported = self._reported_options
        if profile.double_tap:
            sides = []
            if profile.double_tap.left:
                sides.append(side("left", reported.get("double_tap")
                                  or P.options_for(profile, P.CONTROL_DOUBLE_TAP)))
            if profile.double_tap.right:
                sides.append(side("right", reported.get("double_tap")
                                  or P.options_for(profile, P.CONTROL_DOUBLE_TAP)))
            if profile.double_tap.in_call:
                sides.append(side("in_call", P.options_for(profile, P.CONTROL_DOUBLE_TAP_IN_CALL)))
            if sides:
                controls.append({"control": "double_tap",
                                  "title": GESTURE_CONTROL_TITLES["double_tap"], "sides": sides})
        if profile.triple_tap:
            options = reported.get("triple_tap") or P.options_for(profile, P.CONTROL_TRIPLE_TAP)
            sides = []
            if profile.triple_tap.left: sides.append(side("left", options))
            if profile.triple_tap.right: sides.append(side("right", options))
            if sides:
                controls.append({"control": "triple_tap",
                                  "title": GESTURE_CONTROL_TITLES["triple_tap"], "sides": sides})
        if profile.long_tap:
            if profile.long_tap.kind == "combined":
                controls.append({"control": "combined_long_tap",
                                 "title": GESTURE_CONTROL_TITLES["combined_long_tap"],
                                 "sides": [side("", P.options_for(profile, P.CONTROL_COMBINED_LONG_TAP))]})
            else:
                sides = []
                if profile.long_tap.left:
                    sides.append(side("left", P.options_for(profile, P.CONTROL_LONG_TAP)))
                if profile.long_tap.right:
                    sides.append(side("right", P.options_for(profile, P.CONTROL_LONG_TAP)))
                if profile.long_tap.in_call:
                    sides.append(side("in_call", P.options_for(profile, P.CONTROL_LONG_TAP_IN_CALL)))
                if sides:
                    controls.append({"control": "long_tap",
                                      "title": GESTURE_CONTROL_TITLES["long_tap"], "sides": sides})
        if profile.noise_cycle:
            options = P.options_for(profile, P.CONTROL_NOISE_CYCLE)
            sides = []
            if profile.long_tap is not None:
                if profile.long_tap.left: sides.append(side("left", options))
                if profile.long_tap.right: sides.append(side("right", options))
            if not sides:
                sides = [side("left", options), side("right", options)]
            controls.append({"control": "noise_cycle",
                              "title": GESTURE_CONTROL_TITLES["noise_cycle"], "sides": sides})
        if profile.swipe:
            controls.append({"control": "swipe",
                             "title": GESTURE_CONTROL_TITLES["swipe"],
                             "sides": [side("", P.options_for(profile, P.CONTROL_SWIPE))]})
        if profile.power_button:
            controls.append({"control": "power_button",
                             "title": GESTURE_CONTROL_TITLES["power_button"],
                             "sides": [side("", P.options_for(profile, P.CONTROL_POWER_BUTTON))]})
        return controls

    def _refresh_profile_section(self):
        self.snapshot["profile"] = self._profile_section(self.profile)
        self.snapshot["gestures"] = {
            key: None for key in self._gesture_keys(self.profile)
        }

    async def emit(self):
        self.snapshot["phase"] = self.phase
        self.snapshot["manual"] = self.manually_stopped
        self.snapshot["address"] = self.target_address
        self.snapshot["device_name"] = self.device_name
        try:
            await self._emit_cb(deepcopy(self.snapshot))
        except Exception:
            self._log.exception("emit failed")

    # ------------------------------------------------------------------
    # Applying packets to the snapshot. Ported from DeviceState.swift so the
    # panel only ever shows what the earbuds actually report.

    def _apply(self, packet: ControlPacket):
        profile = self.profile
        command = packet.command

        if command == Cmd.INFO:
            code = packet.text(10) or packet.text(15)
            if code: self.snapshot["model_code"] = code
            value = packet.text(7)
            if value: self.snapshot["firmware"] = value
            value = packet.text(3)
            if value: self.snapshot["hardware"] = value
            value = packet.text(9)
            if value: self.snapshot["serial"] = value
        elif command in (Cmd.BATTERY, Cmd.BATTERY_PUSH):
            self._apply_battery(packet)
        elif command == Cmd.NOISE_STATE:
            if profile.anc is not None:
                self._apply_noise(packet)
        elif command == Cmd.EQ_STATE:
            if profile.eq is not None:
                self._apply_eq(packet)
        elif command == Cmd.DOUBLE_TAP_READ:
            if profile.power_button:
                self._apply_power_button(packet)
            elif profile.double_tap is not None:
                self.snapshot["gestures"]["double_tap_left"] = self._tap_action(packet, 1, P.CONTROL_DOUBLE_TAP)
                self.snapshot["gestures"]["double_tap_right"] = self._tap_action(packet, 2, P.CONTROL_DOUBLE_TAP)
                if profile.double_tap.in_call:
                    value = packet.signed_byte(4)
                    if value is not None:
                        self.snapshot["gestures"]["double_tap_in_call"] = P.action_for(profile, value, P.CONTROL_DOUBLE_TAP_IN_CALL)
                self._reported_options["double_tap"] = self._options_from_param(
                    packet, P.CONTROL_DOUBLE_TAP, profile.double_tap.options)
                self.snapshot["profile"] = self._profile_section(profile)
        elif command == Cmd.TRIPLE_TAP_READ:
            if profile.triple_tap is not None:
                self.snapshot["gestures"]["triple_tap_left"] = self._tap_action(packet, 1, P.CONTROL_TRIPLE_TAP)
                self.snapshot["gestures"]["triple_tap_right"] = self._tap_action(packet, 2, P.CONTROL_TRIPLE_TAP)
                self._reported_options["triple_tap"] = self._options_from_param(
                    packet, P.CONTROL_TRIPLE_TAP, profile.triple_tap.options)
                self.snapshot["profile"] = self._profile_section(profile)
        elif command == Cmd.HOLD_READ:
            self._apply_hold(packet)
        elif command == Cmd.SWIPE_READ:
            if profile.swipe:
                value = packet.signed_byte(1)
                if value is not None:
                    self.snapshot["gestures"]["swipe"] = P.action_for(profile, value, P.CONTROL_SWIPE)
        elif command == Cmd.CYCLE_READ:
            self._apply_noise_cycle(packet)
        elif command == Cmd.AUTO_PAUSE_READ:
            if profile.auto_pause:
                value = packet.boolean(1)
                if value is not None:
                    self.snapshot["toggles"]["auto_pause"] = value
        elif command == Cmd.LATENCY:
            if profile.low_latency:
                value = packet.boolean(2)
                if value is not None:
                    self.snapshot["toggles"]["low_latency"] = value
        elif command == Cmd.SOUND_PREF_READ:
            if profile.sound_preference:
                raw = packet.byte(2)
                if raw is None: raw = packet.byte(1)
                if raw is not None:
                    for name, value in P.SOUND_PREF_VALUES.items():
                        if value == raw:
                            self.snapshot["toggles"]["sound_preference"] = name
        elif command == Cmd.IN_EAR_STATE:
            if profile.reads_in_ear:
                value = packet.boolean(1)
                if value is not None: self.snapshot["in_ear"]["left"] = value
                value = packet.boolean(2)
                if value is not None: self.snapshot["in_ear"]["right"] = value
        elif command == Cmd.WEAR_STATE:
            if profile.has_in_ear:
                value = packet.boolean(8)
                if value is not None: self.snapshot["in_ear"]["left"] = value
                value = packet.boolean(9)
                if value is not None: self.snapshot["in_ear"]["right"] = value
            if profile.refreshes_anc_on_wear_push and self._anc_refresh_task is None:
                # FreeLace Pro reuses this push for on-device ANC changes.
                # Poll the ANC state so the panel does not wait for the next tick.
                self._anc_refresh_task = asyncio.create_task(self._refresh_anc_after_push())
        # Anything else is an unsolicited push we do not interpret; the Swift
        # app logs it, the decoder already resynced past it.

    def _tap_action(self, packet: ControlPacket, key: int, control: str) -> str | None:
        value = packet.signed_byte(key)
        if value is None:
            return None
        return P.action_for(self.profile, value, control)

    def _options_from_param(self, packet: ControlPacket, control: str,
                            fallback: tuple[str, ...]) -> list[str]:
        """Device parameter 3 lists the codes this firmware accepts. Fall back
        to the profile table when a model omits it."""
        raw = packet.raw(3)
        if raw is None:
            return list(fallback)
        result: list[str] = []
        for byte in raw:
            code = byte - 256 if byte >= 128 else byte
            action = P.action_for(self.profile, code, control)
            if action == P.GESTURE_UNSUPPORTED or action in result:
                continue
            result.append(action)
        return result or list(fallback)

    def _apply_battery(self, packet: ControlPacket):
        battery = self.snapshot["battery"]
        overall = packet.byte(1)
        if overall is not None: battery["overall"] = overall
        flags = packet.raw(3)

        if not self.profile.has_tws_battery:
            battery["left"] = None
            battery["right"] = None
            battery["case"] = None
            if flags:
                battery["overall_charging"] = any(b != 0 for b in flags)
            return

        bud = packet.raw(2)
        if bud is not None and len(bud) >= 2:
            battery["left"] = bud[0]
            battery["right"] = bud[1]
            if len(bud) > 2: battery["case"] = bud[2]
        if flags:
            if len(flags) >= 2:
                battery["left_charging"] = flags[0] != 0
                battery["right_charging"] = flags[1] != 0
                if len(flags) > 2: battery["case_charging"] = flags[2] != 0
            else:
                battery["overall_charging"] = flags[0] != 0

    def _apply_noise(self, packet: ControlPacket):
        value = packet.raw(1)
        if value is None or len(value) != 2:
            return
        level, mode_value = value[0], value[1]
        mode = None
        for name, raw in P.NOISE_MODE_VALUES.items():
            if raw == mode_value: mode = name
        if mode is None: return
        noise = self.snapshot["noise"]
        noise["mode"] = mode
        noise["cancelling_level"] = None
        noise["awareness_mode"] = None
        if mode == "cancellation":
            for name, raw in P.CANCELLING_LEVEL_VALUES.items():
                if raw == level and name in (self.profile.anc.levels if self.profile.anc else ()):
                    noise["cancelling_level"] = name
        elif mode == "awareness":
            if self.profile.anc is not None and self.profile.anc.voice_boost:
                for name, raw in P.AWARENESS_VALUES.items():
                    if raw == level: noise["awareness_mode"] = name
            else:
                noise["awareness_mode"] = "standard"

    def _apply_eq(self, packet: ControlPacket):
        capability = self.profile.eq
        if capability is None:
            return
        offered: dict[int, P.EQPreset] = {p.id: p for p in capability.built_ins}

        # FreeLace Pro 2 has no predefined table; its firmware reports the
        # available built-in ids in parameter 3. Other models use a fixed
        # table because the raw ids are renumbered (Pro 3/4/5).
        if capability.uses_reported_built_ins:
            raw = packet.raw(3)
            if raw:
                offered = {i: P.EQPreset(i, P.preset_title(i)) for i in raw}

        # Custom presets are fixed 36-byte records: id, band count, bands, then
        # a NUL-padded label. Keep the label inside its own record: scanning to
        # the end of the whole blob would pick up the next record's id and
        # curve as label bytes.
        if capability.custom:
            custom = packet.raw(8)
            if custom:
                record_size = 36
                offset = 0
                while offset + 2 <= len(custom):
                    record_end = min(offset + record_size, len(custom))
                    preset_id = custom[offset]
                    bands = custom[offset + 1]
                    data_end = offset + 2 + bands
                    if data_end > record_end:
                        break
                    curve = bytes(custom[offset + 2:data_end])
                    label_bytes = bytes(custom[data_end:record_end]).split(b"\x00", 1)[0]
                    try:
                        label = label_bytes.decode("utf-8")
                    except UnicodeDecodeError:
                        label = ""
                    if label:
                        offered[preset_id] = P.EQPreset(preset_id, label, curve)
                    offset += record_size

        self._presets = offered
        self.snapshot["eq"]["presets"] = [
            {"id": p.id, "label": p.title, "custom": p.custom_data is not None}
            for p in offered.values()
        ]

        active = packet.byte(2)
        if active is not None:
            if active not in offered:
                offered[active] = P.EQPreset(active, P.preset_title(active))
                self.snapshot["eq"]["presets"].append(
                    {"id": active, "label": offered[active].title, "custom": False})
            self.snapshot["eq"]["active_id"] = active

    def _apply_hold(self, packet: ControlPacket):
        long_tap = self.profile.long_tap
        if long_tap is None: return
        gestures = self.snapshot["gestures"]
        if long_tap.kind == "combined":
            value = packet.signed_byte(1)
            if value is not None:
                gestures["combined_long_tap"] = P.action_for(self.profile, value, P.CONTROL_COMBINED_LONG_TAP)
        else:
            if long_tap.left:
                value = packet.signed_byte(1)
                if value is not None:
                    gestures["long_tap_left"] = P.action_for(self.profile, value, P.CONTROL_LONG_TAP)
            if long_tap.right:
                value = packet.signed_byte(2)
                if value is not None:
                    gestures["long_tap_right"] = P.action_for(self.profile, value, P.CONTROL_LONG_TAP)
            if long_tap.in_call:
                value = packet.signed_byte(4)
                if value is not None:
                    gestures["long_tap_in_call"] = P.action_for(self.profile, value, P.CONTROL_LONG_TAP_IN_CALL)

    def _apply_noise_cycle(self, packet: ControlPacket):
        if not self.profile.noise_cycle or self.profile.long_tap is None: return
        long_tap = self.profile.long_tap
        gestures = self.snapshot["gestures"]
        if long_tap.left:
            value = packet.signed_byte(1)
            if value is not None:
                gestures["noise_cycle_left"] = P.action_for(self.profile, value, P.CONTROL_NOISE_CYCLE)
        if long_tap.right:
            value = packet.signed_byte(2)
            if value is not None:
                gestures["noise_cycle_right"] = P.action_for(self.profile, value, P.CONTROL_NOISE_CYCLE)

    def _apply_power_button(self, packet: ControlPacket):
        if not self.profile.power_button: return
        value = packet.signed_byte(1)
        if value is not None:
            self.snapshot["gestures"]["power_button"] = P.action_for(self.profile, value, P.CONTROL_POWER_BUTTON)

    async def _refresh_anc_after_push(self):
        try:
            if self.link.is_open:
                await self.link.read(Feature.NOISE_CONTROL)
        except (LinkError, asyncio.TimeoutError):
            pass
        finally:
            self._anc_refresh_task = None

    # ------------------------------------------------------------------
    # Reads

    async def refresh_all(self):
        await self._refresh_readings()
        try:
            await self.link.read(Feature.INFO)
        except LinkError:
            pass

    async def _refresh_readings(self):
        for feature in self._poll_features():
            try:
                await self.link.read(feature)
            except LinkError:
                pass

    def _poll_features(self) -> list[Feature]:
        profile = self.profile
        features = [Feature.BATTERY]
        if profile.reads_in_ear: features.append(Feature.IN_EAR)
        if profile.anc is not None: features.append(Feature.NOISE_CONTROL)
        if profile.eq is not None and profile.eq.reads_state: features.append(Feature.EQ)
        if profile.power_button: features.append(Feature.POWER_BUTTON)
        if profile.double_tap is not None: features.append(Feature.DOUBLE_TAP)
        if profile.triple_tap is not None: features.append(Feature.TRIPLE_TAP)
        if profile.long_tap is not None:
            if profile.long_tap.kind == "combined" or \
               profile.long_tap.left or profile.long_tap.right or profile.long_tap.in_call:
                features.append(Feature.HOLD)
        if profile.noise_cycle: features.append(Feature.NOISE_CYCLE)
        if profile.swipe: features.append(Feature.SWIPE)
        if profile.auto_pause: features.append(Feature.AUTO_PAUSE)
        if profile.low_latency: features.append(Feature.LATENCY)
        if profile.sound_preference: features.append(Feature.SOUND_PREFERENCE)
        return features

    # ------------------------------------------------------------------
    # Writes. Each one is confirmed by a read-back before reporting success.

    async def _op(self, coro) -> dict:
        try:
            await coro
        except LinkError as e:
            self.snapshot["error"] = e.message
            await self.emit()
            return {"ok": False, "error": e.message}
        self.snapshot["error"] = None
        await self.emit()
        return {"ok": True, "error": None}

    async def set_noise(self, mode: str, level: str | None = None) -> dict:
        """Sets the noise mode, including the level when cancelling or aware.

        Switching modes sends 0xFF for the second byte, which asks the device
        to keep its stored level (the same thing OpenFreebuds does). Changing
        a level while the mode is already active sends the new level instead.
        """
        anc = self.profile.anc
        if anc is None:
            return await self._op(self._reject("Noise control is not available on this model."))
        if mode not in P.NOISE_MODE_VALUES:
            return await self._op(self._reject("Unknown noise mode."))

        changing_mode = self.snapshot["noise"]["mode"] != mode
        expected_level: int | None = None
        if mode == "off":
            value = b"\x00\x00"
        elif mode == "cancellation":
            if level not in P.CANCELLING_LEVEL_VALUES: level = "normal"
            supports_levels = bool(anc.levels)
            keeps_stored = changing_mode or not supports_levels
            raw = P.CANCELLING_LEVEL_VALUES[level]
            value = b"\x01" + (b"\xff" if keeps_stored else bytes([raw]))
            expected_level = None if keeps_stored else raw
        else:  # awareness
            if level not in P.AWARENESS_VALUES: level = "standard"
            supports_levels = anc.voice_boost
            keeps_stored = changing_mode or not supports_levels
            raw = P.AWARENESS_VALUES[level] if supports_levels else 0x02
            value = b"\x02" + (b"\xff" if keeps_stored else bytes([raw]))
            expected_level = None if keeps_stored else raw

        mode_value = P.NOISE_MODE_VALUES[mode]

        def matcher(packet: ControlPacket) -> bool:
            state = packet.raw(1)
            if state is None or len(state) != 2: return False
            if state[1] != mode_value: return False
            if expected_level is None: return True
            return state[0] == expected_level

        return await self._op(self.link.write(Feature.NOISE_CONTROL, {1: value}, matcher))

    async def select_preset(self, preset_id: int) -> dict:
        capability = self.profile.eq
        if capability is None:
            return await self._op(self._reject("The equalizer is not available on this model."))
        preset = self._presets.get(preset_id)
        if preset is None:
            return await self._op(self._reject("Unknown equalizer preset."))

        if preset.custom_data is not None and not capability.custom:
            return await self._op(self._reject(
                "Custom equalizer presets are not supported on this model."))

        if not capability.reads_state:
            # Studio acknowledges the write but never reports the active
            # preset, so apply it optimistically instead of confirming.
            try:
                await self.link.write_nowait(Feature.EQ, preset.write_fields)
            except LinkError as e:
                self.snapshot["error"] = e.message
                await self.emit()
                return {"ok": False, "error": e.message}
            self.snapshot["eq"]["active_id"] = preset.id
            self.snapshot["error"] = None
            await self.emit()
            return {"ok": True, "error": None}

        def matcher(packet: ControlPacket) -> bool:
            return packet.byte(2) == preset.id

        return await self._op(self.link.write(Feature.EQ, preset.write_fields, matcher))

    async def set_gesture(self, control: str, side: str | None, action: str) -> dict:
        write = _GESTURE_WRITES.get((control, side))
        if write is None or not self._gesture_allowed(control, side):
            return await self._op(self._reject("That control is not available on this model."))
        feature, keys, context = write
        code = P.code_for(self.profile, action, context)
        if code is None:
            return await self._op(self._reject("That action is not supported by this model."))

        fields = {key: _signed(code) for key in keys}

        def matcher(packet: ControlPacket) -> bool:
            return packet.signed_byte(keys[0]) == code

        return await self._op(self.link.write(feature, fields, matcher))

    async def set_auto_pause(self, enabled: bool) -> dict:
        if not self.profile.auto_pause:
            return await self._op(self._reject("Auto-pause is not available on this model."))
        fields = {1: b"\x01" if enabled else b"\x00"}

        def matcher(packet: ControlPacket) -> bool:
            return packet.boolean(1) == enabled

        return await self._op(self.link.write(Feature.AUTO_PAUSE, fields, matcher))

    async def set_low_latency(self, enabled: bool) -> dict:
        if not self.profile.low_latency:
            return await self._op(self._reject("Low-latency mode is not available on this model."))
        fields = {1: b"\x01" if enabled else b"\x00"}

        def matcher(packet: ControlPacket) -> bool:
            return packet.boolean(2) == enabled

        return await self._op(self.link.write(Feature.LATENCY, fields, matcher))

    def _gesture_allowed(self, control: str, side: str | None) -> bool:
        """The protocol accepts writes the model does not implement, so every
        gesture write is gated by the profile, not just by having a code."""
        profile = self.profile
        if control == "double_tap":
            if profile.double_tap is None:
                return False
            if side == "in_call":
                return profile.double_tap.in_call
            return getattr(profile.double_tap, side or "left", False)
        if control == "triple_tap":
            return profile.triple_tap is not None and getattr(profile.triple_tap, side or "left", False)
        if control == "long_tap":
            if profile.long_tap is None or profile.long_tap.kind != "split":
                return False
            if side == "in_call":
                return profile.long_tap.in_call
            return getattr(profile.long_tap, side or "left", False)
        if control == "noise_cycle":
            if not profile.noise_cycle or profile.long_tap is None:
                return False
            if profile.long_tap.kind == "combined":
                return False
            return getattr(profile.long_tap, side or "left", False)
        if control == "swipe":
            return profile.swipe
        if control == "power_button":
            return profile.power_button
        if control == "combined_long_tap":
            return profile.long_tap is not None and profile.long_tap.kind == "combined"
        return False

    async def set_sound_pref(self, preference: str) -> dict:
        if not self.profile.sound_preference:
            return await self._op(self._reject("Sound preference is not available on this model."))
        if preference not in P.SOUND_PREF_VALUES:
            return await self._op(self._reject("Unknown sound preference."))
        raw = P.SOUND_PREF_VALUES[preference]
        fields = {1: bytes([raw])}

        def matcher(packet: ControlPacket) -> bool:
            value = packet.byte(2)
            if value is None: value = packet.byte(1)
            return value == raw

        return await self._op(self.link.write(Feature.SOUND_PREFERENCE, fields, matcher))

    async def _reject(self, message: str):
        """Marks the change as rejected without touching the device."""
        self.snapshot["error"] = message
        await self.emit()
        raise LinkError(message)

    # ------------------------------------------------------------------
    # Bluetooth (bluetoothctl on SteamOS; the decky loader runs as root)

    async def _run(self, *args: str, timeout: float = 15.0) -> str:
        try:
            proc = await asyncio.create_subprocess_exec(
                *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        except (FileNotFoundError, OSError):
            return ""
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            return ""
        return out.decode("utf-8", "replace")

    async def bt_list_devices(self) -> list[dict]:
        out = await self._run("bluetoothctl", "devices")
        devices = []
        for line in out.splitlines():
            match = _DEVICE_LINE.search(line)
            if match:
                devices.append({"address": match.group(1).upper(),
                                "name": match.group(2).strip()})
        return devices

    async def bt_device_info(self, address: str) -> dict:
        out = await self._run("bluetoothctl", "info", address)
        info: dict = {"address": address, "name": None, "paired": False, "connected": False}
        for line in out.splitlines():
            match = _INFO_FIELD.match(line)
            if not match: continue
            key, value = match.group(1), match.group(2).strip()
            if key == "Name": info["name"] = value
            elif key == "Paired": info["paired"] = value.lower() == "yes"
            elif key == "Connected": info["connected"] = value.lower() == "yes"
        return info

    async def bt_connect(self, address: str) -> bool:
        """Brings the audio link up. The earbuds only accept the control
        channel once the ACL link exists."""
        out = await self._run("bluetoothctl", "connect", address, timeout=25.0)
        # An empty output means the command timed out; treat only an explicit
        # success (or an already-connected device) as connected.
        return "Connection successful" in out or "already connected" in out

    async def list_devices(self) -> list[dict]:
        """All known devices with live connection state, for the picker."""
        devices = await self.bt_list_devices()

        # One bluetoothctl process per device, but only a few at a time: the
        # picker is an explicit action, not something polled.
        gate = asyncio.Semaphore(6)

        async def decorate(device: dict) -> dict:
            async with gate:
                info = await self.bt_device_info(device["address"])
            return {
                "address": device["address"],
                "name": device["name"] or info["name"],
                "paired": info["paired"],
                "connected": info["connected"],
                "looks_like_buds": P.looks_like_buds(device["name"]),
                "selected": device["address"] == self.target_address,
            }

        decorated = await asyncio.gather(*(decorate(d) for d in devices[:24]))
        return sorted(decorated, key=lambda d: (not d["connected"], not d["looks_like_buds"], d["name"] or ""))

    async def _resolve_target(self) -> tuple[str, str | None] | None:
        """The device to talk to: the saved address if it is still known,
        otherwise the first known device that looks like Huawei/HONOR audio
        gear."""
        devices = await self.bt_list_devices()
        if not devices:
            return None
        by_address = {d["address"]: d for d in devices}

        saved = await self._get_setting("deviceAddress", None)
        if saved:
            saved = saved.upper()
            if saved in by_address:
                return saved, by_address[saved]["name"]
            # A remembered address always wins while it exists; if the device
            # was unpaired, fall through to the heuristic.
        for device in devices:
            if P.looks_like_buds(device["name"]):
                return device["address"], device["name"]
        return None

    # ------------------------------------------------------------------
    # Session loop

    async def start(self):
        self.profile_override = await self._get_setting("profileOverride", P.DeviceProfile.AUTOMATIC_ID)
        self.poll_interval = await self._get_setting("pollInterval", DEFAULT_POLL_INTERVAL)
        self._stopping = False
        self._loop_task = asyncio.create_task(self._session_loop())

    async def stop(self):
        self._stopping = True
        self._kick()
        task, self._loop_task = self._loop_task, None
        if task is not None:
            try:
                await asyncio.wait_for(task, 5.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                task.cancel()
        await self.link.close()
        if self._anc_refresh_task is not None:
            self._anc_refresh_task.cancel()
            self._anc_refresh_task = None

    async def _session_loop(self):
        while not self._stopping:
            try:
                await self._cycle()
            except Exception:
                self._log.exception("session cycle failed")
                await self._wait(5.0)

    async def _cycle(self):
        if self.manually_stopped:
            if self.phase != "idle":
                self.phase = "idle"
                await self.emit()
            await self._wait(5.0)
            return

        target = await self._resolve_target()
        address, name = target if target else (None, None)
        if address != self.target_address or name != self.device_name:
            self.target_address, self.device_name = address, name
            await self.emit()

        if address is None:
            if self.link.is_open:
                await self.link.close()
            if self.phase != "idle":
                self.phase = "idle"
                await self.emit()
            await self._wait(10.0)
            return

        if not self.link.is_open:
            if self.phase != "connecting":
                self.phase = "connecting"
                await self.emit()

            info = await self.bt_device_info(address)
            if not info["connected"]:
                # Not visible yet: try to bring the audio link up, at most once
                # per 30 s, so the panel reconnects when the case opens.
                now = time.monotonic()
                if now - self._last_connect_attempt > 30.0:
                    self._last_connect_attempt = now
                    await self.bt_connect(address)
                await self._wait(5.0)
                return

            if not await self._open_session(address, name):
                await self._wait(5.0)
                return

        # Session open: poll, then wait for the next tick.
        await self._refresh_readings()
        await self.emit()
        await self._wait(self.poll_interval)

    async def _open_session(self, address: str, name: str | None) -> bool:
        hint = P.resolve(name, None, self.profile_override).fallback_port
        ports: list[int] = []
        for port in (hint, 16, 1):
            if port not in ports:
                ports.append(port)

        def session_cancelled() -> bool:
            # The target can change (select_device) or the user can pull the
            # plug (control_disconnect) while the socket connect is in
            # flight; opening on behalf of a stale target would connect the
            # panel to the wrong earbuds.
            return (self._stopping or self.manually_stopped
                    or self.target_address != address)

        last_error: LinkError = LinkError(LinkError.CONTROL_SERVICE_MISSING)
        for index, port in enumerate(ports):
            # The earbuds keep the previous RFCOMM session for a moment after
            # an ungraceful close, so an open is retried a couple of times.
            attempts = 3 if index == 0 else 2
            for attempt in range(attempts):
                if attempt > 0:
                    await asyncio.sleep(0.9)
                if session_cancelled():
                    return False
                try:
                    await self.link.open(address, port)
                    break
                except LinkError as e:
                    last_error = e
                    await self.link.close()
            else:
                continue
            break
        else:
            if session_cancelled():
                return False
            self.snapshot["error"] = last_error.message
            await self.emit()
            return False

        if session_cancelled():
            await self.link.close()
            return False

        try:
            info = await self.link.read(Feature.INFO)
        except LinkError as e:
            await self.link.close()
            self.snapshot["error"] = e.message
            await self.emit()
            return False

        if session_cancelled():
            await self.link.close()
            return False

        model_code = info.text(10) or info.text(15)
        self._adopt_profile(P.resolve(name, model_code, self.profile_override))

        # Remember the address so a renamed pair keeps working.
        await self._set_setting("deviceAddress", address)
        self.phase = "connected"
        self.snapshot["error"] = None
        await self.refresh_all()
        await self.emit()
        return True

    def _adopt_profile(self, profile: P.DeviceProfile):
        if profile.id == self.profile.id and self.snapshot["profile"]["id"] == profile.id:
            return
        self.profile = profile
        self._reported_options = {}
        self._presets = {p.id: p for p in (profile.eq.built_ins if profile.eq else [])}
        # Keep the info fields read during open; reseed everything derived
        # from the profile.
        snapshot = self.snapshot
        snapshot["gestures"] = {key: None for key in self._gesture_keys(profile)}
        snapshot["noise"] = {"mode": None, "cancelling_level": None, "awareness_mode": None}
        snapshot["eq"] = {
            "active_id": None,
            "presets": [{"id": p.id, "label": p.title, "custom": False}
                        for p in (profile.eq.built_ins if profile.eq else [])],
        }
        snapshot["toggles"] = {"auto_pause": None, "low_latency": None, "sound_preference": None}
        snapshot["in_ear"] = {"left": None, "right": None}
        if not profile.has_tws_battery:
            snapshot["battery"]["left"] = None
            snapshot["battery"]["right"] = None
            snapshot["battery"]["case"] = None
        snapshot["profile"] = self._profile_section(profile)

    def _reset_readings(self):
        """Clears everything the earbuds report; identity fields stay so the
        panel keeps its header while reconnecting. Used on disconnects —
        showing a stale battery for earbuds that just left would be a lie."""
        profile = self.profile
        snapshot = self.snapshot
        snapshot["battery"] = {
            "overall": None, "left": None, "right": None, "case": None,
            "overall_charging": False, "left_charging": False,
            "right_charging": False, "case_charging": False,
        }
        snapshot["noise"] = {"mode": None, "cancelling_level": None,
                             "awareness_mode": None}
        snapshot["eq"] = {
            "active_id": None,
            "presets": [{"id": p.id, "label": p.title, "custom": False}
                        for p in (profile.eq.built_ins if profile.eq else [])],
        }
        snapshot["gestures"] = {key: None for key in self._gesture_keys(profile)}
        snapshot["toggles"] = {"auto_pause": None, "low_latency": None,
                               "sound_preference": None}
        snapshot["in_ear"] = {"left": None, "right": None}
        self._presets = {p.id: p for p in (profile.eq.built_ins if profile.eq else [])}
        self._reported_options = {}
        snapshot["profile"] = self._profile_section(profile)

    def _on_link_closed(self):
        if self.phase == "connected":
            self.phase = "connecting"
        self._reset_readings()
        self._kick()

    def _kick(self):
        """Wakes the session loop early (reconnect request, device change,
        dropped link). The nonce makes a kick that lands while the loop is
        still processing survive the next _wait's clear()."""
        self._wake_nonce += 1
        self._wake.set()

    async def _wait(self, seconds: float):
        loop = asyncio.get_running_loop()
        nonce = self._wake_nonce
        self._wake.clear()
        deadline = loop.time() + seconds
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                return
            try:
                await asyncio.wait_for(self._wake.wait(), remaining)
            except asyncio.TimeoutError:
                return
            self._wake.clear()
            if self._wake_nonce != nonce:
                return
            # A spurious set from before this wait started; keep waiting.

    # ------------------------------------------------------------------
    # Frontend entry points

    async def get_state(self) -> dict:
        return deepcopy(self.snapshot)

    async def refresh(self):
        """Explicit refresh, e.g. after reopening the panel."""
        if self.phase == "connected" and self.link.is_open:
            await self.refresh_all()
        self._kick()
        await self.emit()
        return deepcopy(self.snapshot)

    async def control_disconnect(self):
        """Releases the control channel but keeps the earbuds connected for
        audio. Auto-reconnect stays off until the user reconnects."""
        self.manually_stopped = True
        await self.link.close()
        self._reset_readings()
        self.snapshot["error"] = None
        self.phase = "idle"
        await self.emit()

    async def control_connect(self):
        self.manually_stopped = False
        self._last_connect_attempt = 0.0
        self._kick()
        await self.emit()

    async def select_device(self, address: str | None):
        address = (address or "").strip().upper() or None
        await self._set_setting("deviceAddress", address)
        await self.link.close()
        self.manually_stopped = False
        self.target_address = None
        self.device_name = None
        self._reset_readings()
        # The loop repopulates the snapshot for the new device.
        self._kick()
        await self.emit()

    async def set_profile_override(self, profile_id: str):
        await self._set_setting("profileOverride", profile_id)
        self.profile_override = profile_id
        if self.link.is_open:
            self._adopt_profile(P.resolve(self.device_name, self.snapshot.get("model_code"),
                                          profile_id))
            await self.refresh_all()
        self._kick()
        await self.emit()

    async def set_poll_interval(self, seconds: int):
        seconds = max(MIN_POLL_INTERVAL, min(MAX_POLL_INTERVAL, int(seconds)))
        await self._set_setting("pollInterval", seconds)
        self.poll_interval = seconds
        self._kick()
        await self.emit()

    async def settings_summary(self) -> dict:
        """What the Settings section shows: the saved choices, not the
        resolved target (an auto-picked device must not look manual)."""
        return {
            "device_address": await self._get_setting("deviceAddress", None),
            "profile_override": self.profile_override,
            "poll_interval": self.poll_interval,
        }
