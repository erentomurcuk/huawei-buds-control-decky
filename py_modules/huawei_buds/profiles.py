# SPDX-License-Identifier: GPL-3.0-only
"""Per-model capabilities and protocol quirks.

Ported from Huawei Audio Control for Mac (DeviceProfile.swift). Protocol data
and algorithms derived from OpenFreebuds (GPL-3.0).

The command framing is shared by every Huawei SPP audio device, but the feature
set is not. OpenFreebuds models this with a handler list per model; this table
keeps the equivalent information in one place so reads, writes and the UI can
all ask the same question: "does this pair support that?" A capability is only
enabled when the corresponding handler exists in OpenFreebuds; we do not assume
an unlisted feature will answer.
"""

from __future__ import annotations

from dataclasses import dataclass, field


# A logical gesture action. Models do not share a single set of device codes:
# FreeBuds 3 uses 4 for "next track" while newer models use 2, and some
# long-press actions use a different value from a double-tap with the same
# meaning. The profile layer owns the code tables; these strings are the stable
# values the UI and the snapshot work with.

GESTURE_NONE = "none"
GESTURE_ASSISTANT = "assistant"
GESTURE_PLAY_PAUSE = "play_pause"
GESTURE_NEXT_TRACK = "next_track"
GESTURE_PREVIOUS_TRACK = "previous_track"
GESTURE_NOISE_CONTROL = "noise_control"
GESTURE_ANSWER = "answer"
GESTURE_CHANGE_VOLUME = "change_volume"
GESTURE_VOLUME_UP = "volume_up"
GESTURE_VOLUME_DOWN = "volume_down"
GESTURE_SWITCH_DEVICE = "switch_device"
GESTURE_CYCLE_OFF_ON = "cycle_off_on"
GESTURE_CYCLE_ALL = "cycle_all"
GESTURE_CYCLE_ON_AWARENESS = "cycle_on_awareness"
GESTURE_CYCLE_OFF_AWARENESS = "cycle_off_awareness"
GESTURE_UNSUPPORTED = "unsupported"

# Display labels, shared by the backend (error messages) and mirrored in the
# frontend. Keep in sync with src/labels.ts.
GESTURE_TITLES: dict[str, str] = {
    GESTURE_NONE: "Do nothing",
    GESTURE_ASSISTANT: "Voice assistant",
    GESTURE_PLAY_PAUSE: "Play / Pause",
    GESTURE_NEXT_TRACK: "Next track",
    GESTURE_PREVIOUS_TRACK: "Previous track",
    GESTURE_NOISE_CONTROL: "Switch noise control",
    GESTURE_ANSWER: "Answer call",
    GESTURE_CHANGE_VOLUME: "Change volume",
    GESTURE_VOLUME_UP: "Increase volume",
    GESTURE_VOLUME_DOWN: "Decrease volume",
    GESTURE_SWITCH_DEVICE: "Switch device",
    GESTURE_CYCLE_OFF_ON: "Off ↔ Cancelling",
    GESTURE_CYCLE_ALL: "All three modes",
    GESTURE_CYCLE_ON_AWARENESS: "Cancelling ↔ Awareness",
    GESTURE_CYCLE_OFF_AWARENESS: "Off ↔ Awareness",
    GESTURE_UNSUPPORTED: "Unsupported",
}

# Noise modes, levels and toggles. The raw device values are ints; these are the
# stable strings the frontend works with.
NOISE_MODES = ("off", "cancellation", "awareness")
NOISE_MODE_VALUES = {"off": 0x00, "cancellation": 0x01, "awareness": 0x02}
NOISE_MODE_TITLES = {
    "off": "Off",
    "cancellation": "Noise cancelling",
    "awareness": "Awareness",
}
# Cancelling strength. The 6i reports 0 normal, 1 comfort, 2 ultra, 3 dynamic.
CANCELLING_LEVELS = ("comfort", "normal", "ultra", "dynamic")
CANCELLING_LEVEL_VALUES = {"normal": 0x00, "comfort": 0x01, "ultra": 0x02, "dynamic": 0x03}
CANCELLING_LEVEL_TITLES = {
    "normal": "Normal",
    "comfort": "Comfort",
    "ultra": "Ultra",
    "dynamic": "Dynamic",
}
# Awareness flavour.
AWARENESS_MODES = ("voice_boost", "standard")
AWARENESS_VALUES = {"voice_boost": 0x01, "standard": 0x02}
AWARENESS_TITLES = {"voice_boost": "Voice boost", "standard": "Standard"}
SOUND_PREFERENCES = ("stability", "quality")
SOUND_PREF_VALUES = {"stability": 0x00, "quality": 0x01}
SOUND_PREF_TITLES = {"stability": "Connection stability", "quality": "Sound quality"}


