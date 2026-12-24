"""Putting the shots of a multi-shot reel together (ADR-0038, ADR-0013).

Each shot is a clip Higgsfield made from a finished frame of the post. Joining them is plain ffmpeg
and costs nothing: every shot is brought to the reel's size and frame rate, then cut or cross-faded
in order. The reel is silent. Alongside the video come the shot-level checks ADR-0038 asks for: the
shots add up to a length that fits the slot, and no cut is a violent jump. Both are advice; a person
looks at the reel at the gate.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from athena.config import find_upwards
from athena.schemas.production import SIZES, QACheck, Transition


class ReelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    transition: Transition = "fade"
    transition_seconds: float = 0.4
    fps: int = 30
    long_edge: int = 1280
    max_shots: int = 10
    max_total_seconds: int = 60
    cut_jump_threshold: float = 0.45
    suggest_min_frames: int = 2
    end_card_seconds: float = 2.5


@lru_cache
def reel_config() -> ReelConfig:
    path = Path(os.environ.get("ATHENA_REEL_CONFIG") or find_upwards("config/reel_assembly.yaml"))
    return ReelConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


def reel_suggested(
    frame_count: int,
    placements: Iterable[str],
    video_placements: Collection[str],
    video_channels: Collection[str] = (),
    *,
    min_frames: int | None = None,
) -> bool:
    """Whether a campaign post is suited to a reel (ADR-0038): enough frames, and a video placement.

    Purely advice for the person at the gates; nothing starts from it (ADR-0042, ADR-0043). The frame
    threshold lives in ``config/reel_assembly.yaml``; the video placements and channels in
    ``config/scheduling.yaml`` and ``config/planning.yaml``.
    """
    needed = reel_config().suggest_min_frames if min_frames is None else min_frames
    if frame_count < max(needed, 1):
        return False
    return any(p in video_placements or p in video_channels for p in placements)


class ReelError(Exception):
    """A reel could not be put together; the message says what to do."""


def target_size(ratio: str) -> tuple[int, int]:
    """The reel's pixel size for a ratio: the long edge from the config, both sides even."""
    w, h = SIZES[ratio]
    scale = reel_config().long_edge / max(w, h)
    return (round(w * scale) // 2 * 2, round(h * scale) // 2 * 2)


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _run(args: list[str], *, timeout: int = 300) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(args, capture_output=True, timeout=timeout, check=False)  # noqa: S603
    except subprocess.TimeoutExpired:
        raise ReelError(
            "Putting the reel together took too long. Try again with fewer or shorter shots."
        ) from None


def probe_seconds(path: Path) -> float:
    done = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        timeout=60,
    )
    try:
        return float(done.stdout.decode().strip())
    except ValueError:
        raise ReelError("One of the shots is not a playable video. Make that shot again.") from None


def _grey(path: Path, *, last: bool) -> bytes:
    """A 16 by 16 greyscale thumbnail of a clip's first or last frame."""
    seek = ["-sseof", "-0.1"] if last else []
    done = _run(
        ["ffmpeg", "-v", "error", *seek, "-i", str(path), "-vf", "scale=16:16,format=gray"]
        + ["-frames:v", "1", "-f", "rawvideo", "-"],
        timeout=60,
    )
    return done.stdout


def cut_jump(before: bytes, after: bytes) -> float:
    """How much brighter or darker the picture gets across a cut, 0 (the same) to 1."""
    if not before or len(before) != len(after):
        return 0.0
    return abs(sum(before) - sum(after)) / (len(before) * 255)


def overlap(transition: Transition) -> float:
    return reel_config().transition_seconds if transition == "fade" else 0.0


def reel_seconds(durations: list[float], transition: Transition) -> float:
    """The finished length: the shots end to end, less the overlap of each fade."""
    return max(0.0, sum(durations) - overlap(transition) * (len(durations) - 1))


def checks_for(durations: list[float], jumps: list[float], transition: Transition) -> list[QACheck]:
    """Shot-to-shot checks (ADR-0038): the length fits the slot, and no cut is a violent jump."""
    cfg = reel_config()
    total = reel_seconds(durations, transition)
    out = [
        QACheck(
            name="reel_length",
            passed=total <= cfg.max_total_seconds,
            advisory=True,
            detail=f"The reel is {total:.1f} seconds"
            + (
                "."
                if total <= cfg.max_total_seconds
                else f", longer than the {cfg.max_total_seconds}-second slot. Use fewer or shorter shots."
            ),
            score=round(total, 2),
        )
    ]
    harsh = [i for i, j in enumerate(jumps) if j > cfg.cut_jump_threshold]
    out.append(
        QACheck(
            name="cut_jumps",
            passed=not harsh,
            advisory=True,
            detail="No harsh cuts between shots."
            if not harsh
            else f"A harsh jump in brightness between shot {harsh[0] + 1} and shot {harsh[0] + 2}: "
            f"consider making shot {harsh[0] + 2} again, or reordering.",
            score=round(max(jumps, default=0.0), 3),
        )
    )
    return out


