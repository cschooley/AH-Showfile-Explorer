"""Tests for scene reordering and Qu field maps.

Run from the repo root:
    .venv/bin/python -m unittest discover tests

Uses generated files only. To also check against a real Qu show (read-only copy is made):
    QU_SHOW=realshows/AHQU_10-31/AHQU/SHOWS/SHOW0001 .venv/bin/python -m unittest discover tests
"""
import os
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fieldmap as fm  # noqa: E402
import scene_reorder as sr  # noqa: E402
from qureader import QuReader  # noqa: E402


def qu_scene(index, name):
    """Minimal Qu-style scene: real header, name, valid checksum."""
    buf = bytearray(25888)
    buf[0:12] = bytes([0xA1, 0x00, 0xFE, index, 0x03, 0x63, 0xE7, 0x11, 1, 0, 0, 0])
    buf[0x0C:0x2C] = name.encode().ljust(32, b"\0")
    struct.pack_into("<I", buf, 0x651C, fm.qu_crc(bytes(buf[0x0C:0x651C]), 0))
    return bytes(buf)


def plain_scene(name):
    """Name-only file without a Qu header (like the SQ demo files)."""
    data = bytearray(64)
    data[0x0C:0x14] = name.encode().ljust(8, b"\0")
    return bytes(data)


class ShowCase(unittest.TestCase):
    def make_show(self, scenes, qu=True):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        folder = os.path.join(self.root, "SHOW0000")
        os.makedirs(folder)
        with open(os.path.join(folder, "SHOW.DAT"), "wb") as f:
            f.write(b"Test".ljust(36, b"\0"))
        for num, name in scenes:
            with open(os.path.join(folder, f"SCENE{num:03d}.DAT"), "wb") as f:
                f.write(qu_scene(num, name) if qu else plain_scene(name))
        return folder

    def state(self, folder):
        out = {}
        for f in sorted(os.listdir(folder)):
            if f.startswith("SCENE"):
                with open(os.path.join(folder, f), "rb") as fh:
                    d = fh.read()
                out[f] = (d[0x0C:0x2C].split(b"\0")[0].decode(), d[3])
        return out


class TestReorder(ShowCase):
    def test_sorted_on_read(self):
        show = QuReader.read_show(self.make_show([(9, "D"), (1, "A"), (5, "C"), (2, "B")]))
        self.assertEqual([s.name for s in show.scenes], ["A", "B", "C", "D"])
        self.assertEqual(show.max_scene_number, 99)

    def test_reverse_keeps_gaps_and_rewrites_index(self):
        folder = self.make_show([(1, "A"), (2, "B"), (5, "C"), (9, "D")])
        show = QuReader.read_show(folder)
        sr.apply_plan(sr.plan_reorder(list(reversed(show.scenes))))
        self.assertEqual(self.state(folder), {"SCENE001.DAT": ("D", 1), "SCENE002.DAT": ("C", 2),
                                              "SCENE005.DAT": ("B", 5), "SCENE009.DAT": ("A", 9)})

    def test_checksums_stay_valid(self):
        folder = self.make_show([(0, "A"), (1, "B"), (2, "C")])
        show = QuReader.read_show(folder)
        sr.apply_plan(sr.plan_reorder(list(reversed(show.scenes)), mode=sr.SPACED, gap=3))
        fmap = fm.load_map("qu", "scene")
        for f in os.listdir(folder):
            if f.startswith("SCENE"):
                with open(os.path.join(folder, f), "rb") as fh:
                    self.assertEqual(fm.verify_checksum(fmap, fh.read())[0], "ok", f)

    def test_sequential_and_spaced(self):
        folder = self.make_show([(1, "A"), (2, "B"), (3, "C")])
        show = QuReader.read_show(folder)
        sr.apply_plan(sr.plan_reorder(show.scenes, mode=sr.SPACED, gap=2))
        self.assertEqual(self.state(folder), {"SCENE001.DAT": ("A", 1), "SCENE004.DAT": ("B", 4),
                                              "SCENE007.DAT": ("C", 7)})
        show = QuReader.read_show(folder)
        sr.apply_plan(sr.plan_reorder(show.scenes, mode=sr.SEQUENTIAL))
        self.assertEqual(self.state(folder), {"SCENE001.DAT": ("A", 1), "SCENE002.DAT": ("B", 2),
                                              "SCENE003.DAT": ("C", 3)})

    def test_noop_and_limit(self):
        show = QuReader.read_show(self.make_show([(1, "A"), (2, "B")]))
        self.assertEqual(sr.plan_reorder(show.scenes), [])
        with self.assertRaises(ValueError):
            sr.plan_reorder(show.scenes, mode=sr.SPACED, gap=99, max_number=99)

    def test_non_qu_files_untouched(self):
        folder = self.make_show([(1, "A"), (2, "B")], qu=False)
        show = QuReader.read_show(folder)
        sr.apply_plan(sr.plan_reorder(list(reversed(show.scenes))))
        # No A1 00 FE header: only the filenames change, byte 3 stays 0
        self.assertEqual(self.state(folder), {"SCENE001.DAT": ("B", 0), "SCENE002.DAT": ("A", 0)})

    def test_rollback_restores_names_and_bytes(self):
        folder = self.make_show([(0, "A"), (1, "B"), (2, "C"), (3, "D")])
        show = QuReader.read_show(folder)
        before = {f: open(os.path.join(folder, f), "rb").read() for f in os.listdir(folder)}
        plan = sr.plan_reorder(list(reversed(show.scenes)))
        real, calls = os.rename, [0]

        def flaky(a, b):
            calls[0] += 1
            if calls[0] == len(plan) + 2:  # fail during the second phase
                raise OSError("boom")
            real(a, b)

        os.rename = flaky
        try:
            with self.assertRaises(OSError):
                sr.apply_plan(plan)
        finally:
            os.rename = real
        after = {f: open(os.path.join(folder, f), "rb").read() for f in os.listdir(folder)}
        self.assertEqual(after, before)

    def test_backup(self):
        import zipfile
        folder = self.make_show([(0, "A"), (1, "B")])
        z = sr.backup_show(folder, os.path.join(self.root, "bk"))
        self.assertEqual(len(zipfile.ZipFile(z).namelist()), 3)


