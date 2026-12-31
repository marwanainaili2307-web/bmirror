# bmirror

Cross-platform Android mirror in your browser: a single Blood binary
speaking ADB + the scrcpy v5.2 server protocol, serving an embedded
WebCodecs UI. No FFmpeg, SDL, libusb, or OpenSSL; zero package deps.

Phase 2: real Android KVM emulator E2E + Chrome WebCodecs verification in GitHub Actions (`.github/workflows/e2e-android.yml`).

## Run

Download `scrcpy-server-v5.2` from Genymobile/scrcpy releases
(SHA-256 `24c077cb675b72adfa759e9d46a561585201a999fba172e196de85c71aae7e56`,
verified before every push), start an ADB server with a device attached,
then:

```sh
blood build --release --opt 3 -o bmirror
./bmirror --listen 0.0.0.0:8080
# open http://localhost:8080/
```

No device? Replay the bundled sample stream end-to-end:

```sh
./bmirror --demo-replay assets/demo.bmr
```

Options: `--adb-host`, `--adb-port`, `--serial`, `--server-jar`,
`--server-sha256`, `--max-size`, `--video-bit-rate`, `--record FILE`
(record the stream to `.bmr`, committed cleanly on SIGINT/SIGTERM).
See `--help`.

## How it works

- Pure-Blood ADB smart-socket client: `host:devices`,
  `host:transport:<serial>`, `sync:` SEND push of the server jar to
  `/data/local/tmp/bmirror-server.jar`, `shell:` launch of
  `com.genymobile.scrcpy.Server 5.2`, then `localabstract:scrcpy_<scid>`
  video + control sockets (`tunnel_forward=true`, `audio=false`,
  `video_codec=h264`, `send_frame_meta=true`).
- Pure-Blood HTTP + RFC 6455 WebSocket server. `GET /` is an embedded
  dark-mode page: WebCodecs `VideoDecoder` (codec string parsed from SPS,
  Annex-B chunks) onto `<canvas>`, FPS / decode-ms / bitrate HUD,
  pointer + keyboard input, Back/Home/Recents, clipboard sync.
- WS video frames: `[0x01][pts_us u64be][flags u8][annexb]`; meta
  `[0x03][w u32be][h u32be][name]`; clipboard `[0x02][utf8]`.
  Browser control frames map to exact scrcpy v5.2 control packets
  (touch/keycode/text/back/clipboard/reset-video).
- Latest-wins frame queue: stale frames are drained, never buffered
  into latency. One viewer at a time in Phase 1.

## Verify

```sh
blood check && blood test && blood lint
python3 tests/mock_adb_ws.py   # mock ADB + scrcpy loopback, 24 checks
```

The mock harness asserts the ADB handshake, sync push bytes, shell
launch args, WS meta/config/keyframe integrity, byte-for-byte v5.2
control packets, and device-clipboard forwarding.

`assets/demo.bmr` is a 320×240@30 H.264 sample (SPS `avc1.42C01E`);
regenerate with `tools/make_sample.py` from an Annex-B stream.

## Next

Real-device latency measurement, audio, multi-viewer broadcast,
GitHub Pages demo replay from a CI-captured `.bmr`.