@dataclass
class Assembled:
    data: bytes
    seconds: float
    checks: list[QACheck]


def filter_graph(durations: list[float], transition: Transition, size: tuple[int, int]) -> str:
    """The ffmpeg filter graph joining the shots, as text. Pure, so its shape is tested."""
    cfg = reel_config()
    w, h = size
    parts = [
        f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={cfg.fps},format=yuv420p[v{i}]"
        for i in range(len(durations))
    ]
    if transition == "cut" or len(durations) == 1:
        joined = "".join(f"[v{i}]" for i in range(len(durations)))
        parts.append(f"{joined}concat=n={len(durations)}:v=1:a=0[out]")
        return ";".join(parts)
    d = cfg.transition_seconds
    previous, elapsed = "v0", durations[0]
    for i in range(1, len(durations)):
        label = "out" if i == len(durations) - 1 else f"x{i}"
        parts.append(
            f"[{previous}][v{i}]xfade=transition=fade:duration={d}:offset={elapsed - d:.3f}[{label}]"
        )
        previous, elapsed = label, elapsed + durations[i] - d
    return ";".join(parts)


def still_clip(picture: Path, out: Path, *, ratio: str, seconds: float) -> None:
    """A finished frame held still for a few seconds, at the reel's size and frame rate (the end card)."""
    cfg = reel_config()
    w, h = target_size(ratio)
    done = _run(
        [
            "ffmpeg", "-v", "error", "-y", "-loop", "1", "-t", f"{seconds:.2f}", "-i", str(picture),
            "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,"
            f"setsar=1,fps={cfg.fps},format=yuv420p",
            "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(out),
        ]
    )  # fmt: skip
    if done.returncode != 0 or not out.exists():
        raise ReelError(
            "The end card could not be made: "
            + (done.stderr.decode(errors="replace").strip().splitlines() or ["ffmpeg stopped"])[-1][:200]
        )


def assemble(
    clips: list[bytes], *, ratio: str, transition: Transition, end_card: bytes | None = None
) -> Assembled:
    """Join the shots, in order, into one silent MP4; with ``end_card`` (a finished frame's picture),
    end on it held still for ``end_card_seconds``."""
    if len(clips) < 2:
        raise ReelError("A reel needs at least two shots.")
    if not ffmpeg_available():
        raise ReelError("Putting reels together needs ffmpeg on the server, and it is not installed.")
    cfg = reel_config()
    with tempfile.TemporaryDirectory(prefix="athena-reel-") as tmp:
        root = Path(tmp)
        paths: list[Path] = []
        for i, data in enumerate(clips):
            path = root / f"shot{i}.mp4"
            path.write_bytes(data)
            paths.append(path)
        if end_card is not None:
            picture = root / "end-card.img"
            picture.write_bytes(end_card)
            still_clip(picture, root / "end-card.mp4", ratio=ratio, seconds=cfg.end_card_seconds)
            paths.append(root / "end-card.mp4")
        durations = [probe_seconds(p) for p in paths]
        shortest = min(durations)
        if transition == "fade" and shortest <= cfg.transition_seconds * 2:
            transition = "cut"  # a shot too short to fade
        jumps = [
            cut_jump(_grey(paths[i], last=True), _grey(paths[i + 1], last=False))
            for i in range(len(paths) - 1)
        ]
        out = root / "reel.mp4"
        cmd = ["ffmpeg", "-v", "error", "-y"]
        for p in paths:
            cmd += ["-i", str(p)]
        cmd += ["-filter_complex", filter_graph(durations, transition, target_size(ratio)), "-map", "[out]"]
        cmd += ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-movflags", "+faststart"]
        cmd += [str(out)]
        done = _run(cmd)
        if done.returncode != 0 or not out.exists():
            raise ReelError(
                "The shots could not be joined: "
                + (done.stderr.decode(errors="replace").strip().splitlines() or ["ffmpeg stopped"])[-1][:200]
            )
        return Assembled(out.read_bytes(), probe_seconds(out), checks_for(durations, jumps, transition))
