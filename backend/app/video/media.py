"""FFmpeg helpers: read a video's metadata, make a browser-playable copy, cut a clip.

The original file is only ever opened for reading. Every output is a new file in a separate place.
"""

import hashlib
import json
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Any

from app.video.labels import PLAYABLE_CODECS, PLAYABLE_CONTAINERS

_CHUNK = 1024 * 1024


class MediaError(RuntimeError):
    """FFmpeg could not read or write a video."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _rate(text: str | None) -> float | None:
    try:
        value = float(Fraction(text)) if text and text != "0/0" else None
    except (ValueError, ZeroDivisionError):
        return None
    return value if value and value > 0 else None


def _float(text: Any) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def probe(path: Path) -> dict[str, Any]:
    """Duration, resolution, frame rate, codec... as ffprobe reads them. Missing values are None, never guessed."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=120, check=True,
        ).stdout
    except subprocess.CalledProcessError as exc:
        raise MediaError(f"FFmpeg cannot read this file as a video: {exc.stderr.strip()[:300]}") from exc
    data = json.loads(out or "{}")
    fmt = data.get("format", {})
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if not video:
        raise MediaError("The file contains no video stream.")
    tags = {k.lower(): v for k, v in {**fmt.get("tags", {}), **video.get("tags", {})}.items()}
    rotation = None
    for side in video.get("side_data_list", []) or []:
        if "rotation" in side:
            rotation = _float(side["rotation"])
    nb_frames = video.get("nb_frames")
    return {
        "container": fmt.get("format_name"),
        "container_name": fmt.get("format_long_name"),
        "duration_seconds": _float(video.get("duration")) or _float(fmt.get("duration")),
        "width": video.get("width"),
        "height": video.get("height"),
        "fps": _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate")),
        "nominal_fps": _rate(video.get("r_frame_rate")),
        "frame_count": int(nb_frames) if str(nb_frames or "").isdigit() else None,
        "codec": video.get("codec_name"),
        "pixel_format": video.get("pix_fmt"),
        "bit_rate": int(fmt["bit_rate"]) if str(fmt.get("bit_rate", "")).isdigit() else None,
        "start_time": _float(video.get("start_time")),
        "rotation": rotation,
        "has_audio": any(s.get("codec_type") == "audio" for s in data.get("streams", [])),
        # Written by the camera or by whatever exported the file. Not verified; may be the export time.
        "file_creation_time": tags.get("creation_time"),
    }


def browser_playable(info: dict[str, Any]) -> bool:
    return info.get("container") in PLAYABLE_CONTAINERS and info.get("codec") in PLAYABLE_CODECS


def _run(args: list[str], timeout: int) -> None:
    try:
        subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=True)
    except subprocess.CalledProcessError as exc:
        raise MediaError(exc.stderr.strip()[-400:]) from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaError("FFmpeg took too long and was stopped.") from exc


def _encode_args(info: dict[str, Any]) -> list[str]:
    audio = ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "128k"] if info.get("has_audio") else ["-an"]
    return [
        "-map", "0:v:0", *audio,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
    ]


def make_playable_copy(source: Path, target: Path, info: dict[str, Any]) -> None:
    """Re-encode to H.264 MP4 for the browser. Frame times stay the same, so offsets match the original."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".part.mp4")
    tmp.unlink(missing_ok=True)  # an unfinished copy left by an interrupted run (derived, never evidence)
    duration = info.get("duration_seconds") or 3600
    _run(["ffmpeg", "-nostdin", "-v", "error", "-n", "-i", str(source), *_encode_args(info), str(tmp)], timeout=int(duration * 4) + 300)
    tmp.rename(target)


def cut_clip(source: Path, target: Path, start: float, end: float, info: dict[str, Any]) -> None:
    """A new MP4 of [start, end] seconds, re-encoded so it starts exactly at `start`."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".part.mp4")
    tmp.unlink(missing_ok=True)  # an unfinished copy left by an interrupted run (derived, never evidence)
    _run(
        ["ffmpeg", "-nostdin", "-v", "error", "-n", "-ss", f"{start:.3f}", "-i", str(source), "-t", f"{end - start:.3f}",
         *_encode_args(info), str(tmp)],
        timeout=int((end - start) * 10) + 300,
    )
    tmp.rename(target)
