# SPDX-License-Identifier: GPL-3.0-only
"""Huawei Buds Control for Decky — backend package.

Protocol data and algorithms derived from OpenFreebuds (GPL-3.0),
https://github.com/melianmiko/OpenFreebuds
"""

from .protocol import Cmd, ControlPacket, FrameDecoder
from .link import Feature, HuaweiLink, LinkError
from . import profiles
from .service import BudsService

__all__ = [
    "Cmd", "ControlPacket", "FrameDecoder",
    "Feature", "HuaweiLink", "LinkError",
    "profiles", "BudsService",
]
