# Huawei Buds Control for Decky

A [Decky](https://github.com/SteamDeckHomebrew/decky-loader) plugin that lets
you control HUAWEI/HONOR earbuds — **FreeBuds, FreeClip, FreeLace** — from the
Steam Deck's Quick Access menu, without the phone app.

| | |
|---|---|
| Battery levels | Left / right / case, with charging state |
| Noise control | Off / Cancelling / Awareness quick switch, comfort–ultra levels, voice boost |
| Equalizer | Built-in presets, plus the custom presets stored on the earbuds |
| Gestures | Double/triple tap, press & hold, in-call actions, swipe, noise-control cycles |
| Toggles | Low latency, auto-pause (wear detection), sound quality vs connection stability |
| Status | In-ear detection, firmware, serial, model code |

The panel reflects what the earbuds actually report: every change is written
over the earbuds' Bluetooth control channel and confirmed by reading the
setting back. The backend keeps watching the device in the background and
pushes battery and state changes to the panel as they happen, so opening the
QAM always shows fresh values.

## Supported devices

Everything OpenFreebuds supports: FreeBuds 3, 4i, 5i, 6i, Pro, Pro 2, Pro 3/4,
Pro 5, SE, SE 2, SE 4 ANC, Studio, FreeClip/FreeClip 2, FreeLace Pro/Pro 2 and
HONOR Earbuds 2 variants. A renamed pair ("iBuds") falls back to a 6i profile;
you can pick the exact model in Settings.

## Installing

**From zip (developer mode):** enable the Developer Mode toggle in the Decky
plugin browser's settings, then use *Install from zip file* with the archive
produced by `scripts/package.sh`.

**From source:**

```bash
./scripts/package.sh          # builds the frontend and packs the zip
```

or manually:

```bash
npm install
npm run build                 # produces dist/index.js
zip -r huawei-buds-control.zip plugin.json package.json main.py py_modules dist
```

Copy the plugin to the Deck and it installs like any other local plugin:

```bash
scp -r . deck@steamdeck:/tmp/huawei-buds-control
# on the Deck:  sudo systemctl restart plugin_loader   (or use the zip installer)
```

The backend is pure Python standard library — no `requirements.txt`, no Docker
backend build. It needs the `_root` flag (declared in `plugin.json`) because
raw Bluetooth sockets require root; the Decky loader already runs as root on
SteamOS.

## How it works

The earbuds expose a serial control channel over Bluetooth Classic (SPP /
RFCOMM). A frame is:

```
5A | length (2, BE) | 00 | command (2, BE) | TLV… | CRC16 (2, BE)
```

The protocol implementation lives in `py_modules/huawei_buds`:

| File | Role |
|---|---|
| `protocol.py` | Frame codec (`ControlPacket`, resyncing `FrameDecoder`, CRC-16/XMODEM) |
| `profiles.py` | Per-model capability table: ANC levels, EQ, gesture code tables, fallback RFCOMM ports |
| `link.py` | RFCOMM session: one request at a time, read-back confirmation for writes |
| `service.py` | Session loop, `bluetoothctl` discovery/auto-connect, the JSON snapshot the UI renders |

`main.py` wires it to Decky: settings storage, the RPC surface the frontend
calls, and the `buds_state` event pushed after every poll and write. The
frontend (`src/`) is plain decky-frontend-lib components over that snapshot —
no local state that could disagree with the device.

Protocol data and algorithms are derived from
[OpenFreebuds](https://github.com/melianmiko/OpenFreebuds) (GPL-3.0); the
distilled implementation this plugin ports is
[Huawei Audio Control for Mac](https://github.com/melianmiko/OpenFreebuds).
See `NOTICE`.

## Testing

The suite runs on a bare `python3` — no test dependencies — and is driven by
real device traffic captured in the OpenFreebuds test suite (see
`tests/vectors.py` for provenance):

```bash
python3 tests/run.py
```

It pins, among other things:

- the CRC and byte layout of every captured frame (parity with what real
  hardware accepted);
- that the plugin's read and write requests are **byte-identical** to the
  frames OpenFreebuds sent to real earbuds — request keys, in-call gesture
  key, both-key swipe writes, signed gesture codes;
- the decoder against fragmentation, concatenated frames, garbage resync and
  the status pushes (parameter `0x7f`) that share a command id with the
  awaited reply;
- the full gesture code table round-trip for every model;
- snapshot application and write/read-back confirmation logic, including
  rejection when the earbuds report the change did not stick.

The functions are pytest-shaped, so `pytest tests/` also works if you have it.

## Project layout

```
├── plugin.json          Decky plugin manifest
├── main.py              Decky backend entry point
├── py_modules/huawei_buds/  Protocol implementation (pure stdlib)
├── src/                 Frontend (decky-frontend-lib / @decky/ui)
├── tests/               Python test suite + captured device traffic
└── scripts/package.sh   Build + pack the installable zip
```

## License

GPL-3.0 — see `LICENSE` and `NOTICE` (the protocol work this builds on is
GPL-3.0, so this plugin is too).
