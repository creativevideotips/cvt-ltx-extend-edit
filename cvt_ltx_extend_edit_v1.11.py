#!/usr/bin/env python3
# ---------------------------------------------------------------------------
# cvt_ltx_extend_edit_v1.11
#
# From Creative Video Tips (CVT)
# Created by Chadwick  |  https://creativevideotips.com
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at https://mozilla.org/MPL/2.0/.
#
# What it does:
#   1. Adds up to 2 seconds of new frames, made by LTX 2.5 on this Mac,
#      before or after the clip selected on the Edit page, carrying on its
#      motion (like a generative extend).
#   2. Checks that it is a plain video clip (no speed change, compound clip,
#      multicam, still or Fusion comp). A clip at another frame rate than the
#      timeline (23.976 on 24) is fine: the work is done at the clip's rate.
#   3. Asks where to extend it (Tail, Head or Both), by how many seconds (up
#      to 2), at what work size (Half or Full), how many takes, and an
#      optional prompt.
#   4. Makes a new timeline "<timeline>_<clip>_extend" at the clip's own frame
#      rate and resolution, in LTX Extend/Timelines inside the VFX bin, with the
#      part of the clip used in the edit and the real frames up to the end
#      (or start) of the media.
#   5. Renders the last (or first) second of the media from it as EXR, with no
#      grade, in the timeline's working space when the project is color
#      managed (the clip's own values when it is not).
#   6. Runs LTX 2.5 on this Mac (the LTX tools' runtime and model) to make the
#      new frames, carrying on the motion of the real ones.
#   7. Saves each take as an EXR sequence in the project's media location,
#      VFX/LTX Extend/<clip>_LTXext_tail_v001/ (DWAA 45 compressed),
#      numbered so the timecode
#      carries on from the clip's; imports it, tags its color space, puts it
#      after (or before) the clip on the new timeline (more takes on V2, V3
#      ...) and copies the clip's grade onto it. The takes go in the
#      LTX Extend/Generated Footage bin.
#   8. Makes a compound clip of the first take and the real frames in the
#      LTX Extend/Compound Clips bin, with the clip's timecode: cut it into the edit like an
#      ordinary clip, so a long transition (a fade to black) can run over the
#      join between real and new frames.
#
# v1.01: checks first that the clip and timeline frame rates are the same; the
#        new frames get the clip's frame rate (an image sequence comes in at the
#        project's); the timeline's last real frame is no longer cut; Resolve
#        goes back to the page you were on; one-line labels so the window is
#        not squashed; faster upscale of the new frames.
#
# v1.02: also makes a compound clip of the extended clip (new frames and real
#        frames as one clip) in the LTX Extend bin, with the camera timecode, so
#        it cuts into an edit like an ordinary clip and a long transition can
#        run over the join.
#
# v1.03: the new frames are saved as DWAB 45 EXRs, about a sixth of the size
#        of the ZIP files before (no visible change).
#        The files go in the project's own media location (Fusion could
#        still point at the previous project's).
#
# v1.04: the LTX Extend bin is split into three bins, so it doesn't fill up:
#        Footage (the new frames), Timelines and Compound Clips.
#
# v1.05: the first line of "What it does" says what the tool does (the
#        Script Launcher shows it).
#
# v1.06: the bin for the new frames is called Generated Footage (was Footage).
#
# v1.07: a clip at another frame rate than the timeline (23.976 on a 24 fps
#        timeline) is extended too, where it was refused: the extend timeline,
#        new frames and compound clip are at the clip's own frame rate. An error
#        during the render of the real frames no longer leaves the job in the
#        render queue and Deliver on Single clip.
#
# v1.08: security review for the public release: the prompt no longer shows
#        in the Mac's process list, and the working folder in ~/.cache is
#        private to you (Resolve can start scripts with files open to all).
#
# v1.09: also finds the LTX worker where the installer (pkg) puts it, in
#        /Library/Application Support/Creative Video Tips/LTX Extend Edit.
#
# v1.10: the new frames are saved as DWAA 45 EXRs instead of DWAB 45: same
#        picture and size, faster to write and to play back.
# v1.11: fixed a fault that could put a faint second copy of the picture, and a hard vertical edge, in the
#        new frames. Takes made with earlier versions can have it: look at them, and make them again if so.
#        The render job of the real frames no longer stays in the Deliver queue now and then.
#
# Install location: Fusion/Scripts/Utility/Timeline  (Workspace > Scripts); the installer
#   (pkg) puts it in /Library/.../Fusion/Scripts/Utility for all users
# The LTX worker comes with it in the installer (pkg), or from install.sh.
# ---------------------------------------------------------------------------
"""
cvt_ltx_extend_edit_v1.11.py
============================

LTX Extend Edit: adds generated frames before or after a clip, for a cut or a
transition that needs more than the shot has.

The Resolve side lives here; the model runs in its own process with the LTX
runtime's Python (cvtLTXExtendEdit/worker/ltx_extend_worker.py), which reports
its progress line by line. Frame counts and names come from the worker's own
ltxee/plan.py, so the two never disagree.
"""

import fractions
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

SCRIPT_TITLE = "LTX Extend Edit"   # prefix for printed messages and window titles
VERSION = "1.11"                   # keep in sync with the filename, header and docstring
SCRIPT_NAME = "ltx_extend_edit"    # settings file name, no version in it
BRAND = "Creative Video Tips"      # shown at the end of every window title

WINDOW_W = 560
MAIN_H = 396       # measured in Resolve 2026-12-13: 420 with the title bar, nothing squashed
HOME = os.path.expanduser("~")
WORKER_DIRS = [
    os.path.join(HOME, "Library", "Application Support", "Creative Video Tips", "LTX Extend Edit", "worker"),
    "/Library/Application Support/Creative Video Tips/LTX Extend Edit/worker",  # the installer's (pkg) place
    os.path.join(HOME, "Documents", "CVT Templates", "cvtLTXExtendEdit", "worker"),
]
WORKER_FILE = "ltx_extend_worker.py"
LTX_CONFIGS = [os.path.join(HOME, ".config", name, "config.conf")
               for name in ("ltx-inpaint-video", "ltx-inpaint-still", "ltx-alphagen")]
CACHE = os.path.join(HOME, ".cache", "ltx-extend-edit")
LOG_FILE = os.path.join(CACHE, "worker.log")

EXTEND_DIR = "ProjectMedia:/VFX/LTX Extend"  # Fusion path map, beside Render Plus's VFX/Fusion Renders
EXTEND_BIN = "LTX Extend"
FOOTAGE_BIN, TIMELINES_BIN, COMPOUND_BIN = "Generated Footage", "Timelines", "Compound Clips"  # inside LTX Extend
VFX_BIN = "VFX"
PARENT_BIN = "FINISHING"         # the VFX bin goes inside the top-level bin with this word (05 FINISHING)
EXR_CODEC = "RGBHalfZIP"
ACES_WORKING = "ACEScct - CSC"     # as Render Plus: ACES output and input transform for the working space
COMBINED_SPACES = {("DaVinci WG", "DaVinci Intermediate"): "DaVinci WG/Intermediate"}
COMP_PRESET = "CVT Fusion Comp Render"  # Render Plus's preset: loading it clears a Deliver ODT override
RESTORE_PRESET = "CVT LTX Extend Edit - settings before"  # temporary, removed afterwards
PRESET_FILE_PATTERN = r"cvt_render_plus_preset_v(\d+)\.(\d+)\.xml$"
UTILITY_DIR = os.path.join(HOME, "Library", "Application Support", "Blackmagic Design",
                           "DaVinci Resolve", "Fusion", "Scripts", "Utility")
