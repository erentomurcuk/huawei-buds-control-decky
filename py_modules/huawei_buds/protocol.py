# SPDX-License-Identifier: GPL-3.0-only
"""Huawei SPP control-protocol frame codec.

Ported from Huawei Audio Control for Mac (Protocol.swift), with framing
cross-checked against OpenFreebuds' ``HuaweiSppPackage``. Protocol data and
algorithms derived from OpenFreebuds (GPL-3.0).

Wire frame::

    5A | length (2, BE) | 00 | command (2, BE) | TLV... | CRC16 (2, BE)

``length`` counts the command plus the TLV payload plus one. Every parameter is
``key (1) | size (1) | value (size)``. The CRC is CRC-16/XMODEM over every byte
before it. Frames may arrive fragmented, concatenated, or interleaved with
unsolicited pushes, so parsing is incremental and resynchronises on the header.
"""

from __future__ import annotations

MAX_FRAME = 8192


def crc16_xmodem(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


class ControlPacket:
    """One protocol frame: a command id and its TLV fields."""

    __slots__ = ("command", "fields")

    def __init__(self, command: int, fields: dict[int, bytes] | None = None):
        self.command = command
        self.fields: dict[int, bytes] = dict(fields or {})

    @staticmethod
    def read(command: int, keys: list[int]) -> "ControlPacket":
        """A read request names the wanted keys with empty values."""
        return ControlPacket(command, {key: b"" for key in keys})

    @property
    def encoded(self) -> bytes:
        body = bytes([self.command >> 8, self.command & 0xFF])
        # Field order on the wire is sorted, matching the reference apps; the
        # devices also accept insertion order, but deterministic beats "the
        # order the dict happened to be built in".
        for key in sorted(self.fields):
            value = self.fields[key]
            body += bytes([key, len(value) & 0xFF]) + value
        length = len(body) + 1
        frame = bytes([0x5A, (length >> 8) & 0xFF, length & 0xFF, 0x00]) + body
        crc = crc16_xmodem(frame)
        return frame + bytes([crc >> 8, crc & 0xFF])

    # Field accessors. They return None for absent or empty values so callers
    # can distinguish "the device did not answer this key" from "it answered
    # zero" — the read-back matchers depend on that distinction.

    def raw(self, key: int) -> bytes | None:
        value = self.fields.get(key)
        if value is None or len(value) == 0:
            return None
        return value

    def byte(self, key: int) -> int | None:
        value = self.raw(key)
        if value is None or len(value) != 1:
            return None
        return value[0]

    def signed_byte(self, key: int) -> int | None:
        """One-byte value as a signed int; gesture actions use -1."""
        value = self.byte(key)
        if value is None:
            return None
        return value - 256 if value >= 128 else value

    def boolean(self, key: int) -> bool | None:
        value = self.byte(key)
        return None if value is None else value != 0

    def text(self, key: int) -> str | None:
        value = self.raw(key)
        if value is None:
            return None
        trimmed = value.lstrip(b"\x00")
        try:
            string = trimmed.decode("utf-8")
        except UnicodeDecodeError:
            return None
        # Strip control characters; some firmware pads with \x01 etc.
        string = "".join(ch for ch in string if ord(ch) >= 0x20).strip()
        return string or None

    def __repr__(self):
        params = " ".join(f"{k}={v.hex()}" for k, v in sorted(self.fields.items()))
        return f"<ControlPacket {self.command:04x} {params}>"


class FrameDecoder:
    """Reassembles frames out of an arbitrary byte stream."""

    def __init__(self):
        self._buffer = bytearray()

    def feed(self, data: bytes) -> list[ControlPacket]:
        self._buffer.extend(data)
        packets: list[ControlPacket] = []

        while len(self._buffer) >= 6:
            # Drop garbage until the next plausible header.
            header = self._buffer.find(b"\x5A")
            if header < 0:
                self._buffer.clear()
                break
            if header > 0:
                del self._buffer[:header]
            if len(self._buffer) < 6:
                break

            length = (self._buffer[1] << 8) | self._buffer[2]
            total = length + 5
            # A frame is at least header(4) + command(2) + crc(2).
            if not 8 <= total <= MAX_FRAME:
                del self._buffer[:1]
                continue
            # Byte 3 is a constant zero we can use to reject noise.
            if self._buffer[3] != 0:
                del self._buffer[:1]
                continue
            if len(self._buffer) < total:
                break

            frame = bytes(self._buffer[:total])
            expected = crc16_xmodem(frame[:-2])
            actual = (frame[-2] << 8) | frame[-1]
            if expected != actual:
                # Bad CRC: this 0x5A was noise, step past it and resync.
                del self._buffer[:1]
                continue
            del self._buffer[:total]

            packet = self._decode(frame)
            if packet is not None:
                packets.append(packet)

        if len(self._buffer) > MAX_FRAME:
            self._buffer.clear()
        return packets

    @staticmethod
    def _decode(frame: bytes) -> ControlPacket | None:
        command = (frame[4] << 8) | frame[5]
        fields: dict[int, bytes] = {}
        index = 6
        end = len(frame) - 2
        while index < end:
            if index + 2 > end:
                return None
            size = frame[index + 1]
            value_end = index + 2 + size
            if value_end > end:
                return None
            key = frame[index]
            if key in fields:
                # A repeated key means we resynced into the middle of a frame.
                return None
            fields[key] = frame[index + 2:value_end]
            index = value_end
        return ControlPacket(command, fields)


# Command ids, captured from the official Huawei app and cross-checked against
# OpenFreebuds' Huawei drivers. Most writes are acknowledged with the same
# command id; the state commands answer reads and also arrive unsolicited when
# the user changes something on the earbuds themselves.

class Cmd:
    # Readings
    BATTERY = 0x0108
    BATTERY_PUSH = 0x0127
    INFO = 0x0107

    # Noise control. State: parameter 1 is [level, mode].
    # Write: parameter 1 is [mode, level]; acknowledged with parameter 2.
    NOISE_STATE = 0x2B2A
    NOISE_CONTROL = 0x2B04

    # Equalizer
    EQ_STATE = 0x2B4A
    EQ_SELECT = 0x2B49

    # In-ear state. 0x2B03 is a push-only notification on some models
    # (parameters 8 and 9 carry the left and right state); 0x2B25 answers a
    # direct read on the FreeBuds 6i (parameters 1 and 2) and also arrives as a
    # wear transition push.
    WEAR_STATE = 0x2B03
    IN_EAR_STATE = 0x2B25

    # Gestures
    DOUBLE_TAP_READ = 0x0120
    DOUBLE_TAP_WRITE = 0x011F
    TRIPLE_TAP_READ = 0x0126
    TRIPLE_TAP_WRITE = 0x0125
    HOLD_READ = 0x2B17
    HOLD_WRITE = 0x2B16
    SWIPE_READ = 0x2B1F
    SWIPE_WRITE = 0x2B1E
    CYCLE_READ = 0x2B19
    CYCLE_WRITE = 0x2B18

    # Toggles
    AUTO_PAUSE_READ = 0x2B11
    AUTO_PAUSE_WRITE = 0x2B10
    LATENCY = 0x2B6C
    SOUND_PREF_READ = 0x2BA3
    SOUND_PREF_WRITE = 0x2BA2

    # Parameter keys each read asks for.
    BATTERY_KEYS = [1, 2, 3]
    INFO_KEYS = [3, 7, 9, 10, 15]
    NOISE_KEYS = [1, 2]
    EQ_KEYS = [1, 2, 3, 4, 5, 6, 7, 8]
