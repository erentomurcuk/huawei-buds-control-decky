# SPDX-License-Identifier: GPL-3.0-only
"""Profile table tests.

The gesture code tables are the part of the port most likely to rot silently:
one wrong number writes a different action to the earbuds with no error. So
every table is exercised through the same paths the service uses, and the
specific values seen in real traffic are pinned.
"""

from __future__ import annotations

from py_modules.huawei_buds import profiles as P


def test_resolve_by_bluetooth_name():
    cases = [
        ("HUAWEI FreeBuds Pro 5", P.FREEBUDS_PRO_5),
        ("HUAWEI FreeBuds Pro 4", P.FREEBUDS_PRO_3),
        ("HUAWEI FreeBuds Pro 3", P.FREEBUDS_PRO_3),
        ("FreeBuds Pro 2", P.FREEBUDS_PRO_2),
        ("HUAWEI FreeBuds Pro", P.FREEBUDS_PRO),
        ("HUAWEI FreeClip 2", P.FREECLIP_2),
        ("HUAWEI FreeClip", P.FREEBUDS_PRO_3),
        ("HUAWEI FreeLace Pro 2", P.FREELACE_PRO_2),
        ("HUAWEI FreeLace Pro", P.FREELACE_PRO),
        ("HUAWEI FreeBuds Studio", P.FREEBUDS_STUDIO),
        ("HUAWEI FreeBuds SE 4", P.FREEBUDS_SE_4),
        ("FreeBuds SE 2", P.FREEBUDS_SE_2),
        ("FreeBuds SE", P.FREEBUDS_SE),
        ("HUAWEI FreeBuds 6i", P.FREEBUDS_6I),
        ("HUAWEI FreeBuds 5i", P.FREEBUDS_5I),
        ("HUAWEI FreeBuds 4i", P.FREEBUDS_4I),
        ("HONOR Earbuds 2 SE", P.FREEBUDS_4I),
        ("HUAWEI FreeBuds 3", P.FREEBUDS_3),
    ]
    for name, expected in cases:
        assert P.resolve(name, None).id == expected.id, name


def test_resolve_tricky_names():
    # A hypothetical 3i must not match the FreeBuds 3 table.
    assert P.resolve("FreeBuds 3i", None).id == P.FREEBUDS_6I.id
    # Pro 4 must win over the bare "FreeBuds Pro" prefix rule.
    assert P.resolve("FreeBuds Pro 4", None).id == P.FREEBUDS_PRO_3.id
    # A renamed pair ("iBuds") falls back to the legacy 6i profile...
    assert P.resolve("iBuds", None).id == P.FREEBUDS_6I.id
    # ...but its hardware model code still identifies it.
    assert P.resolve("iBuds", "BTFT0019").id == P.FREEBUDS_6I.id
    assert P.resolve(None, "BTFT0014").id == P.FREEBUDS_5I.id
    assert P.resolve(None, "BTFT0027").id == P.FREECLIP_2.id
    # The explicit override beats every name and code.
    assert P.resolve("FreeBuds 6i", "BTFT0019", "freebuds-pro-3").id \
        == P.FREEBUDS_PRO_3.id
    # An unknown override id is ignored rather than crashing.
    assert P.resolve("FreeBuds 6i", None, "not-a-profile").id == P.FREEBUDS_6I.id


def test_every_offered_action_has_a_code_and_back():
    # For every profile, every option the UI could offer must survive the
    # write path: action -> device code -> action. This catches typos in the
    # code tables across all 15 profiles at once.
    controls = [
        P.CONTROL_DOUBLE_TAP, P.CONTROL_TRIPLE_TAP,
        P.CONTROL_DOUBLE_TAP_IN_CALL, P.CONTROL_LONG_TAP,
        P.CONTROL_LONG_TAP_IN_CALL, P.CONTROL_NOISE_CYCLE,
        P.CONTROL_COMBINED_LONG_TAP, P.CONTROL_SWIPE,
        P.CONTROL_POWER_BUTTON,
    ]
    for profile in P.ALL_PROFILES:
        for control in controls:
            for action in P.options_for(profile, control):
                code = P.code_for(profile, action, control)
                assert code is not None, (profile.id, control, action)
                assert P.action_for(profile, code, control) == action, \
                    (profile.id, control, action, code)


