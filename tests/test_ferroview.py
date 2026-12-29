# SPDX-License-Identifier: GPL-3.0-only
"""Run with: python -m unittest discover -s tests"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fe_colors import PALETTES, contrast_on_white, curve_colors      # noqa: E402
from fe_core import (SWITCHED, DataError, Options, dhm_loops, load_file, process, pulse_train, pulse_vs_time,      # noqa: E402
                     tester_area_um2)

sys.path.insert(0, str(ROOT / "tests"))
import made_up      # noqa: E402

_folder = tempfile.TemporaryDirectory()
DEMO = Path(_folder.name)              # made-up files, see made_up.py


def setUpModule():
    made_up.write_all(DEMO)


def tearDownModule():
    _folder.cleanup()


def demo(name):
    m = load_file(DEMO / f"{name}.dat")[0]
    return m, process(m, m.file_area_um2, m.file_thickness_nm)


class Reading(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.lines = (DEMO / "PUND_A.dat").read_text().split("\n")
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


class Keithley(unittest.TestCase):
    """DHM, PUND and endurance files of a Keithley 4200A"""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def rows(self, name):
        import fe_split as ks
        book = ks.KeithleyFile(DEMO / f"Keithley_{name}.xlsx")
        return [[ks._text(c) for c in r] for r in book.rows(book.sheets[0])]

    def write(self, name, rows, sep="\t"):
        path = self.dir / name
        path.write_text("\n".join(sep.join(map(str, r)) for r in rows), encoding="utf-8")
        return path

    def wave(self, name, t, V, I, head=("VMeasCh1", "IMeasCh1", "VMeasCh2", "IMeasCh2", "TimeOutput")):
        return self.write(name, [head, *([v, -i, 0, i, x] for x, v, i in zip(t, V, I))])

    def test_dhm_like_the_matlab_script(self):
        path = DEMO / "Keithley_DHM.xlsx"
        m = load_file(path)[0]
        r = process(m, 1256.64, 10)
        self.assertEqual((m.kind, m.conditions, m.file_area_um2), ("DHM", "1 kHz, 3 V", 1256.64))
        rows = self.rows("DHM")
        V, I, _, t = (np.array([float(q[c]) for q in rows[1:]]) for c in range(1, 5))
        P = np.concatenate([[0], np.cumsum(np.diff(t) * (I[1:] + I[:-1]) / 2)]) / 1256.64e-8 * 1e6
        np.testing.assert_allclose(r.P, P - (P.max() + P.min()) / 2, atol=1e-9)
        np.testing.assert_allclose(r.E, V)                       # 10 nm: 1 V = 1 MV/cm
        np.testing.assert_allclose(r.J, I / 1256.64e-8)
        self.assertAlmostEqual(r.params["TwoPr_uC_cm2"], 38, delta=0.6)
        self.assertAlmostEqual(process(m, 2 * 1256.64, 10).params["TwoPr_uC_cm2"], r.params["TwoPr_uC_cm2"] / 2, places=6)

    def test_pund_agrees_with_the_keithley(self):
        m = load_file(DEMO / "Keithley_PUND.xlsx")[0]
        r = process(m, 1256.64, 10)
        self.assertEqual((m.kind, len(m.sets), m.conditions), ("PUND", 4, "3 V, 250 µs rise"))
        qsw = float(m.meta["Qsw [C]"]) * 1e6 / 1256.64e-8
        self.assertAlmostEqual(r.params["TwoPr_uC_cm2"], qsw, delta=0.01 * qsw)
        self.assertAlmostEqual(r.params["Ec_pos_MV_cm"], 1.35, delta=0.05)
        t, v, regions = pulse_train(m, "V", 4)
        self.assertAlmostEqual(regions[1][0] - regions[0][1], 1e-4, delta=3e-6)          # the real wait between the pulses

    def test_endurance_needs_only_the_area(self):
        m = load_file(DEMO / "Keithley_Endurance.txt")[0]
        r = process(m, 1256.64, None)
        self.assertEqual((m.kind, m.needs_thickness), ("FM", False))
        np.testing.assert_allclose(r.series["2Pr"], m.columns["Qsw [C]"] * 1e6 / 1256.64e-8)
        np.testing.assert_allclose(r.series["Pr+"] - r.series["Pr-"], r.series["2Pr"], rtol=1e-4)
        lines = [x.split("\t") for x in (DEMO / "Keithley_Endurance.txt").read_text().splitlines()[2:]]
        old = ["Cycles", *(f"{x}_C" for x in lines[0][1:9]), "Psw_export_C", "Qsw_export_C", *(f"Other{k}" for k in range(6)), "ElectrodeArea_um2"]
        m2 = load_file(self.write("old.csv", [old, *(q + [1] * 6 + [1256.64] for q in lines[1:])], ","))[0]
        self.assertEqual((m2.kind, m2.file_area_um2), ("FM", 1256.64))
        np.testing.assert_allclose(process(m2, 1256.64, None).series["2Pr"], r.series["2Pr"])
        lines[3][0] = "1"
        with self.assertRaises(DataError):
            load_file(self.write("bad.txt", lines))

    def test_text_and_split_files(self):
        import fe_split as ks
        for name in ("DHM", "PUND"):
            path = self.dir / f"{name}.xlsx"
            path.write_bytes((DEMO / f"Keithley_{name}.xlsx").read_bytes())
            want = process(load_file(path)[0], 1256.64, 10)
            book = ks.KeithleyFile(path)
            self.assertTrue(book.save(book.sheets[0]))
            files = [book.target(book.sheets[0]), self.write(f"{name}.txt", self.rows(name)), self.write(f"{name}.csv", self.rows(name), ",")]
            for f in files:
                got = process(load_file(f)[0], 1256.64, 10)
                self.assertEqual({k: round(v, 6) for k, v in got.params.items()}, {k: round(v, 6) for k, v in want.params.items()})
                self.assertEqual(got.notes, want.notes)          # the saved Qsw is not lost

    def test_pmu_files_and_kinetics(self):
        import fe_keithley as kd
        t = np.linspace(0, 1, 1001) * 1e-3
        loop = 3 * np.interp(t, np.array([0, .25, .75, 1]) * 1e-3, [0, 1, -1, 0])
        I = np.gradient(np.tanh(np.maximum.accumulate(loop) - 1.5), t) * 1e-9 + np.gradient(loop, t) * 1e-10
        I[t > 5e-4] = -I[t <= 5e-4][-1:0:-1][:np.sum(t > 5e-4)][::-1]
        a = load_file(self.wave("a.txt", t, loop, I))[0]
        b = load_file(self.wave("b.txt", t, loop, -I))[0]        # current of the other polarity
        self.assertEqual((a.kind, b.kind), ("DHM", "DHM"))
        np.testing.assert_allclose(a.sets[0].P, b.sets[0].P, atol=1e-12)
        self.assertIn("reversed", b.notes[0])
        def pulses(*signs):
            x, y = [0], [0]
            for s in signs:
                x += [x[-1] + 1, x[-1] + 1.2, x[-1] + 3, x[-1] + 3.2]
                y += [0, s, s, 0]
            u = np.linspace(0, x[-1] + 1, 2001)
            return u * 1e-6, 3 * np.interp(u, x, y)
        for signs in ((-1, 1, 1), (1, 1), (-1, 1), (-1, 1, 1, 1)):                      # pre-pole, write, reads
            u, v = pulses(*signs)
            f = self.wave("k.txt", u, v, np.gradient(v, u) * 1e-15)
            self.assertIsNone(kd.load(f, strict=False), signs)
            with self.assertRaisesRegex(DataError, "Kinetics"):
                load_file(f)
        for signs, order in (((1, 1, -1, -1), "PUND"), ((-1, 1, 1, -1, -1), "PUND"), ((-1, -1, 1, 1), "NDPU")):
            u, v = pulses(*signs)
            m = load_file(self.wave("p.txt", u, v, np.gradient(v, u) * 1e-15))[0]
            self.assertEqual((m.kind, len(m.sets)), ("PUND", 4), signs)
            process(m, 100, 10, Options(pulse_order=order))

    def test_many_sheets(self):
        from openpyxl import Workbook
        wb = Workbook()
        wb.remove(wb.active)
        for n, name in enumerate(("DHM", "PUND", "DHM"), 1):
            ws = wb.create_sheet(f"Run{n}")
            for r in self.rows(name):
                ws.append([float(c) if i and c and c[0] in "-0123456789" else c for i, c in enumerate(r)])
        wb.create_sheet("Run4").append(["Vforce", "Imeas", "Time"])
        wb.save(self.dir / "all.xlsx")
        found = load_file(self.dir / "all.xlsx")
        self.assertEqual([(m.label, m.kind) for m in found], [("all_Run1", "DHM"), ("all_Run2", "PUND"), ("all_Run3", "DHM")])
        self.assertIn("Run4 was left out", found[0].notes[-1])

    def test_unknown_wide_table_is_not_pund(self):
        rows = [[f"x{c}" for c in range(18)], *([r + c for c in range(18)] for r in range(30))]
        with self.assertRaises(DataError):
            load_file(self.write("wide.csv", rows, ","))


class Values(unittest.TestCase):
    """The files of made_up.py are made from known parameters."""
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
        """The area and the thickness of the user replace those of the file in every value"""
        for name in ("PUND_A", "DHM"):
            m, r = demo(name)
            twice, thick = process(m, 2 * 1256.64, 60), process(m, 1256.64, 120)
            self.assertIn("with your electrode area, 2513.28 µm². The tester used 1256.64 µm²", " ".join(twice.notes))
            for k in ("Pr_pos_uC_cm2", "Pr_neg_uC_cm2", "TwoPr_uC_cm2", "Jpeak_pos_A_cm2"):
                self.assertAlmostEqual(twice.params[k], r.params[k] / 2, places=4)
                self.assertAlmostEqual(thick.params[k], r.params[k], places=4)
            for k in ("Ec_pos_MV_cm", "Ec_neg_MV_cm", "EJpeak_pos_MV_cm"):
                self.assertAlmostEqual(twice.params[k], r.params[k], places=6)
                self.assertAlmostEqual(thick.params[k], r.params[k] / 2, places=6)
            self.assertFalse(any("your" in n for n in r.notes))
        m, r = demo("CV")
        self.assertAlmostEqual(process(m, 2 * 1256.64, 120).params["eps0"], r.params["eps0"], places=6)       # C·d/A
        self.assertAlmostEqual(process(m, 1256.64, 120).params["eps0"], 2 * r.params["eps0"], places=6)
        self.assertAlmostEqual(process(m, 1256.64, 120).params["Epeak_pos_MV_cm"], r.params["Epeak_pos_MV_cm"] / 2, places=6)
        m, r = demo("FM")
        np.testing.assert_allclose(process(m, 2 * 1256.64, 60).series["Pr+"], r.series["Pr+"] / 2)
        m = demo("PUND_A")[0]
        m.meta = {}                                                          # the area is not in the header: from P and I
        self.assertAlmostEqual(tester_area_um2(m)[0], 1256.64, delta=1)

    def test_wrong_pulse_order_is_reported(self):
        m, _ = demo("PUND_A")
        self.assertRaises(DataError, process, m, 1256.64, 60, Options(pulse_order="NDPU"))

    def test_dhm(self):
        m, r = demo("DHM")
        self.assertEqual((m.kind, m.count, m.conditions), ("DHM", 2, "1 kHz, 36 V"))
        self.assertAlmostEqual(r.params["Ec_pos_MV_cm"], 4.4, delta=0.1)
        self.assertEqual((r.loop, dhm_loops(m)), ("AC", ["AC", "A", "C"]))
        for loop, k in (("A", 1), ("C", 2)):                                 # as the tester saved them
            other = process(m, 1256.64, 60, Options(dhm_loop=loop))
            self.assertEqual(other.loop, loop)
            self.assertAlmostEqual(other.params["TwoPr_uC_cm2"], r.params["TwoPr_uC_cm2"], delta=3)
            np.testing.assert_allclose(other.P_pos, m.sets[k].P)
        self.assertEqual(process(m, 1256.64, 60, Options(dhm_loop="CB")).loop, "AC")          # not in this file: the first one is shown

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

    def test_nature_colors(self):
        self.assertEqual([c for c, _ in curve_colors(PALETTES["Nature (NPG)"], 10)],
                         ["#E64B35", "#4DBBD5", "#00A087", "#3C5488", "#F39B7F", "#8491B4", "#91D1C2", "#DC0000", "#7E6148", "#B09C85"])


class Symbols(unittest.TestCase):
    """Line, scatter, and line + symbol: fe_plots.Mark"""
    def curves(self, ax):
        return [x for x in ax.get_lines() if hasattr(x, "fv_symbol") and len(x.get_xdata())]

    def test_table_of_symbols(self):
        """All symbols of the table can be drawn, and what is inside does not change their size"""
        import fe_plots as pp
        self.assertEqual((len(pp.SHAPES), len(pp.FILLS), len(pp.STROKES)), (10, 11, 5))

        def size(shape, fill):
            m = pp.symbol(shape, fill)
            parts = [m.get_path().transformed(m.get_transform())]
            if m.get_alt_path() is not None:                                    # the empty half
                parts.append(m.get_alt_path().transformed(m.get_alt_transform()))
            v = np.concatenate([x for p in parts for x in p.to_polygons(closed_only=False)])
            return np.ptp(v, axis=0)
        for shape in pp.SHAPES:
            for fill in pp.FILLS:
                np.testing.assert_allclose(size(shape, fill), size(shape, "solid"), atol=0.02, err_msg=f"{shape} {fill}")
                self.assertNotEqual(pp.partner(shape, fill), (shape, fill))
        for shape in pp.STROKES:
            self.assertAlmostEqual(max(size(shape, "solid")), 1, delta=0.05, msg=shape)
            self.assertNotEqual(pp.partner(shape, "solid")[0], shape)
        self.assertEqual([pp.next_symbol("s", i) for i in (0, 1, 2, 10)], ["s", "o", "^", "s"])

    def test_line_scatter_and_both(self):
        import fe_plots as pp
        r = process(load_file(DEMO / "Keithley_DHM.xlsx")[0], 1256.64, 10)
        for plot in ("line", "scatter", "both"):
            st = pp.Style(marks={"loop": pp.Mark(plot, "s", "open", size=7, edge=0.5, width=2.5)})
            for x in self.curves(pp.loop_figure(r, st, "P").axes[0]):
                self.assertEqual(x.get_linestyle() == "None", plot == "scatter")
                self.assertEqual(x.fv_symbol, ("", "") if plot == "line" else ("s", "open"))
                self.assertEqual(x.get_linewidth(), 2.5)
                if plot != "line":
                    self.assertEqual((x.get_markersize(), x.get_markeredgewidth(), x.get_markerfacecolor()), (7, 0.5, "white"))
                    self.assertEqual(x.get_markevery() is None, plot == "scatter")        # every point in a scatter plot, fewer on a line
        x = self.curves(pp.loop_figure(r, pp.Style(marks={"loop": pp.Mark("both", every=5)}), "P").axes[0])[0]
        self.assertEqual(x.get_markevery(), 5)
        self.assertEqual({x.fv_symbol for x in self.curves(pp.loop_figure(r, pp.Style(), "P").axes[0])}, {("", "")})          # the usual look: a line

    def test_partners_stay_apart(self):
        """Pr+ and Pr−, Psw and Pnsw, P and J of one file have the same color: symbols or dashes tell them apart"""
        import fe_plots as pp
        e = process(load_file(DEMO / "Keithley_Endurance.txt")[0], 1256.64, None)
        r = process(load_file(DEMO / "Keithley_DHM.xlsx")[0], 1256.64, 10)
        for plot in ("line", "scatter", "both"):
            for symbol, fill in (("o", "solid"), ("D", "open"), ("+", "solid"), ("h", "top")):
                m = pp.Mark(plot, symbol, fill, every=1)
                a, b, *_ = self.curves(pp.endurance_figure([("A", e), ("B", e)], pp.Style(marks={"fm": m}), "Psw").axes[0])
                self.assertNotEqual((a.fv_symbol, a.get_linestyle()), (b.fv_symbol, b.get_linestyle()))
                fig = pp.overlay_figure([("A", r), ("B", r)], pp.Style(marks={"loop": m}), "both")
                a, b = (self.curves(ax)[0] for ax in fig.axes)
                self.assertNotEqual((a.fv_symbol, a.get_linestyle()), (b.fv_symbol, b.get_linestyle()))

    def test_fits_stay_lines(self):
        """Measured data are always symbols and fits always solid lines"""
        import fe_fit as ff
        import fe_plots as pp
        c = ff.prepare(ff.load(DEMO / "Processed_kinetics.xlsx")[0])
        for plot in ("line", "scatter", "both"):
            data, fit = self.curves(pp.fit_figure([("A", c)], pp.Style(marks={"fit": pp.Mark(plot, "^")}), "fit", "NLS").axes[0])
            self.assertEqual((data.get_linestyle(), data.fv_symbol[0], fit.get_linestyle(), fit.fv_symbol[0]), ("None", "^", "-", ""))


class KineticsData(unittest.TestCase):
    def pulse(self, d, k, width, q, prepole=False, clip=None, volts=-4.0, tail=0.0):
        """A text file whose Read 1 has q coulomb more than Read 2. Square reads with a pre-pole, else triangles."""
        import numpy as np
        import fe_split as ks
        dt, edge, flat = 2e-8, 1e-6, 8e-6 if prepole else 0
        n = round((2 * edge + flat) / dt)
        x = np.arange(n) * dt
        v = volts * np.clip(np.minimum(x / edge, (2 * edge + flat - x) / edge), 0, 1)
        peak = np.exp(-((x - 0.7e-6) / 1e-7) ** 2 / 2)
        peak *= q / (peak.sum() * dt)
        base = np.gradient(v, dt) * 1e-12 * np.sign(volts)
        t0, rows = 2e-5 + width, []
        parts = [(0.0, v, base)] if prepole else []
        parts += [(t0, v, base + peak + tail * (x > 2e-6)), (t0 + 2 * n * dt, v, base)]
        for start, volt, i in parts:
            if clip:
                i = np.clip(i, -clip, clip)
            rows += zip(volt, i * np.sign(volts) * 1.0, 0 * volt, -i * np.sign(volts), start + x)
        path = d / f"X_Run{k}.txt"
        path.write_text(f"{ks.TITLE}\n# Sheet: Run{k}\n# Write voltage (V): 2.6\n# Write width (s): {width!r}\n# Waveform: X\n"
                        "VMeasCh1\tIMeasCh1\tVMeasCh2\tIMeasCh2\tTimeOutput\n"
                        + "".join("\t".join(repr(float(c)) for c in r) + "\n" for r in rows), encoding="utf-8")
        return path

    def test_charge(self):
        import tempfile
        from pathlib import Path
        import fe_kinetics as fk
        charges = {1e-7: 1e-12, 1e-5: 4e-12, 1e-6: 3e-12}
        for prepole in (False, True):
            for volts in (-4.0, 4.0):
                with tempfile.TemporaryDirectory() as d:
                    files = [self.pulse(Path(d), k, w, q, prepole, volts=volts) for k, (w, q) in enumerate(charges.items())]
                    m, = fk.group([fk.load_pulse(f) for f in files])
                    r = fk.process(m, 1000.0)
                    self.assertEqual(r.width.tolist(), [1e-7, 1e-6, 1e-5])
                    for got, want in zip(r.series["dQ"], (1e-3, 3e-3, 4e-3)):              # nC
                        self.assertAlmostEqual(got / want, 1, places=2)
                    self.assertAlmostEqual(r.series["dP"][-1], 4e-12 * 1e6 / 1000e-8, places=2)      # µC/cm²
                    self.assertAlmostEqual(r.series["f"][-1], 1)
                    self.assertAlmostEqual(fk.process(m, 1000.0, full=0.8).series["f"][-1], 0.5, places=2)
                    self.assertNotIn("dP", fk.process(m).series)
                    self.assertAlmostEqual(r.series["P"][-1], r.series["dP"][-1] / 2)
                    files[0].write_text(files[0].read_text(encoding="utf-8").replace("# Waveform: X", "# Waveform: X\n# Read 1: changed"),
                                        encoding="utf-8")
                    self.assertEqual(len(fk.group([fk.load_pulse(f) for f in files])), 2)      # same name, other waveform

    def test_waveform_as_saved(self):
        import tempfile
        from pathlib import Path
        import numpy as np
        import fe_kinetics as fk
        with tempfile.TemporaryDirectory() as d:
            path = self.pulse(Path(d), 1, 1e-6, 4e-12, True)
            p = fk.load_pulse(path)
            w = fk.waveform(p)
            raw = np.loadtxt(path, skiprows=6, delimiter="\t")
            self.assertEqual((w.drive, len(w.gaps)), ("1", 2))            # after the pre-pole and between the reads
            for got, column in ((w.V["1"], 0), (w.I["1"], 1), (w.V["2"], 2), (w.I["2"], 3), (w.t, 4)):
                self.assertTrue(np.array_equal(got, raw[:, column]))
            t, y = fk.segments(w, w.I["2"])
            self.assertEqual(int(np.isnan(y).sum()), 2)
            self.assertTrue(np.array_equal(y[np.isfinite(y)], raw[:, 3]))
            one = path.with_name("Y_Run2.txt")                             # a file with a single pulse
            one.write_text("\n".join(path.read_text(encoding="utf-8").splitlines()[:450]) + "\n", encoding="utf-8")
            r = fk.process(fk.group([fk.load_pulse(one)])[0])
            self.assertEqual(r.pulses, [])
            self.assertIn("not found", r.notes[0])
            path.unlink()
            with self.assertRaises(fk.DataError):
                fk.waveform(p)

    def test_clipped_and_leaky(self):
        import tempfile
        import numpy as np
        from pathlib import Path
        import fe_kinetics as fk
        with tempfile.TemporaryDirectory() as d:
            p = fk.load_pulse(self.pulse(Path(d), 1, 1e-6, 4e-12, clip=6e-6))
            self.assertTrue(p.bad)
            self.assertIn("clipped", p.note)
            rng = np.random.default_rng(1)
            steady = np.r_[np.full(300, 5e-4), np.zeros(700)] + rng.normal(0, 5e-7, 1000)     # charging current of a square pulse
            self.assertFalse(fk._clipped(steady, None))
            self.assertTrue(fk._clipped(np.minimum(steady, 4.98e-4), None))
            leaky = [fk.load_pulse(self.pulse(Path(d), k, 1e-6 * k, 4e-12, True, tail=1e-6)) for k in (2, 3)]
            r = fk.process(fk.group(leaky)[0])
            self.assertTrue(any("leakage" in n for n in r.notes))
            r = fk.process(fk.group(leaky)[0], window_s=1.8e-6)
            self.assertFalse(any("leakage" in n for n in r.notes))
            self.assertAlmostEqual(r.series["dQ"][0], 4e-3, places=4)

    def test_widths_from_the_clock(self):
        import fe_split as ks
        book = ks.KeithleyFile(DEMO / "kinetics" / "HZO.xlsx")
        widths = ks.clock_widths([ks.look(*book.table(s)) for s in book.sheets], 1e-7)
        self.assertEqual(widths, made_up.WIDTHS)
        self.assertEqual(widths, [ks.read_info(book.target(s))[1] for s in book.sheets])


class SplitKeithley(unittest.TestCase):
    def test_widths(self):
        import fe_split as ks
        for text, seconds in (("100 ns", 1e-7), ("10us", 1e-5), ("10 µs", 1e-5), ("1 ms", 1e-3), ("1e-5 s", 1e-5), ("0,5 s", 0.5),
                              ("3", 3e-6), ("", None), ("-3", None), ("0", None), ("abc", None), ("10 V", None)):
            self.assertEqual(ks.parse_width(text), seconds, text)
        for s in (1e-7, 1e-5, 3.3e-6, 1e-3, 0.02, 1, 40):
            self.assertAlmostEqual(ks.parse_width(ks.show_width(s)) / s, 1, places=6)

    def test_width_from_gap(self):
        import fe_split as ks
        def sheet(width, ramp, prepole):
            t, v, now = [], [], 0.0
            def part(length, a, b, saved=True):
                nonlocal now
                n = round(length / 5e-9)
                if saved:
                    t.extend(now + k * 5e-9 for k in range(n))
                    v.extend(a + (b - a) * k / n for k in range(n))
                now += length
            def pulse(level, flat, edge, saved):
                part(edge, 0, level, saved), part(flat, level, level, saved), part(edge, level, 0, saved)
                part(1e-6, 0, 0, saved or prepole)
            pulse(-28, 5e-6, 1e-6, prepole)
            pulse(20, width, ramp, False)
            pulse(-28, 5e-6, 1e-6, True)
            pulse(-28, 5e-6, 1e-6, True)
            return ["VMeasCh1", "TimeOutput"], [list(x) for x in zip(v, t)]
        for width in (1e-7, 1e-6, 1.1e-4, 0.5):
            for ramp in (1e-7, 1e-6):
                volts, found, _ = ks.find_write(*sheet(width, ramp, True), ramp)
                self.assertIsNone(volts)                     # not in the file, so never invented
                self.assertAlmostEqual(found / width, 1, places=2)
        self.assertEqual(ks.find_write(*sheet(1e-6, 1e-7, False), 1e-7), (None, None, "only two read pulses"))
        self.assertEqual(ks.unwrap([1, 5, 20, 3.525, 8.525])[0], [1, 5, 20, 25, 30])      # clock of the 4200A
        self.assertEqual(ks.unwrap([20, 5, 1])[0], [20, 5, 1])

    def test_sweep_and_check(self):
        import fe_split as ks
        self.assertEqual(ks.sweep(1e-7, 1e-4, 4), [1e-7, 1e-6, 1e-5, 1e-4])
        self.assertEqual(ks.sweep(1e-6, 5e-6, 5, "Linear"), [1e-6, 2e-6, 3e-6, 4e-6, 5e-6])
        self.assertEqual(ks.sweep(1e-7, 1e-6, 4, ks.SPACINGS[3]), [1e-7, 2e-7, 5e-7, 1e-6])
        p = dict(rise=1e-3, width=1e-3, fall=1e-3, delay=1e-3)
        wave = {"before": 1e-3, "pulses": {"Pre-pole": p, "Write": dict(p, rise=1e-7, fall=1e-7), "Read 1": p}}
        irregular = [2e-7, 2.5e-7, 3e-7, 4e-7, 6e-7, 6e-7, 1.1e-6, 7.5e-6, 1e-2]        # as in real HZO files
        seen = [("reads", x + 6.0002e-3, None, x + 6.0002e-3) for x in irregular]
        self.assertEqual(ks.clock_widths(seen, 2e-7), irregular)
        self.assertEqual(ks.start_differs(seen, 2e-7, wave), 0)
        self.assertAlmostEqual(ks.start_differs(seen, 2e-7, dict(wave, before=1.3e-3)), 3e-4)
        self.assertIsNone(ks.clock_widths([("reads", 0.0, None, 0.0)] * 4, 1e-7))
        self.assertIsNone(ks.clock_widths([seen[0], ("gap", 1e-6, None, 1.0)], 1e-7))
        self.assertEqual(ks.compare(seen, irregular, wave)[0], "good")
        state, text, wrong = ks.compare(seen, irregular[:6] + [2e-6] + irregular[7:], wave)
        self.assertEqual((state, wrong), ("wrong", [6]))
        self.assertIn("gives 1.1 µs", text)
        late = [("gap", x % ks.CLOCK, None, (x + 1) % ks.CLOCK, 5e-9) for x in (1, 5, 10, 25, 40)]
        self.assertEqual(ks.moved(late), [])
        gap = [("gap", x + 2e-7, None, x + 2e-5 + (3e-6 if x > 5e-6 else 0), 5e-9) for x in (1e-6, 3e-6, 1e-5, 1e-4)]
        self.assertEqual(ks.moved(gap), [2, 3])                           # a delay before the write became 3 µs longer
        self.assertEqual(ks.clock_widths(gap, 1e-6), [1e-6, 3e-6, 1e-5, 1e-4])
        mixed = [("write", 1.1e-6, 20.0, None, 5e-9, 5e-5), ("gap", 3.2e-6, None, 1.0, 5e-9, 5.2e-5)]      # the write was saved once
        self.assertEqual(ks.clock_widths(mixed, 1e-6), [1e-6, 3e-6])
        self.assertEqual(ks.clock_widths(late, 1), [1, 5, 10, 25, 40])                     # the clock restarts after 21.47 s

    def test_waveform_file_and_names(self):
        import json
        import fe_split as ks
        p = dict(saved=True, V=-4, rise=1e-3, width=0, fall=1e-3, delay=1e-3)
        w = dict(name="HZO", before=1e-3, first=2e-7, last=1e-2, n=53, spacing=ks.SPACINGS[0], pulses={k: dict(p) for k in ks.PULSES})
        again = ks.clean_wave(json.loads(json.dumps(w)))
        self.assertEqual(ks.clean_wave(again), again)
        self.assertEqual((again["n"], again["pulses"]["Read 1"]["V"]), (53, -4.0))
        for bad in ({}, [], None, dict(w, first=None), dict(w, first="x"), dict(w, pulses={}), dict(w, name=" "), dict(w, last=float("nan"))):
            with self.assertRaises(ks.DataError):
                ks.clean_wave(bad)
        for name, volts in (("HZO_2.6V", 2.6), ("HZO 3 V pad2", 3), ("1.4V_HZO", 1.4), ("S1", None), ("HZO_1V_2V", None), ("CV2", None),
                            ("5Vpp", None)):
            self.assertEqual(ks.name_voltage(name + ".xlsx"), volts, name)

    def test_split(self):
        import tempfile
        from pathlib import Path
        from openpyxl import Workbook
        import fe_split as ks
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "HZO 1.2.xlsx"
            wb = Workbook()
            wb.remove(wb.active)
            values = [[0.123456789012345, float(f"{-1.23456789012345e-7 * k:.15g}"), float(f"{k * 5e-9:.15g}")] for k in range(50)]
            for name in ("Run100", "Run99", "Notes", "Calc"):
                ws = wb.create_sheet(name)
                if name.startswith("Run"):
                    ws.append([None, "VMeasCh1", "IMeasCh1", "TimeOutput"])
                    for v in values:
                        ws.append([None, *v])
            ws = wb.create_sheet("Settings")
            for r in (["Run99"], ["Last Executed", "12/20/2026 10:00"]):
                ws.append(r)
            wb.save(path)
            before = path.read_bytes()
            book = ks.KeithleyFile(path)
            self.assertTrue(book.is_keithley())
            self.assertEqual(book.sheets, ["Notes", "Run99", "Run100"])
            self.assertEqual(book.save("Notes"), 0)
            self.assertEqual(book.save("Run99", 3, 1e-5, book.times().get("Run99")), 50)
            self.assertEqual(book.save("Run100"), 50)
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["HZO 1.2.xlsx", "HZO 1.2_Run100.txt", "HZO 1.2_Run99.txt"])
            text = (Path(d) / "HZO 1.2_Run99.txt").read_text(encoding="utf-8")
            self.assertIn("# Measured: 12/20/2026 10:00", text)
            lines = [x for x in text.splitlines() if not x.startswith("#")]
            self.assertEqual(lines[0], "VMeasCh1\tIMeasCh1\tTimeOutput")
            self.assertEqual([[float(c) for c in x.split("\t")] for x in lines[1:]], values)       # every digit kept
            self.assertEqual(ks.read_info(book.target("Run99")), (3, 1e-5))
            self.assertEqual(ks.read_info(book.target("Run100")), (None, None))
            self.assertEqual(path.read_bytes(), before)
            two = book.target("Run100")
            table = [x for x in two.read_text(encoding="utf-8").splitlines() if not x.startswith("#")]
            for width in (1e-6, 2e-6):                                       # processed twice: no double lines
                ks.write_info(two, 2.6, width, ["Waveform: A", "Read 1: -4 V, saved"])
            text = two.read_text(encoding="utf-8").splitlines()
            self.assertEqual([x for x in text if not x.startswith("#")], table)
            self.assertEqual(ks.read_info(two), (2.6, 2e-6))
            self.assertEqual(sum(x.startswith("# Waveform") for x in text), 1)
            self.assertEqual(ks.read_sheet(two), "Run100")
            book.save("Run100", more=ks.kept_info(two))                       # split again
            self.assertEqual(ks.read_info(two), (2.6, 2e-6))
            head, data = ks.read_table(two)
            self.assertEqual((head, data.shape), (["VMeasCh1", "IMeasCh1", "TimeOutput"], (50, 3)))


class Origin(unittest.TestCase):
    """The stand-in in pretend_origin.py plays the part of Origin"""
    def send(self, *pages, version=10.15):
        import fe_send
        import pretend_origin
        op = pretend_origin.load()
        if op is None:
            self.skipTest("originpro is not installed")
        op.po.Attach()
        pretend_origin.APP.version = version
        out = fe_send.send({"name": "Test", "pages": list(pages), "sheets": []}, op)
        return out, pretend_origin.APP.Pages

    def items(self):
        return [(name, process(load_file(DEMO / f"Keithley_{name}.xlsx")[0], 1256.64, 10)) for name in ("DHM", "PUND")]

    def test_two_y_axes(self):
        import fe_origin as fo
        import fe_plots as pp
        items = self.items()
        fig = pp.overlay_figure(items, pp.Style(), "both", [("#112233", "-"), ("#445566", "-")])
        out, pages = self.send(fo.describe(fig, "Both", "P-E and J-E", ["Both"], [((-2, 2), (-10, 10)), None]))
        self.assertEqual((out["ok"], out["failed"]), (True, []), out["error"] + out["log"])
        left, right = pages[-1].Layers
        self.assertEqual([left.props[k] for k in ("x.from", "x.to", "y.from", "y.to")], [-2, 2, -10, 10])          # the zoom
        self.assertEqual([left.props["y.showAxes"], right.props["y.showAxes"], right.props["y.showLabels"], right.props["x.showAxes"]], [1, 2, 2, 0])
        self.assertAlmostEqual(pages[-1].props["width"] / 600 * 25.4, 80, 3)
        self.assertEqual([int(p.props["color"]) for p in left.DataPlots], [0x1112233, 0x1445566])
        r = items[1][1]                                                        # PUND: both branches in one curve, with a gap
        self.assertEqual(len(left.DataPlots[1].x), len(r.E_pos) + 1 + len(r.E_neg))
        np.testing.assert_allclose(left.DataPlots[1].y[:len(r.P_pos)], r.P_pos, rtol=1e-9)
        self.assertEqual(right.DataPlots[0].props["d"], 1)                     # J dashed
        text = {t.name: t.Text for t in (*left.GraphObjects, *right.GraphObjects)}
        self.assertEqual((text["XB"], text["YL"], text["YR"]), ("E (MV/cm)", "P (µC/cm²)", "J (A/cm²)"))
        self.assertEqual([w.split(") ", 1)[1] for w in text["Legend"].replace("   ", "\n").split("\n")], ["DHM", "PUND"])

    def test_pulse_trains_and_endurance(self):
        import fe_origin as fo
        import fe_plots as pp
        m = load_file(DEMO / "Keithley_PUND.xlsx")[0]
        e = process(load_file(DEMO / "Keithley_Endurance.txt")[0], 1256.64, None)
        out, pages = self.send(fo.describe(pp.transient_figure(m, pp.Style()), "Train", "Transient", ["Train"]),
                               fo.describe(pp.endurance_figure([("A", e)], pp.Style(), "Psw"), "Endurance", "Psw", ["A"]))
        self.assertEqual((out["ok"], out["failed"]), (True, []), out["error"] + out["log"])
        train, fm = pages[-2:]
        self.assertEqual(len(train.Layers), 3)
        self.assertEqual([t.Text for t in train.Layers[0].GraphObjects if t.Text.startswith("\\b")], [f"\\b({x})" for x in "PUND"])
        self.assertEqual(train.Layers[2].GraphObjects("Legend").Text, "\\l(1) P\n\\l(2) U")
        filled, empty = fm.Layers[0].DataPlots
        self.assertEqual([(p.kind, p.props["kf"], p.props["skip"]) for p in (filled, empty)], [(202, 0, 1), (202, 1, 1)])      # skip 1: no gap at the symbols
        self.assertEqual(fm.Layers[0].props["x.type"], 2)

    def test_small_ticks_of_a_log_axis(self):
        """100 ns to 10 ms: numbers at every second decade, a tick at every decade, 2 to 9 between them"""
        from types import SimpleNamespace as New
        import fe_origin as fo
        import fe_plots as pp
        width = 10.0 ** np.arange(-7, -1)
        r = New(width=width, series={"dQ": np.arange(1.0, 7)}, pulses=[New(bad=False)] * 6)
        fig = pp.kinetics_figure([("A", r)], pp.Style(frame=True), "dQ")
        ax, = fig.axes
        fig.canvas.draw()
        big, small = ax.xaxis.get_majorticklocs(), ax.xaxis.get_minorticklocs()
        big, small = big[(big > 5e-8) & (big < 2e-2)], small[(small > 5e-8) & (small < 2e-2)]
        np.testing.assert_allclose(big, [1e-6, 1e-4, 1e-2])
        self.assertTrue(all(np.isclose(small, v).any() for v in (1e-7, 2e-6, 9e-6, 1e-5, 2e-5, 1e-3)))
        self.assertFalse(any(np.isclose(small, v).any() for v in big))
        self.assertEqual({t.get_text() for t in ax.xaxis.get_ticklabels(minor=True)}, {""})
        out, pages = self.send(fo.describe(fig, "K", "K", ["K"]))
        self.assertEqual((out["ok"], out["failed"]), (True, []), out["error"] + out["log"])
        p = pages[-1].Layers[0].props
        self.assertEqual([p[k] for k in ("x.type", "x.inc", "x.minorTicks", "x.ticks")], [2, 2, 8, 5])
        ax.set_xlim(2e-6, 8e-6)                                                 # less than a decade: the small ticks have the numbers
        fig.canvas.draw()
        self.assertIn("4", "".join(t.get_text() for t in ax.xaxis.get_ticklabels(minor=True)))

    def test_the_format_is_always_the_same(self):
        """Frame of the axes 80 x 60 mm on a page of 4.092 x 3.252 inch (wider for long numbers), Fixed Factor 1, names 18 pt, numbers 12 pt"""
        import fe_origin as fo
        import fe_plots as pp
        items = self.items()
        st = pp.Style(frame=True)
        short = pp.Style(frame=True, axes={"P": pp.Axis(0, 9, 3)})              # numbers of one digit
        pund = load_file(DEMO / "Keithley_PUND.xlsx")[0]
        for fig, inch in ((pp.loop_figure(items[0][1], short, "P"), 4.092), (pp.overlay_figure(items, st, "P"), None), (pp.overlay_figure(items, st, "both"), None),
                          (pp.transient_figure(pund, st), None)):
            out, pages = self.send(fo.describe(fig, "A", "A", ["A"]))
            self.assertEqual((out["ok"], out["failed"]), (True, []), out["error"] + out["log"])
            page, layers = pages[-1], pages[-1].Layers
            wide = page.props["width"] / 600 * 25.4
            self.assertAlmostEqual(page.props["height"] / 600, 3.252, delta=0.001)
            if inch:
                self.assertAlmostEqual(wide / 25.4, inch, delta=0.01)
                self.assertAlmostEqual(layers[0].props["left"], 19.219, places=3)
            for layer in layers:
                got = [round(layer.props[k], 3) for k in ("unit", "top", "width", "height", "fixed", "factor")]
                self.assertEqual(got, [4, 3.725, 80, 60, 1, 1])                # unit 4: mm
                self.assertEqual(layer.props["y2.label.pt" if layer.right else "y.label.pt"], 12)
                self.assertAlmostEqual(layer.props["tickL"], 4.2)               # points
                for t in layer.GraphObjects:
                    if t.name in ("XB", "YL", "YR"):
                        self.assertEqual(t.props["fsize"], 18)
                    if t.name in ("YL", "YR"):                                 # the name beside the numbers stands on the page
                        lo, hi = layer.props["x.from"], layer.props["x.to"]
                        at = layer.props["left"] + (t.props["x"] - lo) / (hi - lo) * 80
                        self.assertTrue(3 < at < wide - 3, (t.name, at, wide))

    def test_origin_is_opened_like_a_double_click(self):
        """Started for another program, Origin before 2024b draws a line over every text"""
        import subprocess
        from unittest import mock
        import fe_send
        exe, windows = Path("Origin64.exe"), iter([0, 0, 7, 7, 7])
        for version, count, starts in (((10, 1, 5, 132), 0, False), ((10, 1, 0, 178), 1, False), ((10, 1, 0, 178), 0, True)):
            notes = []
            with mock.patch.multiple(fe_send, program=lambda: exe, file_version=lambda p: version, running=lambda p: count, main_window=lambda p: next(windows)), \
                    mock.patch.object(subprocess, "Popen") as popen, mock.patch("time.sleep"):
                fe_send.start(notes.append)
            self.assertEqual(popen.called, starts, version)
        popen.assert_called_once_with(["explorer.exe", "Origin64.exe"])
        self.assertEqual(notes, ["starting Origin 10.1.0.178", "Origin is ready"])
        with mock.patch.object(fe_send, "program", side_effect=FileNotFoundError("no entry")):                         # then it goes on as before
            fe_send.start(notes.append)
        self.assertIn("no entry", notes[-1])

    def test_symbols(self):
        import fe_origin as fo
        import fe_plots as pp
        r = self.items()[0][1]

        def curve(**mark):
            out, pages = self.send(fo.describe(pp.loop_figure(r, pp.Style(frame=True, marks={"loop": pp.Mark(**mark)}), "P"), "A", "A", ["A"]))
            self.assertEqual((out["ok"], out["failed"]), (True, []), out["error"] + out["log"])
            p, = pages[-1].Layers[0].DataPlots
            return p
        p = curve(plot="scatter", symbol="*", fill="left", size=8, edge=1, every=4)
        self.assertEqual((p.kind, p.props["symbol.kind"], p.props["kf"], p.props["symbol.size"], p.props["kh"], p.props["skip"]), (201, 18, 11, 8, 25, 4))
        p = curve(plot="both", symbol="s", fill="open")
        self.assertEqual((p.kind, p.props["symbol.kind"], p.props["kf"]), (202, 1, 1))
        self.assertGreater(p.props["skip"], 2)                                 # evenly spaced: about as many as in FerroView
        self.assertEqual(curve(plot="line").kind, 200)

    def test_old_or_missing_origin_gives_a_clear_reason(self):
        import fe_send
        out, _ = self.send(version=9.6)
        self.assertIn("older than 2021", out["error"])
        if sys.platform != "win32":
            self.assertIn("Windows", fe_send.send({"name": "", "pages": [], "sheets": []})["error"])


class LoopTwo(unittest.TestCase):
    def test_either_voltage(self):
        """Loop 2 of an aixACCT file: the voltage that fits its current"""
        with tempfile.TemporaryDirectory() as d:
            text = (DEMO / "DHM.dat").read_text(encoding="utf-8").splitlines()
            for sign in (-1, 1):
                out = []
                for line in text:
                    c = line.split("\t")
                    if len(c) >= 9 and c[0][:1].isdigit() and sign < 0:
                        c[5], c[6] = c[7], c[8]
                    out.append("\t".join(c))
                p = Path(d) / "a.dat"
                p.write_text("\n".join(out), encoding="utf-8")
                m = load_file(p)[0]
                np.testing.assert_allclose(m.sets[1].V, sign * m.sets[0].V)
                np.testing.assert_allclose(m.sets[2].V, -m.sets[0].V)


class FatigueDHM(unittest.TestCase):
    """Custom test FM-DHM of the 4200A"""
    folder = DEMO / "fatigue"

    def test_loops_agree_with_the_summary_of_the_test(self):
        s = process(load_file(self.folder / "summary.csv")[0], 1256.64, 10)
        files = sorted(self.folder.glob("dhm_*.csv"))
        self.assertEqual(len(files), len(s.cycles))
        for i, f in enumerate(files):
            m, = load_file(f)
            self.assertEqual((m.kind, len(m.sets), m.file_area_um2, m.meta["Total Cycles"]), ("DHM", 3, 1256.64, f"{s.cycles[i]:g}"))
            r = process(m, 1256.64, 10)
            for key, name in (("Pr_pos_uC_cm2", "Pr+"), ("Pr_neg_uC_cm2", "Pr-")):
                self.assertAlmostEqual(r.params[key], s.series[name][i], delta=0.06)
            for key, name in (("Ec_pos_MV_cm", "Ec+"), ("Ec_neg_MV_cm", "Ec-")):
                self.assertAlmostEqual(r.params[key], s.series[name][i], delta=0.011)
            pr = 20 - 1.5 * i                                                # the made-up film: 2Pr = 2·0.98·pr without leakage
            q = float(m.meta["Charge C-B [C]"]) * 1e6 / 1256.64e-8
            self.assertAlmostEqual(q, 1.98 * pr, delta=0.03 * pr)
            self.assertGreater(r.params["TwoPr_uC_cm2"], q + 1)              # what the leakage adds
            self.assertIn("mean current", " ".join(r.notes))
            r2 = process(m, 2 * 1256.64, 10)
            self.assertAlmostEqual(r2.params["Pr_pos_uC_cm2"], r.params["Pr_pos_uC_cm2"] / 2, 6)

    def test_workbook(self):
        table, *loops = load_file(self.folder / "FM-DHM.xlsx")
        s = process(load_file(self.folder / "summary.csv")[0], 1256.64, 10)
        r = process(table, 1256.64, 10)
        for a, b in (("Pr+", "PrS+"), ("Pr-", "PrS-"), ("Psw", "Psw"), ("Pnsw", "Pnsw"), ("dPsw", "dPsw"), ("Jpk+", "Jpk+")):
            np.testing.assert_allclose(r.series[a], s.series[b], rtol=1e-4)
        self.assertEqual((s.labels["Pr"], r.labels["Pr"]), ("Pr+ and Pr− (A and C joined)", "Pr+ and Pr− (loop A)"))
        self.assertTrue(s.has("2PrCB") and s.has("PrS"))
        self.assertFalse(r.has("2PrCB") or r.has("PrS"))
        self.assertEqual([m.conditions for m in loops][:2], ["0 cycles, 10 kHz, 5 V", "1 cycle, 10 kHz, 5 V"])
        self.assertEqual(len(loops), 5)
        full = process(load_file(self.folder / "dhm_000_0cyc.csv")[0], 1256.64, 10)
        few = process(loops[0], 1256.64, 10)
        self.assertAlmostEqual(few.params["Pr_pos_uC_cm2"], full.params["Pr_pos_uC_cm2"], delta=0.5)      # loop A only, against A and C
        self.assertAlmostEqual(few.J_pos.max(), full.J_pos.max(), delta=0.2 * full.J_pos.max())      # current from the slope

    def test_switched_charge_in_table_and_against_cycles(self):
        import csv
        from fe_core import parameters, save_summary_csv
        s = process(load_file(self.folder / "summary.csv")[0], 1256.64, 10)
        loops = [(m, process(m, 1256.64, 10)) for f in sorted(self.folder.glob("dhm_*.csv")) for m in load_file(f)]
        np.testing.assert_allclose(s.series["2Pr C-B"], [r.params[SWITCHED[0]] for _, r in loops], rtol=1e-5)
        self.assertEqual([k for k, *_ in parameters([r for _, r in loops])][2:4], ["TwoPr_uC_cm2", SWITCHED[0]])
        self.assertNotIn(SWITCHED, parameters([None]))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.csv"
            save_summary_csv([(m, 1256.64, 10, r, "") for m, r in loops], p)
            with open(p, encoding="utf-8-sig", newline="") as f:
                self.assertAlmostEqual(float(next(csv.DictReader(f))[SWITCHED[0]]), loops[0][1].params[SWITCHED[0]], 3)
            q = Path(d) / "summary.csv"                                      # without the files of the loops
            q.write_text((self.folder / "summary.csv").read_text(), encoding="utf-8")
            self.assertNotIn("2Pr C-B", process(load_file(q)[0], 1256.64, 10).series)

    def test_unused_rows_and_baselines(self):
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            book = load_workbook(self.folder / "FM-DHM.xlsx")                # sizes larger than needed: the module leaves zeros
            ws = book.worksheets[0]
            n = ws.max_row
            for c in range(2, 11):
                for row in range(7, 41):
                    ws.cell(row, c, 0)
            for c in range(11, 14):
                for row in range(n + 1, n + 401):
                    ws.cell(row, c, 0)
            book.save(Path(d) / "a.xlsx")
            for a, b in zip(load_file(self.folder / "FM-DHM.xlsx"), load_file(Path(d) / "a.xlsx"), strict=True):
                self.assertEqual(a.label[6:], b.label[1:])
                for x, y in zip((*a.columns.values(), *(s.P for s in a.sets)), (*b.columns.values(), *(s.P for s in b.sets)), strict=True):
                    np.testing.assert_array_equal(x, y)
            # BaseCorr 2: rows a, b, c hold the current at 0 V before each loop. Here an offset of 3 µA is added to all of them
            out, off = [], 3e-6
            for line in (self.folder / "dhm_001_1cyc.csv").read_text().splitlines()[1:]:
                k, i, t, v, i1, v2, i2 = line.split(",")
                if int(i) % 2000 == 0:
                    out += [f"{k.lower()},{j},{float(t) - (400 - j) * 5e-8:.10g},0,0,0,{off}" for j in range(400)]
                out.append(f"{k},{i},{t},{v},{i1},{v2},{float(i2) + off:.8g}")
            p = Path(d) / "dhm_001_1cyc.csv"
            p.write_text("loop,index,time_s,V_drive,I_drive_A,V_sense,I_sense_A\n" + "\n".join(out))
            m, = load_file(p)
            plain, = load_file(self.folder / "dhm_001_1cyc.csv")
            self.assertEqual([len(s.t) for s in m.sets], [2000] * 3)
            self.assertAlmostEqual(float(m.meta["Charge C-B [C]"]), float(plain.meta["Charge C-B [C]"]), delta=1e-14)
            a, b = process(m, 1256.64, 10), process(plain, 1256.64, 10)      # the offset is part of the mean current, which is subtracted
            for k in ("Pr_pos_uC_cm2", "Pr_neg_uC_cm2", "Ec_pos_MV_cm", "Ec_neg_MV_cm", "TwoPr_uC_cm2"):
                self.assertAlmostEqual(a.params[k], b.params[k], places=3)
            self.assertIn("A mean current of −4.34 µA was subtracted", " ".join(a.notes))

    def test_file_alone_and_damaged(self):
        text = (self.folder / "dhm_001_1cyc.csv").read_text()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "dhm_001_1cyc.csv"                                 # no summary.csv beside it
            p.write_text(text)
            m, = load_file(p)
            self.assertIsNone(m.file_area_um2)
            self.assertEqual(m.conditions, "1 cycle, 10 kHz, 5 V")
            lines = text.splitlines()
            lines[500] = lines[500].rsplit(",", 1)[0] + ","
            p.write_text("\n".join(lines))
            self.assertRaisesRegex(DataError, "Values are missing in loop A", load_file, p)
            p.write_text("\n".join([lines[0], *(x for x in text.splitlines()[1:] if x[0] != "A")]))
            self.assertRaisesRegex(DataError, "Loop A is missing", load_file, p)


class Loops(unittest.TestCase):
    """One closed loop from the loops A and C, centred as on the TF3000"""
    def test_joined_loop(self):
        from fe_core import PulseSet, join_loops
        n, area = 2000, 1e-5
        t = np.arange(n) * 1e-4 / n
        V = 5 * np.interp(t / 1e-4, [0, .25, .75, 1], [0, 1, -1, 0])
        rng = np.random.default_rng(1)

        def film(v, start):                                                  # charge of the film in C, no leakage
            return made_up._film(rng, t, v, start, pr=20) * area / made_up.CM2
        A, C = film(V, -.9), film(-V, .9)
        leak = np.where(V > 0, 1, .4) * V ** 3 * 1e-9
        plain, off0 = join_loops({"A": PulseSet(t, V, A, 0 * t), "C": PulseSet(t, -V, C, 0 * t)}, area)
        leaky, off = join_loops({"A": PulseSet(t, V, A + leak + 2e-6, 0 * t), "C": PulseSet(t, -V, C - np.where(V < 0, 1, .4) * V ** 3 * 1e-9 + 2e-6, 0 * t)}, area)
        for curves in (plain, leaky):
            time, v, i, P = curves["AC"]
            self.assertAlmostEqual(P[v.argmax()], -P[v.argmin()], places=6)              # centred between the two tips
            self.assertAlmostEqual(P[0], P[-1], delta=0.1)                               # closed
            self.assertAlmostEqual(i.mean(), 0, places=12)
            self.assertTrue(np.all(np.diff(time) > 0))
            a, c = curves["A"], curves["C"]
            self.assertAlmostEqual(a[3][a[1].argmax()], P[v.argmax()], places=6)         # the same state of the film, the same P
            self.assertAlmostEqual(c[3][c[1].argmin()], P[v.argmin()], places=6)
        self.assertAlmostEqual(off0, 0, delta=2e-8)
        self.assertAlmostEqual(off - off0, 2e-6 + (leak[: n // 2].mean() + leak[n // 2:].mean()) / 2, delta=1e-9)
        P, v = plain["AC"][3], plain["AC"][1]
        self.assertAlmostEqual((P[n // 2] - P[0]) / 2, 20, delta=0.3)                    # Pr of the made-up film

    def test_one_loop_is_centred_between_its_tips(self):
        m = load_file(DEMO / "Keithley_DHM.xlsx")[0]
        self.assertEqual((m.instrument, dhm_loops(m)), ("k4200", []))
        r = process(m, 1256.64, 10)
        E, P = np.r_[r.E_pos, r.E_neg], np.r_[r.P_pos, r.P_neg]
        self.assertAlmostEqual(P[E.argmax()], -P[E.argmin()], places=6)
        self.assertAlmostEqual(r.params["Pr_pos_uC_cm2"], 19, delta=0.5)

    def test_switching_part(self):
        """C − B: 2Pr without the leakage that both loops share"""
        for k, f in enumerate(sorted((DEMO / "fatigue").glob("dhm_*.csv"))):
            m, = load_file(f)
            self.assertEqual(dhm_loops(m), ["AC", "A", "B", "C", "CB"])
            r = process(m, 1256.64, 10, Options(dhm_loop="CB"))
            self.assertEqual(r.loop, "CB")
            self.assertAlmostEqual(r.params["TwoPr_uC_cm2"], 1.98 * (20 - 1.5 * k), delta=0.6)
            self.assertAlmostEqual(r.params["TwoPr_uC_cm2"], r.params[SWITCHED[0]], places=3)
            self.assertTrue(np.isnan(r.params["Pr_pos_uC_cm2"]))
            self.assertAlmostEqual(r.params["Ec_neg_MV_cm"], -1.35, delta=0.03)


class Capacitance(unittest.TestCase):
    """C–V sweeps of the capacitance unit of a Keithley 4200A. No real file was at hand: the names are those of its manual"""
    def test_all_pairs_of_values(self):
        import fe_keithley as kd
        V = np.r_[np.linspace(0, 3, 31), np.linspace(2.9, -3, 60)]
        C, tan, w = 30e-12 * (1 + .1 * np.cos(V)), .01 + .002 * V ** 2, 2 * np.pi * 1e5
        series = C * (1 + tan ** 2)
        layouts = {"Cp_GB,Gp_GB,DCV_GB,F_GB": (C, w * C * tan, V, 1e5), "Cp_AB,D_AB,DCV_AB,F_AB": (C, tan, V, 1e5),
                   "Cs_AB,Rs_AB,DCV_AB,F_AB": (series, tan / (w * series), V, 1e5), "Cs_AB,D_AB,DCV_AB,F_AB": (series, tan, V, 1e5)}
        with tempfile.TemporaryDirectory() as d:
            for names, columns in layouts.items():
                M = np.column_stack([np.broadcast_to(np.asarray(c, float), V.shape) for c in columns])
                p = Path(d) / "a.csv"
                p.write_text("\n".join([names, *(",".join(f"{x:.12g}" for x in r) for r in M)]))
                m, = kd.load(p)
                r = process(m, 1256.64, 10)
                self.assertEqual((m.kind, m.instrument, m.conditions), ("CV", "k4200", "100 kHz, 3 V"))
                np.testing.assert_allclose(r.series["tan"], tan, rtol=1e-6)
                np.testing.assert_allclose(r.series["C"], columns[0] * 1e12, rtol=1e-6)
                self.assertEqual(any("series capacitance" in n for n in [*m.notes, *r.notes]), "Cs" in names)

    def test_workbook(self):
        m, = load_file(DEMO / "Keithley_CV.xlsx")
        r = process(m, 1256.64, 10)
        self.assertEqual((m.kind, m.instrument, m.conditions), ("CV", "k4200", "100 kHz, 3 V, small signal 30 mV"))
        self.assertAlmostEqual(r.params["eps0"], 27.2, delta=0.3)
        self.assertAlmostEqual(r.params["tan0"], 0.0084, delta=0.0003)
        self.assertAlmostEqual(r.params["Epeak_pos_MV_cm"], 1.1, delta=0.1)


class DirectCurrent(unittest.TestCase):
    def test_instruments(self):
        import fe_iv as iv
        a, = iv.load(DEMO / "IV_4200A.xlsx")
        b, = iv.load(DEMO / "IV_2636.txt")
        self.assertEqual((a.label, b.label, a.kind), ("IV_4200A", "IV_2636", "IV"))
        V, I = a.sets[0]
        self.assertEqual((len(V), V.max(), V.min()), (401, 20, -20))
        self.assertGreater(I[np.argmax(V)], 0)                               # the anode, not the cathode
        self.assertEqual((len(b.sets[0][0]), b.sets[0][0][0], b.sets[0][0][-1]), (97, 0, 24))      # the first line has a remark
        r = iv.process(a, 1256.64, 60)
        np.testing.assert_allclose(r.E, V / 60e-7 / 1e6, rtol=1e-12)         # V/cm → MV/cm
        np.testing.assert_allclose(r.J, I / 1256.64e-8, rtol=1e-12)
        self.assertAlmostEqual(r.params["E_max"], 10 / 3, 6)
        k = np.argmin(np.abs(r.E - 1))
        self.assertAlmostEqual(np.log10(r.params["J_at_pos"]), np.log10(r.J[k]), 1)
        only_area = iv.process(a, 1256.64)
        np.testing.assert_allclose(iv.series(only_area, "logJV"), (V, np.abs(I) / 1256.64e-8), rtol=1e-12)
        self.assertIsNone(iv.series(only_area, "J"))
        self.assertIn("Until then the plot shows J–V", " ".join(only_area.notes))
        free = iv.process(a)                                                 # I–V needs no area and thickness
        self.assertIsNone(iv.series(free, "J"))
        self.assertEqual(len(iv.series(free, "I")[0]), 401)

    def test_many_layouts(self):
        import fe_iv as iv
        V = np.linspace(-5, 5, 21)
        I = V * 1e-9
        rows = lambda *f: "".join(",".join(str(g(k, v, i)) for g in f) + "\n" for k, (v, i) in enumerate(zip(V, I)))
        v, i, k = (lambda k, v, i: v), (lambda k, v, i: i), (lambda k, v, i: k)
        files = {"plain": "Voltage,Current\n" + rows(v, i), "units": "Index,V (mV),I [nA]\n" + rows(k, lambda k, v, i: v * 1e3, lambda k, v, i: i * 1e9),
                 "row": "Voltage,Current\nV,A\n" + rows(v, i), "buffer": "smua.nvbuffer1.sourcevalues,smua.nvbuffer1.readings\n" + rows(v, i),
                 "time": "Run,1\n\nReading Number,SMU-1 Voltage (V),SMU-1 Current (A),SMU-1 Time (s)\n" + rows(k, v, i, lambda k, v, i: k * .1),
                 "density": "# start: -5 V\nV_meas,J (A/cm2),I_meas\n" + rows(v, lambda k, v, i: 7, i), "smu": "SMUA_I,SMUA_V\n" + rows(i, v)}
        with tempfile.TemporaryDirectory() as d:
            for name, text in files.items():
                p = Path(d) / f"{name}.csv"
                p.write_text(text, encoding="utf-8")
                m, = iv.load(p)
                np.testing.assert_allclose(m.sets[0][0], V, atol=1e-12, err_msg=name)
                np.testing.assert_allclose(m.sets[0][1], I, atol=1e-20, err_msg=name)
            # voltage from Ch1, current from Ch2 with the opposite sign, as in Keithley4200_Universal.m; Ch1 has an offset
            p.write_text("VMeasCh1,IMeasCh1,VMeasCh2,IMeasCh2,TimeOutput\n" + rows(v, lambda k, v, i: i + 3e-9, lambda k, v, i: 0.001 * (k % 2),
                                                                                  lambda k, v, i: -i, lambda k, v, i: k * .1), encoding="utf-8")
            m, = iv.load(p)
            np.testing.assert_allclose(m.sets[0], (V, I), atol=1e-20)
            p.write_text("V,I,V,I\n" + rows(v, i, lambda k, v, i: 2 * v, lambda k, v, i: 3 * i), encoding="utf-8")
            self.assertEqual([round(float(m.sets[0][0].max())) for m in iv.load(p)], [5, 10])
            p.write_text(rows(v, i), encoding="utf-8")                       # no names: only if the user says that it is I–V
            self.assertEqual(len(iv.load(p)), 1)
            p.write_text(rows(k, v, i), encoding="utf-8")                    # three columns without names: not clear
            self.assertIsNone(iv.load(p))
            p.write_text(rows(v, lambda k, v, i: 50 + v), encoding="utf-8")
            self.assertIsNone(iv.load(p))

    def test_time_in_the_first_column(self):
        """The remark in the first line of the files of the 2636 says what the columns are"""
        import fe_iv as iv
        p = DEMO / "IV_loops_1.5V_Delay-0.2.txt"
        t, V, I = np.array([line.split("\t")[1:4] for line in p.read_text(encoding="utf-8").splitlines()], float).T
        m, = iv.load(p)
        np.testing.assert_array_equal(m.sets[0], (V, I))                     # not the time as the voltage
        self.assertEqual((m.conditions, m.meta["Instrument"]), ("±1.5 V", "Keithley 2636"))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.txt"

            def read(columns, remark, sure=True, encoding="utf-8"):
                lines = ["\t" + "\t".join(f"{x:.12g}" for x in row) for row in zip(*columns)]
                p.write_text("\n".join([lines[0] + "\t" + remark, *lines[1:]]) + "\n", encoding=encoding)
                return iv.load(p, sure)
            for columns, remark, encoding in (
                    ((V, I), "IV data: Voltage(V), Current(A).Testing time:2026/1/1/12:00:00", "utf-8"),
                    ((V, I, t), "IV data: Voltage(V), Current(A), Time(s).Testing time:2026/1/1/12:00:00", "utf-8"),
                    ((t, I * 1e9, V), "IV data: Time(s), Current(nA), Voltage(V)", "utf-8"),
                    ((t, 0 * t + 300, V, I), "IV data: Time(s), Temperature(K), Voltage(V), Current(A)", "utf-8"),
                    ((t, V, I), "IV测试数据，时间(s)，输出电压(V)，测试电流(A)。测试时间：2026/1/1/12:00:00", "gb18030"),
                    ((V, I), "IV data: Time(s), Voltage(V), Current(A)", "utf-8"),                 # the time is named, but not there
                    ((t, V, I), "IV data: Voltage(V), Current(A)", "utf-8")):                      # and the other way round
                m, = read(columns, remark, encoding=encoding)
                np.testing.assert_allclose(m.sets[0], (V, I), rtol=1e-9, err_msg=remark)
                self.assertEqual(m.meta["Instrument"], "Keithley 2636")
            self.assertIsNone(read((t, V, I), ""))                           # nothing says what it is
            np.testing.assert_allclose(read((t, V, I), "", False)[0].sets[0], (V, I), rtol=1e-9)       # opened with "Open DC IV files…"
            np.testing.assert_allclose(read((V, I, V / I), "", False)[0].sets[0], (V, I), rtol=1e-9)
            self.assertIsNone(read((t * 1e-6, V, I), "Time(s), Voltage(V), Current(A)"))               # pulses

    def test_loops(self):
        import fe_iv as iv
        from fe_core import Measurement
        make = lambda V, I=None: iv.process(Measurement(Path("a"), 1, 1, "IV", [(np.array(V, float), 1e-9 * np.array(V, float) if I is None else I)]), 314, 3)
        with tempfile.TemporaryDirectory() as d:
            m, = iv.load(made_up.dc_loops(d, loops=4))
            r, (V, I) = iv.process(m, 314, 3), m.sets[0]
            self.assertEqual([(x.number, len(x.V), x.complete) for x in r.loops], [(k, 241, True) for k in (1, 2, 3, 4)])
            self.assertIn("964 points, loops: 4.", r.notes[0])
            for k, x in enumerate(r.loops):
                part = slice(241 * k, 241 * k + 241)
                np.testing.assert_array_equal((x.V, x.I), (V[part], I[part]))
                np.testing.assert_allclose((x.E, x.J), (V[part] / .3, I[part] / 314e-8), rtol=1e-12)
                self.assertEqual((x.params["I_max"], x.params["I_min"]), (I[part][V[part].argmax()], I[part][V[part].argmin()]))
            self.assertEqual([k for k, _ in iv.choices([r])], ["all", "last", 1, 2, 3, 4])
            self.assertEqual([[x.number for x in iv.pick(r, k)] for k in ("all", "last", 2)], [[1, 2, 3, 4], [4], [2]])
            names = [c[2] for c in iv.table([("a", r)])]
            self.assertEqual((names[0], names[-1], len(names)), ("a, loop 1", "a, loop 4", 4 * 8))
            p = Path(d) / "r.csv"
            iv.save_csv([(m, 314, 3, r)], p, 1)
            rows = [line.split(",")[:4] for line in p.read_text(encoding="utf-8-sig").splitlines()]
            self.assertEqual((rows[0], [x[1] for x in rows[1:]]), (["File", "Loop", "Area_um2", "Thickness_nm"], ["1", "2", "3", "4"]))
            r = iv.process(iv.load(made_up.dc_loops(d, points=400))[0])      # stopped in the second loop
            self.assertEqual([(len(x.V), x.complete) for x in r.loops], [(241, True), (159, False)])
            self.assertEqual([x.number for x in iv.pick(r, "last")], [1])
        for name in ("IV_4200A.xlsx", "IV_2636.txt"):                        # a single sweep is not cut
            r = iv.process(iv.load(DEMO / name)[0])
            self.assertEqual((len(r.loops), len(r.loops[0].V), iv.choices([r])), (1, len(r.V), []))
            self.assertEqual([c[2] for c in iv.table([("a", r)])], ["a"] * 3)
        up = np.linspace(0, 5, 26)
        self.assertEqual([len(x.V) for x in make(np.r_[up, up[-2::-1], up, up[-2::-1]]).loops], [51, 51])           # there and back twice
        self.assertEqual([len(x.V) for x in make(np.tile(up, 3)).loops], [26, 26, 26])                              # only there: the jump back is no part
        self.assertEqual(len(make(np.r_[up, -up]).loops), 1)                 # first the positive, then the negative branch
        self.assertEqual([len(x.V) for x in make(np.r_[up[::-1] * -1, up[1:], up[-2::-1], up[1:] * -1]).loops], [101])                # −5 → 5 → −5

    def test_other_measurements_are_left_alone(self):
        import fe_iv as iv
        for p in made_up.files(DEMO):
            if not p.name.startswith("IV_"):
                self.assertIsNone(iv.load(p), p.name)

    def test_notes(self):
        import fe_iv as iv
        from fe_core import Measurement
        V = np.linspace(0, 10, 101)
        def notes(I):
            return " ".join(iv.process(Measurement(Path("a"), 1, 1, "IV", [(V, I)])).notes)
        self.assertIn("compliance", notes(np.minimum(1e-12 * np.exp(V * 2.5), 1e-4)))
        self.assertIn("breakdown", notes(np.where(V < 7, 1e-10 * (1 + V), 1e-3 * V)))
        step = np.exp(V)                                                     # 1 V steps, a jump of 48 times, back on another path
        self.assertIn("breakdown", notes(1e-9 * np.where(V < 6, step, 48 * step)))
        broken = notes(np.where(V < 7, 1e-10 * np.exp(V), 1e-2))
        self.assertIn("looks like a breakdown", broken)
        self.assertIn("compliance", broken)
        switching = notes(1e-12 * np.exp(V) * np.where(V < 6, 1, 10))        # a step of a switching film: no warning
        self.assertNotIn("breakdown", switching)
        clean = notes(1e-12 * np.exp(V))
        self.assertNotIn("compliance", clean)
        self.assertNotIn("breakdown", clean)


class TunnelJunctions(unittest.TestCase):
    """R-V loops: the made-up junction has 60 MΩ and 190 MΩ and switches at ±0.85 V"""
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def check(self, r, loops=2, low=60e6, high=190e6):
        self.assertEqual(len(r.loops), loops)
        for x in r.loops:
            v = x.values
            self.assertAlmostEqual(v["R_pos"] / low, 1, 1)
            self.assertAlmostEqual(v["R_neg"] / high, 1, 1)
            self.assertAlmostEqual(v["ratio"], v["R_neg"] / v["R_pos"], 9)
            self.assertAlmostEqual(v["TER"], 100 * (v["ratio"] - 1), 6)
            self.assertAlmostEqual(v["V_neg"], -.85, delta=.03)
            if x.number > 1:
                self.assertAlmostEqual(v["V_pos"], .85, delta=.03)

    def test_file_of_the_labview_program(self):
        import fe_rv as fr
        for options in (dict(), dict(read=.2, seed=3), dict(remark=False), dict(uneven=True, loops=3)):
            path = made_up.rv(self.dir.name, **options)
            for ending in (".txt", ".xls"):                                      # LabVIEW likes this ending for text files
                path = path.replace(path.with_suffix(ending))                      # Windows does not rename onto an existing file
                m, = fr.load(path)
                self.assertEqual((m.kind, m.instrument, m.needs_thickness, m.conditions), ("RV", "", False, "±2 V"))
                s, n = m.sets[0], options.get("loops", 2)
                self.assertEqual((len(s.V), int(np.isfinite(s.R).sum())), (161 * n, 161 * n))        # the zeros at the end are no reads
                self.assertEqual(m.meta["Read voltage"], f"{options.get('read', -.1):g} V")
                self.assertEqual((m.meta["Write pulse"], m.meta["Length of a read"]), ("1 ms", "300 ms"))
                self.assertEqual("Timestamp" in m.meta, options.get("remark", True))
                r = fr.process(m, 1000)
                self.check(r, n)
                self.assertEqual("1 ms to 3 ms" in " ".join(r.notes), "uneven" in options)
                self.assertIn("Positive pulses set the low resistance", " ".join(r.notes))
                np.testing.assert_allclose(fr.series(r, r.loops[0], "RA"), r.loops[0].R * 1e-5, rtol=1e-12)         # 1000 µm² = 1e-5 cm²
                np.testing.assert_allclose(fr.series(r, r.loops[0], "I") * r.loops[0].R, abs(options.get("read", -.1)), rtol=1e-9)

    def test_where_loops_begin_and_end(self):
        import fe_rv as fr
        way = lambda *corners: np.concatenate([np.linspace(a, b, round(abs(b - a) * 10) + 1)[i > 0:] for i, (a, b) in enumerate(zip(corners, corners[1:]))])
        one = way(0, 1, -1, 0)
        for name, V, ends in (("0 V twice", np.r_[one, one], [(0, 41), (41, 82)]), ("0 V once", way(0, 1, -1, 1, -1, 0), [(0, 41), (40, 81)]),
                              ("from the lowest", way(-1, 1, -1, 1, -1), [(0, 41), (40, 81)]), ("first negative", -one, [(0, 41)]),
                              ("one side", way(0, 1, 0, 1, 0), [(0, 21), (20, 41)]), ("growing", np.r_[one, 2 * one], [(0, 41), (41, 82)]),
                              ("stopped", way(0, 1, -1, 1, .5), [(0, 41), (40, 56)]), ("only up", way(0, 1), [(0, 11)]), ("set and reset", np.tile([1.0, -1], 9), [(0, 18)]),
                              ("measured voltage", np.r_[one, one] + np.random.default_rng(1).normal(0, 1e-3, 82), None)):
            got = fr.split(np.asarray(V, float))
            if ends:
                self.assertEqual(got, ends, name)
            else:
                self.assertEqual(len(got), 2, name)

    def test_tables_with_names(self):
        import fe_rv as fr
        import fe_iv as iv
        m, = fr.load(made_up.rv(self.dir.name))
        s, p = m.sets[0], Path(self.dir.name) / "t.csv"
        rows = lambda *c: "".join(",".join(f"{x:.6e}" for x in r) + "\n" for r in zip(*c))
        for text in ("Write voltage (V),Resistance (MΩ)\n" + rows(s.V, s.R / 1e6), "Point,Vwrite [mV],R (Ohm)\n" + rows(range(322), s.V * 1e3, s.R),
                     "V_write (V),V_read (V),I_read (nA)\n" + rows(s.V, np.full(322, -.1), s.I * 1e9), "Voltage (V),Resistance (kOhm)\n" + rows(s.V, s.R / 1e3),
                     "Film A\nPulse voltage,Read voltage,Read current\nV,V,A\n" + rows(s.V, np.full(322, .1), -s.I)):
            p.write_text(text, encoding="utf-8")
            t, = fr.load(p)
            np.testing.assert_allclose(t.sets[0].R, s.R, rtol=1e-5, err_msg=text[:40])
            self.check(fr.process(t))
        from openpyxl import Workbook
        wb = Workbook()
        for k, name in enumerate("AB"):
            ws = wb.create_sheet(name) if k else wb.active
            ws.title = name
            ws.append(["Write voltage (V)", "Resistance (Ω)"])
            for v, r in zip(s.V, s.R):
                ws.append([v, r * (k + 1)])
        wb.save(p.with_suffix(".xlsx"))
        a, b = fr.load(p.with_suffix(".xlsx"))
        self.assertEqual((a.label, b.label), ("t_A", "t_B"))
        self.check(fr.process(b), low=120e6, high=380e6)
        V = np.linspace(-5, 5, 22)
        p.write_text("Voltage (V),Current (A),Resistance (Ohm)\n" + rows(V, V * 1e-9, np.full(22, 1e9)), encoding="utf-8")       # a DC sweep with its V/I
        self.assertIsNone(fr.load(p))
        self.assertEqual(iv.load(p)[0].kind, "IV")
        for p in made_up.files(DEMO):
            self.assertEqual([m.kind for m in fr.load(p) or []], ["RV"] * ("10nA" in p.name) + ["RC"] * ("cycles" in p.name), p.name)

    def test_endurance_files(self):
        """The columns for the cycles and for R are found from names, English or Chinese, from the remark of the LabVIEW program, or from the numbers"""
        import fe_rv as fr
        n, rng = np.unique(np.round(np.logspace(0, 6, 25))), np.random.default_rng(0)
        hi, lo = (x * np.exp(rng.normal(0, .03, len(n))) for x in (1.9e8, 6e7))
        two = lambda a, b: np.column_stack([a, b]).ravel()                       # one row for every read
        N, V, R, I = two(n, n), two(3.2 + 0 * n, -3.2 + 0 * n), two(lo, hi), two(-.1 / lo, -.1 / hi)
        rows = lambda *c: ["\t" + "\t".join(f"{x:.9g}" for x in r) for r in zip(*c)]
        when = "    测试时间：2026/1/1/12:00:00"
        good = "E_10nA_3.2V_1ms_-0.1V.txt"                                       # the read voltage is the smallest one in the name
        for name, remark, columns, states in (
                ("a.txt", "耐久性测试数据，循环次数，高阻(Ω)，低阻(Ω)。" + when, (n, hi, lo), ("HRS", "LRS")),
                ("b.txt", "疲劳测试数据：次数，低阻态电阻（MΩ），高阻态电阻（MΩ）。" + when, (n, lo / 1e6, hi / 1e6), ("LRS", "HRS")),
                (good, "Endurance测试数据，循环次数，输出电压(V)，测试电流(A)。" + when, (N, V, I), ("after +V", "after −V")),
                (good, "循环次数，读电流(nA)，读电流(nA)" + when, (n, -1e8 / lo, -1e8 / hi), ("LRS", "HRS")),
                ("c.txt", "", (n, hi, lo), ("HRS", "LRS")), ("c.txt", "", (N, two(hi, lo)), ("HRS", "LRS")), ("c.txt", "", (N, V, R), ("after +V", "after −V")),
                ("c.txt", "", (N, V, two(.1 + 0 * n, .1 + 0 * n), two(.1 / lo, .1 / hi)), ("after +V", "after −V"))):
            p = Path(self.dir.name) / name
            lines = rows(*columns)
            p.write_bytes("\r\n".join([lines[0] + ("\t" + remark if remark else ""), *lines[1:], ""]).encode("gb18030"))
            m, = fr.load(p)
            r = fr.process(m)
            self.assertEqual((m.kind, r.names, m.conditions, "Timestamp" in m.meta), ("RC", states, "1e6 cycles", bool(remark)), remark)
            np.testing.assert_allclose(r.cycles, n)
            np.testing.assert_allclose(r.ratio, hi / lo, rtol=1e-7, err_msg=remark)
            np.testing.assert_allclose(r.R[states.index("HRS") if "HRS" in states else 1], hi, rtol=1e-7)
        p = Path(self.dir.name) / "d.txt"
        for text, states in (("Cycle number\tR after +V (kΩ)\tR after -V (kΩ)\n" + "\n".join(x[1:] for x in rows(n, lo / 1e3, hi / 1e3)), ("after +V", "after −V")),
                             ("N;R+;R-\n" + "\n".join(x[1:].replace("\t", ";") for x in rows(n, lo, hi)), ("after +V", "after −V")),
                             ("循环次数\t正向后电阻(MΩ)\t负向后电阻(MΩ)\n" + "\n".join(x[1:] for x in rows(n, lo / 1e6, hi / 1e6)), ("after +V", "after −V")),
                             ("Film A\nCycles,Vwrite,Resistance (Ohm)\n" + "\n".join(x[1:].replace("\t", ",") for x in rows(N, V, R)), ("after +V", "after −V"))):
            p.write_text(text, encoding="utf-8")
            r = fr.process(fr.load(p)[0])
            self.assertEqual(r.names, states, text[:30])
            np.testing.assert_allclose(r.ratio, hi / lo, rtol=1e-7)
        p.write_text("\n".join(rows(n, hi)), encoding="utf-8")                    # one state only
        r = fr.process(fr.load(p)[0])
        self.assertEqual((r.both, [name for name, _ in r.states], [k for k, _ in fr.views([r])]), (False, ["R"], ["logN", "N"]))
        p.write_text("Cycles\tWrite voltage (V)\tRead current (A)\n" + "\n".join(x[1:] for x in rows(N, V, I)), encoding="utf-8")
        with self.assertRaisesRegex(DataError, "no read voltage"):
            fr.load(p)
        for columns in ((np.arange(25.0), 1e-9 * np.arange(25)), (np.arange(25), .1 * np.arange(25), 1e-9 * np.arange(25)), (n, 20 + 0 * n, -20 + 0 * n),
                        (np.arange(20, 60, .02), 100 + np.arange(2000)), (.01 * np.arange(500), 1e3 + np.arange(500))):
            p.write_text("\n".join(rows(*columns)), encoding="utf-8")            # DC I–V, P against cycles, X-ray data, something against time
            self.assertIsNone(fr.load(p))

    def test_endurance_plots(self):
        import fe_rv as fr
        import fe_plots as pp
        a, b = (fr.process(fr.load(DEMO / f"R_cycles_{x}.txt")[0]) for x in "AB")
        self.assertEqual((a.names, b.names), (("HRS", "LRS"), ("HRS", "LRS")))
        self.assertAlmostEqual(np.log10(a.ratio[0]), np.log10(2.2e7 / 1.6e3), 1)
        self.assertIn("less than half of its first value after", a.notes[-1])
        self.assertEqual([k for k, _ in fr.views([a])], ["logN", "N", "ratio", "step"])
        self.assertEqual((fr.usual([a]), fr.usual([fr.Cycling(np.arange(9), (np.full(9, 2e8), np.full(9, 1e8)), ("HRS", "LRS"))])), ("logN", "N"))
        for view, scales, names in (("logN", ("log", "log"), ["HRS", "LRS"]), ("N", ("log", "linear"), ["HRS", "LRS"]), ("ratio", ("log", "log"), ["x"]), ("step", ("linear", "log"), ["x"])):
            ax = pp.rc_figure([("x", a)], pp.Style(), view).axes[0]
            self.assertEqual((ax.get_xscale(), ax.get_yscale(), ax.get_legend_handles_labels()[1]), (*scales, names), view)
        ax = pp.rc_figure([("A", a), ("B", b)], pp.Style()).axes[0]
        self.assertEqual((len(ax.lines), ax.get_legend_handles_labels()[1], len({x.get_color() for x in ax.lines})), (4, ["A", "B"], 2))
        ax = pp.rc_figure([("x", a)], pp.Style(axes={"rc_N": pp.Axis(alt=True)})).axes[0]
        self.assertEqual(ax.get_xscale(), "linear")
        self.assertEqual([c[0] for c in fr.cycling_table([("A", a)])], ["Cycles", "HRS", "LRS", "HRS / LRS"])
        self.assertEqual([p for _, p in fr.prefixes([1.5e3, 2e3], [2e7])], ["k", "M"])
        self.assertEqual([p for _, p in fr.prefixes([9e5], [2e6])], ["M", "M"])

    def test_files_that_say_little(self):
        import fe_rv as fr
        p = made_up.rv(self.dir.name, low=100e6, high=100.2e6)                  # both states are the same
        r = fr.process(fr.load(p)[0])
        self.assertIn("not clearly different", " ".join(r.notes))
        self.assertTrue(np.isnan([x.values[k] for x in r.loops for k in ("V_pos", "V_neg")]).all())
        m, = fr.load(made_up.rv(self.dir.name, seed=5))
        s = m.sets[0]
        s.R[[3, 50, 120]] = np.nan                                               # current 0 or with the wrong sign
        r = fr.process(m)
        self.check(r)
        self.assertIn("3 reads cannot be used", " ".join(r.notes))
        s.V, s.R, s.I = s.V[:100], s.R[:100], s.I[:100]                          # stopped at −1 V: no way back from the negative pulses
        r = fr.process(m)
        self.assertEqual((len(r.loops), r.loops[0].complete), (1, False))
        self.assertAlmostEqual(r.loops[0].values["R_pos"] / 60e6, 1, 1)
        self.assertTrue(np.isnan(r.loops[0].values["TER"]))
        s.R[:] = np.nan
        self.assertRaises(DataError, fr.process, m)

    def test_plot_and_results(self):
        import csv
        import fe_rv as fr
        import fe_plots as pp
        rs = [fr.process(fr.load(made_up.rv(self.dir.name, top, seed=k))[0], 1256.64) for k, top in enumerate((1, 2))]
        self.assertEqual([k for k, _ in fr.views(rs)], ["R", "logR", "RA", "logRA", "I"])
        self.assertEqual([k for k, _ in fr.views([fr.process(fr.load(made_up.rv(self.dir.name, 2))[0])])], ["R", "logR", "I"])
        self.assertEqual([k for k, _ in fr.choices(rs)], ["all", "last", 1, 2])
        for view, label in (("R", "R (MΩ)"), ("logR", "R (Ω)"), ("RA", "RA (kΩ·cm²)"), ("logRA", "RA (Ω·cm²)"), ("I", "|I| (nA)")):
            ax = pp.rv_figure([("", rs[1])], pp.Style(), view).axes[0]
            self.assertEqual((ax.get_ylabel(), ax.get_yscale(), len(ax.lines)), (label, "log" if "log" in view else "linear", 2))
            self.assertEqual(ax.get_legend_handles_labels()[1], ["Loop 1", "Loop 2"])
        two = pp.rv_figure([("1V", rs[0]), ("2V", rs[1])], pp.Style()).axes[0]
        self.assertEqual((len(two.lines), two.get_legend_handles_labels()[1]), (4, ["1V", "2V"]))
        self.assertEqual(len({x.get_color() for x in two.lines}), 2)              # one color for every file
        looks = [("#111111", "-"), ("#222222", "-")]
        ax = pp.rv_figure([("", rs[1])], pp.Style(), "R", looks, 2).axes[0]
        self.assertEqual([x.get_color() for x in ax.lines], ["#222222"])          # loop 2 alone keeps its color
        self.assertEqual([x.number for x in fr.pick(rs[0], "last")], [2])
        many = pp.rv_figure([("", fr.process(fr.load(made_up.rv(self.dir.name, 1, loops=30))[0]))], pp.Style()).axes[0]
        self.assertEqual((len(many.lines), len(many.get_legend_handles_labels()[1])), (30, 8))
        out = Path(self.dir.name) / "r.csv"
        m, = fr.load(made_up.rv(self.dir.name, 2))
        fr.save_csv([(m, 1256.64, rs[1])], out)
        with open(out, encoding="utf-8-sig", newline="") as f:
            head, *rows = csv.reader(f)
        self.assertEqual((len(rows), rows[1][head.index("Loop")]), (2, "2"))
        self.assertAlmostEqual(float(rows[1][head.index("TER_percent")]), rs[1].loops[1].values["TER"], 1)
        self.assertEqual(rows[0][head.index("Read_voltage")], "-0.1 V")


class Fitting(unittest.TestCase):
    T = np.logspace(-8, 1, 91)

    def test_models_give_the_numbers_of_the_literature(self):
        import fe_fit as ff
        kai = ff.Fit("KAI2", {"z": -4, "n": 2.0}, {}, 1)
        self.assertAlmostEqual(ff.width(kai), 0.53, 2)                 # Yang et al., section S6
        self.assertAlmostEqual(ff.width(kai), ff.FWHM_KAI2, 4)
        x = np.linspace(-7, -1, 61)
        for w in (0.03, 0.0999, 0.1001, 0.6):
            f = ff.Fit("NLS", {"z": -4, "n": 2.0, "w": w}, {}, 1)
            slope = (ff.model(f, 10 ** (x + 1e-4)) - ff.model(f, 10 ** (x - 1e-4))) / 2e-4
            np.testing.assert_allclose(ff.rate(f, 10 ** x), slope, atol=1e-5)
            self.assertGreater(ff.width(f), 0.53)
        wide = ff.Fit("NLS", {"z": -4, "n": 2.0, "w": 0.8}, {}, 1)     # far from t1 close to the arctan form (Guido et al., S4)
        self.assertAlmostEqual(float(ff.model(wide, np.array([1e-1]))[0]), np.arctan(3 / 0.8) / np.pi + 0.5, 1)

    def test_parameters_are_found_again(self):
        import fe_fit as ff
        x = np.log10(self.T)
        for name, y, want in (("KAI2", ff.kai(x, -4.3, 2), {"z": -4.3}), ("KAIn", ff.kai(x, -4.3, 0.8), {"z": -4.3, "n": 0.8}),
                              ("KAIn", ff.kai(x, -3.1, 4.5), {"z": -3.1, "n": 4.5}), ("NLS", ff.nls(x, -5.2, 0.35), {"z": -5.2, "w": 0.35}),
                              ("NLS", ff.nls(x, -2.2, 0.06), {"z": -2.2, "w": 0.06})):
            f = ff.fit(self.T, y, name)
            for k, v in want.items():
                self.assertAlmostEqual(f.p[k], v, 4)
            self.assertGreater(f.r2, 0.99999)

    def test_snng_follows_the_published_equation(self):
        import fe_fit as ff
        x = np.linspace(-7, -3, 41)
        for m, a, imp in ((1.5, -5, -5), (3, -6, -5), (5, -4.6, -5), (9, -4, -5)):
            alpha, K = 10 ** (-a * m), np.pi / 2 / 10 ** (2 * imp)           # Yazawa et al., equations 4 and 14: K = 2π d v² N
            for lt in x[::4]:
                t = 10 ** lt
                tau = (np.arange(40000) + 0.5) / 40000 * t
                rate = alpha * m * tau ** (m - 1) * np.exp(-alpha * tau ** m)
                want = -np.expm1(-min(K * np.sum(rate * (t - tau) ** 2) * t / 40000, 700))
                self.assertAlmostEqual(float(ff.snng(lt, a, imp, m)), want, 4)
        early = ff.snng(x, -8, -4.5, 5)                                      # nucleation first: KAI with n = 2
        np.testing.assert_allclose(early, ff.kai(x, -4.5 + np.log10(np.sqrt(2 / np.pi)), 2), atol=2e-3)
        late = ff.Fit("SNNG", {"z": -4.9, "m": 5, "a": -3, "imp": -5}, {}, 1)
        self.assertAlmostEqual(1.0624 / ff.width(late), 7, 1)                # nucleation rate still rising: KAI with n = m + 2

    def test_snng_parameters(self):
        import fe_fit as ff
        import made_up
        curves = [ff.prepare(m) for m in ff.load(DEMO / "Processed_abrupt.xlsx")]
        for c, (_, a, imp) in zip(curves, made_up.ABRUPT):
            for name in ("SNNG:5", "SNNG"):
                f = c.fit(name)
                self.assertAlmostEqual(f.p["peak"], a + np.log10(4 / 5) / 5, delta=0.05)
                self.assertAlmostEqual(f.p["imp"], imp, delta=0.05)
                self.assertTrue(f.sure)
            self.assertEqual(c.fit("SNNG:5").p["m"], 5)
        widths = [c.fit("SNNG:5").fwhm for c in curves]
        self.assertTrue(widths[0] > widths[1] > widths[2])
        self.assertGreater(curves[2].fit("SNNG:5").r2, curves[2].fit("KAI2").r2)
        slow = ff.fit(self.T, ff.kai(np.log10(self.T), -4, 2), "SNNG:5")     # KAI data: the nucleation times are unknown, and it is said
        self.assertFalse(slow.sure)
        self.assertIn("n = 2", slow.note)
        names = {c[0] for c in dict(ff.tables([(c.sample, c) for c in curves], "SNNG:5"))["Parameters"]}
        self.assertTrue({"Write voltage", "m", "t peak", "t impingement", "FWHM of df/dlog t", "R²"} <= names)

    def test_curve_that_is_not_saturated_gets_a_note(self):
        import fe_fit as ff
        t = np.logspace(-7, -2, 40)
        y = ff.nls(np.log10(t), -3, 0.6)
        f = ff.fit(t, y / y[-1], "NLS")
        self.assertLess(f.p["w"], 0.5)
        self.assertIn("about 0.6 ", f.note)

    def test_processed_file_is_read_back(self):
        import fe_export as fx
        import fe_fit as ff
        import fe_kinetics as fk
        table = fk.group([fk.load_pulse(p) for p in sorted((DEMO / "kinetics").glob("*.txt"))])[0]
        for area, what in ((None, "ΔQ"), (1256.64, "Psw")):
            r = fk.process(table, area)
            sheet = fk.tables([("HZO 2.5 V", r)])
            with tempfile.TemporaryDirectory() as d:
                fx.save_origin_xlsx(sheet, Path(d) / "a.xlsx")
                fx.save_origin_txt(sheet[0][1], Path(d) / "a.txt")
                old = [c for c in sheet[0][1] if c[0] != "Write voltage"]       # as saved by version 1.10
                (Path(d) / "10 nm" / "Results").mkdir(parents=True)
                fx.save_origin_xlsx([("Kinetics", [(n, u, c.replace("HZO ", ""), v) for n, u, c, v in old])], Path(d) / "10 nm" / "Results" / "b.xlsx")
                for name, label in (("a.xlsx", "HZO 2.5 V"), ("a.txt", "HZO 2.5 V"), ("10 nm/Results/b.xlsx", "10 nm 2.5 V")):
                    m, = ff.load(Path(d) / name)
                    c = ff.prepare(m)
                    self.assertEqual((m.label, c.voltage, m.sets[0].what), (label, 2.5, what))
                    np.testing.assert_allclose(c.y, r.series["dQ"] / r.series["dQ"][-1], rtol=1e-6)
                    self.assertEqual(c.y[-1], 1)
        for name in ("PUND_A.dat", "Keithley_PUND.xlsx", "Keithley_Endurance.txt"):
            self.assertIsNone(ff.load(DEMO / name))

    def test_made_up_curves(self):
        import fe_fit as ff
        import made_up
        curves = [ff.prepare(m) for m in ff.load(DEMO / "Processed_kinetics.xlsx")]
        self.assertEqual([c.voltage for c in curves], [v for v, *_ in made_up.FITS])
        fits = [c.fit("NLS") for c in curves]
        for f, (_, z, w) in zip(fits, made_up.FITS):
            self.assertAlmostEqual(f.p["z"], z, delta=0.08)
            self.assertAlmostEqual(f.p["w"], w, delta=0.08)            # a little too small: normalized to the last point
        self.assertTrue(all(c.fit("KAI2").r2 < c.fit("NLS").r2 for c in curves))
        import fe_plots as pp                                          # measured: symbols, fitted: solid lines, also with many curves
        many = [(str(i), curves[i % 4]) for i in range(12)]
        ax = pp.fit_figure(many, pp.Style(), "fit", "NLS").axes[0]
        kinds = [(line.get_marker(), line.get_linestyle()) for line in ax.get_lines()]
        self.assertEqual((kinds.count(("o", "None")), kinds.count(("None", "-"))), (12, 12))
        sheets = dict(ff.tables([(c.sample, c) for c in curves], "NLS"))
        self.assertEqual(list(sheets), ["Normalized", "Fit", "Parameters"])
        np.testing.assert_allclose(next(c[3] for c in sheets["Parameters"] if c[0] == "w"), [f.p["w"] for f in fits])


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
        app.self_test(DEMO)


def needs_two_languages(test):
    """FerroView is offered in English only. These tests wait for the next language, see fe_lang.OFFERED"""
    def run(self):
        import fe_lang
        if "zh" not in fe_lang.languages():
            self.skipTest("English only")
        test(self)
    return run


class Languages(unittest.TestCase):
    """languages.csv: all texts of the window in every language"""
    def tearDown(self):
        import fe_lang
        fe_lang.use("en")

    @staticmethod
    def shown():
        """(file, line, text) of what the program can show: the arguments of T(), DataError(), notes.append() ... The parts that change are 7"""
        import ast

        def text(node):
            if isinstance(node, ast.Constant):
                return node.value if isinstance(node.value, str) else None
            if isinstance(node, ast.JoinedStr):
                return "".join(v.value if isinstance(v, ast.Constant) else "FerroView" if getattr(v.value, "id", "") == "APP" else "7" for v in node.values)
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) and (text(node.left) or text(node.right)):
                return (text(node.left) or "7") + (text(node.right) or "7")

        def all_texts(node):
            for part in (node.body, node.orelse) if isinstance(node, ast.IfExp) else node.values if isinstance(node, ast.BoolOp) else ():
                yield from all_texts(part)
            if t := text(node):
                yield t
        for path in sorted(ROOT.glob("*.py")):
            for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(n, ast.Call):
                    name, of = getattr(n.func, "attr", getattr(n.func, "id", "")), getattr(getattr(n.func, "value", None), "id", "")
                    if name in ("T", "DataError") or (of, name) == ("notes", "append") or path.name == "app.py" and (
                            name in ("say", "update_box") or name == "add" and getattr(n.args[0], "id", "") == "m"):
                        for t in (t for a in n.args for t in all_texts(a)):
                            if re.search("[A-Za-z]{2}", t) and t != "PUND" and (name != "add" or " " in t):
                                yield path.name, n.lineno, t

    def test_only_offered_languages(self):
        """The choice of version 1.12 or 1.13, or a table that is left in the folder, does not bring back a language"""
        import fe_lang
        if len(fe_lang.OFFERED) > 1:
            self.skipTest("several languages")
        with tempfile.TemporaryDirectory() as d:
            before, fe_lang.FILE = fe_lang.FILE, Path(d) / "languages.csv"
            self.addCleanup(setattr, fe_lang, "FILE", before)
            for table in (None, "en English,zh 中文\nOpen files…,打开文件…\n"):
                if table:
                    fe_lang.FILE.write_text(table, encoding="utf-8-sig")
                self.assertEqual(fe_lang.languages(), {"en": "English"})
                fe_lang.use("zh")
                self.assertEqual((fe_lang.now, fe_lang.T("Open files…")), ("en", "Open files…"))

    @needs_two_languages
    def test_every_text_has_a_translation(self):
        import csv
        import fe_lang
        with open(fe_lang.FILE, encoding="utf-8-sig", newline="") as f:
            head, *rows = csv.reader(f)
        self.assertEqual(head[:2], ["en English", "zh 中文"])
        self.assertEqual(len(rows), len({r[0] for r in rows}))
        shown = list(self.shown())
        self.assertGreater(len(shown), 400)
        for k, code in enumerate(list(fe_lang.languages())[1:], 1):
            for r in rows:
                self.assertTrue(r[k].strip(), r[0])
                self.assertEqual(set(re.findall(r"\{\d\}", r[0])), set(re.findall(r"\{\d\}", r[k])), r[0])
            fe_lang.use(code)
            self.assertEqual([x for x in shown if fe_lang._find(x[2]) is None], [], "add these texts to languages.csv")

    @needs_two_languages
    def test_parts_that_change(self):
        from fe_lang import T, use
        use("zh")
        self.assertEqual(T("Saved 3 files in D:/a. b"), "已在 D:/a. b 中保存 3 个文件")
        self.assertEqual(T("&File"), "文件(&F)")
        self.assertEqual(T("&Waveform…"), "波形(&W)…")
        self.assertEqual(T("11 files. 2 saved pulses found: Read 1, Read 2."), "11 个文件。找到 2 个已保存的脉冲：Read 1, Read 2。")
        self.assertEqual(T("No DHM file of the TF3000 is open.\n\nOpen one with “Open files…”, or drop it here.").split("\n")[0], "没有打开的 DHM 文件（TF3000）。")
        self.assertEqual(T("No DHM file is open.\n\nOpen one with “Open files…”, or drop it here.").split("\n")[0], "没有打开的 DHM 文件。")
        self.assertEqual(T("A text that nobody knows"), "A text that nobody knows")
        use("en")
        self.assertEqual(T("&File"), "&File")

    def test_the_installer_offers_the_same_languages(self):
        import fe_lang
        setup = (ROOT / "FerroView.iss").read_text(encoding="utf-8-sig")
        offered = dict(re.findall(r'^Name: "(\w+)"; MessagesFile: "([^"]+)"', setup, re.MULTILINE))
        self.assertEqual(list(offered), list(fe_lang.languages()))
        self.assertEqual("ShowLanguageDialog=yes" in setup, len(offered) > 1)
        for code, file in offered.items():
            self.assertTrue(file.startswith("compiler:") or (ROOT / file.replace("\\", "/")).is_file(), file)
            for text in ("SelectLanguageLabel", "StillInstalled")[len(offered) < 2:]:
                self.assertRegex(setup, rf"(?m)^{code}\.{text}=\S")


class Window(unittest.TestCase):
    """Tabs, lists and messages of the main window"""
    def setUp(self):
        import app
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.a, self.qt = app, app.QApplication.instance() or app.QApplication([])

    def window(self, *names):
        from PySide6.QtCore import QSettings
        self.settings = QSettings(str(Path(self.dir.name) / "settings.ini"), QSettings.IniFormat)
        self.settings.setValue("language", "en")
        w = self.a.Main(self.settings)
        self.addCleanup(w.close)
        self.open(w, *names)
        return w

    def open(self, w, *names):
        w.add_files([DEMO / n for n in names], remember=False)
        for e in w.entries:
            e.thick = e.thick or 10                                          # the files of the FM-DHM test do not know it
        w.recalculate()
        self.qt.processEvents()

    @staticmethod
    def items(box):
        return [box.itemData(i) for i in range(box.count())]

    def test_tabs(self):
        """A new file opens its own tab. After that only the user changes the tab"""
        w = self.window("DHM.dat")
        self.assertEqual(w.tabs.place, ("DHM", "tf"))
        for name, place in (("Keithley_DHM.xlsx", ("DHM", "k4200")), ("PUND_A.dat", ("PUND", "tf")), ("Keithley_PUND.xlsx", ("PUND", "k4200")),
                            ("FM.dat", ("FM", "tf")), ("fatigue/summary.csv", ("FM", "k4200")), ("CV.dat", ("CV", "tf")), ("Keithley_CV.xlsx", ("CV", "k4200")),
                            ("IV_2636.txt", ("IV", "k2636")), ("IV_4200A.xlsx", ("IV", "k4200")),
                            (next(DEMO.glob("*10nA*")).name, ("RV", "loops")), ("Processed_kinetics.xlsx", ("KIN", "fit"))):
            self.open(w, name)
            self.assertEqual(w.tabs.place, place, name)
            self.assertEqual({e.table.path.name for e in w.here()}, {Path(name).name}, name)       # the list shows the files of this tab only
        w.tabs.go("all")
        self.assertEqual(len(w.here()), len(w.entries))
        for row in range(len(w.entries)):
            w.files.selectRow(row)
            self.qt.processEvents()
            self.assertEqual(w.tabs.place, ("all", ""))
        for main, n in (("DHM", 3), ("PUND", 2), ("FM", 2), ("CV", 2), ("IV", 2)):
            w.tabs.go(main, "cmp")
            self.assertEqual(len(w.shown()), n, main)
            self.assertEqual(sum(not w.files.isRowHidden(i) for i in range(w.files.rowCount())), n)
        self.open(w, "Keithley_DHM.xlsx")                                    # opened a second time: nothing jumps away from the file
        self.assertEqual(w.tabs.place, ("DHM", "k4200"))

    def test_lists_offer_only_what_the_files_have(self):
        w = self.window("DHM.dat", "Keithley_DHM.xlsx", "fatigue/dhm_001_1cyc.csv", "PUND_A.dat", "FM.dat", "fatigue/summary.csv", "Keithley_Endurance.txt")
        w.tabs.go("DHM", "tf")
        self.assertEqual(self.items(w.loop_box), ["AC", "A", "C"])
        w.tabs.go("DHM", "k4200")
        w.files.selectRow(next(i for i, e in enumerate(w.entries) if "1cyc" in e.label))
        self.assertEqual(self.items(w.loop_box), ["AC", "A", "B", "C", "CB"])
        w.choose(w.loop_box, "CB")
        self.assertEqual(w.current().result.loop, "CB")
        w.files.selectRow(next(i for i, e in enumerate(w.entries) if e.label == "Keithley_DHM"))
        self.assertTrue(w.loop_box.isHidden())                               # an ordinary DHM file has only one loop
        self.assertEqual(self.items(w.show_box), ["split", "both", "P", "J", "time"])
        w.tabs.go("PUND", "tf")
        self.assertTrue(w.loop_box.isHidden())
        self.assertFalse(w.pund_box.isHidden())
        self.assertEqual(self.items(w.show_box), ["split", "both", "P", "J"])
        w.tabs.go("FM", "tf")
        self.assertTrue(w.pund_box.isHidden())
        names = [w.fm_show.itemText(i) for i in range(w.fm_show.count())]
        self.assertFalse([n for n in names if "joined" in n or "C − B" in n or "summary" in n], names)
        self.assertIn("Shift", self.items(w.fm_show))
        w.tabs.go("FM", "k4200")
        w.files.selectRow(next(i for i, e in enumerate(w.entries) if e.label == "Keithley_Endurance"))
        self.assertEqual(self.items(w.fm_show), ["Pr", "2Pr", "Psw", "dPsw"])           # the PUND endurance test measures no Ec
        self.assertEqual(w.fm_show.currentData(), "dPsw")
        w.files.selectRow(next(i for i, e in enumerate(w.entries) if e.label == "fatigue_summary"))
        names = [w.fm_show.itemText(i) for i in range(w.fm_show.count())]
        for n in ("Pr+ and Pr− (A and C joined)", "2Pr (C − B)", "Pr+ and Pr− (from summary.csv)"):
            self.assertIn(n, names)
        w.tabs.go("FM", "cmp")
        self.assertEqual(self.items(w.fm_show), ["split", "Pr", "2Pr", "Ec"])           # files of different tests together
        np.testing.assert_allclose(next(e for e in w.entries if e.label == "FM").result.cycles[0], 0.1)

    def test_loops_against_the_voltage(self):
        w = self.window("DHM.dat", "PUND_A.dat")
        for main, sub in (("DHM", "tf"), ("PUND", "tf"), ("DHM", "cmp")):
            w.loop_x.setCurrentIndex(0)
            w.tabs.go(main, sub)
            self.assertFalse(w.loop_x.isHidden())
            field = [ax.lines[0].get_xdata() for ax in w.visible_plot().fig.axes]
            w.loop_x.setCurrentIndex(1)
            axes = w.visible_plot().fig.axes
            self.assertEqual({ax.get_xlabel() for ax in axes}, {"V (V)"})
            for x, ax in zip(field, axes):
                np.testing.assert_allclose(ax.lines[0].get_xdata(), x * 6, rtol=1e-12)               # 60 nm: 1 MV/cm = 6 V
            self.assertIn("P–V", (w.quantity if sub == "cmp" else w.show_box).currentText())
            self.assertEqual([s["name"] for s in w.origin_job()["sheets"]], ["All data P-V", "All data J-V"])
            self.assertEqual([c[4] for c in w.origin_job()["sheets"][0]["columns"][:2]], ["X", "Y"])
        self.assertAlmostEqual(np.abs(axes[0].lines[0].get_xdata()).max(), np.abs(w.entries[0].result.V).max(), 6)       # the voltage of the file
        w.tabs.go("CV", "tf")
        self.assertTrue(w.loop_x.isHidden())
        self.assertEqual(self.settings.value("loop_x"), "V")                      # kept for the next start

    def test_tunnel_junctions(self):
        names = [p.name for p in made_up.files(DEMO) if "10nA" in p.name]
        w = self.window(*names)
        self.assertEqual((w.tabs.place, len(w.here()), len(w.shown())), (("RV", "loops"), 3, 1))             # the selected file
        self.assertTrue(w.files.isColumnHidden(3))                                # the thickness is not needed
        self.assertEqual({w.files.item(i, 4).text() for i in range(3)}, {"OK"})
        self.assertEqual((self.items(w.rv_show), self.items(w.rv_loop)), (["R", "logR", "I"], ["all", "last", 1, 2]))
        lines = lambda: [x for ax in w.visible_plot().fig.axes for x in ax.lines]
        self.assertEqual((w.loop_label.isHidden(), w.loop_box.isHidden(), len(lines())), (False, True, 2))
        w.choose(w.rv_loop, 2)
        self.assertEqual(len(lines()), 1)
        self.assertEqual(w.table.rowCount(), 6)                                   # always all loops of all files
        others = sum(w.table.columnWidth(c) for c in range(1, w.table.columnCount()))
        self.assertLessEqual(w.table.columnWidth(0), max(220, w.table.viewport().width() - others))      # a long name leaves room for the values
        if w.table.columnWidth(0) < w.table.sizeHintForColumn(0):                 # how wide the letters are depends on the computer
            self.assertEqual(w.table.item(0, 0).toolTip(), w.entries[0].label)
        heads = [w.table.horizontalHeaderItem(c).text() for c in range(w.table.columnCount())]
        self.assertEqual(heads[2:8], ["V max\n(V)", "V min\n(V)", "R after +V\n(MΩ)", "R after −V\n(MΩ)", "HRS / LRS", "TER\n(%)"])
        for e in w.entries:
            e.area = 1000
        w.recalculate()
        self.assertEqual(self.items(w.rv_show), ["R", "logR", "RA", "logRA", "I"])
        self.assertEqual(w.table.horizontalHeaderItem(10).text(), "RA after +V\n(kΩ·cm²)")
        w.tabs.go("RV", "cmp")
        w.choose(w.rv_loop, "all")
        self.assertEqual(len(lines()), 6)
        self.assertEqual(sorted(w.visible_plot().fig.axes[0].get_legend_handles_labels()[1]), ["1.5V", "1V", "2V"])        # what differs in the names
        job = w.origin_job()
        self.assertEqual([s["name"] for s in job["sheets"]], ["All data R-V"])
        self.assertEqual([c[4] for c in job["sheets"][0]["columns"][:4]], ["X", "Y", "Y", "Y"])
        self.assertEqual(self.a.different(["A_10nA_2", "A_10nA_3"]), ["A_2", "A_3"])                      # a number alone says nothing
        self.assertEqual(self.a.different(["A_1V", "B_1V_x"]), ["A_1V", "B_1V_x"])
        box = self.a.ExportDialog(w)
        self.assertEqual(set(box.checks), {"origin_xlsx", "origin_txt", "summary", "rv", "grid"})
        self.open(w, "R_cycles_A.txt", "R_cycles_B.txt")                      # both kinds of files are in one tab, but not in one plot
        self.assertEqual((w.tabs.place, len(w.here()), len(w.shown())), (("RV", "end"), 2, 1))
        self.assertTrue(w.geo.isHidden() and w.rv_loop.isHidden() and w.files.isColumnHidden(2))
        self.assertEqual((self.items(w.rv_show), w.rv_show.currentData(), len(lines())), (["logN", "N", "ratio", "step"], "logN", 2))
        self.assertEqual([w.table.horizontalHeaderItem(c).text() for c in range(4)], ["Cycles", "HRS\n(MΩ)", "LRS\n(kΩ)", "HRS / LRS"])
        self.assertEqual(w.table.rowCount(), len(w.current().result.cycles))
        w.choose(w.rv_show, "ratio")
        w.tabs.go("RV", "loops")
        self.assertEqual((w.rv_show.currentData(), len(w.here()), len(lines())), ("R", 3, 2))
        w.tabs.go("RV", "cmp")
        self.assertEqual((len(w.here()), self.items(w.rv_show)), (5, ["R", "logR", "RA", "logRA", "I", "logN", "N", "ratio", "step"]))
        self.assertEqual((w.rv_show.currentData(), len(lines())), ("ratio", 2))                     # the last choice
        self.assertEqual([s["name"] for s in w.origin_job()["sheets"]], ["All data R-Endurance"])
        w.choose(w.rv_show, "R")
        self.assertEqual((len(lines()), w.table.rowCount()), (6, 6))
        w.tabs.go("KIN", "data")
        self.assertEqual((w.loop_label.isHidden(), w.rv_loop.isHidden()), (True, True))

    def test_dc_loops(self):
        d = Path(self.dir.name)
        files = [made_up.dc_loops(d, f"DCIV-A1-1uA_{top:g}V_0.05_1uA_NPLC-10_Delay-{delay:g}_0", top, .05, loops, delay)
                 for top, delay, loops in ((1, .2, 4), (1, .05, 4), (1.5, .2, 2))]
        w = self.window("IV_2636.txt")
        lines = lambda: [x for ax in w.visible_plot().fig.axes for x in ax.lines]
        heads = lambda: [w.table.horizontalHeaderItem(c).text() for c in range(w.table.columnCount())]
        self.assertEqual((w.rv_loop.isHidden(), len(lines()), "Loop" in heads()), (True, 1, False))                 # one sweep
        self.open(w, *files)
        self.assertEqual((w.tabs.place, w.current().label, self.items(w.rv_loop)), (("IV", "k2636"), files[0].stem, ["all", "last", 1, 2, 3, 4]))
        self.assertEqual((w.rv_loop.isHidden(), w.loop_label.isHidden(), len(lines()), len({x.get_color() for x in lines()})), (False, False, 4, 4))
        self.assertEqual((w.files.item(1, 1).text(), heads()[:2], w.table.rowCount()), ("DC IV, ±1 V", ["Measurement", "Loop"], 1 + 4 + 4 + 2))
        self.assertEqual([w.table.item(r, 1).text() for r in range(5)], ["1", "1", "2", "3", "4"])
        w.choose(w.rv_loop, "last")
        x, = lines()
        np.testing.assert_array_equal(x.get_xdata(), w.current().result.loops[-1].V)
        w.tabs.go("IV", "cmp")
        w.files.selectRow(1)
        w.entries[0].use = False
        w.refresh_view()
        self.assertEqual((len(lines()), w.table.rowCount()), (3, 10))
        w.choose(w.rv_loop, "all")
        self.assertEqual((len(lines()), len({x.get_color() for x in lines()})), (10, 3))
        self.assertEqual(w.visible_plot().fig.axes[0].get_legend_handles_labels()[1], ["1V_Delay-0.2", "1V_Delay-0.05", "1.5V_Delay-0.2"])
        w.iv_show.setCurrentIndex(w.iv_show.findData("logI"))
        job = w.origin_job()
        curves = job["pages"][0]["layers"][0]["curves"]
        self.assertEqual([c["name"] for c in curves[:5]], ["1V_Delay-0.2", *(f"1V_Delay-0.2, loop {k}" for k in (2, 3, 4)), "1V_Delay-0.05"])
        self.assertEqual(sum(bool(c["legend"]) for c in curves), 3)
        self.assertEqual(job["sheets"][0]["columns"][3][:3], ["V", "V", "1V_Delay-0.2, loop 2"])
        box = self.a.ExportDialog(w)
        fig = box.iv_figure("logI", self.a.pp.Style())
        self.assertEqual(len(fig.axes[0].lines), 10)
        w.choose(w.rv_loop, 3)                                               # the file with two loops has no third one
        self.assertEqual((len(lines()), len(box.iv_figure("I", self.a.pp.Style()).axes[0].lines)), (2, 2))
        w.tabs.go("CV", "tf")
        self.assertTrue(w.rv_loop.isHidden())

    def test_names_that_look_the_same(self):
        """In a narrow list, long names are cut in the middle. When this makes them equal, only what differs is shown"""
        from PySide6.QtWidgets import QStyleOptionViewItem
        a, d = self.a, Path(self.dir.name)
        names = [f"DCIV-A1-{i}_1V_0.05_NPLC-10_Delay-{t:g}_0" for i in ("1uA", "100nA") for t in (.2, .05)]
        self.assertEqual(a.short_names(names), ["1uA_Delay-0.2", "1uA_Delay-0.05", "100nA_Delay-0.2", "100nA_Delay-0.05"])
        self.assertEqual(a.short_names(names[:2]), ["Delay-0.2", "Delay-0.05"])                      # not 0.2 and 0.05
        self.assertEqual(a.short_names(names[:1]), names[:1])
        w = self.window(*(made_up.dc_loops(d, n, 1, .05, 1) for n in names))

        def seen(width):
            out = []
            for row in range(w.files.rowCount()):
                o = QStyleOptionViewItem()
                o.initFrom(w.files)
                o.rect.setWidth(width)
                w.names.initStyleOption(o, w.files.model().index(row, 0))
                out.append(o.text)
            return out
        self.assertEqual(seen(5000), names)
        self.assertEqual(seen(50), ["…" + n for n in a.short_names(names)])      # room for two or three letters
        self.assertEqual([w.files.item(i, 0).text() for i in range(4)], names)

    def test_area_and_thickness(self):
        w = self.window("DHM.dat", "Keithley_DHM.xlsx")
        w.tabs.go("DHM", "tf")
        before = w.entries[0].result.params["TwoPr_uC_cm2"]
        w.area.setText("2513.28")
        w.thick.setText("120")
        w.apply_geometry(True)
        self.assertAlmostEqual(w.entries[0].result.params["TwoPr_uC_cm2"], before / 2, places=3)
        self.assertEqual((w.entries[2].area, w.entries[2].thick), (1256.64, 10))        # not in the list of this tab
        w.use_file_values()
        self.assertAlmostEqual(w.entries[0].result.params["TwoPr_uC_cm2"], before, places=6)

    def test_kinetics_from_data_to_compare(self):
        import fe_fit as ff
        w = self.window(*(f"kinetics/{p.name}" for p in sorted((DEMO / "kinetics").glob("*.txt"))))
        self.assertEqual(w.tabs.place, ("KIN", "data"))
        w.tabs.go("KIN", "fit")
        curve, = w.here()                                                    # comes from the sub-tab Data by itself
        self.assertIs(curve.source, w.entries[0])
        w.fit_buttons["NLS"].click()
        want = curve.result.fit("NLS")
        p = Path(self.dir.name) / "a.txt"
        ff.save_fitted(curve.result, curve.label, "NLS", p)
        self.open(w, p)
        self.assertEqual(w.tabs.place, ("KIN", "cmp"))
        saved, = w.here()
        got = saved.result.fit(ff.OWN)
        self.assertAlmostEqual(got.r2, want.r2, places=6)
        self.assertAlmostEqual(got.p["z"], want.p["z"], places=5)
        np.testing.assert_allclose(saved.result.y, curve.result.y, rtol=1e-6)
        marks = {(x.get_marker(), x.get_linestyle()) for x in w.visible_plot().fig.axes[0].get_lines() if len(x.get_xdata()) > 2}
        self.assertEqual(marks, {("o", "None"), ("None", "-")})              # data: symbols, fit: solid line

    def test_graph_properties(self):
        w = self.window("DHM.dat", "Keithley_DHM.xlsx", "PUND_A.dat", "FM.dat", "CV.dat", "IV_4200A.xlsx", "Processed_kinetics.xlsx",
                        *(f"kinetics/{p.name}" for p in sorted((DEMO / "kinetics").glob("*.txt"))))

        def curves():
            return [x for ax in w.visible_plot().fig.axes for x in ax.get_lines() if hasattr(x, "fv_symbol") and len(x.get_xdata())]
        w.open_graph()
        g = w.graph
        for main, _, subs in self.a.TABS:                                       # the icon stands behind the five others in every tab
            for sub, _ in subs or [("", "")]:
                w.tabs.go(main, sub)
                bar = w.visible_plot().bar
                icons = [a for a in bar.actions() if not a.icon().isNull()]
                self.assertEqual((len(icons), icons[-1]), (6, bar.graph))
                self.assertEqual(bar.graph.isEnabled(), bool(w.visible_plot().fig.axes), (main, sub))
                self.assertEqual(g.pages.widget(0).isEnabled(), bool(curves()), (main, sub))
        for place, kind, plot in ((("DHM", "cmp"), "loop", "line"), (("FM", "tf"), "fm", "both"), (("CV", "tf"), "cv", "both"), (("IV", "k4200"), "iv", "line"),
                                  (("PUND", "time"), "time", "line")):
            w.tabs.go(*place)
            self.assertEqual((g.kind.currentData(), next(k for k, b in g.type_buttons.items() if b.isChecked())), (kind, plot))         # the usual look
        w.tabs.go("DHM", "cmp")
        shown = lambda: [n for n, x in (("width", g.width_), ("symbol", g.symbol_row), ("size", g.size_), ("edge", g.edge), ("every", g.every)) if g.form.isRowVisible(x)]
        self.assertEqual((shown(), g.width_.text()), (["width"], "Automatic (1.5 pt)"))                                                 # a line has no symbols
        g.width_.stepBy(1)                                                      # from 1.5 pt on, not from 0
        self.assertEqual((g.width_.text(), {x.get_linewidth() for x in curves()}), ("1.75 pt", {1.75}))
        g.width_.stepBy(-20)
        self.assertEqual({x.get_linewidth() for x in curves()}, {0.25})         # never without a line
        g.reset()
        self.assertEqual(g.width_.text(), "Automatic (1.5 pt)")
        g.type_buttons["scatter"].click()
        self.assertEqual(shown(), ["symbol", "size", "edge", "every"])
        g.edge.stepBy(1)
        self.assertEqual({round(x.get_markeredgewidth(), 2) for x in curves()}, {1.19})                                                 # 0.94 + 0.25
        g.reset()
        g.put(plot="both", symbol="s", fill="top", size=6)
        self.assertEqual(shown(), ["width", "symbol", "size", "edge", "every"])
        self.assertEqual({(x.fv_symbol, x.get_markersize(), x.get_linestyle()) for x in curves()}, {(("s", "top"), 6, "-")})
        g.each.click()
        self.assertEqual([x.fv_symbol[0] for x in curves()], ["s", "o", "^"] * 2)                                                      # three files, P-E and J-E
        g.curve.setCurrentIndex(2)                                              # one file alone
        g.put(symbol="*", size=9)
        self.assertEqual([x.fv_symbol[0] for x in curves()], ["s", "*", "^"] * 2)
        self.assertEqual([e.mark for e in w.ticked()], [{}, {"symbol": "*", "size": 9}, {}])
        job = w.origin_job()
        self.assertEqual([(c["symbol"], c["inside"], c["size"]) for c in job["pages"][0]["layers"][0]["curves"]], [("s", "top", 6), ("*", "top", 9), ("^", "top", 6)])
        w.tabs.go("DHM", "tf")
        w.files.selectRow(w.entries.index(w.here()[0]))
        self.assertEqual({x.fv_symbol for x in curves()}, {("s", "top")})
        self.assertTrue(g.form.isRowVisible(g.type_row) and not g.form.isRowVisible(g.curve))
        w.tabs.go("PUND", "tf")
        self.assertEqual({x.fv_symbol for x in curves()}, {("s", "top")})                                                               # loops look the same everywhere
        w.tabs.go("CV", "tf")
        self.assertEqual({x.fv_symbol for x in curves()}, {("o", "solid")})                                                             # other plots do not change
        other = self.a.Main(self.settings)                                      # the next start
        self.addCleanup(other.close)
        self.assertEqual(other.marks, w.marks)
        w.tabs.go("DHM", "cmp")
        g.curve.setCurrentIndex(0)
        g.reset()
        self.assertEqual(({x.fv_symbol for x in curves()}, w.marks, [e.mark for e in w.ticked()]), ({("", "")}, {}, [{}, {}, {}]))
        for text in ("", "{", "[1]", '{"loop": {"size": -1}, "fm": {"plot": "x"}, "cv": {"new": 1}, "abc": {}, "iv": {"symbol": "s"}}'):          # damaged settings
            self.assertEqual(self.a.read_marks(text), {"iv": self.a.pp.Mark(symbol="s")} if "iv" in text else {})
        w.tabs.go("KIN", "fit")
        self.assertFalse(g.form.isRowVisible(g.type_row))                       # data are symbols, fits are lines

    def test_colors_and_axes_are_in_the_same_window(self):
        w = self.window("DHM.dat", "Keithley_DHM.xlsx", "CV.dat")
        w.tabs.go("DHM", "cmp")
        self.assertTrue(w.controls2.isHidden())                                 # no second row above the plot
        w.open_axes()
        g = w.graph
        self.assertIs(g.pages.currentWidget(), g.axes)
        for x in (w.pal, w.spread, w.reverse, w.c_p, w.c_j):
            self.assertIs(x.window(), g)
        self.assertTrue(g.colors.isRowVisible(w.pal) and not g.colors.isRowVisible(g.single))
        low = g.axes.rows["E"][0]
        low.setText("-3")
        low.editingFinished.emit()
        self.assertEqual([ax.get_xlim()[0] for ax in w.visible_plot().fig.axes], [-3, -3])
        self.assertEqual(g.pages.tabText(2), "Axes (set)")
        self.assertIn("orange dot", w.visible_plot().bar.graph.toolTip())
        w.tabs.go("CV", "tf")                                                   # another axis
        self.assertEqual(g.pages.tabText(2), "Axes")
        self.assertNotIn("orange dot", w.visible_plot().bar.graph.toolTip())
        w.tabs.go("DHM", "tf")
        self.assertTrue(g.colors.isRowVisible(g.single) and not g.colors.isRowVisible(w.pal))
        w.reset_axes()
        self.assertEqual(g.pages.tabText(2), "Axes")

    def test_english_only(self):
        import fe_lang
        if len(fe_lang.OFFERED) > 1:
            self.skipTest("several languages")
        w = self.window("DHM.dat")
        self.settings.setValue("language", "zh")                             # from version 1.13
        w = self.a.Main(self.settings)
        self.addCleanup(w.close)
        w.show()
        self.assertEqual((w.b_export.text(), w.language_bar.isHidden(), list(w.languages)), ("Export…", True, ["en"]))

    @needs_two_languages
    def test_languages(self):
        """Every note and list in Chinese, and the change of the language keeps files, choices and the tab"""
        import fe_lang
        self.addCleanup(self.a.use_language, "en")
        w = self.window()
        w.set_language("zh")
        w = self.qt.fv_window
        self.addCleanup(w.close)
        self.assertEqual(self.settings.value("language"), "zh")
        self.open(w, *(p.relative_to(DEMO) for p in made_up.files(DEMO)))
        for main, _, subs in self.a.TABS:
            for sub, _ in subs or [("", "")]:
                w.tabs.go(main, sub)
                for e in w.here():
                    w.files.selectRow(w.entries.index(e))
        names = re.compile(r"Keithley [\w-]+|(Pr. \(summary\.csv\)|Prrel.|Eshift|Wloss)\n\(.*\)")     # symbols are the same in every language
        self.assertEqual([x for x in fe_lang.missing if re.search("[a-z]{4,}", x) and not names.fullmatch(x)], [])
        self.assertEqual(w.b_export.text(), "导出…")
        self.assertIn("回线", w.loop_label.text())
        w.tabs.go("FM", "k4200")
        w.files.selectRow(next(i for i, e in enumerate(w.entries) if e.label == "fatigue_summary"))
        w.choose(w.fm_show, "2PrCB")
        w.order.setCurrentIndex(w.order.findData("NDPU"))
        n, cur, title = len(w.entries), w.current(), w.visible_plot().fig.axes[0].get_ylabel()
        w.set_language("en")
        w = self.qt.fv_window
        self.addCleanup(w.close)
        self.assertEqual((w.b_export.text(), len(w.entries), w.tabs.place, w.current().label), ("Export…", n, ("FM", "k4200"), cur.label))
        self.assertEqual((w.fm_show.currentData(), w.order.currentData()), ("2PrCB", "NDPU"))
        self.assertEqual(w.visible_plot().fig.axes[0].get_ylabel(), title)             # plots are English in every language

    def test_message_about_a_new_version(self):
        import json
        from PySide6.QtCore import QByteArray
        from PySide6.QtNetwork import QNetworkReply

        class Reply:
            def __init__(self, tag=None):
                self.tag = tag

            def error(self):
                return QNetworkReply.NoError if self.tag else QNetworkReply.HostNotFoundError

            def errorString(self):
                return "offline"

            def readAll(self):
                return QByteArray(json.dumps([{"tag_name": self.tag, "draft": False, "assets": [{"name": "Setup.exe"}]}]).encode())

            def deleteLater(self):
                pass
        w, seen = self.window(), []
        w.new_version = lambda tag, url: seen.append((tag, url))
        w.update_box = lambda *a: seen.append(a)
        w.updates_checked(Reply(), None, [])                                 # offline: no message, and it tries again the next time
        self.assertEqual((seen, self.settings.value("updates/last", "")), ([], ""))
        w.updates_checked(Reply("v" + self.a.VERSION), None, [])             # nothing new: no message
        self.assertEqual(seen, [])
        w.updates_checked(Reply("v99.0"), None, [])
        self.assertEqual(seen, [("v99.0", f"{self.a.SOURCE}/releases/tag/v99.0")])
        self.settings.setValue("updates/skip", "v99.0")
        w.updates_checked(Reply("v99.0"), None, [])                          # skipped by the user
        self.assertEqual(len(seen), 1)
        w.updates_checked(Reply("v99.1"), None, [])
        self.assertEqual(len(seen), 2)
        asked = []
        w.show()
        w.check_updates = lambda quiet=False: asked.append(quiet)
        timer, self.a.QTimer.singleShot = self.a.QTimer.singleShot, lambda ms, fn: fn()
        try:
            w.check_at_start()                                               # today it has already asked
            self.assertEqual(asked, [])
            self.settings.setValue("updates/last", "2026-01-01")
            w.check_at_start()
            self.assertEqual(asked, [True])
            w.a_auto.setChecked(False)
            w.check_at_start()
            self.assertEqual(asked, [True])
        finally:
            self.a.QTimer.singleShot = timer


if __name__ == "__main__":
    unittest.main()
