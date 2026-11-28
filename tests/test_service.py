# SPDX-License-Identifier: GPL-3.0-only
"""BudsService tests: snapshot application, write flows and capability gating.

Reads are applied from real captured traffic (see vectors.py) wherever a
capture exists, so the snapshot values are what a real device actually
reported. Writes assert the exact protocol fields they put on the wire —
for gesture writes those fields are byte-identical to the captures, which is
pinned separately in test_protocol.py.
"""

from __future__ import annotations

import asyncio
import json

from py_modules.huawei_buds import profiles as P
from py_modules.huawei_buds.link import Feature
from py_modules.huawei_buds.protocol import Cmd, ControlPacket
from support import make_service, pkt
from vectors import (AUTO_PAUSE_RESP_OFF, BATTERY_RESP_BASE,
                     BATTERY_RESP_LEGACY, CYCLE_RESP, DOUBLE_TAP_RESP,
                     HOLD_RESP, LATENCY_RESP_OFF, SWIPE_RESP)


def decode(hex_string: str) -> ControlPacket:
    from py_modules.huawei_buds.protocol import FrameDecoder
    return FrameDecoder().feed(bytes.fromhex(hex_string))[0]


def six_i():
    return make_service(P.FREEBUDS_6I)


# ---------------------------------------------------------------------------
# Applying captured reads

def test_battery_base_capture():
    service, _, _ = six_i()
    service._apply(decode(BATTERY_RESP_BASE))
    battery = service.snapshot["battery"]
    assert battery["overall"] == 0x40
    assert battery["left"] == 0x10
    assert battery["right"] == 0x20
    assert battery["case"] == 0x30
    # Flags 00 01 00: the right bud is charging.
    assert battery["left_charging"] is False
    assert battery["right_charging"] is True
    assert battery["case_charging"] is False


def test_battery_legacy_capture():
    service, _, _ = six_i()
    service._apply(decode(BATTERY_RESP_LEGACY))
    battery = service.snapshot["battery"]
    assert battery["overall"] == 0x40
    assert battery["left"] is None
    assert battery["right"] is None
    assert battery["case"] is None
    # Legacy flags 00: single-value devices report only overall charging.
    assert battery["overall_charging"] is False


def test_gesture_reads_from_captures():
    service, _, _ = six_i()
    gestures = service.snapshot["gestures"]

    service._apply(decode(DOUBLE_TAP_RESP))
    assert gestures["double_tap_left"] == P.GESTURE_PLAY_PAUSE
    assert gestures["double_tap_right"] == P.GESTURE_NEXT_TRACK
    assert gestures["double_tap_in_call"] == P.GESTURE_NONE
    # The firmware's own accepted-code list (param 3) replaces the profile
    # table for the dropdowns.
    controls = {c["control"]: c for c in service.snapshot["profile"]["gestures"]}
    double_tap = {s["side"]: s for s in controls["double_tap"]["sides"]}
    assert double_tap["left"]["options"] == [
        P.GESTURE_PLAY_PAUSE, P.GESTURE_PREVIOUS_TRACK,
        P.GESTURE_NEXT_TRACK, P.GESTURE_ASSISTANT, P.GESTURE_NONE,
    ]

    service._apply(decode(HOLD_RESP))
    assert gestures["long_tap_left"] == P.GESTURE_NOISE_CONTROL
    assert gestures["long_tap_right"] == P.GESTURE_NOISE_CONTROL
    # The capture's param 4 carries an in-call hold (answer), but the 6i
    # profile does not expose that control; it must not appear.
    assert "long_tap_in_call" not in gestures

    service._apply(decode(CYCLE_RESP))
    assert gestures["noise_cycle_left"] == P.GESTURE_CYCLE_ALL
    assert gestures["noise_cycle_right"] == P.GESTURE_CYCLE_ALL

    service._apply(decode(SWIPE_RESP))
    assert gestures["swipe"] == P.GESTURE_CHANGE_VOLUME