@dataclass(frozen=True)
class EQPreset:
    """A sound profile offered by the earbuds.

    ``custom_data`` carries the raw 10-band curve for a custom preset, in
    device byte order.
    """
    id: int
    title: str
    custom_data: bytes | None = None

    @property
    def write_fields(self) -> dict[int, bytes]:
        """Parameters for the EQ_SELECT write. Built-ins only need their id;
        custom presets use the extended payload with curve and label."""
        if self.custom_data is None:
            return {1: bytes([self.id & 0xFF])}
        return {
            1: bytes([self.id & 0xFF]),
            2: bytes([len(self.custom_data)]),
            3: self.custom_data,
            4: self.title.encode("utf-8"),
            5: b"\x01",
        }


def preset_title(preset_id: int) -> str:
    """Display name for a built-in preset id."""
    return {
        1: "Default",
        2: "Hard Bass",
        3: "Treble",
        9: "Voices",
    }.get(preset_id, f"Preset {preset_id}")


@dataclass(frozen=True)
class AncCapability:
    levels: tuple[str, ...]  # of CANCELLING_LEVELS
    voice_boost: bool


@dataclass(frozen=True)
class EqCapability:
    built_ins: tuple[EQPreset, ...]
    custom: bool
    # Studio answers EQ writes but does not report the active preset, so
    # selecting a preset must not perform a read-back confirmation.
    reads_state: bool
    # Some models (FreeLace Pro 2) have no predefined table and report their
    # built-ins in parameter 3 instead.
    uses_reported_built_ins: bool = False


@dataclass(frozen=True)
class TapCapability:
    options: tuple[str, ...]
    codes: dict[str, int]
    left: bool
    right: bool
    in_call: bool


@dataclass(frozen=True)
class LongTapCapability:
    kind: str  # "split" or "combined"
    left: bool
    right: bool
    in_call: bool
    # FreeBuds 6i/Pro-style split hold only offers off/switch; models with an
    # extra config also offer assistant and volume actions.
    extra_options: bool


@dataclass(frozen=True)
class DeviceProfile:
    id: str
    title: str
    # RFCOMM port used when no SDP record is available. On Linux, OpenFreebuds
    # connects straight to this port; we try it first, then 16, then 1.
    fallback_port: int
    has_tws_battery: bool
    has_in_ear: bool
    anc: AncCapability | None
    auto_pause: bool
    low_latency: bool
    sound_preference: bool
    eq: EqCapability | None
    double_tap: TapCapability | None
    triple_tap: TapCapability | None
    long_tap: LongTapCapability | None
    swipe: bool
    power_button: bool
    noise_cycle: bool

    AUTOMATIC_ID = "auto"

    @property
    def refreshes_anc_on_wear_push(self) -> bool:
        """FreeLace Pro reports on-device ANC changes through the wear-state
        command; OpenFreebuds' legacy handler reacts by re-reading ANC state."""
        return self.id == "freelace-pro"

    @property
    def reads_in_ear(self) -> bool:
        """The FreeBuds 6i answers a direct read of 0x2B25 with parameters 1
        and 2, so its in-ear badges can be filled as soon as the session opens.
        Other models only push 0x2B03 (parameters 8/9) on a wear change."""
        return self.id == "freebuds-6i"


# Option tables.

