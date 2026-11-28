# SPDX-License-Identifier: GPL-3.0-only
"""Test doubles: a link that replays canned device responses, and service
fixtures wired to in-memory settings."""

from __future__ import annotations

import asyncio
import logging

from py_modules.huawei_buds import profiles as P
from py_modules.huawei_buds.link import Feature, LinkError
from py_modules.huawei_buds.protocol import ControlPacket
from py_modules.huawei_buds.service import BudsService


def pkt(command: int, fields: dict[int, bytes]) -> ControlPacket:
    """A packet as the device would have sent it."""
    return ControlPacket(command, dict(fields))


class FakeLink:
    """Replays the same request/response choreography as HuaweiLink.

    ``responses`` maps a Feature to a list of packets the "device" sends for
    consecutive reads. Every replayed packet first goes through ``on_packet``
    (so the service's snapshot sees it, exactly like a real push) before the
    read-back matcher runs against it.
    """

    def __init__(self):
        self.on_packet = None
        self.on_closed = None
        self.sent: list[ControlPacket] = []
        self.responses: dict[Feature, list[ControlPacket]] = {}
        self.opened = False
        # Optional gate: when set, open() blocks on it until the test
        # releases it, so a select_device can interleave mid-connect.
        self.open_gate: asyncio.Event | None = None
        self.open_requests: list[tuple[str, int]] = []

    # Configuration
    def queue(self, feature: Feature, *packets: ControlPacket):
        self.responses.setdefault(feature, []).extend(packets)

    @property
    def is_open(self) -> bool:
        return self.opened

    async def open(self, address: str, port: int):
        self.open_requests.append((address, port))
        if self.open_gate is not None:
            await self.open_gate.wait()
        self.opened = True

    async def close(self):
        self.opened = False

    async def read(self, feature: Feature) -> ControlPacket:
        queue = self.responses.get(feature)
        if not queue:
            raise LinkError(LinkError.READ_TIMED_OUT)
        packet = queue.pop(0)
        if self.on_packet is not None:
            self.on_packet(packet)
        return packet

    async def write(self, feature: Feature, fields: dict[int, bytes], matches) -> ControlPacket:
        command = feature.write_command
        if command is None:
            raise LinkError(LinkError.NOT_CONNECTED)
        if not self.is_open:
            raise LinkError(LinkError.CLOSED)
        self.sent.append(ControlPacket(command, dict(fields)))
        last_error = LinkError(LinkError.READ_TIMED_OUT)
        for _ in range(3):
            await asyncio.sleep(0)
            try:
                packet = await self.read(feature)
            except LinkError as e:
                last_error = e
                continue
            if matches(packet):
                return packet
        raise LinkError(LinkError.WRITE_NOT_APPLIED)

    async def write_nowait(self, feature: Feature, fields: dict[int, bytes]):
        command = feature.write_command
        if command is None:
            raise LinkError(LinkError.NOT_CONNECTED)
        if not self.is_open:
            raise LinkError(LinkError.CLOSED)
        self.sent.append(ControlPacket(command, dict(fields)))


class Emissions:
    """Collects the snapshots the service pushes."""

    def __init__(self):
        self.states: list[dict] = []

    async def __call__(self, snapshot: dict):
        self.states.append(snapshot)


def make_service(profile: P.DeviceProfile) -> tuple[BudsService, FakeLink, Emissions]:
    """A BudsService with a fake link, in-memory settings, and collected
    emissions. The service's profile is adopted without touching the device."""
    service = BudsService(
        get_setting=_fake_get_setting({}),
        set_setting=_fake_set_setting({}),
        logger=logging.getLogger("test"),
        emit=Emissions(),
    )
    link = FakeLink()
    link.on_packet = service._apply
    link.opened = True  # the fixture implies a live session
    service.link = link
    service._adopt_profile(profile)
    service.phase = "connected"
    return service, link, service._emit_cb


class _Settings:
    def __init__(self):
        self.values: dict = {}

    async def get(self, key, default=None):
        return self.values.get(key, default)

    async def set(self, key, value):
        self.values[key] = value


def _fake_get_setting(store: dict):
    async def get_setting(key, default=None):
        return store.get(key, default)
    return get_setting


def _fake_set_setting(store: dict):
    async def set_setting(key, value):
        store[key] = value
    return set_setting
