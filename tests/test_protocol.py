# SPDX-License-Identifier: GPL-3.0-only
"""Frame codec tests, driven entirely by real device traffic.

The captured frames come from OpenFreebuds' test suite (see vectors.py). The
point of these tests is parity: a plugin is only correct if it puts the same
bytes on the wire and reads the same bytes off it as the reference
implementations did against real hardware.
"""

from __future__ import annotations

from py_modules.huawei_buds.protocol import (Cmd, ControlPacket, FrameDecoder,
                                             crc16_xmodem)
from vectors import (ALL_CAPTURED_FRAMES, AUTO_PAUSE_RQ, AUTO_PAUSE_RESP_OFF,
                     AUTO_PAUSE_SET_ON, BATTERY_RESP_BASE, BATTERY_RESP_LEGACY,
                     BATTERY_RQ, CYCLE_RQ, CYCLE_SET_RIGHT_OFF_AWARE,
                     CYCLE_RESP, DOUBLE_TAP_RESP, DOUBLE_TAP_RQ,
                     DOUBLE_TAP_SET_IN_CALL_ANSWER, DOUBLE_TAP_SET_LEFT_NEXT,
                     HOLD_RQ, HOLD_RESP, HOLD_SET_LEFT_NONE, LATENCY_RQ,
                     LATENCY_RESP_OFF, LATENCY_SET_ON, LATENCY_STATUS_PUSH,
                     SWIPE_RESP, SWIPE_RQ, SWIPE_SET_NONE)


def frame(hex_string: str) -> bytes:
    return bytes.fromhex(hex_string)


def test_crc_matches_every_captured_frame():
    # The captured frames were produced by OpenFreebuds' table-driven CRC
    # against real devices; this bitwise implementation must agree with all
    # of them, which proves CRC-16/XMODEM parity without a golden value.
    for hex_string in ALL_CAPTURED_FRAMES:
        data = frame(hex_string)
        expected = (data[-2] << 8) | data[-1]
        assert crc16_xmodem(data[:-2]) == expected, hex_string


def test_encode_read_requests_byte_exact():
    # Each read below must be byte-identical to what OpenFreebuds sent to a
    # real device — this pins the request key lists, not just the framing.
    assert ControlPacket.read(Cmd.BATTERY, Cmd.BATTERY_KEYS).encoded == frame(BATTERY_RQ)
    assert ControlPacket.read(Cmd.SWIPE_READ, [1, 2]).encoded == frame(SWIPE_RQ)
    assert ControlPacket.read(Cmd.DOUBLE_TAP_READ, [1, 2]).encoded == frame(DOUBLE_TAP_RQ)
    assert ControlPacket.read(Cmd.HOLD_READ, [1, 2]).encoded == frame(HOLD_RQ)
    assert ControlPacket.read(Cmd.CYCLE_READ, [1, 2]).encoded == frame(CYCLE_RQ)
    assert ControlPacket.read(Cmd.AUTO_PAUSE_READ, [1]).encoded == frame(AUTO_PAUSE_RQ)
    # Low latency reads key 2 and writes key 1 — mixing them up is the classic
    # bug here, and the capture pins both.
    assert ControlPacket.read(Cmd.LATENCY, [2]).encoded == frame(LATENCY_RQ)


def test_encode_write_commands_byte_exact():
    # The exact writes the service must produce, byte for byte.
    assert ControlPacket(Cmd.SWIPE_WRITE, {1: b"\xff", 2: b"\xff"}).encoded \
        == frame(SWIPE_SET_NONE)
    assert ControlPacket(Cmd.DOUBLE_TAP_WRITE, {1: b"\x02"}).encoded \
        == frame(DOUBLE_TAP_SET_LEFT_NEXT)
    # In-call actions live on key 4 and answer is code 0.
    assert ControlPacket(Cmd.DOUBLE_TAP_WRITE, {4: b"\x00"}).encoded \
        == frame(DOUBLE_TAP_SET_IN_CALL_ANSWER)
    # Gesture code -1 encodes as 0xff.
    assert ControlPacket(Cmd.HOLD_WRITE, {1: b"\xff"}).encoded \
        == frame(HOLD_SET_LEFT_NONE)
    # The right-bud noise-control cycle is key 2, code 4.
    assert ControlPacket(Cmd.CYCLE_WRITE, {2: b"\x04"}).encoded \
        == frame(CYCLE_SET_RIGHT_OFF_AWARE)
    assert ControlPacket(Cmd.AUTO_PAUSE_WRITE, {1: b"\x01"}).encoded \
        == frame(AUTO_PAUSE_SET_ON)
    assert ControlPacket(Cmd.LATENCY, {1: b"\x01"}).encoded == frame(LATENCY_SET_ON)


def test_decode_battery_responses():
    base = FrameDecoder().feed(frame(BATTERY_RESP_BASE))
    assert len(base) == 1
    packet = base[0]
    assert packet.command == Cmd.BATTERY
    assert packet.byte(1) == 0x40                      # overall
    assert packet.raw(2) == b"\x10\x20\x30"           # left, right, case
    assert packet.raw(3) == b"\x00\x01\x00"           # charging flags
    assert packet.raw(4) == b"\x14\x0a"               # extra param, preserved

    legacy = FrameDecoder().feed(frame(BATTERY_RESP_LEGACY))[0]
    assert legacy.byte(1) == 0x40
    assert legacy.raw(2) is None                       # no per-bud levels
    assert legacy.raw(3) == b"\x00"                    # not charging