STANDARD_TAP_CODES = {
    GESTURE_NONE: -1,
    GESTURE_ASSISTANT: 0,
    GESTURE_PLAY_PAUSE: 1,
    GESTURE_NEXT_TRACK: 2,
    GESTURE_PREVIOUS_TRACK: 7,
}

FREEBUDS_3_TAP_CODES = {
    GESTURE_NONE: -1,
    GESTURE_ASSISTANT: 0,
    GESTURE_PLAY_PAUSE: 1,
    GESTURE_NOISE_CONTROL: 3,
    GESTURE_NEXT_TRACK: 4,
}

IN_CALL_CODES = {
    GESTURE_NONE: -1,
    GESTURE_ANSWER: 0,
}

NOISE_CYCLE_CODES = {
    GESTURE_CYCLE_OFF_ON: 1,
    GESTURE_CYCLE_ALL: 2,
    GESTURE_CYCLE_ON_AWARENESS: 3,
    GESTURE_CYCLE_OFF_AWARENESS: 4,
}

COMBINED_LONG_TAP_CODES = {
    GESTURE_NONE: -1,
    GESTURE_CYCLE_OFF_ON: 3,
    GESTURE_CYCLE_ALL: 5,
    GESTURE_CYCLE_ON_AWARENESS: 6,
    GESTURE_CYCLE_OFF_AWARENESS: 9,
}

SWIPE_CODES = {
    GESTURE_CHANGE_VOLUME: 0,
    GESTURE_NONE: -1,
}

POWER_CODES = {
    GESTURE_SWITCH_DEVICE: 12,
    GESTURE_NONE: -1,
}


def _tap(options, codes=None, left=True, right=True, in_call=False) -> TapCapability:
    return TapCapability(
        options=tuple(options),
        codes=dict(codes if codes is not None else STANDARD_TAP_CODES),
        left=left, right=right, in_call=in_call,
    )


def _split_hold(left=True, right=True, in_call=False, extra_options=False) -> LongTapCapability:
    return LongTapCapability(kind="split", left=left, right=right,
                             in_call=in_call, extra_options=extra_options)


def _presets(ids) -> tuple[EQPreset, ...]:
    return tuple(EQPreset(i, preset_title(i)) for i in ids)


# Pro 3/4/FreeClip and Pro 5 put the default preset at id 5 and use the other
# ids for Hard Bass, Treble and Voices.
_RENUMBERED_PRESETS = (
    EQPreset(5, "Default"),
    EQPreset(1, "Hard Bass"),
    EQPreset(2, "Treble"),
    EQPreset(9, "Voices"),
)

_ALL_LEVELS = ("comfort", "normal", "ultra", "dynamic")

FREEBUDS_3 = DeviceProfile(
    id="freebuds-3", title="FreeBuds 3", fallback_port=1,
    has_tws_battery=True, has_in_ear=True,
    anc=None, auto_pause=False, low_latency=False, sound_preference=False, eq=None,
    double_tap=_tap([GESTURE_NONE, GESTURE_ASSISTANT, GESTURE_PLAY_PAUSE,
                     GESTURE_NOISE_CONTROL, GESTURE_NEXT_TRACK], FREEBUDS_3_TAP_CODES),
    triple_tap=None, long_tap=None, swipe=False, power_button=False, noise_cycle=False,
)

FREEBUDS_4I = DeviceProfile(
    id="freebuds-4i", title="FreeBuds 4i / HONOR Earbuds 2 (SE/Lite)", fallback_port=16,
    has_tws_battery=True, has_in_ear=True,
    anc=AncCapability(levels=(), voice_boost=False),
    auto_pause=True, low_latency=False, sound_preference=False, eq=None,
    double_tap=_tap([GESTURE_NONE, GESTURE_ASSISTANT, GESTURE_PLAY_PAUSE,
                     GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK]),
    triple_tap=None, long_tap=_split_hold(left=True, right=False),
    swipe=False, power_button=False, noise_cycle=True,
)

