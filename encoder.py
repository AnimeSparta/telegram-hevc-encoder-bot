"""Run ffmpeg to convert one video to HEVC (x265)."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path


class EncodeError(RuntimeError):
    """ffmpeg could not make the output file."""


async def encode_video(
    src: Path,
    dst: Path,
    *,
    crf: int = 28,
    preset: str = "medium",
    timeout: int = 1800,
) -> Path:
    """Encode ``src`` to HEVC MP4 at ``dst`` and return ``dst``."""
    if shutil.which("ffmpeg") is None:
        raise EncodeError("ffmpeg is not installed on this machine")

    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(src),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-c:v",
        "libx265",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-tag:v",
        "hvc1",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(dst),
    ]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise EncodeError(f"encoding took longer than {timeout} seconds") from None

    if proc.returncode != 0:
        lines = (stderr or b"").decode("utf-8", "replace").strip().splitlines()
        detail = " ".join(lines[-5:]) or f"exit code {proc.returncode}"
        raise EncodeError(f"ffmpeg failed: {detail}")

    if not dst.exists() or dst.stat().st_size == 0:
        raise EncodeError("ffmpeg gave no output file")

    return dst
