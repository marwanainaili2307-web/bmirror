#!/usr/bin/env bash
# Runs inside reactivecircus/android-emulator-runner with AVD booted.
set -u
cd "$GITHUB_WORKSPACE" || cd "$(dirname "$0")/.."

echo "== adb devices =="
adb devices
adb devices | grep -E '^emulator-5554[[:space:]]+device' || { echo "emulator-5554 not in device state"; exit 1; }

echo "== start bmirror =="
./bmirror --server-jar scrcpy-server-v5.2 --max-size 720 \
  --listen 127.0.0.1:8080 --record /tmp/emulator-demo.bmr > /tmp/bmirror.log 2>&1 &
BMIRROR_PID=$!
for i in $(seq 1 60); do
  if curl -fsS http://127.0.0.1:8080/health; then echo; break; fi
  sleep 1
done
curl -fsS http://127.0.0.1:8080/health || { cat /tmp/bmirror.log; exit 1; }
echo

echo "== playwright webcodecs e2e =="
node tests/e2e_playwright.mjs
E2E_RC=$?

echo "== stop bmirror (SIGINT, record flush) =="
kill -INT "$BMIRROR_PID" 2>/dev/null
for i in $(seq 1 15); do
  kill -0 "$BMIRROR_PID" 2>/dev/null || break
  sleep 1
done
kill -9 "$BMIRROR_PID" 2>/dev/null
cat /tmp/bmirror.log

echo "== artifacts =="
ls -l /tmp/emulator-demo.bmr bmirror-live.png /tmp/pw-video/*.webm 2>/dev/null
python3 - <<'PY'
import struct
data = open("/tmp/emulator-demo.bmr", "rb").read()
assert data[:4] == b"BMR1", data[:4]
w, h = struct.unpack(">II", data[4:12])
at, n, key = 12, 0, 0
out = open("/tmp/emulator-demo.h264", "wb")
while at + 13 <= len(data):
    pts, flags, ln = struct.unpack(">QBI", data[at:at+13])
    out.write(data[at+13:at+13+ln])
    at += 13 + ln; n += 1; key += 1 if flags & 2 else 0
out.close()
print(f"bmr {w}x{h} records={n} keyframes={key} bytes={len(data)} exact_eof={at==len(data)}")
assert n > 10 and key >= 1 and at == len(data)
PY
ffprobe -v error -show_entries stream=codec_name,width,height,nb_frames \
  -of default=noprint_wrappers=1 /tmp/emulator-demo.h264 || true
exit $E2E_RC