FREEBUDS_5I = DeviceProfile(
    id="freebuds-5i", title="FreeBuds 5i", fallback_port=16,
    has_tws_battery=True, has_in_ear=True,
    anc=AncCapability(levels=_ALL_LEVELS, voice_boost=False),
    auto_pause=True, low_latency=True, sound_preference=True,
    eq=EqCapability(built_ins=_presets([1, 2, 3, 9]), custom=False, reads_state=True),
    double_tap=_tap([GESTURE_NONE, GESTURE_ASSISTANT, GESTURE_PLAY_PAUSE,
                     GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK], in_call=True),
    triple_tap=_tap([GESTURE_NONE, GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK]),
    long_tap=_split_hold(left=True, right=True),
    swipe=True, power_button=False, noise_cycle=True,
)

FREEBUDS_6I = DeviceProfile(
    id="freebuds-6i", title="FreeBuds 6i", fallback_port=1,
    has_tws_battery=True, has_in_ear=True,
    anc=AncCapability(levels=_ALL_LEVELS, voice_boost=False),
    auto_pause=True, low_latency=True, sound_preference=True,
    eq=EqCapability(built_ins=_presets([1, 2, 3, 9]), custom=True, reads_state=True),
    double_tap=_tap([GESTURE_NONE, GESTURE_ASSISTANT, GESTURE_PLAY_PAUSE,
                     GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK], in_call=True),
    triple_tap=_tap([GESTURE_NONE, GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK]),
    long_tap=_split_hold(left=True, right=True),
    swipe=True, power_button=False, noise_cycle=True,
)

FREEBUDS_PRO = DeviceProfile(
    id="freebuds-pro", title="FreeBuds Pro", fallback_port=1,
    has_tws_battery=True, has_in_ear=True,
    anc=AncCapability(levels=_ALL_LEVELS, voice_boost=True),
    auto_pause=False, low_latency=False, sound_preference=False, eq=None,
    double_tap=None, triple_tap=None, long_tap=_split_hold(left=True, right=True),
    swipe=True, power_button=False, noise_cycle=True,
)

FREEBUDS_PRO_2 = DeviceProfile(
    id="freebuds-pro-2", title="FreeBuds Pro 2", fallback_port=1,
    has_tws_battery=True, has_in_ear=True,
    anc=AncCapability(levels=("normal", "comfort", "ultra"), voice_boost=False),
    auto_pause=True, low_latency=False, sound_preference=True,
    eq=EqCapability(built_ins=_presets([1, 2, 3]), custom=False, reads_state=True),
    double_tap=None, triple_tap=None, long_tap=_split_hold(left=True, right=True),
    swipe=True, power_button=False, noise_cycle=True,
)

FREEBUDS_PRO_3 = DeviceProfile(
    id="freebuds-pro-3", title="FreeBuds Pro 3 / Pro 4 / FreeClip", fallback_port=1,
    has_tws_battery=True, has_in_ear=True,
    anc=AncCapability(levels=_ALL_LEVELS, voice_boost=True),
    auto_pause=True, low_latency=True, sound_preference=True,
    eq=EqCapability(built_ins=_RENUMBERED_PRESETS, custom=True, reads_state=True),
    double_tap=_tap([GESTURE_NONE, GESTURE_ASSISTANT, GESTURE_PLAY_PAUSE,
                     GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK]),
    triple_tap=None, long_tap=_split_hold(left=True, right=True),
    swipe=True, power_button=False, noise_cycle=True,
)

FREEBUDS_PRO_5 = DeviceProfile(
    id="freebuds-pro-5", title="FreeBuds Pro 5", fallback_port=1,
    has_tws_battery=True, has_in_ear=True,
    anc=AncCapability(levels=_ALL_LEVELS, voice_boost=True),
    auto_pause=True, low_latency=True, sound_preference=True,
    eq=EqCapability(built_ins=_RENUMBERED_PRESETS, custom=True, reads_state=True),
    double_tap=_tap([GESTURE_NONE, GESTURE_ASSISTANT, GESTURE_PLAY_PAUSE,
                     GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK]),
    triple_tap=None, long_tap=_split_hold(left=True, right=True),
    swipe=True, power_button=False, noise_cycle=True,
)

