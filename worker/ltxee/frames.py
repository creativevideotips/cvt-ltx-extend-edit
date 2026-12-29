# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, You can obtain one at
# https://mozilla.org/MPL/2.0/.
"""Pictures in and out: the rendered EXRs, the model's work size, and the takes' EXRs. Needs numpy only, and
the OpenEXR package (in the LTX runtime) for the files."""

from __future__ import annotations

import os

import numpy as np

from . import plan


# --------------------------------------------------------------------- size
def halve(picture: np.ndarray) -> np.ndarray:
    """(N,H,W,C) to half size by the mean of each 2x2 block; an odd side repeats its last row or column first."""
    n, h, w = picture.shape[:3]
    p = np.pad(picture, ((0, 0), (0, h % 2), (0, w % 2), (0, 0)), mode="edge")
    return p.reshape(n, p.shape[1] // 2, 2, p.shape[2] // 2, 2, p.shape[3]).mean(axis=(2, 4), dtype=np.float32)


def enlarge(picture: np.ndarray, h: int, w: int) -> np.ndarray:
    """(N,h2,w2,3) back up to (N,h,w,3), cubic (OpenCV: scipy took about 7 s a UHD frame), kept in 0-1."""
    import cv2

    out = np.empty((picture.shape[0], h, w, picture.shape[3]), np.float32)
    for i, frame in enumerate(picture):
        out[i] = cv2.resize(np.ascontiguousarray(frame, np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    return np.clip(out, 0.0, 1.0, out=out)


def pad(picture: np.ndarray) -> tuple[np.ndarray, tuple[int, int]]:
    """Pad H and W to multiples of 32 with the edge pixels, centred. Returns the picture and (top, left)."""
    n, h, w = picture.shape[:3]
    ph, pw = plan.padded(h), plan.padded(w)
    top, left = (ph - h) // 2, (pw - w) // 2
    if (ph, pw) == (h, w):
        return picture, (0, 0)
    return np.pad(picture, ((0, 0), (top, ph - h - top), (left, pw - w - left), (0, 0)), mode="edge"), (top, left)


def for_model(context: np.ndarray, made: int, size: str) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """The real frames at the work size, padded, with `made` copies of the last one after them (they are
    replaced by the model; a held frame is a calm start for it). Returns (frames 0-1, (top, left, h, w))."""
    clean = np.clip(np.nan_to_num(context.astype(np.float32)), 0.0, 1.0)
    if size == plan.HALF:
        clean = halve(clean)
    h, w = clean.shape[1:3]
    clean, (top, left) = pad(clean)
    held = np.repeat(clean[-1:], made, axis=0)
    return np.concatenate([clean, held]), (top, left, h, w)


def from_model(out: np.ndarray, context: int, wanted: int, box: tuple[int, int, int, int], full_h: int,
               full_w: int) -> np.ndarray:
    """The new frames only, unpadded and back at the clip's size."""
    top, left, h, w = box
    new = np.clip(out[context:context + wanted, top:top + h, left:left + w, :3].astype(np.float32), 0.0, 1.0)
    if (h, w) != (full_h, full_w):
        new = enlarge(new, full_h, full_w)
    return new


# --------------------------------------------------------------------- EXR files
def read_exr(path: str) -> np.ndarray:
    """(H,W,3) float32 from any EXR Resolve writes (half or float, any compression)."""
    import OpenEXR

    with OpenEXR.File(path) as f:
        channels = f.channels()
        if "RGB" in channels:
            rgb = channels["RGB"].pixels
        elif "RGBA" in channels:
            rgb = channels["RGBA"].pixels[..., :3]
        else:
            rgb = np.stack([channels[c].pixels for c in ("R", "G", "B")], axis=-1)
    return np.asarray(rgb, np.float32)


def read_sequence(paths: list[str]) -> np.ndarray:
    frames = [read_exr(p) for p in paths]
    shape = frames[0].shape
    if any(f.shape != shape for f in frames):
        raise ValueError("the rendered frames are not all the same size")
    return np.stack(frames)


def write_exr(path: str, rgb: np.ndarray, metadata: dict[str, str] | None = None, compression: str = "dwaa") -> None:
    """Half-float RGB, DWAA 45 compressed (ZIP if asked: the real frames read back in tests), written to a temporary name first so a half-written file
    is never seen."""
    import OpenEXR

    if compression in ("dwaa", "dwab"):
        method = OpenEXR.DWAA_COMPRESSION if compression == "dwaa" else OpenEXR.DWAB_COMPRESSION
        header = {"compression": method, "dwaCompressionLevel": 45.0}
    else:
        header = {"compression": OpenEXR.ZIP_COMPRESSION}
    header["type"] = OpenEXR.scanlineimage
    for key, value in (metadata or {}).items():
        header[key] = str(value)
    tmp = f"{path}.part.exr"
    with OpenEXR.File(header, {"RGB": np.ascontiguousarray(rgb[..., :3], dtype=np.float16)}) as f:
        f.write(tmp)
    os.replace(tmp, path)


def frame_path(folder: str, name: str, frame: int, last: int) -> str:
    return os.path.join(folder, f"{name}.{frame:0{plan.frame_digits(last)}d}.exr")
