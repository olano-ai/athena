"""Make the synthetic competitor reels for the social_reel suite (ADR-0061, ADR-0011).

Each case is a short, silent 9:16 video of a few scenes, each a solid colour with large on-screen
words that appear at a known time, plus its cover (the first frame) and a case.yaml holding the
ground truth: every line of on-screen text, when each scene starts, the hook, and that there is no
voiceover. Synthetic on purpose: the truth is exact, nothing is copied from a real account, and the
files stay small. A breakdown written from the cover alone can only know the first scene; one that
watches the video can know them all.

    python evals/golden/social_reel/make_reels.py [--font /path/to/Bold.ttf]

The outputs are committed; ffmpeg and the font are needed only to make them again.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

HERE = Path(__file__).parent
SIZE = (540, 960)
FPS = 30

# id, client, competitor, offer, caption, counts, scenes [(seconds, colour, [lines])]
CASES = [
    {
        "id": "bakery-three-things",
        "client": "Kampong Crumb",
        "competitor": "Butter Lane Bakes",
        "offer": "Pineapple tart hamper, $58, handmade in Tiong Bahru",
        "caption": "The three things we never skip ✨ #cny #pineappletarts",
        "counts": {"likes": 1840, "comments": 52, "views": 41200},
        "scenes": [
            (3.0, "0xb5452b", ["3 things we never skip"]),
            (2.5, "0x2b6cb5", ["1. Real butter"]),
            (2.5, "0x2e7d4f", ["2. Fresh pineapple jam"]),
            (2.5, "0x7a3fb5", ["3. Rolled by hand"]),
            (2.5, "0x1a1a1a", ["Order by 20 Jan", "Link in bio"]),
        ],
    },
    {
        "id": "gym-myth",
        "client": "Body Society",
        "competitor": "Iron Lab SG",
        "offer": "First personal training session free",
        "caption": "Stop believing this one 🙅",
        "counts": {"likes": 960, "comments": 88, "views": 30500},
        "scenes": [
            (3.0, "0x111111", ["Myth: cardio burns more fat"]),
            (3.0, "0xc0392b", ["Truth: strength keeps it off"]),
            (3.0, "0x16a085", ["Train 3x a week"]),
            (2.5, "0xf39c12", ["Free trial session", "Book now"]),
        ],
    },
    {
        "id": "cafe-before-after",
        "client": "Marha Coffee",
        "competitor": "Dawn Roasters",
        "offer": "Kopi and kaya toast set, $6.50",
        "caption": "Our morning in 10 seconds",
        "counts": {"likes": 2310, "comments": 41, "views": 58800},
        "scenes": [
            (2.0, "0x5d4037", ["6:30 am"]),
            (2.5, "0x8d6e63", ["Beans roasted fresh"]),
            (2.5, "0xd7ccc8", ["First pour of the day"]),
            (3.0, "0x3e2723", ["Open daily from 7 am", "Tanjong Pagar"]),
        ],
    },
    {
        "id": "skincare-routine",
        "client": "Anake Skin",
        "competitor": "Glow Theory",
        "offer": "Hydrating serum, 30 ml, $42",
        "caption": "Humid weather routine 💧",
        "counts": {"likes": 3120, "comments": 130, "views": 97000},
        "scenes": [
            (2.5, "0xf8bbd0", ["Singapore humidity routine"]),
            (2.5, "0xce93d8", ["Step 1: gel cleanser"]),
            (2.5, "0x90caf9", ["Step 2: light serum"]),
            (2.5, "0xa5d6a7", ["Step 3: SPF 50"]),
            (2.5, "0x37474f", ["Shop the set", "20% off this week"]),
        ],
    },
    {
        "id": "florist-countdown",
        "client": "Thirty Two Florals",
        "competitor": "Petal & Stem",
        "offer": "Same-day bouquets from $45",
        "caption": "Valentine's countdown is on 💐",
        "counts": {"likes": 1205, "comments": 33, "views": 22100},
        "scenes": [
            (3.0, "0xad1457", ["5 days to Valentine's"]),
            (3.0, "0x6a1b9a", ["Pre-order closes Sunday"]),
            (3.5, "0x1b5e20", ["Same-day delivery islandwide", "Order on our site"]),
        ],
    },
    {
        "id": "tuition-question",
        "client": "K Sisters Learning",
        "competitor": "Bright Minds Tuition",
        "offer": "PSLE Maths small-group classes, 4 students per class",
        "caption": "Can your child answer this? 🤔",
        "counts": {"likes": 640, "comments": 210, "views": 18300},
        "scenes": [
            (3.0, "0x0d47a1", ["Can you solve this?"]),
            (3.5, "0xffffff", ["1/2 of 3/4 = ?"]),
            (3.0, "0x2e7d32", ["Answer: 3/8"]),
            (2.5, "0xe65100", ["Free trial class", "DM us"]),
        ],
    },
]


def _text_colour(bg: str) -> str:
    r, g, b = (int(bg[i : i + 2], 16) for i in (2, 4, 6))
    return "black" if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else "white"


def _escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "’").replace("%", "\\%")


def _fit(line: str, font: str, width: int, size: int = 44) -> int:
    """The largest size up to ``size`` at which the line fits in 90% of the frame. A fixed 44 px cut
    the ends off the longer lines ("th: cardio burns more"), so a model that read the frame exactly
    was graded wrong."""
    from PIL import ImageFont

    while size > 16 and ImageFont.truetype(font, size).getlength(line) > width * 0.9:
        size -= 2
    return size


def make(case: dict, font: str, out_dir: Path) -> None:
    w, h = SIZE
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        parts = []
        for n, (secs, colour, lines) in enumerate(case["scenes"]):
            part = Path(tmp) / f"s{n}.mp4"
            fg = _text_colour(colour)
            draws = []
            for i, line in enumerate(lines):
                y = f"(h/2)-{(len(lines) - 1) * 40}+{i * 80}"
                draws.append(
                    f"drawtext=fontfile={font}:text='{_escape(line)}':fontcolor={fg}:"
                    f"fontsize={_fit(line, font, w)}:x=(w-text_w)/2:y={y}:expansion=none"
                )
            cmd = [
                "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                f"color=c={colour}:s={w}x{h}:r={FPS}:d={secs}",
                "-vf", ",".join(draws), "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "28", "-an", str(part),
            ]  # fmt: skip
            subprocess.run(cmd, check=True)
            parts.append(part)
        listing = Path(tmp) / "list.txt"
        listing.write_text("".join(f"file '{p}'\n" for p in parts))
        reel = out_dir / "reel.mp4"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy",
             "-movflags", "+faststart", str(reel)],
            check=True,
        )  # fmt: skip
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-ss", "0.5", "-i", str(reel), "-frames:v", "1", "-q:v", "4",
             str(out_dir / "cover.jpg")],
            check=True,
        )  # fmt: skip
    starts, t = [], 0.0
    for secs, _c, _l in case["scenes"]:
        starts.append(round(t, 1))
        t += secs
    truth = {
        "id": case["id"],
        "inputs": {
            "client": case["client"],
            "competitor": case["competitor"],
            "offer": case["offer"],
            "caption": case["caption"],
            "counts": case["counts"],
            "video": "reel.mp4",
            "cover": "cover.jpg",
        },
        "truth": {
            "seconds": round(t, 1),
            "scene_starts": starts,
            "on_screen_text": [line for _s, _c, lines in case["scenes"] for line in lines],
            "hook_text": " ".join(case["scenes"][0][2]),
            "voiceover": False,
        },
    }
    header = "# Made by make_reels.py: a synthetic, silent reel with known scenes and on-screen text.\n"
    (out_dir / "case.yaml").write_text(header + yaml.safe_dump(truth, sort_keys=False, allow_unicode=True))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", default="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    args = parser.parse_args()
    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg is needed to make the reels")
    for case in CASES:
        make(case, args.font, HERE / case["id"])
        print(case["id"])


if __name__ == "__main__":
    main()