def test_unknown_gesture_code_stays_visible():
    service, _, _ = six_i()
    service._apply(pkt(Cmd.DOUBLE_TAP_READ, {1: b"\x63", 2: b"\x02"}))
    # 0x63 is not in the 6i table; the panel must show "unsupported" rather
    # than silently rendering it as "do nothing".
    assert service.snapshot["gestures"]["double_tap_left"] == P.GESTURE_UNSUPPORTED
    assert service.snapshot["gestures"]["double_tap_right"] == P.GESTURE_NEXT_TRACK


def test_noise_state_application():
    service, _, _ = six_i()
    noise = service.snapshot["noise"]

    # Parameter 1 is [level, mode].
    service._apply(pkt(Cmd.NOISE_STATE, {1: b"\x00\x00"}))
    assert noise["mode"] == "off"

    service._apply(pkt(Cmd.NOISE_STATE, {1: b"\xff\x01"}))
    # 0xff is not a real level; the mode is still valid.
    assert noise["mode"] == "cancellation"
    assert noise["cancelling_level"] is None

    service._apply(pkt(Cmd.NOISE_STATE, {1: b"\x02\x01"}))
    assert noise["mode"] == "cancellation"
    assert noise["cancelling_level"] == "ultra"

    # The 6i has no voice boost; awareness always reports as standard.
    service._apply(pkt(Cmd.NOISE_STATE, {1: b"\x01\x02"}))
    assert noise["mode"] == "awareness"
    assert noise["awareness_mode"] == "standard"

    # Malformed (param 1 shorter than 2 bytes) is ignored entirely.
    service._apply(pkt(Cmd.NOISE_STATE, {1: b"\x01"}))
    assert noise["mode"] == "awareness"


def test_noise_state_with_voice_boost():
    service, _, _ = make_service(P.FREEBUDS_PRO_3)
    service._apply(pkt(Cmd.NOISE_STATE, {1: b"\x01\x02"}))
    noise = service.snapshot["noise"]
    assert noise["mode"] == "awareness"
    assert noise["awareness_mode"] == "voice_boost"


def test_toggles_from_captures():
    service, _, _ = six_i()
    service._apply(decode(LATENCY_RESP_OFF))
    assert service.snapshot["toggles"]["low_latency"] is False
    service._apply(decode(AUTO_PAUSE_RESP_OFF))
    assert service.snapshot["toggles"]["auto_pause"] is False
    service._apply(pkt(Cmd.SOUND_PREF_READ, {2: b"\x01"}))
    assert service.snapshot["toggles"]["sound_preference"] == "quality"


def test_in_ear_states():
    service, _, _ = six_i()
    # The 6i answers a direct read of 0x2B25.
    service._apply(pkt(Cmd.IN_EAR_STATE, {1: b"\x01", 2: b"\x00"}))
    assert service.snapshot["in_ear"] == {"left": True, "right": False}
    # Other models only push 0x2B03 on wear changes.
    service._apply(pkt(Cmd.WEAR_STATE, {8: b"\x01", 9: b"\x01"}))
    assert service.snapshot["in_ear"] == {"left": True, "right": True}

    se, _, _ = make_service(P.FREEBUDS_SE)  # no in-ear detection
    se._apply(pkt(Cmd.WEAR_STATE, {8: b"\x01", 9: b"\x01"}))
    assert se.snapshot["in_ear"] == {"left": None, "right": None}


def test_info_read_fills_device_details():
    service, _, _ = six_i()
    service._apply(pkt(Cmd.INFO, {
        10: b"BTFT0019", 7: b"1.2.3", 3: b"HW1", 9: b"WCS123",
    }))
    assert service.snapshot["model_code"] == "BTFT0019"
    assert service.snapshot["firmware"] == "1.2.3"
    assert service.snapshot["hardware"] == "HW1"
    assert service.snapshot["serial"] == "WCS123"


# ---------------------------------------------------------------------------
# Equalizer parsing