DONE_STATES = ("Complete", "Cancelled", "Failed")
EMPTY_COMP_TOOLS = ("MediaIn", "MediaOut", "AudioDisplay")
ENDS = [("tail", "Tail (after the clip)"), ("head", "Head (before the clip)"), ("both", "Both")]
SIZES = [("half", "Half (faster)"), ("full", "Full")]
MAX_TAKES = 4

# ---------------------------------------------------------------------------
# CVT window colours (from cvt_script_template)
# ---------------------------------------------------------------------------

WINDOW_STYLE = """
QWidget { background-color: rgb(46, 58, 66); color: rgb(233, 239, 242); }
QLineEdit, QTextEdit, QComboBox {
    background-color: rgb(31, 40, 46); border: 1px solid rgb(76, 95, 107);
    border-radius: 3px; padding: 2px 4px; }
QLineEdit:focus, QTextEdit:focus, QComboBox:focus { border: 1px solid rgb(34, 184, 174); }
QComboBox QAbstractItemView { background-color: rgb(31, 40, 46);
    selection-background-color: rgb(26, 140, 132); }
QPushButton { background-color: rgb(59, 73, 82); border: 1px solid rgb(76, 95, 107);
    border-radius: 4px; padding: 4px 14px; }
QPushButton:hover { background-color: rgb(70, 86, 96); }
QPushButton:pressed { background-color: rgb(50, 62, 70); }
QPushButton:default { background-color: rgb(34, 184, 174); border: 1px solid rgb(34, 184, 174);
    color: rgb(255, 255, 255); }
QPushButton:default:hover { background-color: rgb(46, 204, 193); }
"""
HEADING_STYLE = "color: rgb(95, 224, 212); font-size: 11px; font-weight: bold;"
DIVIDER_STYLE = "min-height: 1px; max-height: 1px; background-color: rgb(76, 95, 107);"
SECTION_LINE_STYLE = (" border-top: 1px solid rgb(76, 95, 107);"
                      " margin-top: 6px; padding-top: 8px;")
HINT_STYLE = "color: rgb(150, 165, 174);"
WARNING_STYLE = "color: rgb(230, 170, 60);"

# ---------------------------------------------------------------------------
# Remembered settings (unversioned file, so they carry over between versions)
# ---------------------------------------------------------------------------

SETTINGS_PATH = os.path.join(HOME, ".cvt", SCRIPT_NAME + ".json")


def default_settings():
    return {"end": "tail", "seconds": 1.0, "size": "half", "takes": 1, "prompt": ""}


def load_settings():
    settings = default_settings()
    try:
        with open(SETTINGS_PATH) as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return settings
    if isinstance(saved, dict):
        for key in settings:
            if key in saved:
                settings[key] = saved[key]
    return settings


def save_settings(settings):
    try:
        os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
        with open(SETTINGS_PATH, "w") as f:
            json.dump(settings, f, indent=2)
    except OSError as e:
        print("%s: could not save settings: %s" % (SCRIPT_TITLE, e))


# ---------------------------------------------------------------------------
# Pure helpers (no Resolve dependency)
# ---------------------------------------------------------------------------


def window_title(name=None):
    """Title for any UI Manager window: script name and version first, then the brand."""
    return "%s - v%s  |  %s" % (name or SCRIPT_TITLE, VERSION, BRAND)


def section_heading(ui, title, first=False):
    """A numbered section's teal heading, with the line between sections above it (template)."""
    style = HEADING_STYLE if first else HEADING_STYLE + SECTION_LINE_STYLE
    return ui.Label({"Text": title.upper(), "Weight": 0, "StyleSheet": style})


def button_divider(ui, width):
    """The line above the button row (template)."""
    return [
        ui.VGap(4, 0),
        ui.Label({"Weight": 0, "Text": "", "StyleSheet": DIVIDER_STYLE,
                  "MinimumSize": [width, 1], "MaximumSize": [4000, 1]}),
        ui.VGap(4, 0),
    ]


def number_field(ui, field_id, text):
    """A short number entry box (template)."""
    return ui.LineEdit({"ID": field_id, "Text": text, "Weight": 0, "MaximumSize": [16777215, 24],
                        "StyleSheet": "min-width: 60px; padding: 2px 8px;"})


def option_row(ui, field_id, label, text):
    """Label column, then a short number field with nothing to its right (template)."""
    return ui.HGroup({"Weight": 0, "Spacing": 8}, [
        ui.Label({"Text": label, "Weight": 0, "MinimumSize": [150, 0], "MaximumSize": [150, 24]}),
        number_field(ui, field_id, text),
        ui.HGap(0, 1),
    ])


def combo_row(ui, combo_id, label):
    """Label column, then a drop-down at its natural width."""
    return ui.HGroup({"Weight": 0, "Spacing": 8}, [
        ui.Label({"Text": label, "Weight": 0, "MinimumSize": [150, 0], "MaximumSize": [150, 24]}),
        ui.ComboBox({"ID": combo_id, "Weight": 0}),
        ui.HGap(0, 1),
    ])


def read_conf(paths):
    """ltx_python and model_dir from the first LTX tool's config.conf that has both."""
    for path in paths:
        values = {}
        try:
            with open(path) as f:
                for line in f:
                    if "=" in line and not line.lstrip().startswith("#"):
                        key, value = line.split("=", 1)
                        values[key.strip()] = value.strip()
        except OSError:
            continue
        if values.get("ltx_python") and values.get("model_dir"):
            return values
    return {}


def worker_dir():
    for folder in WORKER_DIRS:
        if os.path.isfile(os.path.join(folder, WORKER_FILE)):
            return folder
    return None


def is_drop(tc):
    return ";" in (tc or "") or "," in (tc or "")