FREEBUDS_SE = DeviceProfile(
    id="freebuds-se", title="FreeBuds SE", fallback_port=16,
    has_tws_battery=True, has_in_ear=False,
    anc=None, auto_pause=False, low_latency=False, sound_preference=False, eq=None,
    double_tap=_tap([GESTURE_NONE, GESTURE_ASSISTANT, GESTURE_PLAY_PAUSE,
                     GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK]),
    triple_tap=None, long_tap=None, swipe=False, power_button=False, noise_cycle=False,
)

FREEBUDS_SE_2 = DeviceProfile(
    id="freebuds-se-2", title="FreeBuds SE 2", fallback_port=1,
    has_tws_battery=True, has_in_ear=False,
    anc=None, auto_pause=False, low_latency=True, sound_preference=False,
    eq=EqCapability(built_ins=_presets([1, 2, 3, 9]), custom=False, reads_state=True),
    double_tap=_tap([GESTURE_NONE, GESTURE_ASSISTANT, GESTURE_PLAY_PAUSE,
                     GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK], in_call=True),
    triple_tap=_tap([GESTURE_NONE, GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK]),
    # SE 2 exposes only the in-call long-press action.
    long_tap=_split_hold(left=False, right=False, in_call=True),
    swipe=False, power_button=False, noise_cycle=False,
)

FREEBUDS_SE_4 = DeviceProfile(
    id="freebuds-se-4", title="FreeBuds SE 4 ANC", fallback_port=1,
    has_tws_battery=True, has_in_ear=False,
    anc=AncCapability(levels=_ALL_LEVELS, voice_boost=False),
    auto_pause=False, low_latency=True, sound_preference=False,
    eq=EqCapability(built_ins=_presets([1, 2, 3, 9]), custom=False, reads_state=True),
    double_tap=_tap([GESTURE_NONE, GESTURE_ASSISTANT, GESTURE_PLAY_PAUSE,
                     GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK], in_call=True),
    triple_tap=_tap([GESTURE_NONE, GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK]),
    long_tap=_split_hold(left=True, right=True, extra_options=True),
    swipe=False, power_button=False, noise_cycle=True,
)

FREEBUDS_STUDIO = DeviceProfile(
    id="freebuds-studio", title="FreeBuds Studio", fallback_port=1,
    has_tws_battery=False, has_in_ear=False,
    anc=AncCapability(levels=_ALL_LEVELS, voice_boost=True),
    auto_pause=True, low_latency=False, sound_preference=False,
    eq=EqCapability(built_ins=_presets([1, 2, 3]), custom=False, reads_state=False),
    double_tap=None, triple_tap=None, long_tap=None,
    swipe=False, power_button=False, noise_cycle=False,
)

FREECLIP_2 = DeviceProfile(
    id="freeclip-2", title="FreeClip 2", fallback_port=1,
    has_tws_battery=True, has_in_ear=True,
    anc=None, auto_pause=True, low_latency=True, sound_preference=True,
    eq=EqCapability(built_ins=_presets([1, 2, 3, 9]), custom=False, reads_state=True),
    double_tap=_tap([GESTURE_NONE, GESTURE_ASSISTANT, GESTURE_PLAY_PAUSE,
                     GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK]),
    triple_tap=_tap([GESTURE_NONE, GESTURE_NEXT_TRACK, GESTURE_PREVIOUS_TRACK]),
    long_tap=_split_hold(left=True, right=True, extra_options=True),
    swipe=True, power_button=False, noise_cycle=True,
)

FREELACE_PRO = DeviceProfile(
    id="freelace-pro", title="FreeLace Pro", fallback_port=16,
    has_tws_battery=False, has_in_ear=False,
    anc=AncCapability(levels=("normal", "comfort", "ultra"), voice_boost=False),
    auto_pause=False, low_latency=False, sound_preference=False, eq=None,
    double_tap=None, triple_tap=None,
    long_tap=LongTapCapability(kind="combined", left=False, right=False,
                               in_call=False, extra_options=False),
    swipe=False, power_button=True, noise_cycle=False,
)

