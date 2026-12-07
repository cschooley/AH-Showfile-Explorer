"""Generate fake Qu and SQ showfile trees in ./demofiles for testing the UI.

These are NOT real mixer files: only the name fields the app reads are filled
in, the rest is zero padding. Never load them onto a mixer.

Re-run at any time to reset demofiles to a known state:
    .venv/bin/python make_demofiles.py
"""
import os
import shutil

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demofiles")

# Byte offsets / name lengths used by qureader.py and sqreader.py
FORMATS = {
    "qu": {"scene": (0x0c, 8), "library": (0x1e8, 8), "size": 0x200},
    "sq": {"scene": (0x14, 16), "library": (0x170, 16), "size": 0x200},
}


def write_dat(path, offset, length, name, size):
    data = bytearray(size)
    data[offset:offset + length] = name.encode("utf-8")[:length].ljust(length, b"\0")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(bytes(data))


def show(fmt, folder, name, scenes, libraries=()):
    f = FORMATS[fmt]
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "SHOW.DAT"), "wb") as fh:
        fh.write(name.encode().ljust(16, b"\0") + bytes(f["size"] - 16))
    with open(os.path.join(folder, "NVDATA.DAT"), "wb") as fh:
        fh.write(bytes(f["size"]))
    for num, scene_name in scenes:
        write_dat(os.path.join(folder, f"SCENE{num:03d}.DAT"), *f["scene"], scene_name, f["size"])
    for lib_file, lib_name in libraries:
        write_dat(os.path.join(folder, lib_file), *f["library"], lib_name, f["size"])


def scene(fmt, path, name):
    write_dat(path, *FORMATS[fmt]["scene"], name, FORMATS[fmt]["size"])


def library(fmt, path, name):
    write_dat(path, *FORMATS[fmt]["library"], name, FORMATS[fmt]["size"])


def build(fmt, top, mixer_dir, names):
    base = os.path.join(ROOT, top, mixer_dir)
    shows = os.path.join(base, "SHOWS")

    # Contiguous scenes 0-5, plus libraries inside the show
    show(fmt, os.path.join(shows, "SHOW0000"), names["main"],
         [(0, "Preshow"), (1, "Intro"), (2, "Act1 Sc1"), (3, "Act1 Sc2"), (4, "Interval"), (5, "Act2 Sc1")],
         [("LIB0000.DAT", "Vox EQ"), ("LIB0001.DAT", "Kick Gate")])

    # Gaps in numbering (tests "keep gaps" vs "renumber sequentially"),
    # listed out of order on disk to check sorting
    show(fmt, os.path.join(shows, "SHOW0001"), names["gaps"],
         [(42, "Encore"), (3, "Soundchk"), (10, "Opener"), (11, "Ballad"), (20, "Closer")])

    # Only one scene: Reorder should say there are fewer than two scenes
    show(fmt, os.path.join(shows, "SHOW0002"), names["single"], [(1, "Only one")])

    # Empty show
    show(fmt, os.path.join(shows, "SHOW0003"), names["empty"], [])

    # Big show near the top of the scene range (long list, 3-digit numbers)
    show(fmt, os.path.join(shows, "SHOW0004"), names["big"],
         [(n, f"Cue {n}") for n in range(90, 100)] + [(150, "Cue 150"), (299, "Last")])

    # Show folder outside SHOWS (scanner also checks the top level)
    show(fmt, os.path.join(base, "SHOW0099"), names["loose"], [(1, "Loose A"), (2, "Loose B")])

    # Standalone libraries and scenes: saved on the mixer outside any show,
    # to be combined into a show later or recalled directly
    library(fmt, os.path.join(base, "LIBRARY", "LIB0100.DAT"), "Shared PEQ")
    library(fmt, os.path.join(base, "LIBRARY", "LIB0101.DAT"), "Shared Comp")
    scene(fmt, os.path.join(base, "SCENES", "SCENE001.DAT"), "Wedding")
    scene(fmt, os.path.join(base, "SCENES", "SCENE002.DAT"), "Festival")

    # Standalone scene / library sitting loose in the mixer folder itself
    # (the scanner also picks these up)
    scene(fmt, os.path.join(base, "SCENE007.DAT"), "Root Scn")
    library(fmt, os.path.join(base, "LIB0007.DAT"), "Root Lib")


def main():
    if os.path.exists(ROOT):
        shutil.rmtree(ROOT)
    build("qu", "Qu USB stick", "AHQU", {
        "main": "Demo Musical", "gaps": "Gig Gaps", "single": "One Scene",
        "empty": "Empty Show", "big": "Big Show", "loose": "Loose Show"})
    build("sq", "SQ USB stick", "AHSQ", {
        "main": "SQ Musical", "gaps": "SQ Gig Gaps", "single": "SQ One Scene",
        "empty": "SQ Empty", "big": "SQ Big Show", "loose": "SQ Loose Show"})
    print(f"Demo files written to {ROOT}")


if __name__ == "__main__":
    main()
