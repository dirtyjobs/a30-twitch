#!/usr/bin/env python3
"""Generate device/TwitchA30/icon.png — a 70x70 Twitch icon, stdlib only."""
import os
import struct
import zlib

W = H = 70
BG = (0x64, 0x41, 0xA5)  # Twitch purple
WHITE = (255, 255, 255)


def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(
        ">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def build():
    px = [[BG for _ in range(W)] for _ in range(H)]

    # White chat-bubble box, x=14..55, y=12..47
    for y in range(12, 48):
        for x in range(14, 56):
            px[y][x] = WHITE
    # Tail at bottom-left
    for i in range(6):
        for y in range(48, 54):
            for x in range(14 + (5 - i), 14 + (5 - i) + (i + 1)):
                if x < W and y < H:
                    px[y][x] = WHITE

    # Two purple vertical bars, 4 px wide, y=20..40
    for y in range(20, 40):
        for x in range(26, 30):
            px[y][x] = BG
        for x in range(41, 45):
            px[y][x] = BG

    raw = b"".join(b"\x00" + b"".join(bytes(p) for p in row) for row in px)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "device", "TwitchA30", "icon.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "wb") as f:
        f.write(build())
    print("wrote", out)