FREELACE_PRO_2 = DeviceProfile(
    id="freelace-pro-2", title="FreeLace Pro 2", fallback_port=16,
    has_tws_battery=False, has_in_ear=False,
    anc=AncCapability(levels=_ALL_LEVELS, voice_boost=True),
    auto_pause=False, low_latency=True, sound_preference=True,
    eq=EqCapability(built_ins=_presets([1, 2, 3, 9]), custom=True, reads_state=True,
                    uses_reported_built_ins=True),
    double_tap=None, triple_tap=None, long_tap=_split_hold(left=True, right=False),
    swipe=False, power_button=False, noise_cycle=True,
)

ALL_PROFILES: tuple[DeviceProfile, ...] = (
    FREEBUDS_3, FREEBUDS_4I, FREEBUDS_5I, FREEBUDS_6I,
    FREEBUDS_PRO, FREEBUDS_PRO_2, FREEBUDS_PRO_3, FREEBUDS_PRO_5,
    FREEBUDS_SE, FREEBUDS_SE_2, FREEBUDS_SE_4,
    FREEBUDS_STUDIO, FREECLIP_2, FREELACE_PRO, FREELACE_PRO_2,
)

PROFILE_BY_ID = {p.id: p for p in ALL_PROFILES}


def resolve(name: str | None, model_code: str | None,
            override: str = DeviceProfile.AUTOMATIC_ID) -> DeviceProfile:
    """Resolves a profile from the Bluetooth name, falling back to the hardware
    model code and finally to the legacy 6i profile. A custom Bluetooth name
    cannot be identified, so Settings also offers an explicit model choice."""
    if override != DeviceProfile.AUTOMATIC_ID:
        selected = PROFILE_BY_ID.get(override)
        if selected is not None:
            return selected

    n = (name or "").lower()
    if "freebuds pro 5" in n: return FREEBUDS_PRO_5
    if "freebuds pro 4" in n or "freebuds pro 3" in n: return FREEBUDS_PRO_3
    if "freebuds pro 2" in n: return FREEBUDS_PRO_2
    if "freebuds pro" in n: return FREEBUDS_PRO
    if "freeclip 2" in n: return FREECLIP_2
    if "freeclip" in n: return FREEBUDS_PRO_3
    if "freelace pro 2" in n: return FREELACE_PRO_2
    if "freelace pro" in n: return FREELACE_PRO
    if "freebuds studio" in n: return FREEBUDS_STUDIO
    if "freebuds se 4" in n: return FREEBUDS_SE_4
    if "freebuds se 2" in n: return FREEBUDS_SE_2
    if "freebuds se" in n: return FREEBUDS_SE
    if "freebuds 6i" in n: return FREEBUDS_6I
    if "freebuds 5i" in n: return FREEBUDS_5I
    if "freebuds 4i" in n: return FREEBUDS_4I
    if "honor earbuds 2" in n: return FREEBUDS_4I
    # Avoid matching a hypothetical FreeBuds 3i.
    if "freebuds 3" in n and "freebuds 3i" not in n: return FREEBUDS_3

    # Model codes seen in OpenFreebuds device reports. 0014 is shared by the 5i
    # and SE 2, so the 5i is the safer feature-complete guess.
    code = (model_code or "").upper()
    if "BTFT0027" in code: return FREECLIP_2
    if "BTFT0019" in code: return FREEBUDS_6I
    if "BTFT0014" in code: return FREEBUDS_5I

    # Preserve the original behaviour for a renamed 6i with an unknown model
    # code. Users with other renamed models can pick their model in Settings.
    return FREEBUDS_6I


# Gesture controls: the context a gesture code belongs to. The same numeric
# value can mean different things in different contexts.

CONTROL_DOUBLE_TAP = "double_tap"
CONTROL_TRIPLE_TAP = "triple_tap"
CONTROL_DOUBLE_TAP_IN_CALL = "double_tap_in_call"
CONTROL_LONG_TAP = "long_tap"
CONTROL_LONG_TAP_IN_CALL = "long_tap_in_call"
CONTROL_NOISE_CYCLE = "noise_cycle"
CONTROL_COMBINED_LONG_TAP = "combined_long_tap"
CONTROL_SWIPE = "swipe"
CONTROL_POWER_BUTTON = "power_button"


