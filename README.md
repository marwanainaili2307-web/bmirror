# bmirror

**Android screen mirror & control in any browser — pure [Blood](https://blood-lang.org) server (~696 KiB binary, ~3 MiB RAM, 0 deps, 0 unsafe, 0 KB client install).**

▶ **Live WebCodecs demo:** https://marwanainaili2307-web.github.io/bmirror/
(real Android 14 CI capture, decoded locally in your browser — 0 server upload)

![bmirror live in Chrome, mirroring Android 14](docs/assets/bmirror-live.png)

## Measured

| Metric | Value |
|---|---|
| Release binary (CI, `--release --opt 3`) | **712,976 B** |
| Idle RSS (demo-replay mode) | **2,988 KB** |
| Package dependencies | **0** (no FFmpeg / SDL / libusb / OpenSSL) |
| `unsafe` / FFI | **0** |
| Client install | **0 KB** — embedded HTML/JS, browser `VideoDecoder` |
| E2E | ✅ Android 14 KVM emulator + `scrcpy-server-v5.2` + Chrome WebCodecs, [green Actions run 53060249737](https://github.com/marwanainaili2307-web/bmirror/actions/runs/53060249737) |

E2E proof from that run: `codec=avc1.42C029`, `configSupported=true`,
decoded frames 1 → 97, canvas hash changed after swipe/Home/Settings
input through the browser controls, `consoleErrors=0`, and a clean
125-frame `.bmr` recording (320×640, ffprobe-valid H.264) committed on
SIGINT. That exact recording is the [live demo](https://marwanainaili2307-web.github.io/bmirror/).

## Quick Start

You need an ADB server with a device/emulator attached, and the pinned
scrcpy server jar (verified by SHA-256 before every push):

```sh
curl -fsSL -o scrcpy-server-v5.2 \
  https://github.com/Genymobile/scrcpy/releases/download/v5.2/scrcpy-server-v5.2
echo "24c077cb675b72adfa759e9d46a561585201a999fba172e196de85c71aae7e56  scrcpy-server-v5.2" | sha256sum -c -

blood build --release --opt 3 -o bmirror
./bmirror --listen 0.0.0.0:8080
# open http://localhost:8080/  — touch, keyboard, Back/Home/Recents, clipboard
```

No device handy? Replay the bundled sample, or record a real session
for later replay (clean stop on SIGINT/SIGTERM):

```sh
./bmirror --demo-replay assets/demo.bmr
./bmirror --record session.bmr --max-size 720
./bmirror --demo-replay session.bmr
```

Options: `--adb-host`, `--adb-port`, `--serial`, `--server-jar`,
`--server-sha256`, `--max-size`, `--video-bit-rate`, `--record`.
See `--help`.

## How it works

- **Pure-Blood ADB smart-socket client**: `host:devices`,
  `host:transport:<serial>`, `sync:` SEND push of the server jar to
  `/data/local/tmp/bmirror-server.jar`, `shell:` launch of
  `com.genymobile.scrcpy.Server 5.2`, then `localabstract:scrcpy_<scid>`
  video + control sockets (`tunnel_forward=true`, `audio=false`,
  `video_codec=h264`, `send_frame_meta=true`, 5 s abstract-connect retry).
- **Pure-Blood HTTP + RFC 6455 WebSocket server.** `GET /` is an
  embedded dark-mode page: WebCodecs `VideoDecoder` with an avcC
  description built from SPS/PPS and Annex-B → AVCC conversion, onto
  `<canvas>`, with FPS / decode-ms / bitrate HUD, pointer + keyboard
  input, Back/Home/Recents, and two-way clipboard.
- Browser control frames map to **exact scrcpy v5.2 control packets**
  (touch / keycode / text / back / clipboard / reset-video),
  byte-for-byte asserted in the mock harness.
- Latest-wins frame queue: stale frames are drained, never buffered
  into latency. `--record` writes the `.bmr` replay format through an
  atomic file, committed cleanly on SIGINT/SIGTERM.

## Verify

```sh
blood check && blood test && blood lint
python3 tests/mock_adb_ws.py    # mock ADB + scrcpy loopback, 24 checks
node tests/verify_demo.mjs      # docs demo parser + AVCC check
```

CI (`.github/workflows/e2e-android.yml`) builds the binary, boots a
real Android 14 KVM emulator, mirrors it into headless Chrome via
Playwright, asserts decoded frames + canvas pixel change after real
input, and uploads the `.bmr` recording, screenshot, and video.

## Current Limits

- **1 WebSocket viewer at a time.**
- Video + input + clipboard — **no audio yet**.
- IPv4 listen address only.
- **Emulator-verified** (Android 14, API 34); physical-device OEM
  touch-security toggles (e.g. Xiaomi "USB debugging (Security
  settings)") are unverified.
- The 734 KB `scrcpy-server-v5.2` jar is not bundled; supply it beside
  the binary or via `--server-jar` (SHA-256 pinned).
