# SPDX-License-Identifier: GPL-3.0-only
"""RFCOMM session with one pair of earbuds.

Ported from Huawei Audio Control for Mac (BluetoothLink.swift), with the
socket transport taken from OpenFreebuds' Linux SPP driver. Protocol data and
algorithms derived from OpenFreebuds (GPL-3.0).

The earbuds answer a single request at a time and keep the session until the
channel is closed properly, so the channel is closed on teardown and every
request carries its own deadline. All requests are serialised through one
lock; a write is only reported as successful once a read-back confirms it.
"""

from __future__ import annotations

import asyncio
import socket
from enum import Enum, auto

from .protocol import Cmd, ControlPacket, FrameDecoder

CONNECT_TIMEOUT = 8.0
REQUEST_TIMEOUT = 3.0


class LinkError(Exception):
    """A failure with a user-presentable message."""

    NOT_CONNECTED = "The earbuds are not connected to this Steam Deck."
    CONTROL_SERVICE_MISSING = (
        "The earbuds did not accept the control channel. If they are connected "
        "to your phone, disconnect them there first."
    )
    CONNECT_FAILED = "Could not open the control channel to the earbuds."
    READ_TIMED_OUT = "The earbuds did not answer. Try again in a moment."
    CLOSED = "The connection to the earbuds was lost."
    WRITE_NOT_APPLIED = "The earbuds did not apply that change."

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class Feature(Enum):
    """A readable (and often writable) earbud setting."""

    BATTERY = auto()
    INFO = auto()
    NOISE_CONTROL = auto()
    EQ = auto()
    DOUBLE_TAP = auto()
    TRIPLE_TAP = auto()
    HOLD = auto()
    SWIPE = auto()
    NOISE_CYCLE = auto()
    POWER_BUTTON = auto()
    AUTO_PAUSE = auto()
    LATENCY = auto()
    SOUND_PREFERENCE = auto()
    IN_EAR = auto()

    @property
    def read_command(self) -> int:
        return {
            Feature.BATTERY: Cmd.BATTERY,
            Feature.INFO: Cmd.INFO,
            Feature.NOISE_CONTROL: Cmd.NOISE_STATE,
            Feature.EQ: Cmd.EQ_STATE,
            Feature.DOUBLE_TAP: Cmd.DOUBLE_TAP_READ,
            Feature.TRIPLE_TAP: Cmd.TRIPLE_TAP_READ,
            Feature.HOLD: Cmd.HOLD_READ,
            Feature.SWIPE: Cmd.SWIPE_READ,
            Feature.NOISE_CYCLE: Cmd.CYCLE_READ,
            # The power-button action shares the double-tap commands.
            Feature.POWER_BUTTON: Cmd.DOUBLE_TAP_READ,
            Feature.AUTO_PAUSE: Cmd.AUTO_PAUSE_READ,
            Feature.LATENCY: Cmd.LATENCY,
            Feature.SOUND_PREFERENCE: Cmd.SOUND_PREF_READ,
            Feature.IN_EAR: Cmd.IN_EAR_STATE,
        }[self]

    @property
    def keys(self) -> list[int]:
        # OpenFreebuds asks for keys 1 and 2 on the gesture reads even though
        # the response also carries the option list (3) and in-call action
        # (4); mirrors that request rather than sending keys some firmware may
        # not expect.
        return {
            Feature.BATTERY: Cmd.BATTERY_KEYS,
            Feature.INFO: Cmd.INFO_KEYS,
            Feature.NOISE_CONTROL: Cmd.NOISE_KEYS,
            Feature.EQ: Cmd.EQ_KEYS,
            Feature.DOUBLE_TAP: [1, 2],
            Feature.TRIPLE_TAP: [1, 2],
            Feature.HOLD: [1, 2],
            Feature.SWIPE: [1, 2],
            Feature.NOISE_CYCLE: [1, 2],
            Feature.POWER_BUTTON: [1],
            Feature.AUTO_PAUSE: [1],
            Feature.LATENCY: [2],
            Feature.SOUND_PREFERENCE: [1],
            Feature.IN_EAR: [1, 2],
        }[self]

    @property
    def write_command(self) -> int | None:
        return {
            Feature.NOISE_CONTROL: Cmd.NOISE_CONTROL,
            Feature.EQ: Cmd.EQ_SELECT,
            Feature.DOUBLE_TAP: Cmd.DOUBLE_TAP_WRITE,
            # The power-button action writes through the double-tap command.
            Feature.POWER_BUTTON: Cmd.DOUBLE_TAP_WRITE,
            Feature.TRIPLE_TAP: Cmd.TRIPLE_TAP_WRITE,
            Feature.HOLD: Cmd.HOLD_WRITE,
            Feature.SWIPE: Cmd.SWIPE_WRITE,
            Feature.NOISE_CYCLE: Cmd.CYCLE_WRITE,
            Feature.AUTO_PAUSE: Cmd.AUTO_PAUSE_WRITE,
            Feature.LATENCY: Cmd.LATENCY,
            Feature.SOUND_PREFERENCE: Cmd.SOUND_PREF_WRITE,
            Feature.BATTERY: None,
            Feature.INFO: None,
            Feature.IN_EAR: None,
        }[self]

    def accepts(self, packet: ControlPacket) -> bool:
        """True when this packet answers the feature's read."""
        if packet.command != self.read_command:
            return False
        if self is Feature.INFO:
            # Any populated info response means the device is answering. Some
            # firmware omits the model-name keys, so don't gate on a specific
            # field or a valid device would fail to connect.
            return len(packet.fields) > 0
        if self is Feature.BATTERY:
            return packet.byte(1) is not None or (packet.raw(2) is not None and len(packet.raw(2)) >= 2)
        if self is Feature.NOISE_CONTROL:
            value = packet.raw(1)
            return value is not None and len(value) == 2
        if self is Feature.EQ:
            return packet.byte(2) is not None or packet.raw(3) is not None
        if self is Feature.AUTO_PAUSE:
            return packet.byte(1) is not None
        if self is Feature.LATENCY:
            return packet.byte(2) is not None
        if self is Feature.SOUND_PREFERENCE:
            return packet.byte(1) is not None or packet.byte(2) is not None
        if self in (Feature.DOUBLE_TAP, Feature.TRIPLE_TAP, Feature.POWER_BUTTON):
            return any(packet.raw(k) is not None for k in (1, 2, 3, 4))
        if self is Feature.HOLD:
            return any(packet.raw(k) is not None for k in (1, 2, 4))
        if self is Feature.IN_EAR:
            return packet.raw(1) is not None or packet.raw(2) is not None
        return packet.raw(1) is not None or packet.raw(2) is not None


