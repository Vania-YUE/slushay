"""Generate a valid Windows multi-size .ico from PNG icons with zero third-party deps.

Uses PNG-in-ICO encoding (supported natively since Windows Vista / Windows 7/10/11).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import struct


def png_dimensions(data: bytes) -> tuple[int, int]:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Input file is not a valid PNG")
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def build_ico(png_paths: list[Path], out_path: Path) -> None:
    images: list[tuple[int, int, bytes]] = []
    for p in png_paths:
        raw = p.read_bytes()
        w, h = png_dimensions(raw)
        images.append((w, h, raw))

    # ICONDIR: reserved(2), type=1(2), count(2)
    header = struct.pack("<HHH", 0, 1, len(images))
    entries = bytearray()
    offset = 6 + 16 * len(images)

    for w, h, raw in images:
        # Per ICO spec: 0 means 256px (or larger PNG frame)
        bw = 0 if w >= 256 else w
        bh = 0 if h >= 256 else h
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                bw,
                bh,
                0,  # color count
                0,  # reserved
                1,  # color planes
                32,  # bits per pixel
                len(raw),
                offset,
            )
        )
        offset += len(raw)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(header + bytes(entries) + b"".join(raw for _, _, raw in images))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("pngs", nargs="+", type=Path)
    args = parser.parse_args()
    build_ico(args.pngs, args.out)
    print(f"Generated ICO: {args.out} ({args.out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