def tc_to_frames(tc, fps):
    """Frame count of a timecode at fps (drop frame when it has ';')."""
    parts = [int(p) for p in re.split(r"[:;.,]", (tc or "").strip()) if p.isdigit()]
    if len(parts) != 4:
        return 0
    h, m, s, f = parts
    base = int(round(fps))
    frames = ((h * 60 + m) * 60 + s) * base + f
    if is_drop(tc) and base in (30, 60):
        drop = base // 15
        minutes = h * 60 + m
        frames -= drop * (minutes - minutes // 10)
    return frames


def frames_to_tc(frames, fps, drop=False):
    base = int(round(fps))
    if drop and base in (30, 60):
        d = base // 15
        per_10 = base * 600 - d * 9
        per_min = base * 60 - d
        tens, rest = divmod(frames, per_10)
        frames += d * 9 * tens + (d * ((rest - d) // per_min) if rest > d else 0)
    h, rest = divmod(frames, base * 3600)
    m, rest = divmod(rest, base * 60)
    s, f = divmod(rest, base)
    return "%02d:%02d:%02d%s%02d" % (h % 24, m, s, ";" if drop else ":", f)


def rate_setting(fps):
    """The timelineFrameRate value to set: a whole number, "23" is 23.976 (Fusion Handles Timeline)."""
    return str(int(float(fps) + 1e-6))


def true_rate(fps):
    """The exact rate as a fraction: 23.976 is 24000/1001."""
    base = int(round(float(fps)))
    if abs(base - float(fps)) < 0.001:
        return fractions.Fraction(base)
    return fractions.Fraction(base * 1000, 1001)


def compound_tc_frames(frames, fps, project_fps):
    """The frame count (at the project's rate) to pass as a compound clip's startTimecode, and the clip frame it
    gives.

    Measured 2026-12-13: Resolve reads that timecode at the project's frame rate, turns it into seconds and counts
    clip frames at the clip's true rate, dropping the fraction ("01:00:00:00" in a 24 fps project gives a 23.976
    clip 00:59:56:09). Take the smallest timecode that reaches the frame. When the clip's rate is higher than the
    project's (59.94 in a 24 project) not every frame can be reached: the start is then the next one it can be.
    """
    clip_rate, project_rate = true_rate(fps), true_rate(project_fps)
    n = math.ceil(fractions.Fraction(frames) * project_rate / clip_rate)
    return n, math.floor(fractions.Fraction(n) / project_rate * clip_rate)


def same_rate(a, b):
    try:
        return abs(float(a) - float(b)) < 0.001
    except (TypeError, ValueError):
        return False


def resolution_of(text):
    m = re.match(r"\s*(\d+)\s*x\s*(\d+)", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def project_media_folder(mapped, media_location, project_name, *parts):
    """<project media location>/<project>/parts; Fusion's ProjectMedia: path only when the project has no media
    location. Fusion can still hold the previous project's path after a project switch (seen 2026-12-13: a new
    project's takes went into another project's folder), so the project's own setting comes first."""
    name = (project_name or "").replace("/", "-").replace(":", "-").strip(" .") or "Project"
    if media_location and str(media_location).startswith("/"):
        return os.path.join(str(media_location), name, *parts)
    if mapped and str(mapped).startswith("/"):
        return os.path.normpath(str(mapped))
    return os.path.join(HOME, "Movies", name, *parts)


def unique_name(base, taken):
    name, n = base, 2
    while name in taken:
        name = "%s_%d" % (base, n)
        n += 1
    return name


def speed_changed(src_start, src_end, duration, clip_fps, timeline_fps):
    """True when the clip plays more or fewer source frames than its length at the rate change alone. Near rates
    (23.976 on 24) may play frame for frame or keep real time, so 0.2% is allowed besides a frame of rounding."""
    played, expected = src_end - src_start, duration * float(clip_fps) / float(timeline_fps)
    return abs(played - expected) > 1.0 + 0.002 * max(played, expected)


def clip_problem(kind, item_type, comp_tools, has_media):
    """Why a clip can't be extended in version 1, or ""."""
    if not has_media:
        return "it is a title, generator or Fusion clip"
    t = (item_type or "").lower()
    for word, text in (("compound", "a compound clip"), ("multicam", "a multicam clip"),
                       ("timeline", "a timeline used as a clip"), ("still", "a still"),
                       ("fusion", "a Fusion clip")):
        if word in t:
            return "it is " + text
    if "video" not in t:
        return "it has no video"
    if kind == "speed":
        return "it has a speed change"
    if any(tool not in EMPTY_COMP_TOOLS for tool in comp_tools):
        return "it has a Fusion composition"
    return ""


# ---------------------------------------------------------------------------
# Window helpers
# ---------------------------------------------------------------------------


def screen_area():
    """(left, top, width, height) of the screen Resolve is on, minus the menu bar, in points, or None."""
    script = ("ObjC.import('AppKit'); var p = $.NSScreen.screens.objectAtIndex(0).frame; "
              "var v = $.NSScreen.mainScreen.visibleFrame; "
              "[p.size.height, v.origin.x, v.origin.y, v.size.width, v.size.height].join(',')")
    try:
        proc = subprocess.run(["osascript", "-l", "JavaScript", "-e", script],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=3)
        primary_h, vx, vy, vw, vh = (float(v) for v in proc.stdout.decode().strip().split(","))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return int(vx), int(primary_h - vy - vh), int(vw), int(vh)


def centered_geometry(width, height):
    area = screen_area()
    if not area:
        return [300, 200, width, height]
    left, top, screen_w, screen_h = area
    width, height = min(width, screen_w - 40), min(height, screen_h - 40)
    return [left + (screen_w - width) // 2, top + (screen_h - height) // 2, width, height]


# ---------------------------------------------------------------------------
# Resolve
# ---------------------------------------------------------------------------


def get_resolve():
    """Return the Resolve application object, or None if it can't be reached."""
    injected = globals().get("resolve")
    if injected is not None:
        return injected
    api = os.environ.get("RESOLVE_SCRIPT_API",
                         "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting")
    lib = os.environ.get("RESOLVE_SCRIPT_LIB",
                         "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so")
    os.environ["RESOLVE_SCRIPT_API"] = api
    os.environ["RESOLVE_SCRIPT_LIB"] = lib
    modules = os.path.join(api, "Modules")
    if modules not in sys.path:
        sys.path.append(modules)
    try:
        import DaVinciResolveScript as dvr_script
    except ImportError:
        print("%s: could not import DaVinciResolveScript. Is DaVinci Resolve Studio installed?" % SCRIPT_TITLE)
        return None
    return dvr_script.scriptapp("Resolve")


def get_fusion(resolve_app):
    try:
        return fu  # noqa: F821
    except NameError:
        return resolve_app.Fusion()


def get_bmd():
    try:
        return bmd  # noqa: F821
    except NameError:
        import fusionscript
        return fusionscript


def real_path(fusion, text):
    """A typed Resolve path name (ProjectMedia:/...) as a real folder (template)."""
    text = (text or "").strip()
    if ":" in text and not text.startswith(("/", "~")):
        try:
            mapped = fusion.MapPath(text)
        except Exception:
            mapped = None
        if mapped and mapped != text:
            text = str(mapped)
    return os.path.expanduser(text)


def color_mode(text):
    mode = (text or "").lower()
    if mode.startswith("aces"):
        return "aces"
    if "colormanaged" in mode:
        return "rcm"
    return None


def working_space_plan(mode, timeline_space, timeline_gamma, separate=True):
    """As Render Plus: (output settings, input tag choices) that render in the working space and read it back."""
    if mode == "aces":
        return {"colorAcesODT": ACES_WORKING}, [[("IDT", ACES_WORKING)]]
    if mode == "rcm" and timeline_space:
        output = {"colorSpaceOutput": timeline_space, "outputDRT": "None"}
        tags = []
        if timeline_gamma and separate:
            output["colorSpaceOutputGamma"] = timeline_gamma
            tags.append([("Input Color Space", timeline_space), ("Input Gamma", timeline_gamma)])
        combined = COMBINED_SPACES.get((timeline_space, timeline_gamma))
        if combined:
            tags.append([("Input Color Space", combined)])
        tags.append([("Input Color Space", timeline_space)])
        return output, tags
    return None, None


class WorkingSpaceOutput:
    """While rendering, set the new timeline's output to its working space, and tag what comes back with it.
    Afterwards the timeline's output and the project's color settings are put back."""

    def __init__(self, project, timeline):
        self.project, self.timeline = project, timeline
        self.mode = color_mode(timeline.GetSetting("colorScienceMode"))
        self.output, self.tags = working_space_plan(
            self.mode, timeline.GetSetting("colorSpaceTimeline"),
            timeline.GetSetting("colorSpaceTimelineGamma"),
            str(timeline.GetSetting("separateColorSpaceAndGamma")) == "1")
        self.old_project, self.old_timeline = {}, {}

    def switch(self):
        """True when the output is the working space, or there is no color management (nothing to change)."""
        if not self.output:
            return True
        words = ("color", "drt", "luminance", "aces", "tonemap", "gamut")
        self.old_project = {k: v for k, v in (self.project.GetSetting() or {}).items()
                            if any(w in k.lower() for w in words) and isinstance(v, (str, int, float))}
        self.old_timeline = {key: str(self.timeline.GetSetting(key)) for key in self.output}
        for key, value in self.output.items():
            if str(self.timeline.GetSetting(key)) != value:
                self.timeline.SetSetting(key, value)
            if str(self.timeline.GetSetting(key)) != value:
                print("%s: Resolve would not set the new timeline's %s to %s." % (SCRIPT_TITLE, key, value))
                return False
        return True

    def restore(self):
        """The new timeline's output back as it was (so it looks like the edit), and the project's settings."""
        for key, value in self.old_timeline.items():
            if str(self.timeline.GetSetting(key)) != value:
                self.timeline.SetSetting(key, value)
        now = self.project.GetSetting() or {}
        for key, value in self.old_project.items():
            if str(now.get(key)) != str(value):
                self.project.SetSetting(key, str(value))

    def tag(self, media):
        """Tag an imported take with the space it was rendered in. Returns "" or the setting to make by hand."""
        for choice in self.tags or []:
            if all(media.SetClipProperty(key, value) and media.GetClipProperty(key) == value
                   for key, value in choice):
                return ""
        if not self.tags:
            return ""
        return ", ".join("%s %s" % kv for kv in self.tags[0])


def preset_file():
    """The newest cvt_render_plus_preset_vX.YY.xml installed with Render Plus, or None."""
    found = []
    for folder in (UTILITY_DIR, os.path.join(UTILITY_DIR, "Export")):
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            match = re.match(PRESET_FILE_PATTERN, name)
            if match:
                found.append(((int(match.group(1)), int(match.group(2))), os.path.join(folder, name)))
    return max(found)[1] if found else None


def ensure_comp_preset(resolve_app, project):
    """Render Plus's COMP_PRESET in this project, imported from its file if needed. True when it is there."""
    if COMP_PRESET in (project.GetRenderPresetList() or []):
        return True
    source = preset_file()
    if not source:
        return False
    temp_dir = tempfile.mkdtemp(prefix="cvt_ltx_extend_")
    try:
        copy_path = os.path.join(temp_dir, COMP_PRESET + ".xml")
        shutil.copyfile(source, copy_path)
        if RESTORE_PRESET in (project.GetRenderPresetList() or []):
            project.DeleteRenderPreset(RESTORE_PRESET)
        kept = project.SaveAsNewRenderPreset(RESTORE_PRESET)
        resolve_app.ImportRenderPreset(copy_path)
        if kept:
            project.LoadRenderPreset(RESTORE_PRESET)
            project.DeleteRenderPreset(RESTORE_PRESET)
    except OSError:
        return False
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
    return COMP_PRESET in (project.GetRenderPresetList() or [])


def child_bin(media_pool, folder, name):
    for sub in folder.GetSubFolderList() or []:
        if sub.GetName() == name:
            return sub
    return media_pool.AddSubFolder(folder, name)


def extend_bin(media_pool):
    """LTX Extend inside the VFX bin of the FINISHING bin (05 FINISHING/VFX), or of a VFX bin at the top."""
    root = media_pool.GetRootFolder()
    tops = root.GetSubFolderList() or []
    parent = next((f for f in tops if re.search(r"(^|[^A-Za-z])%s([^A-Za-z]|$)" % PARENT_BIN,
                                                 f.GetName() or "", re.IGNORECASE)), root)
    vfx = child_bin(media_pool, parent, VFX_BIN) or parent
    return child_bin(media_pool, vfx, EXTEND_BIN) or vfx


def comp_tool_ids(item):
    ids = []
    try:
        for index in range(1, (item.GetFusionCompCount() or 0) + 1):
            comp = item.GetFusionCompByIndex(index)
            for tool in (comp.GetToolList(False) or {}).values() if comp else []:
                ids.append((tool.GetAttrs() or {}).get("TOOLS_RegID") or "")
    except Exception:
        pass
    return ids


def selected_clip(timeline):
    """(item, track) of the one selected video clip, or (None, reason)."""
    try:
        selected = timeline.GetSelectedClips() or []
    except (AttributeError, TypeError):
        selected = []
    found = []
    for track in range(1, (timeline.GetTrackCount("video") or 0) + 1):
        ids = {it.GetUniqueId(): it for it in timeline.GetItemListInTrack("video", track) or []}
        for item in selected:
            if item.GetUniqueId() in ids:
                found.append((ids[item.GetUniqueId()], track))
    if not found:
        return None, "Select one clip on the timeline first (click it on the Edit page)."
    if len(found) > 1:
        return None, "%d clips are selected. Select only the one to extend." % len(found)
    return found[0]


def clip_info(item, timeline):
    """What the script needs to know about the clip, or (None, reason)."""
    media = item.GetMediaPoolItem()
    props = media.GetClipProperty() if media else {}
    fps_text = props.get("FPS") if props else None
    try:
        clip_fps = float(fps_text)
        total = int(props.get("Frames") or 0)
    except (TypeError, ValueError):
        clip_fps, total = 0.0, 0
    timeline_fps = float(timeline.GetSetting("timelineFrameRate") or 24)
    # A clip at another rate than the timeline is fine (v1.07): the extend timeline, the new frames and the compound
    # clip are made at the clip's own rate, and the source frames below are counted in clip frames.
    src_start, src_end = int(item.GetSourceStartFrame()), int(item.GetSourceEndFrame())
    kind = "speed" if media and clip_fps and speed_changed(
        src_start, src_end, int(item.GetDuration()), clip_fps, timeline_fps) else ""
    problem = clip_problem(kind, props.get("Type") if props else "", comp_tool_ids(item), media is not None)
    if not problem and (not clip_fps or total < 9):
        problem = "Resolve doesn't give its frame rate or length"
    size = resolution_of(props.get("Resolution") if props else "")
    if not problem and not size:
        problem = "Resolve doesn't give its resolution"
    if problem:
        return None, "%s can't be extended: %s. Version 1 works on plain video clips only." % (
            item.GetName() or "This clip", problem)
    return {"item": item, "media": media, "name": item.GetName() or props.get("Clip Name") or "clip",
            "fps": clip_fps, "fps_text": str(fps_text), "total": total, "src_start": max(0, src_start), "src_end": min(total, src_end),
            "start_tc": props.get("Start TC") or "00:00:00:00", "width": size[0], "height": size[1],
            "path": props.get("File Path") or "", "timeline_fps": timeline_fps}, ""


def make_timeline(media_pool, name, start_tc, clip):
    """An empty timeline at the clip's frame rate and resolution, or (None, reason)."""
    new = media_pool.CreateEmptyTimeline(name, start_tc)
    if not new:
        return None, "Resolve would not make the timeline %s" % name
    new.SetSetting("useCustomSettings", "1")
    new.SetSetting("timelineFrameRate", rate_setting(clip["fps"]))
    if not same_rate(new.GetSetting("timelineFrameRate"), clip["fps"]):
        media_pool.DeleteTimelines([new])
        return None, "Resolve would not set a timeline to %g fps" % clip["fps"]
    for key, value in (("timelineResolutionWidth", clip["width"]), ("timelineResolutionHeight", clip["height"]),
                       ("timelineOutputResMatchTimelineRes", "1")):
        new.SetSetting(key, str(value))
    return new, ""


def add_render_job(project, tries=20):
    """AddRenderJob, retried: Resolve refuses jobs for about a second after the timeline changes (Render Plus)."""
    for _ in range(tries):
        job = project.AddRenderJob()
        if job:
            return job
        time.sleep(0.5)
    return None


# ---------------------------------------------------------------------------
# Progress window (the worker runs in its own process; this keeps Resolve's window alive and offers Cancel)
# ---------------------------------------------------------------------------


class Progress:
    def __init__(self, ui, disp, title):
        self.disp = disp
        self.win = disp.AddWindow(
            {"ID": "ExtendProgress", "WindowTitle": window_title(), "Geometry": centered_geometry(480, 170),
             "StyleSheet": WINDOW_STYLE},
            ui.VGroup({"Spacing": 4}, [
                section_heading(ui, title, first=True),
                ui.Label({"ID": "Stage", "Text": "Starting ...", "Weight": 0}),
                ui.Label({"ID": "Bar", "Text": "", "Weight": 0}),
                ui.Label({"ID": "Msg", "Text": "", "Weight": 0, "StyleSheet": HINT_STYLE}),
                ui.VGap(0, 1),
                *button_divider(ui, 456),
                ui.HGroup({"Weight": 0}, [
                    ui.HGap(0, 1),
                    ui.Button({"ID": "Cancel", "Text": "Cancel", "Weight": 0, "Default": True}),
                ]),
            ]),
        )
        self.cancelled = False
        self.win.On.ExtendProgress.Close = self.cancel
        self.win.On.Cancel.Clicked = self.cancel
        self.items = self.win.GetItems()
        self.win.Show()

    def cancel(self, ev):
        self.cancelled = True

    def step(self):
        try:
            self.disp.StepLoop()
        except Exception:
            pass

    def stage(self, text):
        self.items["Stage"].Text = text
        self.items["Bar"].Text = ""
        self.step()

    def bar(self, done, total):
        filled = int(20 * done / total) if total else 0
        self.items["Bar"].Text = "%s%s   step %d of %d" % ("■" * filled, "□" * (20 - filled), done, total)

    def message(self, text):
        self.items["Msg"].Text = text
        self.step()

    def close(self):
        try:
            self.win.Hide()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# The job
# ---------------------------------------------------------------------------


class Stopped(Exception):
    pass


def render_context(resolve_app, project, timeline, record_in, record_out, folder, colors, progress):
    """Render record frames [record_in, record_out) of the new timeline as EXR into folder, with no grade, at
    source resolution. Returns the sorted EXR paths. Every Deliver setting is put back afterwards."""
    old_format = project.GetCurrentRenderFormatAndCodec() or {}
    old_mode = project.GetCurrentRenderMode()
    if RESTORE_PRESET in (project.GetRenderPresetList() or []):
        project.DeleteRenderPreset(RESTORE_PRESET)
    saved = project.SaveAsNewRenderPreset(RESTORE_PRESET)
    job = None
    try:
        if ensure_comp_preset(resolve_app, project):
            project.LoadRenderPreset(COMP_PRESET)
        else:
            print("%s: Render Plus's preset was not found, so a Deliver output transform override (if set) "
                  "is not cleared." % SCRIPT_TITLE)
        project.SetCurrentRenderMode(1)  # single clip
        if not project.SetCurrentRenderFormatAndCodec("exr", EXR_CODEC):
            raise Stopped("Resolve would not render EXR (%s)." % EXR_CODEC)
        if not colors.switch():
            raise Stopped("Resolve would not render in the timeline's working space.")
        settings = {"SelectAllFrames": False, "MarkIn": record_in, "MarkOut": record_out - 1,
                    "TargetDir": folder, "CustomName": "real_", "ExportVideo": True, "ExportAudio": False,
                    "ExportAlpha": False, "ExportSubtitle": False, "DataBurnIn": "None",
                    "FlatPass": getattr(resolve_app, "FLAT_PASS_ALWAYS_ON", 2),
                    "DisableSizingAndBlankingOutput": True,
                    "FormatWidth": int(timeline.GetSetting("timelineResolutionWidth")),
                    "FormatHeight": int(timeline.GetSetting("timelineResolutionHeight"))}
        if not project.SetRenderSettings(settings):
            raise Stopped("Resolve refused the render settings for the real frames.")
        job = add_render_job(project)
        if not job:
            raise Stopped("Resolve would not add the render job for the real frames.")
        project.StartRendering([job], False)
        while True:
            progress.step()
            if progress.cancelled:
                project.StopRendering()
                raise Stopped("Cancelled.")
            status = project.GetRenderJobStatus(job) or {}
            state = status.get("JobStatus") or ""
            if state in DONE_STATES:
                break
            progress.message("Rendering the real frames  %s%%" % status.get("CompletionPercentage", 0))
            time.sleep(0.3)
        if state != "Complete":
            raise Stopped("The render of the real frames failed: %s" % (status.get("Error") or state))
    finally:
        # Resolve refuses to delete the job or change any render setting while it renders, so an error mid-render
        # left the job queued and Deliver on Single clip (seen 2026-12-14): stop the render first.
        if project.IsRenderingInProgress():
            project.StopRendering()
            for _ in range(50):
                if not project.IsRenderingInProgress():
                    break
                time.sleep(0.2)
        if job:
            for _ in range(25):  # refused for a moment after a render ends (a job was left in the queue 2026-12-29)
                if project.DeleteRenderJob(job):
                    break
                time.sleep(0.2)
        colors.restore()
        if saved:
            project.LoadRenderPreset(RESTORE_PRESET)
            project.DeleteRenderPreset(RESTORE_PRESET)
        if old_format.get("format"):
            project.SetCurrentRenderFormatAndCodec(old_format["format"], old_format["codec"])
        if old_mode is not None:
            project.SetCurrentRenderMode(old_mode)
    paths = []
    for root, _dirs, files in os.walk(folder):
        paths += [os.path.join(root, f) for f in files if f.lower().endswith(".exr")]
    return sorted(paths, key=lambda p: [int(n) for n in re.findall(r"\d+", os.path.basename(p))] or [0])


def private_cache():
    """~/.cache/ltx-extend-edit, readable and writable by this user only: it holds the job file the worker runs
    from, and Resolve can start scripts with umask 000."""
    os.makedirs(CACHE, exist_ok=True)
    os.chmod(CACHE, 0o700)


def run_worker(python, worker, job_path, progress):
    """Run the LTX worker and show its progress. Returns the take folders it reported. Raises Stopped."""
    os.makedirs(CACHE, exist_ok=True)
    log = open(LOG_FILE, "a")
    log.write("\n--- %s %s ---\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), os.path.basename(job_path)))
    log.flush()
    proc = subprocess.Popen([python, "-B", worker, "--job", job_path], stdout=subprocess.PIPE, stderr=log,
                            stdin=subprocess.DEVNULL, text=True, bufsize=1)
    lines = queue.Queue()

    def read():
        for line in proc.stdout:
            lines.put(line.rstrip("\n"))
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    takes, error, finished, started = [], "", False, time.time()
    try:
        while True:
            progress.step()
            if progress.cancelled:
                raise Stopped("Cancelled.")
            try:
                line = lines.get(timeout=0.2)
            except queue.Empty:
                progress.message("%d:%02d so far" % divmod(int(time.time() - started), 60))
                continue
            if line is None:
                break
            log.write(line + "\n")
            log.flush()
            word, _, rest = line.partition(" ")
            if word == "stage":
                progress.stage(rest)
            elif word == "step":
                done, _, total = rest.partition(" ")
                if done.isdigit() and total.isdigit():
                    progress.bar(int(done), int(total))
            elif word == "take":
                takes.append(rest.partition(" ")[2])
            elif word == "error":
                error = rest.partition(" ")[2] or rest
            elif word == "done":
                finished = True
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        log.close()
    if error:
        raise Stopped("LTX stopped: %s" % error)
    if not finished:
        raise Stopped("LTX stopped without a result. The log is %s" % LOG_FILE)
    return takes


def import_take(media_pool, folder, name, first, last, fps, fps_text, drop, colors):
    """Import one take's EXR sequence, name it, set its timecode and tag its color. Returns (item, notes)."""
    digits = max(4, len(str(last)))
    pattern = os.path.join(folder, "%s.%%0%dd.exr" % (name, digits))
    items = media_pool.ImportMedia([{"FilePath": pattern, "StartIndex": first, "EndIndex": last}]) or []
    if not items:
        return None, ["Resolve did not import %s" % folder]
    media = items[0]
    notes = []
    media.SetClipProperty("Clip Name", name)
    # An image sequence comes in at the project's frame rate: give it the clip's, before its timecode.
    if not same_rate(media.GetClipProperty("FPS"), fps) and not (
            media.SetClipProperty("FPS", fps_text) and same_rate(media.GetClipProperty("FPS"), fps)):
        notes.append("set its frame rate to %s by hand" % fps_text)
    tc = frames_to_tc(first, fps, drop)
    if media.GetClipProperty("Start TC") != tc and not media.SetClipProperty("Start TC", tc):
        notes.append("set its Start TC to %s by hand" % tc)
    by_hand = colors.tag(media)
    if by_hand:
        notes.append("set its %s by hand" % by_hand)
    return media, notes


def free_track(timeline, start, end, lowest):
    """The lowest video track from `lowest` up with nothing in [start, end), adding one if needed."""
    track = lowest
    while True:
        if track > (timeline.GetTrackCount("video") or 0):
            timeline.AddTrack("video")
            return track
        busy = any(int(it.GetStart()) < end and int(it.GetEnd()) > start
                   for it in timeline.GetItemListInTrack("video", track) or [])
        if not busy:
            return track
        track += 1


def extend(resolve_app, project, timeline, clip, options, progress, plan):
    """The whole job. Returns (summary lines, new timeline)."""
    media_pool = project.GetMediaPool()
    fusion = get_fusion(resolve_app)
    ends = ["head", "tail"] if options["end"] == "both" else [options["end"]]
    fps, total = clip["fps"], clip["total"]
    wanted = plan.new_frames(options["seconds"], fps)
    made = plan.generated_frames(wanted)
    conf = read_conf(LTX_CONFIGS)
    worker = worker_dir()
    if not conf or not worker:
        if not conf:
            raise Stopped("No LTX model was found on this Mac. LTX Extend Edit is an add-on: it uses the model that "
                          "LTX Alpha Gen, LTX Inpaint Still or LTX Inpaint Video downloads. Install one of them and "
                          "run its Setup first.")
        raise Stopped("This tool's LTX worker was not found. Run the LTX Extend Edit installer again.")
    # What can be shown to the model: about a second of real frames, all inside the media.
    contexts = {}
    for end in ends:
        context = plan.fit_context(clip["width"], clip["height"], plan.context_frames(fps, total), made,
                                   options["size"])
        if context < plan.MIN_CONTEXT:
            raise Stopped("%dx%d is too large for %d new frames at %s size. Use Half, or fewer seconds."
                          % (clip["width"], clip["height"], wanted, options["size"]))
        contexts[end] = context

    folder = project_media_folder(real_path(fusion, EXTEND_DIR), project.GetSetting("projectMediaLocation"),
                                  project.GetName(), "VFX", EXTEND_BIN)
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError as e:
        raise Stopped("Could not make the folder %s: %s" % (folder, e))

    # 1. The new timeline: [head] real frames [tail].
    progress.stage("Making the timeline")
    bin_ = extend_bin(media_pool)
    bins = {key: child_bin(media_pool, bin_, title) or bin_ for key, title in
            (("footage", FOOTAGE_BIN), ("timelines", TIMELINES_BIN), ("compound", COMPOUND_BIN))}
    bins["extend"] = bin_
    media_pool.SetCurrentFolder(bins["timelines"])
    names = {project.GetTimelineByIndex(i).GetName() for i in range(1, (project.GetTimelineCount() or 0) + 1)}
    name = unique_name("%s_%s_extend" % (timeline.GetName(), plan.safe(os.path.splitext(clip["name"])[0])), names)
    new, problem = make_timeline(media_pool, name, timeline.GetStartTimecode(), clip)
    if not new:
        raise Stopped(problem)
    project.SetCurrentTimeline(new)
    tl_start = int(new.GetStartFrame())
    real_from = 0 if "head" in ends else clip["src_start"]
    real_to = total if "tail" in ends else clip["src_end"]
    head_len = wanted if "head" in ends else 0
    placed = media_pool.AppendToTimeline([{"mediaPoolItem": clip["media"], "startFrame": real_from,
                                           "endFrame": real_to, "trackIndex": 1,
                                           "recordFrame": tl_start + head_len}]) or []
    on_v1 = {v.GetUniqueId() for v in new.GetItemListInTrack("video", 1) or []}
    real = next((it for it in placed if it and it.GetUniqueId() in on_v1), None)
    if not real:
        raise Stopped("Resolve would not put the clip on the new timeline.")
    real_in, real_out = int(real.GetStart()), int(real.GetEnd())

    # 2. The real frames for each end, rendered flat as EXR.
    colors = WorkingSpaceOutput(project, new)
    start_frames = tc_to_frames(clip["start_tc"], fps)
    drop = clip["start_tc"].count(";") > 0
    summary, takes_on_timeline = [], []
    for end in ends:
        context = contexts[end]
        if end == "tail":
            rec_in, rec_out = real_out - context, real_out
        else:
            rec_in, rec_out = real_in, real_in + context
        work = os.path.join(CACHE, "frames", "%s_%s_%d" % (plan.safe(name), end, int(time.time())))
        private_cache()
        os.makedirs(work, exist_ok=True)
        progress.stage("Rendering the real frames (%s)" % end)
        frames = render_context(resolve_app, project, new, rec_in, rec_out, work, colors, progress)
        if len(frames) != context:
            raise Stopped("The render gave %d frames where %d were expected. The frames are in %s"
                          % (len(frames), context, work))

        # 3. LTX
        base = plan.safe(os.path.splitext(clip["name"])[0])
        version = plan.next_version(os.listdir(folder), base, end)
        first = start_frames + (real_to if end == "tail" else real_from - wanted)
        if first < 0:
            first = 0  # before 00:00:00:00: the frames are numbered from 0 and the timecode is not carried on
        takes = []
        for i in range(int(options["takes"])):
            take = plan.take_name(base, end, version + i)
            takes.append({"seed": 42 + version + i, "folder": os.path.join(folder, take), "name": take,
                          "first": first})
        job = {"model_dir": conf["model_dir"], "frames": frames, "end": end, "fps": fps, "new": wanted,
               "size": options["size"], "prompt": options["prompt"], "takes": takes,
               # DWAA 45: a 4K frame is about 4 MB against 25 MB for ZIP, mean change 0.0006 (measured
               # 2026-12-13). Generated frames gain nothing from lossless files (his call).
               "compression": "dwaa"}
        job_path = os.path.join(work, "job.json")
        with open(job_path, "w") as f:
            json.dump(job, f)
        progress.stage("Starting LTX (%s)" % end)
        run_worker(conf["ltx_python"], os.path.join(worker, WORKER_FILE), job_path, progress)
        shutil.rmtree(work, ignore_errors=True)

        # 4. Import and place the takes, copy the grade.
        progress.stage("Importing the new frames (%s)" % end)
        media_pool.SetCurrentFolder(bins["footage"])
        rec = real_out if end == "tail" else real_in - wanted
        for index, take in enumerate(takes):
            media, notes = import_take(media_pool, take["folder"], take["name"], first, first + wanted - 1, fps,
                                       clip["fps_text"], drop, colors)
            if not media:
                summary.append("%s: %s" % (take["name"], "; ".join(notes)))
                continue
            track = free_track(new, rec, rec + wanted, 1 if index == 0 else 2)
            item = (media_pool.AppendToTimeline([{"mediaPoolItem": media, "trackIndex": track,
                                                  "recordFrame": rec}]) or [None])[0]
            if item:
                takes_on_timeline.append(item)
                if not item.SetName(take["name"]) and item.GetName() != take["name"]:
                    pass  # the clip name in the media pool is already the take's name
            else:
                notes.append("put it on the timeline by hand")
            summary.append("%s  (V%d)%s" % (take["name"], track, ("  - " + "; ".join(notes)) if notes else ""))
    # The grade fits the new frames as it fits the clip: both are the ungraded picture.
    original = clip["item"]
    if takes_on_timeline and not original.CopyGrades([real] + takes_on_timeline):
        summary.append("The grade could not be copied: copy it from the original clip by hand.")
    # 5. A compound clip of V1 (the first take with the real frames), so the extended clip cuts into an edit as one
    #    clip and a long transition can run over the join. Made in a copy of the timeline, which is then deleted,
    #    so the new timeline keeps its separate clips.
    if takes_on_timeline:
        progress.stage("Making the compound clip")
        first_frame = start_frames + real_from - head_len
        line = make_compound(project, media_pool, bins, new, ends, plan, os.path.splitext(clip["name"])[0],
                             first_frame, fps, drop)
        summary.insert(0, line)
    if not same_rate(clip["fps"], clip.get("timeline_fps", clip["fps"])):
        summary.append("The new timeline and compound clip run at the clip's %s fps (your timeline is at %g fps); "
                       "Resolve plays the compound clip at the timeline's rate when you cut it in, like the clip."
                       % (clip["fps_text"], clip["timeline_fps"]))
    return summary, new, folder


def make_compound(project, media_pool, bins, new, ends, plan, base, first_frame, fps, drop):
    """The compound clip in the LTX Extend/Compound Clips bin; returns a line for the summary."""
    end = ends[0] if len(ends) == 1 else "both"
    taken = {c.GetName() for key in ("compound", "extend") for c in bins[key].GetClipList() or []}  # v1.03 put them in LTX Extend
    stem = "%s_LTXext_%s_compound" % (plan.safe(base), end)
    version = 1
    while "%s_v%03d" % (stem, version) in taken:
        version += 1
    name = "%s_v%03d" % (stem, version)
    media_pool.SetCurrentFolder(bins["timelines"])
    copy = new.DuplicateTimeline("%s_making_compound" % new.GetName())
    if not copy:
        return "No compound clip: Resolve would not copy the timeline."
    try:
        project.SetCurrentTimeline(copy)
        options = {"name": name}
        if first_frame >= 0:
            project_fps = float(project.GetSetting("timelineFrameRate") or fps)
            options["startTimecode"] = frames_to_tc(compound_tc_frames(first_frame, fps, project_fps)[0],
                                                    project_fps)
        media_pool.SetCurrentFolder(bins["compound"])  # the compound clip goes in the current bin
        item = copy.CreateCompoundClip(copy.GetItemListInTrack("video", 1) or [], options)
        media = item.GetMediaPoolItem() if item else None
    finally:
        project.SetCurrentTimeline(new)
        media_pool.DeleteTimelines([copy])
    if not media:
        return "No compound clip: Resolve would not make one."
    wanted = frames_to_tc(first_frame, fps, drop) if first_frame >= 0 else ""
    got = media.GetClipProperty("Start TC") or ""
    if wanted and got.replace(";", ":") != wanted.replace(";", ":"):
        return ("Compound clip: %s (Start TC %s, not %s: Resolve sets a compound clip's timecode at the "
                "project's frame rate)" % (name, got, wanted))
    return "Compound clip: %s" % name


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------


def show_window(resolve_app, project, timeline, clip, settings, plan):
    fusion = get_fusion(resolve_app)
    ui = fusion.UIManager
    disp = get_bmd().UIDispatcher(ui)
    fps = clip["fps"]
    after = clip["total"] - clip["src_end"]
    before = clip["src_start"]
    # One line each, no WordWrap: a wrapped label gets one line's height and is drawn squashed.
    details = "%dx%d   %s fps   %d frames used, %d real before, %d after" % (
        clip["width"], clip["height"], ("%.3f" % fps).rstrip("0").rstrip("."),
        clip["src_end"] - clip["src_start"], before, after)
    win = disp.AddWindow(
        {"ID": "ExtendMain", "WindowTitle": window_title(), "Geometry": centered_geometry(WINDOW_W, MAIN_H),
         "StyleSheet": WINDOW_STYLE},
        ui.VGroup({"Spacing": 4}, [
            section_heading(ui, "1. Clip", first=True),
            ui.Label({"Text": clip["name"], "Weight": 0}),
            ui.Label({"Text": details, "Weight": 0, "StyleSheet": HINT_STYLE}),
            section_heading(ui, "2. New frames"),
            combo_row(ui, "End", "Extend"),
            option_row(ui, "Seconds", "Seconds (up to 2)", ("%.2f" % float(settings["seconds"]))),
            combo_row(ui, "Size", "Work size"),
            option_row(ui, "Takes", "Takes", str(settings["takes"])),
            section_heading(ui, "3. Prompt (optional)"),
            ui.Label({"Text": "What happens in the new frames. Empty: carry on with what is there.", "Weight": 0,
                      "StyleSheet": HINT_STYLE}),
            ui.LineEdit({"ID": "Prompt", "Text": settings.get("prompt") or "", "Weight": 0,
                         "PlaceholderText": "e.g. the camera keeps panning left, people keep walking"}),
            ui.VGap(4, 0),
            ui.Label({"ID": "Estimate", "Text": "", "Weight": 0, "StyleSheet": HINT_STYLE}),
            *button_divider(ui, WINDOW_W - 24),
            ui.HGroup({"Weight": 0}, [
                ui.HGap(0, 1),
                ui.Button({"ID": "Cancel", "Text": "Cancel", "Weight": 0}),
                ui.Button({"ID": "Run", "Text": "Extend", "Weight": 0, "Default": True}),
            ]),
        ]),
    )
    items = win.GetItems()
    for _key, label in ENDS:
        items["End"].AddItem(label)
    for _key, label in SIZES:
        items["Size"].AddItem(label)
    items["End"].CurrentIndex = next((i for i, (k, _) in enumerate(ENDS) if k == settings["end"]), 0)
    items["Size"].CurrentIndex = next((i for i, (k, _) in enumerate(SIZES) if k == settings["size"]), 0)
    chosen = {}

    def read_options():
        try:
            seconds = float(items["Seconds"].Text)
            takes = int(items["Takes"].Text)
        except ValueError:
            return None, "Seconds and Takes must be numbers."
        if not 0 < seconds <= plan.MAX_SECONDS:
            return None, "Seconds must be more than 0 and at most %g." % plan.MAX_SECONDS
        if not 1 <= takes <= MAX_TAKES:
            return None, "Takes must be 1 to %d." % MAX_TAKES
        return {"end": ENDS[max(0, items["End"].CurrentIndex)][0], "seconds": seconds,
                "size": SIZES[max(0, items["Size"].CurrentIndex)][0], "takes": takes,
                "prompt": " ".join((items["Prompt"].Text or "").split())}, ""

    def estimate(ev=None):
        options, problem = read_options()
        if not options:
            items["Estimate"].Text = problem
            return
        wanted = plan.new_frames(options["seconds"], fps)
        made = plan.generated_frames(wanted)
        context = plan.fit_context(clip["width"], clip["height"], plan.context_frames(fps, clip["total"]), made,
                                   options["size"])
        if not context:
            items["Estimate"].Text = "Too large at this size: use Half, or fewer seconds."
            return
        ends = 2 if options["end"] == "both" else 1
        secs = plan.expected_seconds(clip["width"], clip["height"], context + made, options["size"])
        secs = ends * (secs + 40 * (options["takes"] - 1))
        items["Estimate"].Text = "%d new frames per end from %d real ones. About %d min." % (
            wanted, context, max(1, round(secs / 60)))

    def run(ev):
        options, problem = read_options()
        if not options:
            items["Estimate"].Text = problem
            return
        chosen.update(options)
        disp.ExitLoop()

    def close(ev):
        disp.ExitLoop()

    win.On.ExtendMain.Close = close
    win.On.Cancel.Clicked = close
    win.On.Run.Clicked = run
    win.On.Seconds.TextChanged = estimate
    win.On.Takes.TextChanged = estimate
    win.On.End.CurrentIndexChanged = estimate
    win.On.Size.CurrentIndexChanged = estimate
    estimate()
    win.Show()
    disp.RunLoop()
    win.Hide()
    return chosen or None, ui, disp


def show_result(ui, disp, title, lines):
    """A window that only shows the outcome, with one Close button."""
    text = "\n".join(lines)
    win = disp.AddWindow(
        {"ID": "ExtendDone", "WindowTitle": window_title(), "Geometry": centered_geometry(WINDOW_W, 260),
         "StyleSheet": WINDOW_STYLE},
        ui.VGroup({"Spacing": 4}, [
            section_heading(ui, title, first=True),
            ui.TextEdit({"ID": "Text", "Text": text, "ReadOnly": True}),
            *button_divider(ui, WINDOW_W - 24),
            ui.HGroup({"Weight": 0}, [
                ui.HGap(0, 1),
                ui.Button({"ID": "Close", "Text": "Close", "Weight": 0, "Default": True}),
            ]),
        ]),
    )

    def close(ev):
        disp.ExitLoop()

    win.On.ExtendDone.Close = close
    win.On.Close.Clicked = close
    win.Show()
    disp.RunLoop()
    win.Hide()


def load_plan():
    folder = worker_dir()
    if not folder:
        return None
    if folder not in sys.path:
        sys.path.insert(0, folder)
    from ltxee import plan
    return plan


def main():
    resolve_app = get_resolve()
    if resolve_app is None:
        print("%s: could not connect to DaVinci Resolve. Make sure Resolve Studio is open and external scripting "
              "is set to Local." % SCRIPT_TITLE)
        return 1
    project = resolve_app.GetProjectManager().GetCurrentProject()
    if project is None:
        print("%s: no project is open. Open a project and run the script again." % SCRIPT_TITLE)
        return 1
    timeline = project.GetCurrentTimeline()
    if timeline is None:
        print("%s: no timeline is open. Open a timeline and run the script again." % SCRIPT_TITLE)
        return 1
    plan = load_plan()
    if plan is None:
        print("%s: the LTX Extend Edit worker is not installed. Run the LTX Extend Edit installer again." % SCRIPT_TITLE)
        return 1
    item, problem = selected_clip(timeline)
    clip = None
    if item is not None:
        clip, problem = clip_info(item, timeline)
    fusion = get_fusion(resolve_app)
    if clip is None:
        print("%s: %s" % (SCRIPT_TITLE, problem))
        show_result(fusion.UIManager, get_bmd().UIDispatcher(fusion.UIManager), "Nothing to extend", [problem])
        return 1
    if not read_conf(LTX_CONFIGS):  # an add-on: the model comes with another LTX tool, so say so before the window
        problem = ("No LTX model was found on this Mac. LTX Extend Edit is an add-on: it uses the model that LTX "
                   "Alpha Gen, LTX Inpaint Still or LTX Inpaint Video downloads. Install one of them and run its "
                   "Setup first.")
        print("%s: %s" % (SCRIPT_TITLE, problem))
        show_result(fusion.UIManager, get_bmd().UIDispatcher(fusion.UIManager), "LTX model needed", [problem])
        return 1
    settings = load_settings()
    options, ui, disp = show_window(resolve_app, project, timeline, clip, settings, plan)
    if not options:
        print("%s: cancelled, nothing changed." % SCRIPT_TITLE)
        return 0
    settings.update(options)
    save_settings(settings)
    progress = Progress(ui, disp, "Extending %s" % clip["name"])
    started = time.time()
    page = resolve_app.GetCurrentPage()
    try:
        try:
            lines, new, folder = extend(resolve_app, project, timeline, clip, options, progress, plan)
        finally:
            if page and resolve_app.GetCurrentPage() != page:
                resolve_app.OpenPage(page)
    except Stopped as stop:
        progress.close()
        print("%s: %s" % (SCRIPT_TITLE, stop))
        show_result(ui, disp, "Stopped", [str(stop), "", "Anything already made stays (the new timeline, and "
                                          "takes in the LTX Extend folder)."])
        return 1
    except Exception as e:  # noqa: BLE001 - shown, never lost inside Resolve
        progress.close()
        print("%s: %s" % (SCRIPT_TITLE, e))
        show_result(ui, disp, "Something went wrong", [repr(e), "", "Worker log: %s" % LOG_FILE])
        return 1
    progress.close()
    minutes = (time.time() - started) / 60
    lines = ["Timeline: %s" % new.GetName(), "Files: %s" % folder, ""] + lines + [
        "", "Done in %.1f minutes." % minutes]
    print("%s: %s" % (SCRIPT_TITLE, "\n".join(lines)))
    show_result(ui, disp, "Done", lines)
    return 0


if __name__ == "__main__" or "resolve" in globals():
    main()
