# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, You can obtain one at
# https://mozilla.org/MPL/2.0/.
"""LTX Extend Edit worker: new frames after (or before) a clip's real ones. Runs with the LTX runtime's Python.

  ltx_extend_worker.py --job JOB.json
  ltx_extend_worker.py --encode-prompt - --out FILE --model-dir M   (child process, prompt on stdin)

A job is JSON:
  {"model_dir", "frames": [rendered EXRs, in time order], "end": "tail" | "head", "fps", "new": frames wanted,
   "size": "half" | "full", "prompt": "", "takes": [{"seed", "folder", "name", "first"}], "cache": dir}
For a tail the new frames follow the last rendered frame; for a head they come before the first, and "first" is
the frame number of the earliest new frame either way.

The model is LTX 2.5 distilled with the retake region mask (ltx_pipelines.retake): the real frames are encoded
and kept, only the latents after them are denoised, 8 steps. A head runs the frames backwards.

Output lines on stdout: info <text>, stage <text>, step <k> <n>, take <index> <folder>, done, error <kind> <text>.
The prompt is never written to a log or to stdout.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np  # noqa: E402

from ltxee import encoder as encoder_repair  # noqa: E402
from ltxee import frames as pictures  # noqa: E402
from ltxee import memory, plan  # noqa: E402

CACHE = os.path.expanduser("~/.cache/ltx-extend-edit")
MARKER = os.path.join(CACHE, "run", "worker.sock.json")  # how the other LTX tools see that a model is loaded


def model_paths(m: str) -> dict:
    return {
        "transformer": f"{m}/diffusion_models/ltx-2.5-22b-distilled-transformer-bf16.safetensors",
        "text_encoder": f"{m}/text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors",
        "video_vae": f"{m}/vae/ltx-2.5-video-vae-bf16.safetensors",
        "audio_vae": f"{m}/vae/ltx-2.5-audio-vae-bf16.safetensors",
    }


def split_paths(m: str):  # noqa: ANN201
    from ltx_pipelines.utils.model_paths import ModelPaths

    p = model_paths(m)
    return ModelPaths.from_split(transformer_path=p["transformer"], text_encoder_path=p["text_encoder"],
                                 video_vae_path=p["video_vae"], audio_vae_path=p["audio_vae"])


def emit(*parts) -> None:  # noqa: ANN002
    print(" ".join(str(p) for p in parts), flush=True)


def limit_memory(torch) -> None:  # noqa: ANN001
    """Past this torch reports out of memory and the job fails with a message, where it could have taken the
    Mac down."""
    working_set = torch.mps.recommended_max_memory() / memory.GB
    torch.mps.set_per_process_memory_fraction(min(1.0, memory.MODEL_LIMIT_GB / working_set))


# --------------------------------------------------------------------- prompt
def encode_prompt(text: str, out: str, model_dir: str) -> int:
    """Child process: the text encoder (about 26 GB) runs once for a prompt and is gone before the model loads."""
    import torch
    from safetensors.torch import save_file

    from ltx_pipelines.utils.blocks import PromptEncoder

    limit_memory(torch)
    with torch.inference_mode():
        (encoded,) = PromptEncoder(split_paths(model_dir), torch.bfloat16, torch.device("mps"))([text])
    tensors = {"video_encoding": encoded.video_encoding, "attention_mask": encoded.attention_mask}
    if encoded.audio_encoding is not None:
        tensors["audio_encoding"] = encoded.audio_encoding
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = f"{out}.tmp{os.getpid()}"
    save_file({k: v.contiguous().cpu() for k, v in tensors.items()}, tmp)
    os.replace(tmp, out)
    return 0


def prompt_file(text: str, model_dir: str) -> str:
    st = os.stat(model_paths(model_dir)["text_encoder"])
    key = f"{st.st_size}|{text}".encode()
    return os.path.join(CACHE, "prompts", f"prompt-{hashlib.sha1(key).hexdigest()[:16]}.safetensors")


def prompt_encoding(text: str, model_dir: str):  # noqa: ANN201
    path = prompt_file(" ".join((text or "").split()), model_dir)
    if not os.path.exists(path):
        emit("stage", "Reading the prompt" if text.strip() else "Preparing the model")
        # The prompt goes in on stdin: on the command line any user of the Mac could read it in the process list.
        rc = subprocess.run([sys.executable, "-B", os.path.abspath(__file__), "--encode-prompt", "-", "--out", path,
                             "--model-dir", model_dir], input=text, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            text=True)
        if rc.returncode != 0 or not os.path.exists(path):
            last = (rc.stderr or "").strip().splitlines()[-1:]
            raise RuntimeError("the text encoder failed" + (f": {last[0]}" if last else ""))
    from safetensors.torch import load_file

    return load_file(path)


# --------------------------------------------------------------------- the model
class Model:
    def __init__(self, model_dir: str) -> None:
        import torch

        from ltx_pipelines.retake import RetakePipeline

        self.torch = torch
        self.pipe = RetakePipeline(split_paths(model_dir), loras=[])
        self.pipe.prompt_encoder = None  # encodings come from prompt_encoding, never from this process
        self.device = self.pipe.device

    def encode(self, frames: np.ndarray, fps: float):  # noqa: ANN201
        """(N,H,W,3) in 0-1 -> the video latent."""
        torch = self.torch
        from ltx_core.tiling import TileSizeConfig
        from ltx_core.types import VideoLatentShape, VideoPixelShape
        from ltx_pipelines.utils.helpers import _conform_latent_length

        n, h, w = frames.shape[:3]
        shape = VideoPixelShape(batch=1, frames=n, height=h, width=w, fps=fps)

        def run(encoder):  # noqa: ANN001, ANN202
            pix = torch.from_numpy(frames).permute(3, 0, 1, 2)[None].to(self.device, torch.bfloat16) * 2 - 1
            encoder_repair.repair(encoder)  # or the picture can come back with a ghost of itself (v1.11)
            latent = encoder.tiled_encode(pix, TileSizeConfig.default())
            need = VideoLatentShape.from_pixel_shape(shape, scale_factors=encoder.video_scale_factors).frames
            return _conform_latent_length(latent, need)

        with torch.inference_mode():
            return self.pipe.image_conditioner(run), shape

    def generate(self, latent, shape, context: int, encoding: dict, seed: int) -> np.ndarray:  # noqa: ANN001
        """Denoise the latents after the first `context` frames, decode, return (N,H,W,3) in 0-1."""
        torch = self.torch
        from ltx_core.components.noisers import GaussianNoiser
        from ltx_core.conditioning.types.noise_mask_cond import TemporalRegionMask
        from ltx_core.model.video_vae import AUTO_TILING
        from ltx_pipelines.utils.constants import DISTILLED_SIGMAS
        from ltx_pipelines.utils.denoisers import SimpleDenoiser
        from ltx_pipelines.utils.helpers import (create_initial_audio_latent, ensure_tiling_config,
                                                 tiling_scale_factors_for_vae)
        from ltx_pipelines.utils.types import ModalitySpec, VideoAudio

        dev, fps = self.device, shape.fps
        v_ctx = encoding["video_encoding"].to(dev)
        a_ctx = encoding["audio_encoding"].to(dev) if "audio_encoding" in encoding else None
        # Half a frame in, so the last real latent (which ends at frame `context`) is left alone.
        region = TemporalRegionMask(start_time=(context + 0.5) / fps, end_time=(shape.frames + 1) / fps, fps=fps)
        with torch.inference_mode():
            video = ModalitySpec(latent=latent.clone(), conditioning_fps=fps, context=v_ctx, conditionings=[region],
                                 frozen=False)
            sound = create_initial_audio_latent(latent, fps=fps, video_scale_factors=self.pipe.stage.video_scale_factors)
            audio = ModalitySpec(latent=sound, conditioning_fps=fps, context=a_ctx, conditionings=[], frozen=False)
            generator = torch.Generator(device=dev).manual_seed(int(seed))
            state, _ = self.pipe.stage(denoiser=SimpleDenoiser(v_context=v_ctx, a_context=a_ctx),
                                       sigmas=DISTILLED_SIGMAS.to(device=dev, dtype=torch.float32),
                                       noiser=GaussianNoiser(generator=generator),
                                       modalities=VideoAudio(video=video, audio=audio), max_batch_size=1)
            emit("stage", "Decoding")
            decoder = self.pipe.video_decoder
            tiling = ensure_tiling_config(AUTO_TILING, scale_factors=tiling_scale_factors_for_vae(decoder.checkpoint_path),
                                          vae_checkpoint_path=decoder.checkpoint_path, video_shape=shape,
                                          diffvae_optimization=decoder.diffvae_optimization, device=dev)
            chunks = [c.video if hasattr(c, "video") else c for c in decoder(state.latent, tiling, generator,
                                                                              dtype=torch.bfloat16)]
            out = torch.cat([c.float().cpu() for c in chunks], 0).numpy()
        if out.max() > 1.5:
            out = out / 255.0
        torch.mps.empty_cache()
        return np.clip(out, 0.0, 1.0)


# --------------------------------------------------------------------- the job
def run_job(job: dict) -> None:
    fps, end, size = float(job["fps"]), job["end"], job["size"]
    wanted = int(job["new"])
    emit("stage", "Reading the frames")
    real = pictures.read_sequence(job["frames"])
    if end == plan.HEAD:
        real = real[::-1]
    n_real, full_h, full_w = real.shape[:3]
    made = plan.generated_frames(wanted)
    context = plan.fit_context(full_w, full_h, plan.run_length(n_real), made, size)
    if not context:
        raise ValueError(f"{full_w}x{full_h} is too large for {wanted} new frames at {size} size "
                         f"(limit {plan.MAX_MPX_FRAMES:.0f} megapixel-frames): use Half or fewer seconds")
    real = real[-context:]
    model_in, box = pictures.for_model(real, made, size)
    emit("info", f"{full_w}x{full_h}, {context} real frames + {made} new at {size} size "
                 f"({model_in.shape[2]}x{model_in.shape[1]}), {plan.load(full_w, full_h, context + made, size):.0f} "
                 f"Mpx-frames, {len(job['takes'])} take(s)")

    encoding = prompt_encoding(job.get("prompt", ""), job["model_dir"])
    memory.check_room(MARKER)
    emit("stage", "Loading LTX 2.5")
    import torch

    limit_memory(torch)
    os.makedirs(os.path.dirname(MARKER), exist_ok=True)
    with open(MARKER, "w") as f:
        json.dump({"pid": os.getpid(), "vram_gb": memory.JOB_GB}, f)
    watch = memory.Watch(lambda: (emit("error", "memory", watch.reason), os._exit(3)))
    try:
        model = Model(job["model_dir"])
        emit("stage", "Encoding the real frames")
        latent, shape = model.encode(model_in, fps)
        del model_in
        for index, take in enumerate(job["takes"]):
            t0 = time.time()
            emit("stage", f"Making take {index + 1} of {len(job['takes'])}")
            out = model.generate(latent, shape, context, encoding, int(take["seed"]))
            new = pictures.from_model(out, context, wanted, box, full_h, full_w)
            if end == plan.HEAD:
                new = new[::-1]
            os.makedirs(take["folder"], exist_ok=True)
            first, last = int(take["first"]), int(take["first"]) + wanted - 1
            meta = {"LTXExtendEdit": f"{end} seed {take['seed']} {size}"}
            for i, frame in enumerate(new):
                pictures.write_exr(pictures.frame_path(take["folder"], take["name"], first + i, last), frame, meta,
                                   job.get("compression", "dwaa"))
            emit("take", index, take["folder"])
            emit("info", f"take {index + 1} in {time.time() - t0:.0f} s, lowest free memory {watch.lowest:.0f} GB")
    finally:
        watch.close()
        try:
            os.remove(MARKER)
        except OSError:
            pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--job")
    ap.add_argument("--encode-prompt")
    ap.add_argument("--out")
    ap.add_argument("--model-dir")
    a = ap.parse_args()
    # Resolve can start scripts with umask 000, and this process inherits it: files made here are not to be
    # writable by other users of the Mac (the EXRs stay readable, for shared storage).
    os.umask(0o022)
    os.makedirs(CACHE, exist_ok=True)
    os.chmod(CACHE, 0o700)
    if a.encode_prompt is not None:
        text = sys.stdin.read() if a.encode_prompt == "-" else a.encode_prompt
        return encode_prompt(text, a.out, a.model_dir)
    if not a.job:
        ap.error("give --job")
    t0 = time.time()
    try:
        with open(a.job) as f:
            run_job(json.load(f))
    except Exception as exc:  # noqa: BLE001 - everything goes back to the script
        text = str(exc).replace("\n", " ")
        kind = "memory" if "out of memory" in text.lower() else "job"
        if kind == "memory":
            text = f"the model asked for more than the {memory.MODEL_LIMIT_GB:.0f} GB it may use: use Half or fewer seconds"
        emit("error", kind, text)
        traceback.print_exc(file=sys.stderr)
        return 2
    emit("info", f"finished in {time.time() - t0:.0f} s")
    emit("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
