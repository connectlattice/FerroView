# SPDX-License-Identifier: GPL-3.0-only
"""Run with: python -m unittest discover -s tests"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fe_colors import PALETTES, contrast_on_white, curve_colors      # noqa: E402
from fe_core import (DataError, Options, load_file, process, pulse_train, pulse_vs_time,      # noqa: E402
                     tester_area_um2)

DEMO = ROOT / "demo"


def demo(name):
    m = load_file(DEMO / f"demo_synthetic_{name}.dat")[0]
    return m, process(m, m.file_area_um2, m.file_thickness_nm)


class Reading(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.lines = (DEMO / "demo_synthetic_PUND_A.dat").read_text().split("\n")
        self.header = next(i for i, x in enumerate(self.lines) if x.startswith("Time"))
        self.expected = demo("PUND_A")[1].params

    def same(self, name, text=None, encoding="utf-8"):
        path = Path(self.dir.name) / name
        if text is not None:
            path.write_text(text, encoding=encoding)
        got = process(load_file(path)[0], 1256.64, 60).params
        for k, v in self.expected.items():
            self.assertAlmostEqual(got[k], v, delta=1e-4 * max(1, abs(v)), msg=k)

    def test_text_formats(self):
        self.same("a.csv", "\n".join(self.lines).replace("\t", ","))
        self.same("b.csv", "\n".join(x.replace("\t", ";").replace(".", ",") if i > self.header else x.replace("\t", ";")
                                     for i, x in enumerate(self.lines)))
        self.same("c.txt", "\n".join(self.lines).replace("\t", "  "))
        self.same("d.dat", "\n".join(self.lines), "utf-16")

    def test_excel(self):
        from openpyxl import Workbook
        wb = Workbook()
        for i, x in enumerate(self.lines):
            wb.active.append([float(c) if i > self.header and c else c for c in x.split("\t")])
        wb.save(Path(self.dir.name) / "a.xlsx")
        self.same("a.xlsx")

    def test_summary_table_is_not_data(self):
        """aixACCT files can start with a results table whose columns also contain "Time [s]"."""
        extra = "PulseResult\n\nTable 1\nIndex [1]\t" + "\t".join(f"Write Pulse Time {i} [s]" for i in range(20)) + "\n"
        extra += "\t".join(["9.9"] * 21) + "\n\n"
        self.same("e.dat", extra + "\n".join(self.lines))

    def test_empty_cells_do_not_shift_columns(self):
        rows = list(self.lines)
        for i in range(len(rows) - 41, len(rows) - 1):
            c = rows[i].split("\t")
            if len(c) == 16:
                rows[i] = "\t".join([""] * 4 + c[4:])
        path = Path(self.dir.name) / "f.dat"
        path.write_text("\n".join(rows))
        self.assertLess(np.nanmin(load_file(path)[0].sets[2].V), -38)

    def test_wrong_files(self):
        for text in ("hello\nworld", "Time [s]\tV [V]\n1\t2\n3\t4", "LeakageResult\nx"):
            path = Path(self.dir.name) / "bad.dat"
            path.write_text(text)
            self.assertRaises(DataError, load_file, path)


class Values(unittest.TestCase):
    """The demo files are made from known parameters."""
    def test_pund(self):
        m, r = demo("PUND_A")
        self.assertEqual(m.kind, "PUND")
        self.assertAlmostEqual(r.params["TwoPr_uC_cm2"], 230, delta=6)
        self.assertAlmostEqual(r.params["Ec_pos_MV_cm"], 4.6, delta=0.05)
        self.assertAlmostEqual(r.params["Ec_neg_MV_cm"], -4.6 * 0.96, delta=0.05)
        self.assertAlmostEqual(r.params["EJpeak_pos_MV_cm"], 4.6, delta=0.15)

    def test_no_point_is_lost_when_time_is_rounded(self):
        m, _ = demo("PUND_A")
        for pulse in m.sets:
            t, _ = pulse_vs_time(pulse, "I")
            self.assertEqual(t.size, 281)
            np.testing.assert_allclose(t, np.linspace(0, 70e-6, 281), atol=1e-12)
        t, y, regions = pulse_train(m, "V", 5)
        self.assertEqual(len(regions), 4)
        self.assertEqual(np.isnan(y).sum(), 15)

    def test_area(self):
        m, _ = demo("PUND_A")
        r = process(m, 2000, 60)
        self.assertTrue(any("Area mismatch" in n for n in r.notes))
        fixed = process(m, 2000, 60, Options(rescale_area=True))
        self.assertAlmostEqual(fixed.params["TwoPr_uC_cm2"] / r.params["TwoPr_uC_cm2"], 1256.64 / 2000, places=4)
        m.meta = {}
        self.assertAlmostEqual(tester_area_um2(m)[0], 1256.64, delta=1)

    def test_wrong_pulse_order_is_reported(self):
        m, _ = demo("PUND_A")
        self.assertRaises(DataError, process, m, 1256.64, 60, Options(pulse_order="NDPU"))

    def test_dhm(self):
        m, r = demo("DHM")
        self.assertEqual((m.kind, m.count, m.conditions), ("DHM", 2, "1 kHz, 36 V"))
        self.assertAlmostEqual(r.params["Ec_pos_MV_cm"], 4.4, delta=0.1)
        for loop in (2, 3):
            other = process(m, 1256.64, 60, Options(dhm_loop=loop))
            self.assertAlmostEqual(other.params["TwoPr_uC_cm2"], r.params["TwoPr_uC_cm2"], delta=3)

    def test_endurance(self):
        m, r = demo("FM")
        self.assertEqual(m.kind, "FM")
        self.assertTrue(np.all(np.diff(r.cycles) > 0))
        np.testing.assert_allclose(r.series["2Pr"], m.columns["Pr+ [uC/cm2]"] - m.columns["Pr- [uC/cm2]"])
        np.testing.assert_allclose(r.series["Ec+"], m.columns["Vc+ [V]"] / 6)
        np.testing.assert_allclose(r.series["eps"], m.columns["Epsls [1]"], rtol=1e-5)

    def test_cv(self):
        m, r = demo("CV")
        self.assertEqual(m.kind, "CV")
        self.assertAlmostEqual(r.params["Epeak_pos_MV_cm"], 4, delta=0.3)
        self.assertAlmostEqual(r.params["Epeak_neg_MV_cm"], -4, delta=0.3)
        self.assertAlmostEqual(r.params["eps0"], 15.5, delta=0.3)
        self.assertEqual(r.notes, [])


class Colors(unittest.TestCase):
    def test_every_palette(self):
        for name, colors in PALETTES.items():
            for n in (1, 2, 7, 30):
                for spread in (False, True):
                    looks = curve_colors(colors, n, spread)
                    self.assertEqual(len(looks), n)
                    self.assertTrue(all(contrast_on_white(c) >= 1.06 for c, _ in looks), name)


class Program(unittest.TestCase):
    def test_newest_release(self):
        import app
        def release(tag, *files, draft=False):
            return {"tag_name": tag, "draft": draft, "assets": [{"name": f} for f in files]}
        self.assertGreater(app.version_key("v1.10"), app.version_key("1.9"))
        self.assertEqual(app.version_key("v2.0"), app.version_key("2"))
        self.assertIsNotNone(app.version_key(app.VERSION))
        found = app.newest_release([release("v1.9", "a.exe"), release("v1.10", "a.exe"), release("v3", "a.exe", draft=True),
                                    release("v2.0"), release("test", "a.exe")])       # v2.0 has no program yet
        self.assertEqual(found, "v1.10")
        self.assertIsNone(app.newest_release([]))

    def test_open_draw_and_export(self):
        import app
        app.self_test()


if __name__ == "__main__":
    unittest.main()
