# SPDX-License-Identifier: GPL-3.0-only
"""HuaweiLink tests: request/response choreography without a radio.

These exercise the real link class (not the fake from support.py): a recording
subclass replaces the socket send, and packets are injected the same way the
recv loop delivers them — first through ``on_packet``, then through the
pending-request acceptance test. That ordering is the observable contract.
"""

from __future__ import annotations

import asyncio

from py_modules.huawei_buds.link import Feature, HuaweiLink, LinkError
from py_modules.huawei_buds.protocol import Cmd, ControlPacket, FrameDecoder
from vectors import (AUTO_PAUSE_RESP_OFF, AUTO_PAUSE_RQ, AUTO_PAUSE_SET_ON,
                     AUTO_PAUSE_STATUS_PUSH, BATTERY_RESP_BASE, BATTERY_RQ,
                     LATENCY_RQ, LATENCY_SET_ON, LATENCY_STATUS_PUSH)


def frame(hex_string: str) -> bytes:
    return bytes.fromhex(hex_string)


async def tick_until(predicate, timeout: float = 2.0):
    """Yield to the event loop until predicate() is true or the wall-clock
    timeout expires. sleep(0) alone never lets the link's sub-millisecond
    write delays elapse, so poll in real time."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.001)
    raise AssertionError("condition never became true")


class RecordingLink(HuaweiLink):
    """A link with the socket pulled out; tests feed packets by hand."""

    def __init__(self):
        super().__init__()
        self.request_timeout = 0.2
        self.write_initial_delay = 0.001
        self.write_retry_step = 0.001
        self.latency_write_delay = 0.001
        self.sent: list[ControlPacket] = []
        self.received: list[ControlPacket] = []

    def _send(self, packet: ControlPacket):
        self.sent.append(packet)

    def deliver(self, data: bytes):
        """Feeds raw bytes through the real decoder, exactly like the recv
        loop would."""
        for packet in FrameDecoder().feed(data):
            self.received.append(packet)
            self._handle_packet(packet)


def make_open_link() -> RecordingLink:
    link = RecordingLink()
    # Pretend the channel is open: the tests drive it manually.
    link._writer = _FakeWriter()
    return link


class _FakeWriter:
    def close(self): pass
    def is_closed(self): return False
    async def wait_closed(self): pass


async def test_read_sends_request_and_resolves_on_reply():
    link = make_open_link()

    async def device():
        await tick_until(lambda: len(link.sent) == 1)
        assert link.sent[0].encoded == frame(BATTERY_RQ)
        link.deliver(frame(BATTERY_RESP_BASE))

    packet, _ = await asyncio.gather(link.read(Feature.BATTERY), device())
    assert packet.byte(1) == 0x40
    assert packet.raw(2) == b"\x10\x20\x30"


async def test_push_reaches_snapshot_but_not_pending_request():
    # The devices acknowledge writes with a status push (param 0x7f) that
    # shares the command id with the awaited reply. on_packet must see it,
    # but the pending read must keep waiting for the real state.
    from py_modules.huawei_buds.protocol import crc16_xmodem
    link = make_open_link()
    applied = []
    link.on_packet = applied.append

    # The "low latency on" state reply, built with a correct CRC.
    body = bytes.fromhex("5a0006002b6c020101")
    crc = crc16_xmodem(body)
    latency_on = body + bytes([crc >> 8, crc & 0xFF])

    async def device():
        await tick_until(lambda: len(link.sent) == 1)
        assert link.sent[0].encoded == frame(LATENCY_RQ)
        link.deliver(frame(LATENCY_STATUS_PUSH))     # the decoy
        await tick_until(lambda: len(applied) == 1)  # push applied, still pending
        link.deliver(latency_on)                     # the answer

    packet, _ = await asyncio.gather(link.read(Feature.LATENCY), device())
    # Both frames reached the snapshot callback, in order.
    assert [p.raw(0x7F) for p in applied] == [b"\x00\x01\x86\xa0", None]
    assert applied[-1].boolean(2) is True
    # The read resolved on the state reply, not the push.
    assert packet.boolean(2) is True
    assert packet.raw(0x7F) is None


async def test_read_times_out_without_reply():
    link = make_open_link()
    link.request_timeout = 0.05
    try:
        await link.read(Feature.AUTO_PAUSE)
    except LinkError as e:
        assert e.message == LinkError.READ_TIMED_OUT
    else:
        raise AssertionError("expected a timeout")
    assert link.sent[0].encoded == frame(AUTO_PAUSE_RQ)
    # A late reply after the timeout must not blow up on a dead future.
    link.deliver(frame(AUTO_PAUSE_RESP_OFF))
    assert link.received[0].byte(1) == 0


async def test_write_confirmed_by_readback():
    link = make_open_link()
    from py_modules.huawei_buds.protocol import crc16_xmodem
    body = bytes.fromhex("5a0006002b6c020101")
    crc = crc16_xmodem(body)
    latency_on = body + bytes([crc >> 8, crc & 0xFF])

    async def device():
        await tick_until(lambda: len(link.sent) >= 1)
        # First frame on the wire is the write itself (key 1 = on).
        assert link.sent[0].encoded == frame(LATENCY_SET_ON)
        # The status push arrives while the write settles.
        link.deliver(frame(LATENCY_STATUS_PUSH))
        # Then the read-back request goes out and the device reports the
        # new state.
        await tick_until(lambda: len(link.sent) >= 2)
        assert link.sent[1].encoded == frame(LATENCY_RQ)
        link.deliver(latency_on)

    def matches(packet: ControlPacket) -> bool:
        return packet.boolean(2) is True

    packet, _ = await asyncio.gather(
        link.write(Feature.LATENCY, {1: b"\x01"}, matches), device())
    assert packet.boolean(2) is True


async def test_write_rejected_when_readback_disagrees():
    link = make_open_link()

    async def device():
        # Every read-back reports the old state: auto-pause stays off.
        for _ in range(3):
            await tick_until(lambda: len(link.sent) > device.seen + 1)
            device.seen = len(link.sent) - 1
            link.deliver(frame(AUTO_PAUSE_RESP_OFF))
    device.seen = 0

    def matches(packet: ControlPacket) -> bool:
        return packet.boolean(1) is True

    try:
        await asyncio.gather(
            link.write(Feature.AUTO_PAUSE, {1: b"\x01"}, matches), device())
    except LinkError as e:
        assert e.message == LinkError.WRITE_NOT_APPLIED
    else:
        raise AssertionError("expected WRITE_NOT_APPLIED")
    # Exactly one write plus three read-backs were attempted.
    assert len(link.sent) == 4
    assert link.sent[0].command == Cmd.AUTO_PAUSE_WRITE
    assert all(p.command == Cmd.AUTO_PAUSE_READ for p in link.sent[1:])


async def test_write_nowait_sends_without_readback():
    link = make_open_link()
    await link.write_nowait(Feature.LATENCY, {1: b"\x01"})
    assert len(link.sent) == 1
    assert link.sent[0].encoded == frame(LATENCY_SET_ON)


async def test_closing_fails_pending_request():
    link = make_open_link()

    async def device():
        await tick_until(lambda: len(link.sent) == 1)
        await link.close()

    try:
        await asyncio.gather(link.read(Feature.BATTERY), device())
    except LinkError as e:
        assert e.message == LinkError.CLOSED
    else:
        raise AssertionError("expected CLOSED")


async def test_requests_are_serialised():
    # Two concurrent reads: the second must not put bytes on the wire until
    # the first completed — the earbuds answer one request at a time.
    link = make_open_link()
    link.request_timeout = 1.0

    async def device():
        await tick_until(lambda: len(link.sent) == 1)
        assert len(link.sent) == 1                  # read 2 is queued on the lock
        link.deliver(frame(BATTERY_RESP_BASE))      # completes read 1
        await tick_until(lambda: len(link.sent) == 2)
        link.deliver(frame(BATTERY_RESP_BASE))      # completes read 2

    results = await asyncio.gather(
        link.read(Feature.BATTERY), link.read(Feature.BATTERY), device())
    assert results[0].command == Cmd.BATTERY
    assert results[1].command == Cmd.BATTERY


class _FakeSocketWriter:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True

    def is_closed(self):
        return self.closed

    async def wait_closed(self):
        self.closed = True


async def test_close_during_open_rejects_the_orphan():
    # A disconnect (or device switch) can land while the RFCOMM connect is
    # still in flight. The late socket must be rejected and closed, never
    # adopted as the new session behind the service's back.
    class SlowOpenLink(RecordingLink):
        def __init__(self):
            super().__init__()
            self.sockets: list[_FakeSocketWriter] = []

        async def _open_socket(self, address, port):
            await asyncio.sleep(0.05)
            writer = _FakeSocketWriter()
            self.sockets.append(writer)
            return None, writer

    link = SlowOpenLink()
    task = asyncio.create_task(link.open("AA:BB:CC:DD:EE:FF", 1))
    await asyncio.sleep(0.01)
    await link.close()                      # interleaves with the connect
    try:
        await task
    except LinkError as e:
        assert e.message == LinkError.CLOSED
    else:
        raise AssertionError("expected CLOSED")
    assert len(link.sockets) == 1
    assert link.sockets[0].closed           # orphan torn down, not dangling
    assert link._writer is None
    assert link.is_open is False


async def test_open_after_close_starts_a_fresh_session():
    # The normal reconnect path: a completed close() before open() must not
    # reject the new session (the generation must have settled).
    class FastOpenLink(RecordingLink):
        async def _open_socket(self, address, port):
            return None, _FakeSocketWriter()

    link = FastOpenLink()
    await link.close()
    await link.open("AA:BB:CC:DD:EE:FF", 1)
    assert link.is_open is True