def test_device_codes_seen_in_real_traffic():
    # Values captured from real earbuds (see tests/vectors.py).
    six_i = P.FREEBUDS_6I
    # Double tap: 1=play/pause, 2=next, 7=previous, 0=assistant, -1=none.
    assert P.action_for(six_i, 1, P.CONTROL_DOUBLE_TAP) == P.GESTURE_PLAY_PAUSE
    assert P.action_for(six_i, 2, P.CONTROL_DOUBLE_TAP) == P.GESTURE_NEXT_TRACK
    assert P.action_for(six_i, 7, P.CONTROL_DOUBLE_TAP) == P.GESTURE_PREVIOUS_TRACK
    assert P.action_for(six_i, 0, P.CONTROL_DOUBLE_TAP) == P.GESTURE_ASSISTANT
    assert P.action_for(six_i, -1, P.CONTROL_DOUBLE_TAP) == P.GESTURE_NONE
    assert P.code_for(six_i, P.GESTURE_ANSWER, P.CONTROL_DOUBLE_TAP_IN_CALL) == 0
    # Split hold: 10 = switch noise control; -1 = none.
    assert P.action_for(six_i, 10, P.CONTROL_LONG_TAP) == P.GESTURE_NOISE_CONTROL
    assert P.code_for(six_i, P.GESTURE_NONE, P.CONTROL_LONG_TAP) == -1
    # Noise-control cycle: 2 = all three modes, 4 = off <-> awareness.
    assert P.action_for(six_i, 2, P.CONTROL_NOISE_CYCLE) == P.GESTURE_CYCLE_ALL
    assert P.action_for(six_i, 4, P.CONTROL_NOISE_CYCLE) == P.GESTURE_CYCLE_OFF_AWARENESS
    # Swipe: 0 = change volume.
    assert P.action_for(six_i, 0, P.CONTROL_SWIPE) == P.GESTURE_CHANGE_VOLUME
    # A code outside the table stays visible instead of becoming "none".
    assert P.action_for(six_i, 99, P.CONTROL_DOUBLE_TAP) == P.GESTURE_UNSUPPORTED


def test_model_specific_tables():
    # FreeBuds 3 uses its own tap codes (3=noise control, 4=next).
    buds3 = P.FREEBUDS_3
    assert P.code_for(buds3, P.GESTURE_NOISE_CONTROL, P.CONTROL_DOUBLE_TAP) == 3
    assert P.code_for(buds3, P.GESTURE_NEXT_TRACK, P.CONTROL_DOUBLE_TAP) == 4
    # SE 4 exposes extra long-hold options: assistant 0, volume up 18/down 19.
    se4 = P.FREEBUDS_SE_4
    assert P.code_for(se4, P.GESTURE_ASSISTANT, P.CONTROL_LONG_TAP) == 0
    assert P.code_for(se4, P.GESTURE_VOLUME_UP, P.CONTROL_LONG_TAP) == 18
    assert P.code_for(se4, P.GESTURE_VOLUME_DOWN, P.CONTROL_LONG_TAP) == 19
    # 6i-style split hold offers only off/switch — no volume codes.
    assert P.code_for(P.FREEBUDS_6I, P.GESTURE_VOLUME_UP, P.CONTROL_LONG_TAP) is None
    # FreeLace Pro picks cycles directly on hold: 3/5/6/9.
    lace = P.FREELACE_PRO
    expected = {P.GESTURE_CYCLE_OFF_ON: 3, P.GESTURE_CYCLE_ALL: 5,
                P.GESTURE_CYCLE_ON_AWARENESS: 6, P.GESTURE_CYCLE_OFF_AWARENESS: 9}
    for action, code in expected.items():
        assert P.code_for(lace, action, P.CONTROL_COMBINED_LONG_TAP) == code
    # FreeLace Pro power button: 12 = switch device.
    assert P.code_for(lace, P.GESTURE_SWITCH_DEVICE, P.CONTROL_POWER_BUTTON) == 12


def test_preset_write_fields():
    # Built-in presets write only their id.
    assert P.EQPreset(2, "Hard Bass").write_fields == {1: b"\x02"}
    # Custom presets carry the full payload: id, band count, curve, label,
    # action 1 (create/apply). EQ curves are signed bytes (-5..4 here).
    curve = bytes((v & 0xFF) for v in range(-5, 5))
    preset = P.EQPreset(100, "Bass", curve)
    assert preset.write_fields == {
        1: b"\x64",
        2: b"\x0a",
        3: curve,
        4: b"Bass",
        5: b"\x01",
    }


def test_looks_like_buds_heuristic():
    assert P.looks_like_buds("HUAWEI FreeBuds 6i")
    assert P.looks_like_buds("iBuds")                 # renamed pair
    assert P.looks_like_buds("HONOR Earbuds 2 SE")
    assert not P.looks_like_buds("WH-1000XM5")
    assert not P.looks_like_buds(None)


def test_fallback_ports_match_reference():
    # The RFCOMM port each model answers on, as documented by OpenFreebuds'
    # per-model drivers (ports they hardcode on Linux, where there is no SDP).
    assert P.FREEBUDS_6I.fallback_port == 1
    assert P.FREEBUDS_4I.fallback_port == 16
    assert P.FREEBUDS_5I.fallback_port == 16
    assert P.FREEBUDS_SE.fallback_port == 16
    assert P.FREELACE_PRO.fallback_port == 16
    assert P.FREEBUDS_PRO_3.fallback_port == 1