class HuaweiLink:
    """Owns the Bluetooth serial (RFCOMM) control session.

    Exactly one request is ever outstanding; ``on_packet`` still sees every
    push and acknowledgement so the snapshot stays live while a request waits.
    """

    def __init__(self):
        self.on_packet = None  # callable(ControlPacket) -> None
        self.on_closed = None  # callable() -> None

        # Overridable timings; the suite runs with sub-millisecond values.
        self.request_timeout = REQUEST_TIMEOUT
        self.write_initial_delay = 0.25
        self.write_retry_step = 0.25
        self.latency_write_delay = 1.0

        self._lock = asyncio.Lock()
        self._writer: asyncio.StreamWriter | None = None
        self._recv_task: asyncio.Task | None = None
        self._decoder = FrameDecoder()
        self._pending: tuple | None = None  # (wants, future)
        # Bumped by every close(). open() captures the value before
        # connecting and rejects the channel if a close() interleaved with
        # the connect — otherwise the socket would outlive the session and
        # the service would talk to a device it believes it released.
        self._generation = 0

    @property
    def is_open(self) -> bool:
        return self._writer is not None and not self._writer.is_closed()

    async def open(self, address: str, port: int):
        """Opens the RFCOMM channel to ``address:port``."""
        generation = self._generation
        try:
            reader, writer = await self._open_socket(address, port)
        except (OSError, asyncio.TimeoutError) as e:
            raise LinkError(LinkError.CONNECT_FAILED) from e
        if generation != self._generation:
            # close() ran while the socket was connecting; tear the orphan
            # down and report the channel as closed.
            writer.close()
            raise LinkError(LinkError.CLOSED)
        self._writer = writer
        self._decoder = FrameDecoder()
        self._recv_task = asyncio.create_task(self._recv_loop(reader))

    async def _open_socket(self, address: str, port: int):
        """Creates the connected socket pair. Split out so the suite can
        drive the connect/interleave choreography without a radio."""
        if not hasattr(socket, "AF_BLUETOOTH"):
            raise LinkError(
                "This Python build has no Bluetooth socket support; "
                "the plugin must run on the Steam Deck."
            )

        loop = asyncio.get_running_loop()

        def _connect():
            sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
            sock.settimeout(CONNECT_TIMEOUT)
            try:
                sock.connect((address, port))
            except OSError:
                sock.close()
                raise
            return sock

        try:
            sock = await asyncio.wait_for(loop.run_in_executor(None, _connect), CONNECT_TIMEOUT + 1.0)
        except (OSError, asyncio.TimeoutError) as e:
            raise LinkError(LinkError.CONNECT_FAILED) from e
        return await asyncio.open_connection(sock=sock)

    async def close(self):
        """Releases the control channel. The earbuds keep a stale session if
        the channel is abandoned, so this is always called explicitly."""
        # Bump first, before any await: an open() that is still connecting
        # must observe the change when its socket resolves.
        self._generation += 1
        task, self._recv_task = self._recv_task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

        writer, self._writer = self._writer, None
        self._decoder = FrameDecoder()
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

        self._fail_pending(LinkError(LinkError.CLOSED))

    async def read(self, feature: Feature) -> ControlPacket:
        """Reads the state of one feature."""
        async with self._lock:
            return await self._read_locked(feature)

    async def write(self, feature: Feature, fields: dict[int, bytes],
                    matches) -> ControlPacket:
        """Writes a setting and confirms it by reading the feature back.

        The earbuds acknowledge most writes with the same command id, but that
        acknowledgement does not necessarily carry the new state; the read-back
        is what the UI is allowed to trust. Low-latency mode takes about a
        second to apply on the devices OpenFreebuds supports.
        """
        write_command = feature.write_command
        if write_command is None:
            raise LinkError(LinkError.NOT_CONNECTED)

        async with self._lock:
            if not self.is_open:
                raise LinkError(LinkError.CLOSED)
            self._send(ControlPacket(write_command, fields))

            initial_delay = self.latency_write_delay if feature is Feature.LATENCY else self.write_initial_delay
            for attempt in range(3):
                await asyncio.sleep(initial_delay + attempt * self.write_retry_step)
                try:
                    packet = await self._read_locked(feature)
                except LinkError:
                    if not self.is_open:
                        # The channel died mid-confirmation; that is the
                        # failure to report, not "did not apply".
                        raise
                    continue
                if matches(packet):
                    return packet
            # The last read already reached ``on_packet``, so the UI is showing
            # the earbuds' real state. Tell the user the change did not stick.
            raise LinkError(LinkError.WRITE_NOT_APPLIED)

    async def write_nowait(self, feature: Feature, fields: dict[int, bytes]):
        """Sends a write without a read-back.

        FreeBuds Studio accepts the equalizer command but never reports its
        active preset. Used only for that kind of write-only setting."""
        write_command = feature.write_command
        if write_command is None:
            raise LinkError(LinkError.NOT_CONNECTED)
        async with self._lock:
            if not self.is_open:
                raise LinkError(LinkError.CLOSED)
            self._send(ControlPacket(write_command, fields))

    # Internals. ``_read_locked``/``_send`` must be called with the lock held.

    async def _read_locked(self, feature: Feature) -> ControlPacket:
        if not self.is_open:
            raise LinkError(LinkError.CLOSED)
        return await self._request(
            ControlPacket.read(feature.read_command, feature.keys),
            wants=feature.accepts,
        )

    async def _request(self, packet: ControlPacket, wants, timeout: float | None = None):
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._pending = (wants, future)
        try:
            self._send(packet)
            try:
                return await asyncio.wait_for(future, timeout or self.request_timeout)
            except asyncio.TimeoutError:
                raise LinkError(LinkError.READ_TIMED_OUT) from None
        finally:
            self._pending = None

    def _send(self, packet: ControlPacket):
        if self._writer is None:
            raise LinkError(LinkError.CLOSED)
        try:
            self._writer.write(packet.encoded)
        except (OSError, RuntimeError) as e:
            raise LinkError(LinkError.CLOSED) from e

    def _fail_pending(self, error: LinkError):
        if self._pending is not None:
            _, future = self._pending
            if not future.done():
                future.set_exception(error)

    async def _recv_loop(self, reader: asyncio.StreamReader):
        try:
            while True:
                data = await reader.read(4096)
                if not data:
                    break
                for packet in self._decoder.feed(data):
                    self._handle_packet(packet)
        except (asyncio.CancelledError, OSError):
            pass
        finally:
            was_open = self._writer is not None
            self._writer = None
            self._fail_pending(LinkError(LinkError.CLOSED))
            if was_open and self.on_closed is not None:
                try:
                    self.on_closed()
                except Exception:
                    pass

    def _handle_packet(self, packet: ControlPacket):
        """Delivers one decoded packet: every packet reaches ``on_packet``
        (pushes keep the snapshot live), and a pending request is resolved
        only when its acceptance test passes — the devices send status
        pushes with the same command id as the awaited reply."""
        if self.on_packet is not None:
            try:
                self.on_packet(packet)
            except Exception:
                pass
        if self._pending is not None:
            wants, future = self._pending
            if not future.done() and wants(packet):
                future.set_result(packet)