def _custom_record(preset_id: int, curve: bytes, label: str) -> bytes:
    """One 36-byte custom-preset record: id, band count, bands, NUL-padded
    label. Labels may fill the record to its last byte."""
    record = bytes([preset_id, len(curve)]) + curve + label.encode("utf-8")
    assert len(record) <= 36
    return record + b"\x00" * (36 - len(record))


def test_eq_built_in_presets_and_active():
    service, _, _ = six_i()
    service._apply(pkt(Cmd.EQ_STATE, {2: b"\x01"}))
    eq = service.snapshot["eq"]
    assert eq["active_id"] == 1
    assert [(p["id"], p["label"], p["custom"]) for p in eq["presets"]] == [
        (1, "Default", False), (2, "Hard Bass", False),
        (3, "Treble", False), (9, "Voices", False),
    ]


def test_eq_custom_records_stay_inside_their_boundaries():
    service, _, _ = six_i()
    curve_a = bytes([0, 1, 2, 3, 4, 5, 6, 7, 8, 9])
    # This label fills the record to the very last byte - no NUL terminator.
    label_b = "B" * (36 - 2 - 10)
    blob = _custom_record(100, curve_a, "Bass") + _custom_record(101, curve_a, label_b)
    service._apply(pkt(Cmd.EQ_STATE, {2: b"\x64", 8: blob}))

    presets = {p["id"]: p for p in service.snapshot["eq"]["presets"]}
    assert presets[100]["label"] == "Bass"
    assert presets[100]["custom"] is True
    # The second record's label must not bleed into the first record's bytes
    # (or vice versa): it parses exactly its own 36 bytes.
    assert presets[101]["label"] == label_b
    assert service.snapshot["eq"]["active_id"] == 100
    # The curve survives for the write payload.
    assert service._presets[100].custom_data == curve_a


def test_eq_corrupt_record_stops_the_scan():
    service, _, _ = six_i()
    good = _custom_record(100, bytes(10), "Bass")
    # A record claiming more bands than its 36 bytes can hold is corrupt;
    # parsing stops rather than misreading the tail as another record.
    corrupt = bytes([101, 40]) + bytes(34)
    service._apply(pkt(Cmd.EQ_STATE, {8: good + corrupt}))
    presets = {p["id"] for p in service.snapshot["eq"]["presets"]}
    assert 100 in presets
    assert 101 not in presets


def test_eq_reported_built_ins_freelace_pro_2():
    service, _, _ = make_service(P.FREELACE_PRO_2)
    service._apply(pkt(Cmd.EQ_STATE, {2: b"\x02", 3: b"\x01\x02\x03\x09"}))
    eq = service.snapshot["eq"]
    assert eq["active_id"] == 2
    assert [p["label"] for p in eq["presets"]] == [
        "Default", "Hard Bass", "Treble", "Voices",
    ]


def test_eq_renumbered_presets_pro_3():
    service, _, _ = make_service(P.FREEBUDS_PRO_3)
    # Pro 3/4/5 keep "Default" at id 5.
    service._apply(pkt(Cmd.EQ_STATE, {2: b"\x05"}))
    presets = {p["id"]: p["label"] for p in service.snapshot["eq"]["presets"]}
    assert presets[5] == "Default"
    assert presets[1] == "Hard Bass"
    assert service.snapshot["eq"]["active_id"] == 5


# ---------------------------------------------------------------------------
# Writes

async def test_set_noise_mode_switch_keeps_stored_level():
    service, link, _ = six_i()
    # Current mode is None -> switching to cancellation asks the device to
    # keep its stored level (0xFF), exactly like the reference apps.
    link.queue(Feature.NOISE_CONTROL, pkt(Cmd.NOISE_STATE, {1: b"\x02\x01"}))
    result = await service.set_noise("cancellation", "ultra")
    assert result["ok"] is True
    assert link.sent[0].fields == {1: b"\x01\xff"}
    # The read-back reported the device's own level choice (ultra).
    assert service.snapshot["noise"]["mode"] == "cancellation"
    assert service.snapshot["noise"]["cancelling_level"] == "ultra"


