# FunSync Player

A local desktop video player with device synchronization for funscript playback. Built with Electron. Windows and Linux.

**[Download Latest Release](https://github.com/electrist9/funsync-playerEct9/releases/latest)** — **[日本語版 README](README.ja.md)**

---

## Features

### Video Player
- Full-featured player with custom controls, keyboard shortcuts, and drag-and-drop
- Seek bar thumbnail preview (live frame capture on hover)
- Subtitle support (.srt, .vtt) with automatic SRT to WebVTT conversion
- Screenshot capture, picture-in-picture, aspect ratio cycling
- A-B loop points for repeat sections
- Replay button when video ends
- Script gap auto-skip with configurable countdown or skip button
- **Borderless fullscreen** — the F key and the fullscreen button use borderless-window fullscreen, unified with F11

### Frame Interpolation & Upscale (new in 1.5.0)
- **WebGPU frame interpolation** — real-time frame generation, toggled with **Shift+I**
  - Multipliers: off / 2× / 4× / 6× / **auto** (auto caps at your display's refresh rate — 6× matches 24 fps content to a 144 Hz display)
  - Quality presets, an optional HUD (shows your GPU's full name), and a settings-panel section persisted across sessions
  - Auto-pauses where it can't run: playback speed ≠ 1×, VR, pop-out playback, or no WebGPU-capable GPU
- **Upscale (TinySR 2×)** — GPU 2× resolution boost, toggled independently of interpolation; works standalone or alongside it
- Note: the bundled interpolation weights are **non-commercial** (research / personal use only) — see `renderer/js/interpolation/weights/WEIGHTS_LICENSE.md`

### Photo Slideshow (new in 1.5.0)
- Rhythmslide-style slideshow: photos from a folder cycle in the main area **in time with the funscript's strokes** while the video shrinks to a clickable corner window (click it to restore the full video)
- Toggle from the player's overflow menu or with **C**; requires a funscript
- Presets group the switch rule — per up-stroke, at direction changes (peaks), or cumulative travel — with amplitude threshold and step size; add and edit presets in the settings panel
- Official sample presets (8 presets) with an import guide (Japanese): [docs/SAMPLE-slideshow-presets.md](docs/SAMPLE-slideshow-presets.md)
- Photo order: forward or ping-pong; one shared photo folder is remembered and applies to every video
- Transitions: crossfade, wipe left/right, slide left/right, zoom, or random per switch; the backdrop can use each photo's **dominant color**
- Portrait photos keep their aspect ratio when the window is resized

### Library
- Browse and organize your video collection from one or more source folders
- **Grid / list / folder-tree** view toggle with thumbnail cards and live hover preview
- Drag-to-reorder sources, per-source enable/disable, overlap detection, hot-plug drive detection
- Funscript auto-pairing by filename with auto/manual badges; subtitle auto-detection
- Fuzzy search with exact-title precedence, path + collection + category matching, diacritic folding
- Sort by name, duration, average speed, max speed (matched tab only)
- Playlists, categories, and collections with pin-folder-as-collection support
- Multi-select for bulk playlist/category assignment
- Script variant detection — auto-detects multiple funscript versions per video

### Remote access
- **Web Remote** — control FunSync from your phone on the same WiFi. Library, playback, device sync. Installable as a PWA from the phone's home screen.
- **VR content server** — Quest standalone support via HereSphere. Your library appears in the headset; PC-connected devices sync automatically.
- **PCVR companion bridge** — HereSphere on PC (SteamVR, Virtual Desktop) driven via its timestamp API; all devices follow.
- **Session status card** docks bottom-right when an external source is driving playback, with a 50-entry history viewer and a VR ↔ Web Remote last-wins mutex.

### VR Headset Browser (new in 1.7.0)
- **VR browser client** — a separate WebXR page at `/vr/` (the Web Remote above stays the 2D flat-browser UI). Opens a full 3D space in the headset's own browser — no headset app, no HereSphere — built on Three.js
- Open `https://<your-PC>:5123/vr/` in the headset browser. WebXR requires HTTPS, so start FunSync with `--tls` (self-signed cert; accept it once), or use the `adb reverse tcp:5123 tcp:5123` fallback with `http://localhost:5123/vr/`
- 3D library and player panels you point at with the controllers; thumbstick scrolls the lists
- The video screen floats in the space: **left thumbstick** adjusts its distance and size, **thumbstick click** resets and recenters everything
- **120 Hz** rendering on supported headsets
- **Spatial audio** — a three-state sound button (off / stereo / 3D): in 3D mode stereo plays from two sound points beside the screen, and the spacing follows the screen size
- **Funscript variants** switch (🎢) and the **slideshow photo folder** picker (📷) live right on the player panel
- Square 1:1 cover art in a 4-column grid
- **360° photo environments** — drop equirectangular JPG/PNG panoramas into the `environments` folder in FunSync's data folder, then pick one via the 🌄 button in the library header (thumbnail picker with a "none / grid floor" option); your choice is remembered
- **Environment viewpoint** — with no controller ray on a panel, **right thumbstick left/right** pans the panorama in 30° steps
- **Life-size slideshow (🧍)** — one person per photo is face/body-detected on the PC (MediaPipe; results cached in `faces.db`) and the photo is shown at **true physical size** on the VR screen. With feet in frame it stands **anchored to the floor**; while playing, the player panel always shows each photo's verdict (**full body ~xxx cm / upper body only / no face / multiple people / pending…**) — feet in frame means full body, face-only photos use eye height. Multi-person and no-face photos keep the normal fit display. HMD eye height can be **auto** (your eye level at session start) or **manual** (👁 button, 1.20–2.20 m in 0.05 m steps) — pick manual when seated. The detection packages (mediapipe / pillow) are optional; without them it falls back to fit display automatically

### EroScripts Integration
- Search and download community funscripts from within the app
- Login with 2FA support (authenticator app), persistent session
- Thumbnails and metadata in search results
- One-click download — scripts auto-renamed, auto-associated, and paired with the current video
- Auto-match on video load — if no script is found locally, silently searches EroScripts and notifies

### Funscript Support
- Heatmap overlay on the seek bar (speed-colored)
- Gap indicators on the seek bar showing idle sections
- Manual funscript association with fuzzy-ranked suggestions
- Script variations — switch between multiple script versions during playback (V key)
- Multi-axis funscript support (TCode convention, 10 axes)
- **Custom routing** — assign different scripts to different devices per video, stable across Intiface restarts (index-first matching with name auto-heal)
- Speed stats (average/max) displayed on library cards

### Script Smoothing
- PCHIP interpolation (shape-preserving, no overshoot) for smoother device motion
- Makima interpolation (less aggressive, good for oscillatory patterns)
- Configurable speed limit to prevent impossible device moves
- Per-setting persistence — configure once, applies to all playback

### Auto-Generate Funscripts (Experimental)
- Builds a funscript from the video you are watching, **entirely on your own machine** — the video is never uploaded and nothing leaves your computer
- **Audio beats** — onset detection on the soundtrack with tempo estimation; best for rhythmic or music-driven content
- **Picture motion** — block-motion analysis of the frames; best for POV and motion-driven content with no useful soundtrack
- Quality presets: **Fast** (finest CPU trade-off, finishes in seconds), **Standard**, **High** (finer sampling, slower)
- Advanced options: stroke style (alternating / sine / energy), device speed limit, detection sensitivity, stroke range
- Results are kept **inside FunSync** — preview them in the player first, and nothing is written next to your video until you press **Save next to video**
- Each stored script is named after the video, so you can always tell the two apart: `VideoName-audio.funscript` for an audio-beat run, `VideoName-motion.funscript` for a picture-motion run
- The generate window lists every script already stored for the video you are watching, each with its own **Delete** button — and after a run finishes, its result screen has one too. Deleting clears FunSync's own copy only; the `.funscript` file beside your video is never touched
- **Start** and **Generate again** both ask for confirmation before they replace the script already stored for that video, and neither touches the `.funscript` file beside the video
- Saving **never silently replaces a hand-made `.funscript`**: FunSync warns you first, and cancelling leaves your existing file exactly as it was
- One generation at a time; a running job can be cancelled, and its progress stays visible in the player while you browse

### Device Integration
- **The Handy** — HSSP cloud sync with automatic script upload, drift detection, 10-second cloud health check (catches BT-mode switches)
- **Buttplug.io** — Connect to 700+ devices via Intiface Central (strokers, vibrators, rotators, e-stim)
  - **Per-feature ON/OFF** — for devices that expose multiple features (e.g. rotation + vibration), choose which outputs funscript actually drives. Disabled features stay idle while the rest of the device keeps syncing.
  - **Per-feature range and limits** — each feature gets its own **range** (rescale: the feature's 0–100 is remapped into the min–max window, not just clamped) and its own **limits** (hard clip: values below the floor are pinned up, values above the ceiling are pinned down, everything in between plays unchanged). Both default to 0/100 = no effect, are saved per device, and restored on reconnect. Edit them from a compact chip next to each feature checkbox — the chip shows a summary (e.g. `R 20–80 C 0–60`) and opens a small popover editor with Range and Limits fields plus a Reset button, so the device card stays uncluttered. One invariant: for intensity features (vibrate, scalar, rotate, oscillate) the range never lifts a stopped value off zero — script value 0 keeps the device stopped. That makes quirk devices with a command deadband (e.g. 0 = stop, 1–50 = lowest vibration, 51–100 = linear) usable: set range 50–100 and the script's whole span plays proportionally inside the linear band. Limits still pin 0 up to their floor (they are absolute), and linear — being positional — rescales 0 like any other value.
  - **Application order (pipeline)** — funscript position → smoothing / speed limit / extender → invert → device range (rescale) → device cutoff (clip) → **per-feature range (rescale) → per-feature limits (clip)** → safety cap (Max intensity + ramp-up, on scalar/oscillate devices) → device. The safety cap is always applied last, so a feature floor can never bypass the Max intensity limit, and a feature ceiling above it is still capped.
- **TCode serial (OSR2 / SR6)** — USB serial with per-axis enable + min/max controls for all 10 axes (experimental)
- **Autoblow Ultra / VacuGlide 2** — Cloud API (experimental)
- **Auto-connect on startup** — Handy and Buttplug.io connect automatically if previously configured
- Per-device offset controls + unified Sync tab showing total effective offset (VR + device stacking)
- Device simulator overlay showing real-time stroke position
- Works without any device connected — pure video playback is fully functional

### Script Editor (Experimental)
- OFS-style action graph with centered playhead and speed-colored lines
- Numpad placement (0-9 maps to position 0-100), frame-by-frame stepping, snap-to-frame toggle
- Selection, copy/paste, undo/redo (per-script history persistence)
- Multi-script selector for multi-axis / custom-routing editing
- Modifier tools: half/double speed, remap range, offset time, remove pauses, reverse
- Pattern generator: sine, sawtooth, square, triangle, escalating, random
- Gap detection and fill with configurable patterns
- Audio waveform display and beat detection for music-synced scripting
- Metadata editor (title, creator, tags, performers)
- Bookmarks with named markers on the graph
- Live device preview on numpad placement (when sync engine is idle)
- Autosave toggle (off by default, shows save timestamp when enabled)

### Multi-Axis Support (Experimental)
- TCode convention detection (10 standard axes)
- Companion file detection by filename suffix
- Axis-to-device feature mapping
- Searchable dropdowns for axis assignment with fuzzy matching

### Data
- Settings, playlists, and categories stored locally (no cloud, no account)
- Export/import backups as .funsync-backup zip files
- **Auto-update is disabled in this fork** — download new versions from the [Releases page](https://github.com/electrist9/funsync-playerEct9/releases/latest) (see Install above)
- All user data preserved across updates

---

## Install

1. Download the latest portable zip from the [Releases page](https://github.com/electrist9/funsync-playerEct9/releases/latest)
   - **Windows x64**: `FunSyncPlayerEct9-X.Y.Z-win-x64.zip` (portable — no installer)
2. Extract the zip anywhere and run `FunSyncPlayerEct9.exe`
   - First launch: SmartScreen may flag the unsigned build — "More info" → "Run"
3. The app launches automatically

Your library, settings and logs live in a `data/` folder next to the exe (portable mode). Auto-update is disabled in this fork — grab new zips from the Releases page.

---

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| Space / K | Play / Pause / Replay |
| Left / Right | Seek 5s |
| J / L | Seek 10s |
| Up / Down | Volume |
| M | Mute |
| F / F11 | Fullscreen |
| O | Open file |
| H | Device panel |
| S | Screenshot |
| I | Info overlay |
| Shift+I | Toggle frame interpolation |
| C | Toggle photo slideshow |
| A / B | Loop points |
| Escape | Clear loop / close panels |
| R | Cycle aspect ratio |
| E | Toggle script editor |
| D | Toggle device simulator |
| V / Shift+V | Cycle script variants |
| G / Shift+G | Skip to next/previous action |

### Script Editor (when canvas focused)

| Key / Mouse | Action |
|-------------|--------|
| 0-9 / Numpad 0-9 | Place action at current playhead (positions 0, 11, 22, ..., 100) |
| Alt+Click on empty canvas | Insert action at click position |
| Left / Right | Step one video frame |
| Ctrl+Left / Right | Fast frame step (default 6 — `editor.fastStepFrames`) |
| Shift+Left / Right | Move selected action(s) ±1 frame in time |
| Ctrl+Shift+Left / Right | Move selected action(s) ±N frames in time |
| Up / Down | Select previous / next action (with seek) |
| Ctrl+Up / Down | Select previous / next action across all loaded scripts |
| Shift+Up / Down | Nudge selected position ±5 (coarse) |
| Ctrl+Shift+Up / Down | Nudge selected position ±1 (fine) |
| Delete / Backspace | Delete selected actions |
| Ctrl+Z / Ctrl+Y | Undo / Redo |
| Ctrl+C / V / X | Copy / Paste / Cut |
| Ctrl+A | Select all |
| Ctrl+I | Invert positions |
| Ctrl+S | Save |
| W | Toggle audio waveform overlay |
| B | Add bookmark at current time |
| +/- | Zoom in / out |
| Escape | Clear selection / close editor |

When placing actions: press numpad without moving the playhead to refine the just-placed action's height; seek the playhead before pressing numpad to place a new action at the new time.

---

## Requirements

- Windows 10/11 (x64) or Linux (AppImage — Ubuntu 22+, Fedora 38+, SteamOS)
- [Intiface Central](https://intiface.com/central/) for Buttplug.io device support (optional)

---

## Building from Source

```bash
npm install
cd backend && python -m venv .venv && .venv/Scripts/pip install -r requirements.txt && cd ..
npm run build
```

Requires Node.js 18+, Python 3.11+, and ffmpeg/ffprobe binaries in the `ffmpeg/` directory (or `ffmpeg-linux/` for Linux).

---

## License

FunSync Player is free software, licensed under the **GNU General Public License v3.0 or later**. The full text is in [LICENSE](LICENSE).

You are free to use, study, share and modify it. If you distribute a modified version, it must also be released under the GPL with its source available, so improvements stay available to everyone.

```
Copyright (C) 2026 DaveMakesWaves

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <https://www.gnu.org/licenses/>.
```

### Packaging

Distribution packages are welcome. The GPL permits redistribution of both source and binaries, so no separate permission is needed to package FunSync for a distro repository.
