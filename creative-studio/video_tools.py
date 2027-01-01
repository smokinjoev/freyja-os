#!/usr/bin/env python3
"""Small PyAV utilities used by Freyja Creative Studio long-video jobs."""

from __future__ import annotations

import sys
from fractions import Fraction
from pathlib import Path

import av


def last_frame(source: Path, target: Path) -> None:
    final = None
    with av.open(str(source)) as container:
        for frame in container.decode(video=0):
            final = frame
    if final is None:
        raise RuntimeError(f"No video frames in {source}")
    target.parent.mkdir(parents=True, exist_ok=True)
    final.to_image().save(target, "PNG")


def concat(target: Path, sources: list[Path]) -> None:
    if not sources:
        raise ValueError("No video segments supplied")
    with av.open(str(sources[0])) as first:
        source_stream = first.streams.video[0]
        width, height = source_stream.codec_context.width, source_stream.codec_context.height
        rate = source_stream.average_rate or 16
    target.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(target), "w", options={"movflags": "+faststart"}) as output:
        stream = output.add_stream("libx264", rate=rate)
        stream.codec_context.width = width
        stream.codec_context.height = height
        stream.codec_context.pix_fmt = "yuv420p"
        stream.codec_context.options = {"crf": "18", "preset": "medium"}
        time_base = Fraction(rate.denominator, rate.numerator)
        stream.codec_context.time_base = time_base
        frame_number = 0
        for source in sources:
            with av.open(str(source)) as container:
                for frame in container.decode(video=0):
                    frame.pts = frame_number
                    frame.time_base = time_base
                    frame_number += 1
                    for packet in stream.encode(frame):
                        output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "last-frame" and len(sys.argv) == 4:
        last_frame(Path(sys.argv[2]), Path(sys.argv[3]))
    elif command == "concat" and len(sys.argv) >= 5:
        concat(Path(sys.argv[2]), [Path(value) for value in sys.argv[3:]])
    else:
        raise SystemExit("Usage: video_tools.py last-frame INPUT OUTPUT | concat OUTPUT INPUT...")