async def test_set_noise_level_change_sends_level():
    service, link, _ = six_i()
    service._apply(pkt(Cmd.NOISE_STATE, {1: b"\x02\x01"}))  # already cancelling, ultra
    link.queue(Feature.NOISE_CONTROL, pkt(Cmd.NOISE_STATE, {1: b"\x01\x01"}))
    result = await service.set_noise("cancellation", "comfort")
    assert result["ok"] is True
    # Mode unchanged: the new level is sent explicitly and required back.
    assert link.sent[0].fields == {1: b"\x01\x01"}
    assert service.snapshot["noise"]["cancelling_level"] == "comfort"


async def test_set_noise_readback_rejection():
    service, link, _ = six_i()
    service._apply(pkt(Cmd.NOISE_STATE, {1: b"\x02\x01"}))
    # The device keeps answering with the old level (ultra).
    for _ in range(3):
        link.queue(Feature.NOISE_CONTROL, pkt(Cmd.NOISE_STATE, {1: b"\x02\x01"}))
    result = await service.set_noise("cancellation", "comfort")
    assert result["ok"] is False
    assert "did not apply" in result["error"]
    # The snapshot shows what the earbuds actually report, not the request.
    assert service.snapshot["noise"]["cancelling_level"] == "ultra"


async def test_set_noise_off_and_awareness():
    service, link, _ = six_i()
    link.queue(Feature.NOISE_CONTROL, pkt(Cmd.NOISE_STATE, {1: b"\x00\x00"}))
    assert (await service.set_noise("off"))["ok"] is True
    assert link.sent[-1].fields == {1: b"\x00\x00"}

    # 6i has no voice boost: awareness keeps the stored level on switch.
    link.queue(Feature.NOISE_CONTROL, pkt(Cmd.NOISE_STATE, {1: b"\x02\x02"}))
    assert (await service.set_noise("awareness", "voice_boost"))["ok"] is True
    assert link.sent[-1].fields == {1: b"\x02\xff"}
    assert service.snapshot["noise"]["awareness_mode"] == "standard"


async def test_set_noise_unsupported_model():
    service, link, _ = make_service(P.FREEBUDS_SE)  # no ANC
    result = await service.set_noise("cancellation")
    assert result["ok"] is False
    assert "not available" in result["error"]
    assert link.sent == []


