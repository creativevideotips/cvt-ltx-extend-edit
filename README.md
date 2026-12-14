# LTX Extend Edit for DaVinci Resolve

**Add up to 2 seconds of new frames before or after a clip, on your Mac.** A DaVinci Resolve script for the Edit page: select a clip, run the script, and Lightricks' LTX-2.5 continues the shot's motion past the end (or before the start) of the media. It's for the transition or cut that needs a little more than the shot has.

From [Creative Video Tips](https://creativevideotips.com), created by Chadwick. This is an independent tool, not made or endorsed by Lightricks or Blackmagic Design. It includes open source code; see [NOTICE](NOTICE).

## Is it for you?

- **Mac with Apple Silicon only.** No Windows, Linux or NVIDIA version. Everything runs on your Mac; nothing goes to the internet.
- **DaVinci Resolve Studio**, Edit page. It was tested in Resolve Studio; the script uses Resolve's scripting and window tools.
- **128 GB of RAM.** A job needs about 54 GB of free memory before it starts. 96 GB is untested; 64 GB is not enough.
- **It needs the LTX runtime and models** that the Setup of [LTX Inpaint Still](https://github.com/creativevideotips/cvt-ltx-inpaint-still), [LTX Inpaint Video](https://github.com/creativevideotips/cvt-ltx-inpaint-video) or [LTX Alpha Gen](https://github.com/creativevideotips/cvt-ltx-alpha-gen) downloads. Install one of those and run its Setup first. LTX Extend Edit uses the same files and downloads nothing.
- **Generated frames are soft.** They carry the motion on well, but they are softer than your camera's picture, so they work best under a transition, a fade or a short cut, not as a long hold.

## Install

**LTX Extend Edit is an add-on.** First install [LTX Alpha Gen](https://github.com/creativevideotips/cvt-ltx-alpha-gen), [LTX Inpaint Still](https://github.com/creativevideotips/cvt-ltx-inpaint-still) or [LTX Inpaint Video](https://github.com/creativevideotips/cvt-ltx-inpaint-video) and run its Setup, which downloads the LTX-2.5 model. If one of them already works on your Mac, skip this.

Then:

1. Download **[LTXExtendEdit-1.09.pkg](https://github.com/creativevideotips/cvt-ltx-extend-edit/releases/latest)** from the latest release, with the **[PDF guide](LTX_Extend_Edit_Guide.pdf)**.
2. Quit Resolve and double-click the pkg. It is signed and notarized by Apple. It installs the script for every user of the Mac in `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/`, and its LTX worker in `/Library/Application Support/Creative Video Tips/LTX Extend Edit/`.
3. Start Resolve. The script is under Workspace > Scripts > cvt_ltx_extend_edit.

If no LTX model is found, the script says so as soon as you run it.

**Without the installer:** download this repository (Code > Download ZIP), unzip it, quit Resolve and run `zsh ~/Downloads/cvt-ltx-extend-edit-main/install.sh`. It installs the same files for your user only, in `~/Library/...`, and checks that an LTX runtime is there.

## Using it

1. On the Edit page, select one clip on the timeline.
2. Run Workspace > Scripts > cvt_ltx_extend_edit.
3. Choose:
   - **Extend**: Tail (after the clip, the default), Head (before it) or Both.
   - **Seconds**: 1 by default, 2 at most.
   - **Work Size**: Half (the default, faster) or Full. Large frames may not fit at Full; the window says so.
   - **Takes**: up to 4 versions, each with its own seed.
   - **Prompt** (optional): what happens in the new frames. Leave it empty to carry on with what is there.
4. Press Extend. A progress window shows each step and has a Cancel button. A one-second tail on a 4K clip takes about 4 minutes on an M-series Max.

The clip can run at another frame rate than the timeline (23.976 on a 24 fps timeline, for example): the work is done at the clip's own rate.

### What you get

Everything goes in a bin `VFX/LTX Extend` (inside your FINISHING bin if you have one):

- **Timelines**: a new timeline `<timeline>_<clip>_extend` at the clip's frame rate and resolution: the part of the clip your edit uses, the real frames up to the end (or start) of the media, then the new frames. More takes go on V2, V3 ... at the same place.
- **Generated Footage**: each take as an EXR sequence, `<clip>_LTXext_tail_v001`. The frame numbers carry on the clip's timecode, so match frame and conform line up. Files are half-float EXR, DWAB compressed, in your project's media location under `VFX/LTX Extend/`. Earlier takes are never replaced.
- **Compound Clips**: the clip and its first take as one compound clip with the clip's timecode. Cut it into your edit like any clip and put a transition over the join.

The clip's grade is copied onto the new frames. They are made from the ungraded picture, so the grade fits them as it fits the clip.

## How it works

1. Builds the new timeline and renders the last second of the media (the first, for a head) as EXR: flat pass, no grade, no sizing, in the timeline's working space when the project is color managed, or the clip's own values when it isn't (log stays log). Your Deliver settings are put back afterwards.
2. Runs LTX-2.5 (distilled, 8 steps) in its own process. The real frames are shown to the model, and only the frames after them are generated, so the motion carries on from the last real frame. A head runs the frames backwards.
3. Imports the takes, tags their color space, places them and copies the grade.

Only plain video clips are supported: speed changes, compound clips, multicams, stills, titles and clips with a Fusion composition are refused with a message.

If you use an output color space override on the Deliver page, the real frames are rendered through it. Turn the override off before you extend a clip.

## Protecting your Mac

Like the other LTX tools: one LTX model at a time, enough free memory before the model loads, a 60 GB limit on the model process, and a watch that ends the job if the Mac runs low on memory. The longest extension depends on the frame size: the frames shown to the model plus the new ones must stay under 170 megapixel-frames (at Half size, half the width times half the height).

## Files

| What | Where |
|---|---|
| Script | `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/` (pkg), or the same under `~/Library` (install.sh) |
| Worker | `/Library/Application Support/Creative Video Tips/LTX Extend Edit/worker/` (pkg), or the same under `~/Library` (install.sh) |
| Log | `~/.cache/ltx-extend-edit/worker.log` (your prompt is never written to it) |
| Settings | `~/.cvt/ltx_extend_edit.json` |

## License

The source is under the [Mozilla Public License 2.0](LICENSE). The LTX model code and weights are not part of this project: they are downloaded by each user under the LTX-2.x Community License by the Setup of the LTX tools.
