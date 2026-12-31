#!/usr/bin/env python3
"""Convert an Annex-B H.264 elementary stream to bmirror .bmr replay format.

.bmr: magic "BMR1", u32be width, u32be height, then records:
      u64be pts_us, u8 flags (bit0=config, bit1=keyframe), u32be len, payload.
Config records carry SPS+PPS; frame records carry one slice NAL (Annex-B).
Generate the source stream with:
  ffmpeg -f lavfi -i testsrc2=size=320x240:rate=30:duration=2 \
    -c:v libx264 -profile:v baseline -level 3.0 -pix_fmt yuv420p -g 30 -bf 0 \
    -x264-params sliced-threads=0:scenecut=0 -f h264 sample.h264
"""
import struct
import sys

def split_nals(data: bytes):
    starts = []
    i = 0
    while i < len(data) - 3:
        if data[i:i + 4] == b"\x00\x00\x00\x01":
            starts.append((i, 4)); i += 4
        elif data[i:i + 3] == b"\x00\x00\x01":
            starts.append((i, 3)); i += 3
        else:
            i += 1
    nals = []
    for idx, (pos, ln) in enumerate(starts):
        end = starts[idx + 1][0] if idx + 1 < len(starts) else len(data)
        nals.append((data[pos + ln] & 31, data[pos:end]))
    return nals

def main(src, dst, width=320, height=240, fps=30):
    nals = split_nals(open(src, "rb").read())
    out = bytearray(b"BMR1" + struct.pack(">II", width, height))
    config = bytearray()
    frame_idx = 0
    records = 0
    for nal_type, nal in nals:
        if nal_type in (7, 8):  # SPS, PPS
            config += nal
        elif nal_type in (1, 5):  # slice, IDR slice
            if config:
                out += struct.pack(">QBI", frame_idx * 1_000_000 // fps, 1, len(config)) + config
                records += 1
                config = bytearray()
            flags = 2 if nal_type == 5 else 0
            out += struct.pack(">QBI", frame_idx * 1_000_000 // fps, flags, len(nal)) + nal
            records += 1
            frame_idx += 1
        # drop SEI/AUD/etc.
    open(dst, "wb").write(out)
    print(f"wrote {dst}: {len(out)} bytes, {records} records, {frame_idx} frames")

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
