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


class Keithley(unittest.TestCase):
    """DHM, PUND and endurance files of a Keithley 4200A"""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def rows(self, name):
        import fe_split as ks
        book = ks.KeithleyFile(DEMO / f"demo_synthetic_Keithley_{name}.xlsx")
        return [[ks._text(c) for c in r] for r in book.rows(book.sheets[0])]

    def write(self, name, rows, sep="\t"):
        path = self.dir / name
        path.write_text("\n".join(sep.join(map(str, r)) for r in rows), encoding="utf-8")
        return path

    def wave(self, name, t, V, I, head=("VMeasCh1", "IMeasCh1", "VMeasCh2", "IMeasCh2", "TimeOutput")):
        return self.write(name, [head, *([v, -i, 0, i, x] for x, v, i in zip(t, V, I))])

    def test_dhm_like_the_matlab_script(self):
        path = DEMO / "demo_synthetic_Keithley_DHM.xlsx"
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
        m = load_file(DEMO / "demo_synthetic_Keithley_PUND.xlsx")[0]
        r = process(m, 1256.64, 10)
        self.assertEqual((m.kind, len(m.sets), m.conditions), ("PUND", 4, "3 V, 250 µs rise"))
        qsw = float(m.meta["Qsw [C]"]) * 1e6 / 1256.64e-8
        self.assertAlmostEqual(r.params["TwoPr_uC_cm2"], qsw, delta=0.01 * qsw)
        self.assertAlmostEqual(r.params["Ec_pos_MV_cm"], 1.35, delta=0.05)
        t, v, regions = pulse_train(m, "V", 4)
        self.assertAlmostEqual(regions[1][0] - regions[0][1], 1e-4, delta=3e-6)          # the real wait between the pulses

    def test_endurance_needs_only_the_area(self):
        m = load_file(DEMO / "demo_synthetic_Keithley_Endurance.txt")[0]
        r = process(m, 1256.64, None)
        self.assertEqual((m.kind, m.needs_thickness), ("FM", False))
        np.testing.assert_allclose(r.series["2Pr"], m.columns["Qsw [C]"] * 1e6 / 1256.64e-8)
        np.testing.assert_allclose(r.series["Pr+"] - r.series["Pr-"], r.series["2Pr"], rtol=1e-4)
        lines = [x.split("\t") for x in (DEMO / "demo_synthetic_Keithley_Endurance.txt").read_text().splitlines()[2:]]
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
            path.write_bytes((DEMO / f"demo_synthetic_Keithley_{name}.xlsx").read_bytes())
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

    def test_demo_excel_gives_demo_text(self):
        from pathlib import Path
        import fe_split as ks
        book = ks.KeithleyFile(Path(__file__).resolve().parents[1] / "demo" / "kinetics" / "demo_synthetic_HZO.xlsx")
        widths = ks.clock_widths([ks.look(*book.table(s)) for s in book.sheets], 1e-7)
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