def options_for(profile: DeviceProfile, control: str) -> list[str]:
    if control == CONTROL_DOUBLE_TAP:
        return list(profile.double_tap.options) if profile.double_tap else []
    if control == CONTROL_TRIPLE_TAP:
        return list(profile.triple_tap.options) if profile.triple_tap else []
    if control == CONTROL_DOUBLE_TAP_IN_CALL:
        return [GESTURE_NONE, GESTURE_ANSWER] if profile.double_tap and profile.double_tap.in_call else []
    if control == CONTROL_LONG_TAP:
        if not profile.long_tap or profile.long_tap.kind != "split":
            return []
        result = [GESTURE_NONE, GESTURE_NOISE_CONTROL]
        if profile.long_tap.extra_options:
            result += [GESTURE_ASSISTANT, GESTURE_VOLUME_UP, GESTURE_VOLUME_DOWN]
        return result
    if control == CONTROL_LONG_TAP_IN_CALL:
        return [GESTURE_NONE, GESTURE_ANSWER] if profile.long_tap and profile.long_tap.in_call else []
    if control == CONTROL_NOISE_CYCLE:
        return list(NOISE_CYCLE_CODES) if profile.noise_cycle else []
    if control == CONTROL_COMBINED_LONG_TAP:
        if profile.long_tap and profile.long_tap.kind == "combined":
            return list(COMBINED_LONG_TAP_CODES)
        return []
    if control == CONTROL_SWIPE:
        return list(SWIPE_CODES) if profile.swipe else []
    if control == CONTROL_POWER_BUTTON:
        return list(POWER_CODES) if profile.power_button else []
    return []


def codes_for(profile: DeviceProfile, control: str) -> dict[str, int]:
    if control == CONTROL_DOUBLE_TAP:
        return profile.double_tap.codes if profile.double_tap else {}
    if control == CONTROL_TRIPLE_TAP:
        return profile.triple_tap.codes if profile.triple_tap else {}
    if control in (CONTROL_DOUBLE_TAP_IN_CALL, CONTROL_LONG_TAP_IN_CALL):
        return dict(IN_CALL_CODES)
    if control == CONTROL_LONG_TAP:
        result = {GESTURE_NONE: -1, GESTURE_NOISE_CONTROL: 10}
        if profile.long_tap and profile.long_tap.extra_options:
            result[GESTURE_ASSISTANT] = 0
            result[GESTURE_VOLUME_UP] = 18
            result[GESTURE_VOLUME_DOWN] = 19
        return result
    if control == CONTROL_NOISE_CYCLE:
        return dict(NOISE_CYCLE_CODES) if profile.noise_cycle else {}
    if control == CONTROL_COMBINED_LONG_TAP:
        return dict(COMBINED_LONG_TAP_CODES) if (profile.long_tap and profile.long_tap.kind == "combined") else {}
    if control == CONTROL_SWIPE:
        return dict(SWIPE_CODES) if profile.swipe else {}
    if control == CONTROL_POWER_BUTTON:
        return dict(POWER_CODES) if profile.power_button else {}
    return {}


def action_for(profile: DeviceProfile, code: int, control: str) -> str:
    """Parses a device code. Unknown values are kept visible (as
    ``unsupported``) rather than being silently converted to "do nothing"."""
    table = codes_for(profile, control)
    for action, value in table.items():
        if value == code:
            return action
    return GESTURE_UNSUPPORTED


def code_for(profile: DeviceProfile, action: str, control: str) -> int | None:
    return codes_for(profile, control).get(action)


# Names recognised as Huawei/HONOR audio gear, for auto-picking a device. The
# earbuds can be renamed freely by the user, so this is only a heuristic.
KNOWN_NAME_FRAGMENTS = (
    "freebuds", "ibuds", "earbuds", "freeclip", "freelace", "studio",
    "huawei", "honor",
)


def looks_like_buds(name: str | None) -> bool:
    n = (name or "").lower()
    return any(fragment in n for fragment in KNOWN_NAME_FRAGMENTS)
