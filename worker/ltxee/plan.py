# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, You can obtain one at
# https://mozilla.org/MPL/2.0/.
"""How big a job is: frames shown to the model, frames made, the work size, and names. Standard library only,
so the Resolve script can use it too (it is copied into the script's own helper section where needed).

LTX packs frames into latents of 8 after a first frame of its own, so a run is 1 + 8k frames. The real frames
(the context) are 1 + 8k long, so the first new frame starts a latent of its own and nothing real is redrawn.
The new frames are a whole number of latents too; the extra ones at the end are dropped.
"""

from __future__ import annotations

import math
import re

LATENT = 8  # frames per latent after the first
MIN_CONTEXT = 9  # 1 + 8: less than this and there is no motion to carry on
MAX_SECONDS = 2.0
MAX_MPX_FRAMES = 170.0  # as LTX Inpaint Video: above this Metal refuses the VAE's tensors
SPATIAL = 32  # sides are padded to a multiple of this
HALF, FULL = "half", "full"
TAIL, HEAD = "tail", "head"


def run_length(frames: int) -> int:
    """The longest 1 + 8k that is no more than frames (at least 1)."""
    return 1 + LATENT * max(0, (frames - 1) // LATENT)


def context_frames(fps: float, available: int) -> int:
    """About one second of real frames, as 1 + 8k, no more than the media has: 25 at 24 fps, 33 at 30."""
    want = 1 + LATENT * math.ceil((round(fps) - 1) / LATENT)
    return run_length(min(want, available))


def new_frames(seconds: float, fps: float) -> int:
    """The frames asked for: at least 1, at most MAX_SECONDS."""
    return max(1, int(round(min(seconds, MAX_SECONDS) * fps)))


def generated_frames(wanted: int) -> int:
    """Frames the model makes for `wanted` new ones: whole latents."""
    return LATENT * math.ceil(wanted / LATENT)


def work_side(side: int, size: str) -> int:
    return (side + 1) // 2 if size == HALF else side


def padded(side: int) -> int:
    return SPATIAL * math.ceil(side / SPATIAL)


def load(width: int, height: int, frames: int, size: str) -> float:
    """Megapixel-frames the model works on."""
    return padded(work_side(width, size)) * padded(work_side(height, size)) * frames / 1e6


def fit_context(width: int, height: int, context: int, made: int, size: str) -> int:
    """The context shortened (by whole latents, not below MIN_CONTEXT) until the job fits under MAX_MPX_FRAMES,
    or 0 if it never does."""
    while context >= MIN_CONTEXT:
        if load(width, height, context + made, size) <= MAX_MPX_FRAMES:
            return context
        context -= LATENT
    return 0


def expected_seconds(width: int, height: int, frames: int, size: str) -> float:
    """Rough time for one take, model loading included (measured 2026-12-13, see CLAUDE.md)."""
    return 45.0 + 1.6 * load(width, height, frames, size)


# --------------------------------------------------------------------- names
def safe(text: str) -> str:
    """A file and clip name part: no spaces or dashes (timeline clip names use underscores)."""
    return re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9_.]", "_", text or "")).strip("_.") or "clip"


def take_name(clip: str, end: str, version: int) -> str:
    """<clip>_LTXext_tail_v001."""
    return f"{safe(clip)}_LTXext_{end}_v{version:03d}"


def next_version(names, clip: str, end: str) -> int:  # noqa: ANN001 - any iterable of folder or file names
    """One above the highest version already there, so an earlier take is never replaced."""
    pattern = re.compile(re.escape(f"{safe(clip)}_LTXext_{end}_v") + r"(\d+)")
    best = 0
    for name in names:
        found = pattern.match(name)
        if found:
            best = max(best, int(found.group(1)))
    return best + 1


def frame_digits(last: int) -> int:
    return max(4, len(str(last)))
