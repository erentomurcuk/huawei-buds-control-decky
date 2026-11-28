# Huawei Buds Control

A [Decky](https://github.com/SteamDeckHomebrew/decky-loader) plugin that lets
you control HUAWEI/HONOR earbuds (**FreeBuds, FreeClip, FreeLace**) from the
Steam Deck's Quick Access menu, without the phone app.

| | |
|---|---|
| Battery levels | Left / right / case, with charging state |
| Noise control | Off / Cancelling / Awareness quick switch, comfort/ultra levels, voice boost |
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

```bash
./scripts/package.sh          # builds the frontend and packs the zip
```

The zip mirrors what the plugin store CI bundles: the repository minus
`src/`, `node_modules/` and `__pycache__/`, with the built `dist/` included.
A single `huawei-buds-control/` directory sits at the archive root holding
`plugin.json`, `main.py`, `py_modules/` and `dist/index.js`.

**From source, manually:**

```bash
pnpm install
pnpm run build               # produces dist/index.js
```

Copy the plugin folder to `~/homebrew/plugins/` on the Deck (needs sudo;
Decky owns that folder) and restart the loader, or zip it as above.

The backend is pure Python standard library: no `requirements.txt`, no Docker
backend build. The `_root` flag (declared in `plugin.json`) runs the backend
as root, which raw Bluetooth sockets and `bluetoothctl` can rely on.

## Template compatibility

This plugin is built against
[decky-plugin-template](https://github.com/SteamDeckHomebrew/decky-plugin-template)
and audited against the loader's actual API surface:

- **Frontend**: `@decky/ui` 4.x + `@decky/api` 1.x, the split packages the
  current template uses. Every component and hook used here (`PanelSection`,
  `Field`, `Dropdown`, `ToggleField`, `SliderField`, `ButtonItem`,
  `Focusable`, `callable`, `addEventListener`, `definePlugin`, `toaster`) is
  checked against the installed type declarations, and `npm run build` is
  warning-free.
- **Backend**: the loader's injected `decky` module provides constants
  (`DECKY_PLUGIN_DIR`, `DECKY_PLUGIN_SETTINGS_DIR`, …), `logger`, `emit` and
  the migration helpers, but **not** a settings API. Plugin settings are
  therefore the plugin's own atomic JSON file in `DECKY_PLUGIN_SETTINGS_DIR`,
  exactly like the template and current plugins do it.
- `plugin.json` carries `api_version: 1` and the `publish` block the plugin
  store expects; the version comes from `package.json`, as the loader reads it.
- `py_modules/` is on the plugin's Python path by loader convention;
  `main.py` additionally inserts the plugin dir itself, so the import cannot
  depend on path setup.
- `pnpm-lock.yaml` (lockfileVersion 9.0) is committed because the plugin
  store CI installs with `pnpm i --frozen-lockfile` and builds with
  `pnpm run build`; `scripts/package.sh` mirrors that CI's packaging.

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
| `link.py` | RFCOMM session: one request at a time, read-back confirmation for writes, close-during-open generation guard |
| `service.py` | Session loop, `bluetoothctl` discovery/auto-connect, the JSON snapshot the UI renders |

`main.py` wires it to Decky: settings storage, the RPC surface the frontend
calls, and the `buds_state` event pushed after every poll and write. The
frontend (`src/`) is plain decky-frontend-lib components over that snapshot,
with no local state that could disagree with the device.

## Testing

The suite runs on a bare `python3`, needs no test dependencies, and is driven by
real device traffic captured in the OpenFreebuds test suite (see
`tests/vectors.py` for provenance):

```bash
python3 tests/run.py
```

It pins, among other things:

- the CRC and byte layout of every captured frame (parity with what real
  hardware accepted);
- that the plugin's read and write requests are **byte-identical** to the
  frames OpenFreebuds sent to real earbuds: request keys, in-call gesture
  key, both-key swipe writes, signed gesture codes;
- the decoder against fragmentation, concatenated frames, garbage resync and
  the status pushes (parameter `0x7f`) that share a command id with the
  awaited reply;
- the full gesture code table round-trip for every model;
- snapshot application and write/read-back confirmation logic, including
  rejection when the earbuds report the change did not stick;
- the race paths: a close landing during a connect must reject the orphaned
  socket; a device switch during a connect must cancel the session without
  persisting the stale address;
- the Decky integration layer (settings persistence, event wiring) against
  a stub of the loader's Python module.

The test functions are pytest-shaped; under `pytest tests/` the synchronous
tests run as-is and the `async def` ones need `pytest-asyncio`.

## Project layout

```
├── plugin.json          Decky plugin manifest
├── main.py              Decky backend entry point
├── py_modules/huawei_buds/  Protocol implementation (pure stdlib)
├── src/                 Frontend (decky-frontend-lib / @decky/ui)
├── tests/               Python test suite + captured device traffic
└── scripts/package.sh   Build + pack the installable zip
```

## Generative AI disclosure

This plugin contains no AI or machine-learning components: at runtime it
speaks a fixed binary Bluetooth protocol and nothing else.

Much of the code in this repository (the Python port of the protocol, the
frontend panel, the test suite and the documentation) was written with the
assistance of a generative AI coding agent (Mistral Vibe) under the
maintainer's direction and review. The protocol knowledge itself is not
model-generated: it is a port of OpenFreebuds and Huawei Audio Control for
Mac, both human-written, and the test suite is driven by frames captured
from real devices. The maintainer has reviewed the result and takes
responsibility for it as the author under GPL-3.0.

## License

**This project is free software, licensed under the GNU General Public
License, version 3 (GPL-3.0-only).** The full license text is in
[`LICENSE`](LICENSE); the third-party notice is in [`NOTICE`](NOTICE).

The GPL-3.0 gives everyone these **freedoms**:

- **Run** the program, for any purpose.
- **Study** how it works and **change** it; the complete corresponding
  source code is this repository.
- **Redistribute** copies, verbatim or with your modifications.
- **Distribute modified versions**, including as part of larger works.

Those freedoms are **conditional** on:

1. **Carry the license and notices.** Whatever you distribute must retain
   this copyright notice, the LICENSE text, and the NOTICE file with the
   OpenFreebuds attribution, and must state significant changes you made
   (GPL-3.0 §5(a)).
2. **Provide the source.** Anyone you give the object code to (including a
   built zip) must be offered the complete corresponding source under these
   same terms, or a written offer for it (GPL-3.0 §6).
3. **Copyleft.** Derivative works (ports, forks, any larger work that
   incorporates this code) must be released under the GPL-3.0 as well, and
   may not add restrictions beyond it (GPL-3.0 §4, §10).
4. **No additional restrictions.** You may not impose terms that contradict
   the GPL; obligations like patent licenses pass through automatically
   (GPL-3.0 §10).

**This software is provided "as is", without warranty of any kind**: no
implied warranties of merchantability or fitness for a particular purpose.
See GPL-3.0 sections 15 and 16 and the end of the `LICENSE` file for the exact
disclaimer of liability.

The Huawei SPP protocol data, command definitions and device-handling
algorithms in this plugin are **derived from
[OpenFreebuds](https://github.com/melianmiko/OpenFreebuds)** (GPL-3.0,
© the OpenFreebuds contributors); the distilled implementation this plugin
ports is Huawei Audio Control for Mac, which derives from OpenFreebuds under
the same license. That lineage is why this plugin is GPL-3.0 rather than
something more permissive; see `NOTICE` for the required attribution
text to carry forward in distributions.
