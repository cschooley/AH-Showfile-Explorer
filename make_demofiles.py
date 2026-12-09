"""Generate fake Qu and SQ showfile trees in ./demofiles for testing the UI.

These are NOT real mixer files. Never load them onto a mixer.

Qu files follow the layout reverse engineered in qu-librarian (docs/FORMAT.md):
real sizes, A1 00 FE header with the scene/slot index, full-length names,
60 strip blocks with names / faders / mutes, FX slots, and valid checksums.
Everything else is zero. SQ files only have their name fields filled in.

Re-run at any time to reset demofiles to a known state:
    .venv/bin/python make_demofiles.py
"""
import os
import shutil
import struct

from fieldmap import qu_crc

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demofiles")

# Byte offsets / name lengths used by sqreader.py
FORMATS = {
    "sq": {"scene": (0x14, 16), "library": (0x170, 16), "size": 0x200},
}

# --- Qu layout (qu-librarian docs/FORMAT.md) ---------------------------------
QU_SCENE_SIZE, QU_LIB_SIZE = 25888, 0x200
QU_STRIP0, QU_STRIP_SZ, QU_NSTRIPS = 0x30, 0xC0, 60
QU_FX0, QU_FX_SZ = 0x2D34, 0x4A
CHANNEL_NAMES = ["Lead Vox", "Vox 2", "Vox 3", "Vox 4", "Kick", "Snare", "OH L", "OH R",
                 "Bass DI", "Gtr", "Keys L", "Keys R", "Pit 1", "Pit 2", "Choir L", "Choir R"]


def qu_header(index, kind=1, nvdata=False):
    return bytes([0xB5 if nvdata else 0xA1, 0x00, 0xFE, index, 0x03, 0x63, 0xE7, 0x11, kind, 0, 0, 0])


def qu_strip(buf, base, n, fader_db, muted, name):
    for band in range(4):  # PEQ gains at 0 dB
        struct.pack_into("<H", buf, base + band * 6, 0x8000)
    struct.pack_into("<H", buf, base + 0x7E, 0 if fader_db is None else 0x8000 + int(fader_db * 256))
    buf[base + 0x88] = 1 if muted else 0
    buf[base + 0x9C:base + 0xA6] = name.encode("latin-1")[:10].ljust(10, b"\0")
    buf[base + 0xB7] = n


def qu_scene_bytes(index, name, variant, nvdata=False, stale=b""):
    buf = bytearray(QU_SCENE_SIZE)
    buf[0:12] = qu_header(index, nvdata=nvdata)
    # Name field; the desk can leave bytes from an older, longer name after the NUL
    buf[0x0C:0x2C] = (name.encode("latin-1")[:14] + b"\0" + stale)[:32].ljust(32, b"\0")
    for n in range(QU_NSTRIPS):
        label = CHANNEL_NAMES[n] if n < len(CHANNEL_NAMES) else ""
        # Vary mutes and faders per scene so scenes differ like real cues
        muted = n >= 16 or (n + variant) % 3 == 0
        fader = None if n >= 24 else -10 + ((n * 7 + variant * 3) % 15)
        qu_strip(buf, QU_STRIP0 + n * QU_STRIP_SZ, n, fader, muted, label)
    for i, (kind, engine, fx_name) in enumerate(((2, 4, "Plate"), (2, 2, "Hall"), (1, 10, "Delay"), (2, 9, "ADT"))):
        base = QU_FX0 + i * QU_FX_SZ
        buf[base], buf[base + 1] = kind, engine
        buf[base + 2:base + 0x16] = fx_name.encode().ljust(20, b"\0")
    struct.pack_into("<I", buf, 0x651C, qu_crc(bytes(buf[0x0C:0x651C]), 0))
    return bytes(buf)


def qu_library_bytes(index, name, kind):
    buf = bytearray(QU_LIB_SIZE)
    buf[0:12] = qu_header(index, kind)
    qu_strip(buf, 0x0C, 0, 0, False, name[:10])
    buf[0x1E8:0x1FC] = name.encode("latin-1")[:20].ljust(20, b"\0")
    struct.pack_into("<I", buf, 0x1FC, qu_crc(bytes(buf[0x08:0x1FC]), 0x51))
    return bytes(buf)


