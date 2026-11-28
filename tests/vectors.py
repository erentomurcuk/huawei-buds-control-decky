# SPDX-License-Identifier: GPL-3.0-only
"""Real device traffic used as test vectors.

Every hex string below was captured from actual Huawei earbuds and taken from
the OpenFreebuds test suite (GPL-3.0), which ships packet dumps recorded
against real hardware:

- openfreebuds/driver/huawei/test/test_battery.py
- openfreebuds/driver/huawei/test/test_gestures.py
- openfreebuds/driver/huawei/test/test_low_latency.py
- openfreebuds/driver/huawei/test/test_config.py

If a capture is ever suspect, verify the last two bytes against
py_modules.huawei_buds.protocol.crc16_xmodem of the preceding bytes — that is
itself tested against all of these.
"""

from __future__ import annotations

# --- Battery (FreeBuds battery handler) ---------------------------------
# Read asks keys 1 (overall), 2 (L/R/case), 3 (charging flags).
BATTERY_RQ = "5a0009000108010002000300fbb9"
# Base response: overall 0x40, left 0x10, right 0x20, case 0x30,
# flags 00 01 00 (right bud charging), plus param 4 = 14 0a.
BATTERY_RESP_BASE = "5a0014000108010140020310203003030001000402140a1461"
# Legacy device: overall only, flags 01 (charging).
BATTERY_RESP_LEGACY = "5a0009000108010140030100ed2e"

# --- Swipe gesture ---------------------------------------------------------
SWIPE_RQ = "5a0007002b1f01000200328a"
# Param 1 = 01 (change volume), param 3 lists accepted codes 02 00 ff.
SWIPE_RESP = "5a000a002b1f010100030200ff9e79"
# Writing "none" writes -1 to BOTH keys 1 and 2.
SWIPE_SET_NONE = "5a0009002b1e0101ff0201ff9d9b"
SWIPE_SET_NONE_ACK = "5a0006002b1e030100754d"

# --- Double tap ------------------------------------------------------------
DOUBLE_TAP_RQ = "5a000700012001000200e897"
# Param 1 = 01 (play/pause), param 2 = 02 (next), param 3 lists codes
# 01 07 02 00 ff, param 4 = ff (in-call: do nothing).
DOUBLE_TAP_RESP = "5a0017000120010101020102030501070200ff0401ff060200ffcf60"
DOUBLE_TAP_SET_LEFT_NEXT = "5a000600011f01010203c1"
DOUBLE_TAP_SET_LEFT_NEXT_ACK = "5a000600011f0301004de3"
# In-call action writes to key 4: 00 = answer.
DOUBLE_TAP_SET_IN_CALL_ANSWER = "5a000600011f040100c873"
DOUBLE_TAP_SET_IN_CALL_ANSWER_ACK = "5a000600011f060100a613"

# --- Long tap (split) and noise-control cycle --------------------------------
HOLD_RQ = "5a0007002b170100020030a7"
# Param 1 = 0a (switch noise control) both sides, param 3 lists accepted
# codes 00..0f, param 4 = 00 (in-call: answer).
HOLD_RESP = "5a001f002b1701010a02010a030d000102030405060708090a0e0f040100060200ff520c"
HOLD_SET_LEFT_NONE = "5a0006002b160101ff801e"
HOLD_SET_LEFT_NONE_ACK = "5a0006002b16030100f08e"
CYCLE_RQ = "5a0007002b1901000200ff0f"
# Param 1 = 02 (cycle: all three modes) on both keys, param 3 lists 01..0a.
CYCLE_RESP = "5a0015002b19010102020102030a0102030405060708090a7d45"
# The right-bud cycle writes to key 2: 04 = off <-> awareness.
CYCLE_SET_RIGHT_OFF_AWARE = "5a0006002b180201042560"
CYCLE_SET_RIGHT_OFF_AWARE_ACK = "5a0006002b180301027296"

# --- Low latency ------------------------------------------------------------
# Read asks ONLY key 2; write sends key 1.
LATENCY_RQ = "5a0005002b6c0200b820"
LATENCY_RESP_OFF = "5a0006002b6c020100ed60"
LATENCY_SET_ON = "5a0006002b6c010101a411"
# Unsolicited status push with param 0x7f that shares the command id with the
# awaited reply — it must not resolve a pending read.
LATENCY_STATUS_PUSH = "5a0009002b6c7f04000186a0a497"

# --- Auto pause ---------------------------------------------------------------
AUTO_PAUSE_RQ = "5a0005002b110100772a"
AUTO_PAUSE_RESP_OFF = "5a0006002b11010100cfc3"
AUTO_PAUSE_SET_ON = "5a0006002b10010101a956"
AUTO_PAUSE_STATUS_PUSH = "5a0009002b107f04000186a0729d"

# All captured frames, for CRC validation.
ALL_CAPTURED_FRAMES = [
    BATTERY_RQ, BATTERY_RESP_BASE, BATTERY_RESP_LEGACY,
    SWIPE_RQ, SWIPE_RESP, SWIPE_SET_NONE, SWIPE_SET_NONE_ACK,
    DOUBLE_TAP_RQ, DOUBLE_TAP_RESP,
    DOUBLE_TAP_SET_LEFT_NEXT, DOUBLE_TAP_SET_LEFT_NEXT_ACK,
    DOUBLE_TAP_SET_IN_CALL_ANSWER, DOUBLE_TAP_SET_IN_CALL_ANSWER_ACK,
    HOLD_RQ, HOLD_RESP, HOLD_SET_LEFT_NONE, HOLD_SET_LEFT_NONE_ACK,
    CYCLE_RQ, CYCLE_RESP, CYCLE_SET_RIGHT_OFF_AWARE, CYCLE_SET_RIGHT_OFF_AWARE_ACK,
    LATENCY_RQ, LATENCY_RESP_OFF, LATENCY_SET_ON, LATENCY_STATUS_PUSH,
    AUTO_PAUSE_RQ, AUTO_PAUSE_RESP_OFF, AUTO_PAUSE_SET_ON, AUTO_PAUSE_STATUS_PUSH,
]
