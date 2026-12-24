# social_reel: competitor reel breakdowns (ADR-0061)

Six synthetic, silent 9:16 reels made by `make_reels.py` with ffmpeg: a few solid-colour scenes, each with large on-screen words that appear at a known time. `case.yaml` holds the ground truth the graders compare with: every line of on-screen text, when each scene starts, the hook, and that there is no voiceover. Synthetic on purpose: the truth is exact, nothing is copied from a real account, and the files are small (about 300 KB in all).

The suite calls `social.reel` through `athena.steps.social.break_down_reel`, the same function the step uses. Written from the cover alone, a breakdown can only know the first scene, so it fails `on_screen_text` and `scene_times`; that gap is what a version that watches the video has to close.

Run on demand only (ADR-0076): `python -m athena.evals.run social_reel --spend`, or the manual `evals` workflow.
