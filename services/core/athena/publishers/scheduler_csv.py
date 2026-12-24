"""scheduler_csv: import files for third-party schedulers (ADR-0043). Pure: posts and a URL function in,
CSV text out. Formats live in ``config/publishers/scheduler_csv.yaml`` with the date they were checked.
A person still imports the file and presses Schedule in the other tool; nothing is sent from here.
"""

from __future__ import annotations

import csv
import io
import os
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel

from athena.config import find_upwards
from athena.schemas.publishing import ScheduledPost


class CsvFormat(BaseModel):
    label: str
    checked: str
    source: str
    columns: list[str]
    time_format: str
    date_format: str | None = None
    max_images: int = 1
    # Where a finished video's link goes. Neither tool's documented import has a video column, so
    # the link rides in a documented media column (``video_column``) or at the end of the text
    # (``video_in_text``); ``video_checked`` says when that was last confirmed against the docs.
    video_column: str | None = None
    video_in_text: bool = False
    video_checked: str = ""


class CsvFormats(BaseModel):
    formats: dict[str, CsvFormat]


@lru_cache
def csv_formats() -> CsvFormats:
    path = Path(
        os.environ.get("ATHENA_SCHEDULER_CSV_CONFIG") or find_upwards("config/publishers/scheduler_csv.yaml")
    )
    return CsvFormats.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


def post_text(p: ScheduledPost) -> str:
    """The caption with its hashtags, as it should appear on the network."""
    return p.caption + ("\n\n" + " ".join(p.hashtags) if p.hashtags else "")


def _write(columns: list[str], rows: list[dict[str, str]]) -> str:
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore", lineterminator="\r\n")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in columns})
    return out.getvalue()


def _frames(p: ScheduledPost) -> list[str]:
    return [i.blob_sha256 for i in sorted(p.images, key=lambda i: i.frame_index)]


def _entries(p: ScheduledPost) -> list[tuple[list[str], datetime]]:
    """What each row posts and when. A story sequence (ADR-0038) is one story per frame, a minute
    apart, in order; anything else is one row with all its frames."""
    frames = _frames(p)
    if p.video is not None:  # one video, one row: never split into a story sequence
        return [(frames, p.scheduled_at)]
    if p.placement.endswith("_story") and len(frames) > 1:
        return [([f], p.scheduled_at + timedelta(minutes=i)) for i, f in enumerate(frames)]
    return [(frames, p.scheduled_at)]


def buffer_csv(posts: list[ScheduledPost], url: Callable[[str], str]) -> str:
    fmt = csv_formats().formats["buffer"]
    rows: list[dict[str, str]] = []
    for p in posts:
        if p.video is not None:
            continue  # Buffer's file cannot take a video; see videos_left_out()
        for frames, at in _entries(p):
            rows.append(
                {
                    "Text": post_text(p),
                    "Image URL": url(frames[0]) if frames else "",
                    "Tags": "",
                    "Posting Time": at.strftime(fmt.time_format),
                }
            )
    return _write(fmt.columns, rows)


def videos_left_out(posts: list[ScheduledPost], url: Callable[[str], str]) -> str:
    """The note that goes with the Buffer files: video posts Buffer's bulk upload cannot take."""
    lines = [
        f"{p.placement}, {p.scheduled_at:%Y-%m-%d %H:%M}: {p.hook}\n  {url(p.video.blob_sha256)}"
        for p in posts
        if p.video is not None
    ]
    if not lines:
        return ""
    return (
        "These posts carry a video, and Buffer's bulk upload has no video column, so they are not in the "
        "Buffer files. Metricool's file carries them; or schedule them in Buffer by hand with the link "
        "below.\n\n" + "\n".join(lines) + "\n"
    )


def metricool_csv(posts: list[ScheduledPost], url: Callable[[str], str]) -> str:
    fmt = csv_formats().formats["metricool"]
    networks = {"Facebook": "facebook", "Instagram": "instagram", "LinkedIn": "linkedin"}
    rows: list[dict[str, str]] = []
    for p in posts:
        for frames, at in _entries(p):
            row = {
                "Text": post_text(p),
                "Date": at.strftime(fmt.date_format or "%Y-%m-%d"),
                "Time": at.strftime(fmt.time_format),
                "Draft": "FALSE",
                "Alt text picture 1": p.alt_text,
            }
            for column, channel in networks.items():
                row[column] = "TRUE" if p.channel == channel else "FALSE"
            story = p.placement.endswith("_story")
            if p.channel == "instagram":
                row["Instagram Post Type"] = "STORY" if story else "POST"
            if p.channel == "facebook":
                row["Facebook Post Type"] = "STORY" if story else "POST"
            for n, sha in enumerate(frames[: fmt.max_images], start=1):
                row[f"Picture Url {n}"] = url(sha)
            if p.video is not None:
                link = url(p.video.blob_sha256)
                if fmt.video_column:
                    row[fmt.video_column] = link
                elif fmt.video_in_text:
                    row["Text"] += f"\n\nVideo: {link}"
            rows.append(row)
    return _write(fmt.columns, rows)


RENDERERS: dict[str, Callable[[list[ScheduledPost], Callable[[str], str]], str]] = {
    "buffer": buffer_csv,
    "metricool": metricool_csv,
}


def render(fmt: str, posts: list[ScheduledPost], url: Callable[[str], str]) -> str:
    if fmt not in RENDERERS:
        raise KeyError(fmt)
    return RENDERERS[fmt](posts, url)