async def test_select_preset_built_in_and_custom():
    service, link, _ = six_i()
    service._apply(pkt(Cmd.EQ_STATE, {2: b"\x01"}))
    curve = bytes([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    record = _custom_record(100, curve, "Bass")
    service._apply(pkt(Cmd.EQ_STATE, {2: b"\x64", 8: record}))

    # Real EQ state reads report the whole preset list (keys 1..8 are
    # requested), so the read-back replies carry the custom record too.
    link.queue(Feature.EQ, pkt(Cmd.EQ_STATE, {2: b"\x02", 8: record}))
    assert (await service.select_preset(2))["ok"] is True
    assert link.sent[0].fields == {1: b"\x02"}

    link.queue(Feature.EQ, pkt(Cmd.EQ_STATE, {2: b"\x64", 8: record}))
    assert (await service.select_preset(100))["ok"] is True
    # Custom preset uses the full payload: id, band count, curve, label, apply.
    assert link.sent[1].fields == {
        1: b"\x64", 2: b"\x0a", 3: curve, 4: b"Bass", 5: b"\x01",
    }
    assert service.snapshot["eq"]["active_id"] == 100


async def test_select_preset_write_only_model():
    # Studio acknowledges the write but never reports the active preset, so
    # the change is applied optimistically.
    service, link, _ = make_service(P.FREEBUDS_STUDIO)
    result = await service.select_preset(1)
    assert result["ok"] is True
    assert link.sent[0].fields == {1: b"\x01"}
    assert service.snapshot["eq"]["active_id"] == 1


async def test_select_preset_gates():
    # The 5i cannot store custom presets: the firmware never reports them
    # (custom parsing is gated), so the id is simply unknown there.
    service, link, _ = make_service(P.FREEBUDS_5I)
    service._apply(pkt(Cmd.EQ_STATE, {2: b"\x01", 8: _custom_record(100, bytes(10), "Bass")}))
    result = await service.select_preset(100)
    assert result["ok"] is False
    assert "Unknown equalizer preset" in result["error"]
    assert link.sent == []

    # Even if a custom preset somehow reached the table, a non-custom model
    # must refuse to write it.
    service._presets[100] = P.EQPreset(100, "Bass", bytes(10))
    result = await service.select_preset(100)
    assert result["ok"] is False
    assert "Custom equalizer presets are not supported" in result["error"]
    assert link.sent == []

    # The SE has no equalizer at all.
    se, se_link, _ = make_service(P.FREEBUDS_SE)
    result = await se.select_preset(1)
    assert result["ok"] is False
    assert se_link.sent == []


async def test_set_gesture_write_keys():
    service, link, _ = six_i()

    async def check(control, side, action, expected_fields):
        feature = _feature_for(control)
        # The device answers the read-back with the state just written.
        link.queue(feature, pkt(feature.read_command, dict(expected_fields)))
        result = await service.set_gesture(control, side, action)
        assert result["ok"] is True, (control, side, action, result)
        assert link.sent[0].fields == expected_fields, (control, side, action)
        link.sent.clear()

    # In-call double tap writes key 4 (capture: 011f 040100).
    await check("double_tap", "in_call", P.GESTURE_ANSWER, {4: b"\x00"})
    # Swipe writes BOTH keys (capture: 2b1e 0101ff 0201ff).
    await check("swipe", None, P.GESTURE_NONE, {1: b"\xff", 2: b"\xff"})
    # Long-tap left writes key 1 (capture: 2b16 0101ff).
    await check("long_tap", "left", P.GESTURE_NONE, {1: b"\xff"})
    # Noise-cycle right writes key 2 (capture: 2b18 020104).
    await check("noise_cycle", "right", P.GESTURE_CYCLE_OFF_AWARENESS, {2: b"\x04"})
    # Triple tap and left-side double tap write key 1 and 2 respectively.
    await check("triple_tap", "left", P.GESTURE_NEXT_TRACK, {1: b"\x02"})
    await check("double_tap", "right", P.GESTURE_PLAY_PAUSE, {2: b"\x01"})


def _feature_for(control: str) -> Feature:
    return {
        "double_tap": Feature.DOUBLE_TAP,
        "triple_tap": Feature.TRIPLE_TAP,
        "long_tap": Feature.HOLD,
        "long_tap_in_call": Feature.HOLD,
        "noise_cycle": Feature.NOISE_CYCLE,
        "swipe": Feature.SWIPE,
        "power_button": Feature.POWER_BUTTON,
        "combined_long_tap": Feature.HOLD,
    }[control]


async def test_set_gesture_gating():
    service, link, _ = six_i()

    # In-call long hold is not supported on the 6i.
    result = await service.set_gesture("long_tap", "in_call", P.GESTURE_ANSWER)
    assert result["ok"] is False
    assert link.sent == []

    # The Pro has no tap gestures at all.
    pro, pro_link, _ = make_service(P.FREEBUDS_PRO)
    result = await pro.set_gesture("double_tap", "left", P.GESTURE_PLAY_PAUSE)
    assert result["ok"] is False
    assert pro_link.sent == []

    # The FreeLace Pro uses the combined hold instead of the split one.
    lace, lace_link, _ = make_service(P.FREELACE_PRO)
    result = await lace.set_gesture("long_tap", "left", P.GESTURE_NOISE_CONTROL)
    assert result["ok"] is False
    lace_link.queue(Feature.HOLD, pkt(Cmd.HOLD_READ, {1: b"\x05"}))
    result = await lace.set_gesture("combined_long_tap", None, P.GESTURE_CYCLE_ALL)
    assert result["ok"] is True
    assert lace_link.sent[0].fields == {1: b"\x05", 2: b"\x05"}


async def test_toggle_writes():
    service, link, _ = six_i()
    # Low latency: write key 1, confirm key 2 (capture parity on the write).
    link.queue(Feature.LATENCY, pkt(Cmd.LATENCY, {2: b"\x01"}))
    assert (await service.set_low_latency(True))["ok"] is True
    assert link.sent[0].fields == {1: b"\x01"}
    assert service.snapshot["toggles"]["low_latency"] is True

    # Auto pause: write key 1, confirm key 1.
    link.queue(Feature.AUTO_PAUSE, pkt(Cmd.AUTO_PAUSE_READ, {1: b"\x01"}))
    assert (await service.set_auto_pause(True))["ok"] is True
    assert link.sent[1].fields == {1: b"\x01"}
    assert service.snapshot["toggles"]["auto_pause"] is True

    # Sound preference: write key 1, confirm key 2.
    link.queue(Feature.SOUND_PREFERENCE, pkt(Cmd.SOUND_PREF_READ, {2: b"\x01"}))
    assert (await service.set_sound_pref("quality"))["ok"] is True
    assert link.sent[2].fields == {1: b"\x01"}
    assert service.snapshot["toggles"]["sound_preference"] == "quality"


async def test_toggle_gating():
    pro, pro_link, _ = make_service(P.FREEBUDS_PRO)  # no low latency, no auto-pause
    assert (await pro.set_low_latency(True))["ok"] is False
    assert (await pro.set_auto_pause(True))["ok"] is False
    assert (await pro.set_sound_pref("quality"))["ok"] is False
    assert pro_link.sent == []


async def test_writes_when_disconnected():
    service, link, _ = six_i()
    link.opened = False
    result = await service.set_low_latency(True)
    assert result["ok"] is False
    assert "lost" in result["error"] or "not connected" in result["error"]


async def test_manual_disconnect_clears_stale_readings():
    # A stale battery for earbuds that just left would be a lie; the
    # snapshot must reset while keeping the device identity.
    service, link, emissions = six_i()
    service.device_name = "iBuds"
    service._apply(decode(BATTERY_RESP_BASE))
    service._apply(pkt(Cmd.NOISE_STATE, {1: b"\x02\x01"}))
    assert service.snapshot["battery"]["left"] == 16

    await service.control_disconnect()
    assert service.snapshot["manual"] is True
    assert service.snapshot["phase"] == "idle"
    assert service.snapshot["battery"]["left"] is None
    assert service.snapshot["noise"]["mode"] is None
    # Identity survives so the panel keeps its header.
    assert service.snapshot["device_name"] is not None
    # The pushed event carries the reset too, not just the local copy.
    assert emissions.states, "control_disconnect must emit"
    assert emissions.states[-1]["battery"]["left"] is None

    # An unexpected drop (no manual stop) also resets and schedules a
    # reconnect instead of sitting on stale values.
    service, link, _ = six_i()
    service._apply(decode(BATTERY_RESP_BASE))
    service._on_link_closed()
    assert service.snapshot["battery"]["left"] is None
    assert service.snapshot["manual"] is False
    assert service.phase == "connecting"


async def test_open_session_happy_path():
    # The full connect choreography: open, info read, profile adoption by
    # hardware model code, address persistence, phase transition.
    service, link, _ = six_i()
    store: dict = {}
    service._get_setting = (lambda key, default=None:
                            _async_value(store.get(key, default)))
    service._set_setting = (lambda key, value:
                            _async_value(store.__setitem__(key, value)))
    service.target_address = "AA:BB:CC:DD:EE:FF"
    service.phase = "connecting"
    link.open_gate = None
    link.queue(Feature.INFO, pkt(Cmd.INFO, {10: b"BTFT0019", 7: b"1.0.1"}))

    assert await service._open_session("AA:BB:CC:DD:EE:FF", "iBuds") is True
    assert link.open_requests == [("AA:BB:CC:DD:EE:FF", 1)]  # 6i fallback port first
    assert service.profile.id == "freebuds-6i"   # resolved via BTFT0019
    assert service.snapshot["model_code"] == "BTFT0019"
    assert service.snapshot["firmware"] == "1.0.1"
    assert service.phase == "connected"
    assert store["deviceAddress"] == "AA:BB:CC:DD:EE:FF"


async def test_open_session_aborts_when_target_changes_mid_connect():
    # select_device during an in-flight connect must cancel the session:
    # the panel may never attach to earbuds the user just switched away
    # from, and the stale address must not be persisted.
    service, link, _ = six_i()
    store: dict = {}
    service._get_setting = (lambda key, default=None:
                            _async_value(store.get(key, default)))
    service._set_setting = (lambda key, value:
                            _async_value(store.__setitem__(key, value)))
    service.target_address = "AA:BB:CC:DD:EE:FF"
    service.phase = "connecting"
    link.open_gate = asyncio.Event()
    link.queue(Feature.INFO, pkt(Cmd.INFO, {10: b"BTFT0019"}))

    task = asyncio.create_task(
        service._open_session("AA:BB:CC:DD:EE:FF", "iBuds"))
    await asyncio.sleep(0)                     # let it block inside open()
    await service.select_device("BB:11:22:33:44:55")
    link.open_gate.set()                       # the connect now completes…

    assert await task is False                 # …but the session is refused
    assert link.is_open is False               # and the channel is released
    assert link.responses.get(Feature.INFO)    # no info read happened
    # The stale target's address was never persisted; only the user's new
    # choice is.
    assert store.get("deviceAddress") == "BB:11:22:33:44:55"
    assert service.phase != "connected"


def _async_value(value):
    async def get():
        return value
    return get()


# ---------------------------------------------------------------------------
# Snapshot shape

def test_snapshot_is_json_serializable():
    service, _, _ = six_i()
    service._apply(decode(BATTERY_RESP_BASE))
    service._apply(decode(DOUBLE_TAP_RESP))
    service._apply(pkt(Cmd.EQ_STATE, {2: b"\x01", 8: _custom_record(100, bytes(10), "Bass")}))
    blob = json.dumps(service.snapshot)          # must not raise
    parsed = json.loads(blob)
    assert parsed["battery"]["left"] == 16
    assert parsed["profile"]["id"] == "freebuds-6i"


def test_profile_section_matches_capabilities():
    service, _, _ = six_i()
    profile = service.snapshot["profile"]
    assert profile["anc"]["levels"] == ["comfort", "normal", "ultra", "dynamic"]
    assert profile["eq"]["custom"] is True
    controls = {c["control"] for c in profile["gestures"]}
    assert controls == {"double_tap", "triple_tap", "long_tap", "noise_cycle", "swipe"}
    # Every gesture control exposes at least one side with options.
    for control in profile["gestures"]:
        assert control["sides"], control
        for side in control["sides"]:
            assert side["options"], (control, side)

    se_profile = make_service(P.FREEBUDS_SE)[0].snapshot["profile"]
    assert se_profile["anc"] is None
    assert se_profile["eq"] is None
    assert se_profile["gestures"][0]["control"] == "double_tap"


def test_snapshot_gesture_keys_match_profile():
    service, _, _ = six_i()
    assert set(service.snapshot["gestures"]) == {
        "double_tap_left", "double_tap_right", "double_tap_in_call",
        "triple_tap_left", "triple_tap_right",
        "long_tap_left", "long_tap_right",
        "noise_cycle_left", "noise_cycle_right",
        "swipe",
    }
    # The 4i hold is left-only, and it has no in-call double tap.
    buds_4i, _, _ = make_service(P.FREEBUDS_4I)
    assert set(buds_4i.snapshot["gestures"]) == {
        "double_tap_left", "double_tap_right",
        "long_tap_left",
        "noise_cycle_left", "noise_cycle_right",
    }