class TestFieldMap(unittest.TestCase):
    def test_qu_crc_and_rewrite(self):
        fmap = fm.load_map("qu", "scene")
        data = qu_scene(3, "Hello")
        self.assertEqual(fm.verify_checksum(fmap, data)[0], "ok")
        bad = data[:0x100] + b"\x01" + data[0x101:]
        self.assertEqual(fm.verify_checksum(fmap, bad)[0], "mismatch")
        self.assertEqual(fm.verify_checksum(fmap, fm.write_checksum(fmap, bad))[0], "ok")

    def test_library_type_conditions(self):
        fmap = fm.load_map("qu", "library")
        lib = bytearray(512)
        lib[0:12] = bytes([0xA1, 0x00, 0xFE, 2, 0x03, 0x63, 0xE7, 0x11, 6, 0, 0, 0])
        lib[0x0C], lib[0x0D] = 2, 9
        values = {f["name"]: fm.decode(f, bytes(lib)) for _, f in fm.expand_fields(fmap)}
        self.assertEqual(values["Library type"], "6 (FX)")
        self.assertEqual(values["FX engine"], "9 (ADT (MOD))")
        self.assertEqual(values["Strip Fader"], "(n/a for this file)")

    def test_checksum_search(self):
        import binascii
        data = bytearray(os.urandom(256))
        struct.pack_into("<I", data, 252, binascii.crc32(bytes(data[:252])))
        found = fm.search_checksums(bytes(data), 252, 4)
        self.assertTrue(any(c["algorithm"] == "crc32" for c in found))


@unittest.skipUnless(os.environ.get("QU_SHOW"), "set QU_SHOW to a real SHOWnnnn folder")
class TestRealShow(ShowCase):
    def test_reorder_real_copy(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        folder = os.path.join(self.root, "SHOW0000")
        shutil.copytree(os.environ["QU_SHOW"], folder)
        os.chmod(folder, 0o755)  # the source is kept read-only; the copy must be writable
        for f in os.listdir(folder):
            os.chmod(os.path.join(folder, f), 0o644)
        fmap = fm.load_map("qu", "scene")
        show = QuReader.read_show(folder)
        order = [show.scenes[2], show.scenes[0], show.scenes[1]] + show.scenes[3:]
        sr.apply_plan(sr.plan_reorder(order))
        for s in QuReader.read_show(folder).scenes:
            d = open(s.path, "rb").read()
            self.assertEqual(d[3], int(s.filename[5:8]))
            self.assertEqual(fm.verify_checksum(fmap, d)[0], "ok")


if __name__ == "__main__":
    unittest.main()