def write_file(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def write_dat(path, offset, length, name, size):
    data = bytearray(size)
    data[offset:offset + length] = name.encode("utf-8")[:length].ljust(length, b"\0")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(bytes(data))


def show(fmt, folder, name, scenes, libraries=()):
    if fmt == "qu":
        write_file(os.path.join(folder, "SHOW.DAT"), name.encode()[:32].ljust(36, b"\0"))
        write_file(os.path.join(folder, "NVDATA.DAT"), qu_scene_bytes(0, "", 0, nvdata=True))
        for k, (num, scene_name) in enumerate(scenes):
            # One scene carries stale bytes after its name, as renamed scenes do on the desk
            stale = b"ld name" if scene_name == "Intro" else b""
            write_file(os.path.join(folder, f"SCENE{num:03d}.DAT"), qu_scene_bytes(num, scene_name, k, stale=stale))
        for lib_file, lib_name, *kind in libraries:
            index = int(lib_file[3:-4])
            write_file(os.path.join(folder, lib_file), qu_library_bytes(index, lib_name, (kind or [1])[0]))
        return
    f = FORMATS[fmt]
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "SHOW.DAT"), "wb") as fh:
        fh.write(name.encode().ljust(16, b"\0") + bytes(f["size"] - 16))
    with open(os.path.join(folder, "NVDATA.DAT"), "wb") as fh:
        fh.write(bytes(f["size"]))
    for num, scene_name in scenes:
        write_dat(os.path.join(folder, f"SCENE{num:03d}.DAT"), *f["scene"], scene_name, f["size"])
    for lib_file, lib_name, *_kind in libraries:
        write_dat(os.path.join(folder, lib_file), *f["library"], lib_name, f["size"])


def scene(fmt, path, name):
    if fmt == "qu":
        write_file(path, qu_scene_bytes(int(os.path.basename(path)[5:8]), name, 1))
    else:
        write_dat(path, *FORMATS[fmt]["scene"], name, FORMATS[fmt]["size"])


def library(fmt, path, name, kind=1):
    if fmt == "qu":
        write_file(path, qu_library_bytes(int(os.path.basename(path)[3:-4]), name, kind))
    else:
        write_dat(path, *FORMATS[fmt]["library"], name, FORMATS[fmt]["size"])


def lib(fmt, n):
    """Library filename: Qu uses LIBnnn.DAT."""
    return f"LIB{n:03d}.DAT" if fmt == "qu" else f"LIB{n:04d}.DAT"


def build(fmt, top, mixer_dir, names):
    base = os.path.join(ROOT, top, mixer_dir)
    shows = os.path.join(base, "SHOWS")

    # Contiguous scenes 0-5, plus libraries inside the show
    show(fmt, os.path.join(shows, "SHOW0000"), names["main"],
         [(0, "Preshow"), (1, "Intro"), (2, "Act1 Sc1"), (3, "Act1 Sc2"), (4, "Interval"), (5, "Act2 Sc1")],
         [(lib(fmt, 1), "Vox EQ", 1), (lib(fmt, 2), "Kick Gate", 2), (lib(fmt, 3), "Lead Vox Comp", 4),
          (lib(fmt, 4), "Choir Bus", 5)])

    # Gaps in numbering (tests "keep gaps" vs "renumber sequentially"),
    # listed out of order on disk to check sorting
    show(fmt, os.path.join(shows, "SHOW0001"), names["gaps"],
         [(42, "Encore"), (3, "Soundchk"), (10, "Opener"), (11, "Ballad"), (20, "Closer")])

    # Only one scene: Reorder should say there are fewer than two scenes
    show(fmt, os.path.join(shows, "SHOW0002"), names["single"], [(1, "Only one")])

    # Empty show
    show(fmt, os.path.join(shows, "SHOW0003"), names["empty"], [])

    # Big show running up to the mixer's last scene (Qu: 0-99, SQ: 0-299),
    # so there is no room to space it out further
    top = {"qu": [], "sq": [(150, "Cue 150"), (299, "Last")]}[fmt]
    show(fmt, os.path.join(shows, "SHOW0004"), names["big"],
         [(n, f"Cue {n}") for n in range(90, 100)] + top)

    # Show folder outside SHOWS (scanner also checks the top level)
    show(fmt, os.path.join(base, "SHOW0099"), names["loose"], [(1, "Loose A"), (2, "Loose B")])

    # Standalone libraries and scenes: saved on the mixer outside any show,
    # to be combined into a show later or recalled directly
    library(fmt, os.path.join(base, "LIBRARY", lib(fmt, 10)), "Shared PEQ", 1)
    library(fmt, os.path.join(base, "LIBRARY", lib(fmt, 11)), "Shared Comp", 4)
    scene(fmt, os.path.join(base, "SCENES", "SCENE001.DAT"), "Wedding")
    scene(fmt, os.path.join(base, "SCENES", "SCENE002.DAT"), "Festival")

    # Standalone scene / library sitting loose in the mixer folder itself
    # (the scanner also picks these up)
    scene(fmt, os.path.join(base, "SCENE007.DAT"), "Root Scn")
    library(fmt, os.path.join(base, lib(fmt, 7)), "Root Lib", 2)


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
