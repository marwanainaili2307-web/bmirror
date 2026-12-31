#!/usr/bin/env python3
"""Mock ADB + scrcpy v5.2 loopback harness for bmirror.

Spawns the real bmirror binary against a fake ADB server speaking:
host:devices, host:transport, sync SEND/DATA/DONE, shell launch,
localabstract video+control sockets with dummy byte, 64B device meta,
'h264' codec id, session meta, config/keyframe/P packets (from demo.bmr).
Then acts as a WebSocket browser: asserts meta/config/keyframe frames,
sends touch/key/text/button/clipboard control frames, and asserts the
exact scrcpy v5.2 control bytes arriving on the mock control socket.
Also asserts device clipboard messages are forwarded to the browser.
"""
import base64
import hashlib
import os
import socket
import struct
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bmirror")
DEMO = os.path.join(ROOT, "assets", "demo.bmr")
FAKE_JAR = b"PK\x03\x04 fake scrcpy server jar for mock harness\n" * 64

checks = []
def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    print(f"{'PASS' if cond else 'FAIL'} {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(name)

def read_exact(conn, n):
    buf = b""
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError(f"eof after {len(buf)}/{n}")
        buf += chunk
    return buf

def read_adb_request(conn):
    header = read_exact(conn, 4)
    n = int(header, 16)
    return read_exact(conn, n).decode()

def load_demo_records():
    data = open(DEMO, "rb").read()
    assert data[:4] == b"BMR1"
    w, h = struct.unpack(">II", data[4:12])
    records, at = [], 12
    while at + 13 <= len(data):
        pts, flags, n = struct.unpack(">QBI", data[at:at + 13])
        records.append((pts, flags, data[at + 13:at + 13 + n]))
        at += 13 + n
    return w, h, records

class MockAdb:
    def __init__(self):
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(16)
        self.port = self.listener.getsockname()[1]
        self.shell_command = None
        self.scid = None
        self.pushed = None
        self.control = None
        self.control_bytes = bytearray()
        self.errors = []
        self.feed_lock = threading.Lock()
        self.thread = threading.Thread(target=self.serve, daemon=True)

    def start(self):
        self.thread.start()

    def serve(self):
        try:
            while True:
                conn, _ = self.listener.accept()
                threading.Thread(target=self.handle, args=(conn,), daemon=True).start()
        except OSError:
            pass

    def handle(self, conn):
        try:
            req = read_adb_request(conn)
            if req == "host:devices":
                payload = b"emulator-5554\tdevice\n"
                conn.sendall(b"OKAY" + b"%04x" % len(payload) + payload)
                conn.close()
                return
            assert req == "host:transport:emulator-5554", req
            conn.sendall(b"OKAY")
            req = read_adb_request(conn)
            if req == "sync:":
                conn.sendall(b"OKAY")
                self.handle_sync(conn)
                conn.close()
            elif req.startswith("shell:"):
                self.shell_command = req[6:]
                for part in self.shell_command.split():
                    if part.startswith("scid="):
                        self.scid = part[5:]
                conn.sendall(b"OKAY")
                # keep shell socket open like a running server
                while conn.recv(4096):
                    pass
            elif req.startswith("localabstract:scrcpy_"):
                assert req == f"localabstract:scrcpy_{self.scid}", (req, self.scid)
                conn.sendall(b"OKAY")
                if self.control is None and not hasattr(self, "video_done"):
                    self.video_done = True
                    self.feed_video(conn)
                else:
                    self.control = conn
                    while True:
                        chunk = conn.recv(65536)
                        if not chunk:
                            break
                        self.control_bytes += chunk
                        if b"\x11" in chunk and not getattr(self, "reset_done", False):
                            self.reset_done = True
                            threading.Thread(target=self.feed_packets,
                                             args=(self.video_conn, 1_000_000), daemon=True).start()
            else:
                raise AssertionError(f"unexpected adb request {req!r}")
        except Exception as e:  # noqa: BLE001
            self.errors.append(repr(e))

    def handle_sync(self, conn):
        ident = read_exact(conn, 4)
        assert ident == b"SEND", ident
        n = struct.unpack("<I", read_exact(conn, 4))[0]
        spec = read_exact(conn, n).decode()
        assert spec == "/data/local/tmp/bmirror-server.jar,33188", spec
        data = bytearray()
        while True:
            ident = read_exact(conn, 4)
            n = struct.unpack("<I", read_exact(conn, 4))[0]
            if ident == b"DATA":
                data += read_exact(conn, n)
            elif ident == b"DONE":
                break
            else:
                raise AssertionError(ident)
        self.pushed = bytes(data)
        conn.sendall(b"OKAY")
        assert read_exact(conn, 4) == b"QUIT"

    def feed_video(self, conn):
        w, h, records = load_demo_records()
        conn.sendall(b"\x00")  # dummy byte
        name = b"Mock Pixel".ljust(64, b"\x00")
        conn.sendall(name)
        conn.sendall(b"h264")
        conn.sendall(struct.pack(">III", 0x80000000, w, h))  # session meta
        self.video_conn = conn
        self.feed_packets(conn)
        while conn.recv(4096):
            pass

    def feed_packets(self, conn, pts_offset=0):
        with self.feed_lock:
            self._feed_packets_locked(conn, pts_offset)

    def _feed_packets_locked(self, conn, pts_offset=0):
        w, h, records = load_demo_records()
        sent = 0
        for pts, flags, payload in records:
            if flags & 1:
                header = struct.pack(">QI", 1 << 62, len(payload))
            else:
                v = (pts + pts_offset) | ((1 << 61) if flags & 2 else 0)
                header = struct.pack(">QI", v, len(payload))
            conn.sendall(header + payload)
            sent += 1
            if sent >= 12:  # config + keyframe + 10 P frames is plenty
                break
            time.sleep(0.01)

def ws_connect(port):
    sock = socket.create_connection(("127.0.0.1", port), timeout=5)
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall((
        "GET /ws HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\n"
        "Connection: Upgrade\r\nSec-WebSocket-Key: " + key + "\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n").encode())
    head = b""
    while b"\r\n\r\n" not in head:
        head += sock.recv(4096)
    assert b"101" in head.split(b"\r\n")[0], head
    accept = base64.b64encode(hashlib.sha1(
        (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
    assert accept.encode() in head, head
    rest = head.split(b"\r\n\r\n", 1)[1]
    return sock, rest

def ws_read_frame(sock, buf):
    while len(buf) < 2:
        buf += sock.recv(65536)
    opcode = buf[0] & 0x0f
    n = buf[1] & 0x7f
    at = 2
    if n == 126:
        while len(buf) < at + 2:
            buf += sock.recv(65536)
        n = struct.unpack(">H", buf[at:at + 2])[0]; at += 2
    elif n == 127:
        while len(buf) < at + 8:
            buf += sock.recv(65536)
        n = struct.unpack(">Q", buf[at:at + 8])[0]; at += 8
    while len(buf) < at + n:
        chunk = sock.recv(65536)
        if not chunk:
            raise ConnectionError("ws eof")
        buf += chunk
    return opcode, buf[at:at + n], buf[at + n:]

def ws_send_binary(sock, payload):
    mask = b"\x01\x02\x03\x04"
    n = len(payload)
    if n < 126:
        head = bytes([0x82, 0x80 | n])
    elif n <= 0xffff:
        head = bytes([0x82, 0x80 | 126]) + struct.pack(">H", n)
    else:
        head = bytes([0x82, 0x80 | 127]) + struct.pack(">Q", n)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    sock.sendall(head + mask + masked)

def http_get(port, path):
    sock = socket.create_connection(("127.0.0.1", port), timeout=5)
    sock.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n".encode())
    data = b""
    while True:
        chunk = sock.recv(65536)
        if not chunk:
            break
        data += chunk
    sock.close()
    return data

def wait_for(pred, timeout=5.0, what="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.02)
    raise TimeoutError(what)

def main():
    jar_path = "/tmp/bmirror-fake-server.jar"
    open(jar_path, "wb").write(FAKE_JAR)
    jar_sha = hashlib.sha256(FAKE_JAR).hexdigest()
    mock = MockAdb()
    mock.start()
    listen_port = 18080
    proc = subprocess.Popen(
        [BIN, "--listen", f"127.0.0.1:{listen_port}",
         "--adb-host", "127.0.0.1", "--adb-port", str(mock.port),
         "--server-jar", jar_path, "--server-sha256", jar_sha],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        wait_for(lambda: mock.pushed is not None, what="sync push")
        check("adb sync SEND pushed exact jar bytes", mock.pushed == FAKE_JAR,
              f"{len(mock.pushed)} bytes")
        wait_for(lambda: mock.shell_command is not None, what="shell launch")
        cmd = mock.shell_command
        print("shell:", cmd)
        for token in ["CLASSPATH=/data/local/tmp/bmirror-server.jar", "app_process /",
                      "com.genymobile.scrcpy.Server 5.2", "video_codec=h264",
                      "audio=false", "control=true", "tunnel_forward=true",
                      "send_frame_meta=true", "send_device_meta=true",
                      "send_dummy_byte=true", "send_stream_meta=true"]:
            check(f"shell arg {token}", token in cmd)
        check("scid parsed", mock.scid is not None and len(mock.scid) == 8, str(mock.scid))

        # HTTP surface (retry until listener up)
        page = None
        for _ in range(100):
            try:
                page = http_get(listen_port, "/")
                break
            except OSError:
                time.sleep(0.05)
        check("GET / 200", page is not None and page.startswith(b"HTTP/1.1 200"))
        check("GET / embeds WebCodecs UI", b"VideoDecoder" in page and b"avc1." in page)
        health = http_get(listen_port, "/health")
        check("GET /health", b'"ok":true' in health, health.split(b"\r\n\r\n")[1][:80].decode())

        sock, buf = ws_connect(listen_port)
        check("ws upgrade accept key", True)
        frames = []
        deadline = time.time() + 5
        while time.time() < deadline and len(frames) < 6:
            opcode, payload, buf = ws_read_frame(sock, buf)
            assert opcode == 2, opcode
            frames.append(payload)
        meta = [f for f in frames if f[0] == 3]
        video = [f for f in frames if f[0] == 1]
        check("ws meta frame", bool(meta) and struct.unpack(">II", meta[0][1:9]) == (320, 240)
              and b"Mock Pixel" in meta[0])
        config = [f for f in video if f[9] & 1]
        key = [f for f in video if f[9] & 2]
        check("ws config frame SPS/PPS", bool(config) and b"\x67\x42\xc0\x1e" in config[0][10:],
              f"pts={struct.unpack('>Q', config[0][1:9])[0] if config else '-'}")
        check("ws keyframe intact", bool(key) and b"\x00\x00\x01\x65" in key[0][10:],
              f"pts={struct.unpack('>Q', key[0][1:9])[0] if key else '-'} len={len(key[0]) if key else 0}")
        pts_list = [struct.unpack(">Q", f[1:9])[0] for f in video if not (f[9] & 1)]
        check("ws pts monotonic", pts_list == sorted(pts_list), str(pts_list[:5]))

        # Browser control -> exact scrcpy bytes
        wait_for(lambda: mock.control is not None, what="control socket")
        touch = bytes([1, 0]) + struct.pack(">IIII", 100, 200, 320, 240)
        ws_send_binary(sock, touch)
        ws_send_binary(sock, bytes([2, 0]) + struct.pack(">II", 66, 0))       # Enter down
        ws_send_binary(sock, bytes([3]) + "héllo".encode())                    # text
        ws_send_binary(sock, bytes([4, 1]))                                    # Back
        ws_send_binary(sock, bytes([4, 2]))                                    # Home
        ws_send_binary(sock, bytes([5]) + b"clip-text")                        # set clipboard
        ws_send_binary(sock, bytes([6]))                                       # get clipboard
        expected = b"\x11" + b"".join([
            bytes.fromhex("0200ffffffffffffffff00000064000000c8014000f0ffff0000000100000001"),
            bytes.fromhex("0000000000420000000000000000"),
            bytes([1]) + struct.pack(">I", len("héllo".encode())) + "héllo".encode(),
            bytes.fromhex("04000401"),
            bytes.fromhex("0000000000030000000000000000" "0001000000030000000000000000"),
            bytes([9]) + struct.pack(">Q", 1) + b"\x01" + struct.pack(">I", 9) + b"clip-text",
            bytes.fromhex("0800"),
        ])
        wait_for(lambda: len(mock.control_bytes) >= len(expected), what="control bytes")
        got = bytes(mock.control_bytes[:len(expected)])
        check("control bytes exact v5.2", got == expected,
              f"\n  got      {got.hex()}\n  expected {expected.hex()}")

        # Device clipboard -> browser
        text = b"from-device"
        mock.control.sendall(bytes([0]) + struct.pack(">I", len(text)) + text)
        deadline = time.time() + 5
        clip = None
        while time.time() < deadline:
            opcode, payload, buf = ws_read_frame(sock, buf)
            if payload and payload[0] == 2:
                clip = payload[1:]
                break
        check("device clipboard forwarded", clip == text, repr(clip))
        sock.close()
        check("mock adb errors empty", not mock.errors, "; ".join(mock.errors))
        print(f"ALL {len(checks)} CHECKS PASS")
    finally:
        proc.terminate()
        try:
            out, _ = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, _ = proc.communicate()
        print("--- bmirror output ---")
        print(out)

if __name__ == "__main__":
    main()