def test_decode_double_tap_response():
    packet = FrameDecoder().feed(frame(DOUBLE_TAP_RESP))[0]
    assert packet.command == Cmd.DOUBLE_TAP_READ
    assert packet.signed_byte(1) == 1                 # left: play/pause
    assert packet.signed_byte(2) == 2                 # right: next
    assert packet.signed_byte(4) == -1                # in-call: none
    assert packet.raw(3) == b"\x01\x07\x02\x00\xff"   # accepted codes


def test_decode_long_tap_and_cycle_responses():
    hold = FrameDecoder().feed(frame(HOLD_RESP))[0]
    assert hold.command == Cmd.HOLD_READ
    assert hold.signed_byte(1) == 10                  # noise control
    assert hold.signed_byte(2) == 10
    assert hold.signed_byte(4) == 0                   # in-call: answer
    assert len(hold.raw(3)) == 13

    cycle = FrameDecoder().feed(frame(CYCLE_RESP))[0]
    assert cycle.command == Cmd.CYCLE_READ
    assert cycle.signed_byte(1) == 2                  # all three modes
    assert cycle.signed_byte(2) == 2


def test_decoder_handles_fragmentation():
    # Frames arrive in arbitrary chunk sizes; feed one byte at a time.
    data = frame(DOUBLE_TAP_RESP)
    decoder = FrameDecoder()
    packets = []
    for i in range(len(data)):
        packets.extend(decoder.feed(data[i:i + 1]))
    assert len(packets) == 1
    assert packets[0].signed_byte(4) == -1


def test_decoder_handles_concatenated_frames():
    # A status push (param 0x7f) arrives glued to the state reply.
    decoder = FrameDecoder()
    packets = decoder.feed(frame(LATENCY_STATUS_PUSH) + frame(LATENCY_RESP_OFF))
    assert len(packets) == 2
    assert packets[0].raw(0x7F) == b"\x00\x01\x86\xa0"
    assert packets[0].boolean(2) is None       # push carries no state
    assert packets[1].boolean(2) is False      # low latency off


def test_decoder_resyncs_after_garbage():
    decoder = FrameDecoder()
    garbage = b"\x00\xff\x5a\x00\x07\x00"      # noise, incl. a fake header
    packets = decoder.feed(garbage + frame(SWIPE_RESP))
    assert len(packets) == 1
    assert packets[0].command == Cmd.SWIPE_READ
    # Buffer must be fully drained, not stuck holding garbage.
    assert not decoder._buffer


def test_decoder_rejects_corrupted_frame():
    data = bytearray(frame(SWIPE_RESP))
    data[7] ^= 0xFF                              # flip a payload byte
    assert FrameDecoder().feed(bytes(data)) == []


def test_decoder_rejects_bad_header_constants():
    # Byte 3 must be zero; a frame claiming a non-zero value is noise.
    data = bytearray(frame(SWIPE_RESP))
    data[3] = 0x01
    data[-2:] = b"\x00\x00"                      # CRC no longer matters
    assert FrameDecoder().feed(bytes(data)) == []


def test_decoder_rejects_duplicate_keys():
    # 5a | len=7 | 00 | cmd 2b2a | key1=1B, key1=1B | crc
    body = bytes([0x2B, 0x2A, 0x01, 0x01, 0x00, 0x01, 0x01, 0x00])
    frame_bytes = bytes([0x5A, 0x00, 0x09, 0x00]) + body
    crc = crc16_xmodem(frame_bytes)
    data = frame_bytes + bytes([crc >> 8, crc & 0xFF])
    # A repeated key means we resynced into the middle of a frame; the whole
    # frame must be dropped rather than half-parsed.
    assert FrameDecoder().feed(data) == []


def test_signed_byte_and_text_accessors():
    packet = ControlPacket(Cmd.INFO, {
        10: b"BTFT0019",
        9: b"\x00SN123\x00",
        3: b"\x01\x02HW",
        15: b"\xff\xfe",
    })
    assert packet.text(10) == "BTFT0019"
    # Leading NULs dropped, control characters stripped, padded text trimmed.
    assert packet.text(9) == "SN123"
    assert packet.text(3) == "HW"
    assert packet.text(15) is None                    # not valid UTF-8
    assert packet.signed_byte(1) is None              # absent
    value = ControlPacket(Cmd.INFO, {1: b"\xff"})
    assert value.signed_byte(1) == -1


def test_roundtrip_through_decoder():
    for hex_string in ALL_CAPTURED_FRAMES:
        original = frame(hex_string)
        packet = FrameDecoder().feed(original)[0]
        # The device's field order is not sorted, so compare semantically:
        # re-encode and re-decode must be stable, and the command must match.
        assert packet.command == (original[4] << 8) | original[5]
        redecoded = FrameDecoder().feed(packet.encoded)[0]
        assert redecoded.command == packet.command
        assert redecoded.fields == packet.fields
