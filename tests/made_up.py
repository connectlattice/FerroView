# SPDX-License-Identifier: GPL-3.0-only
"""Invented measurement files for the tests and for the pictures of the manual. Nothing here was measured, and none of it is
part of the program.  python tests/made_up.py FOLDER"""
import shutil
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
NOTE = "SampleName: MADE UP, not measured data"
MM2, UM2, CM2 = 1.25664e-3, 1256.64, 1.25664e-5          # one 40 µm pad
EPS = 14 * 8.854e-14                                      # F/cm


def _table(columns):
    return "\n".join("\t".join(f"{v:.6e}" for v in row) for row in np.array(columns).T) + "\n"


def _charge(current, t):
    return np.r_[0, np.cumsum(np.diff(t) * (current[1:] + current[:-1]) / 2)]


# --------------------------------------------------------------------------
# aixACCT
# --------------------------------------------------------------------------
def pund(path, ec=4.6, pr=115, volts=39, seed=1, d=60):
    rng, n = np.random.default_rng(seed), 281
    t = np.linspace(0, 70e-6, n)
    ramp, w = 1 - abs(t / 35e-6 - 1), 0.28
    level, columns, start = -pr, [], 0
    for sign, switches in ((1, 1), (1, 0), (-1, 1), (-1, 0)):
        V, E = sign * volts * ramp, ramp * volts / d * 10
        f = 1 / (1 + np.exp(-(np.maximum.accumulate(E) - ec * (1 if sign > 0 else 0.96)) / w))
        f = (f - f[0]) / (f[-1] - f[0])
        leak = sign * 2.5 * np.sinh(E * 0.62) / np.sinh(6.5 * 0.62) * 20
        J = np.gradient(sign * 2 * pr * f * switches, t) * 1e-6 + EPS * np.gradient(V / (d * 1e-7), t) + leak
        current = J * CM2 + rng.normal(0, 0.6 * CM2, n)
        P = level + _charge(current, t) / CM2 * 1e6
        level += 2 * pr * switches * sign
        columns += [start + t, V + rng.normal(0, 0.004, n), current, P]
        start += 1
    path.write_text(f"PulseResult\n\nTable 1\n{NOTE}\nArea [mm2]: {MM2}\nThickness [nm]: {d}\nPund Amplitude [V]: {volts}\n"
                    + "\t".join(["Time [s]\tV [V]\tI [A]\tP [uC/cm2]"] * 4) + "\n" + _table(columns), encoding="utf-8")


def dhm(path, frequencies=(1000, 10000), ec=4.4, pr=110, volts=36, d=60):
    """Loop 2 starts with +V and loop 3 with -V, both from a film that relaxed in the pause before them. Loop 1 is the second half of
    loop 3 followed by the second half of loop 2. Its mean current is subtracted, and P is centred between +Vmax and -Vmax"""
    rng, n, out = np.random.default_rng(7), 801, []
    for k, f in enumerate(frequencies, 1):
        t = np.linspace(0, 1 / f, n)
        V, h = volts * np.interp(t * f, [0, .25, .75, 1], [0, 1, -1, 0]), n // 2
        vc, top = ec * (f / 1000) ** 0.05 * d / 10, 8 * pr * f * 1e-6 * volts / 3          # top: about the height of the switching peak
        I2, I3 = (_film(rng, t, v, start, pr, vc, 3, EPS / (d * 1e-7) * 1e6) + np.sign(v) * top / 50 * np.sinh(abs(v / d) * 8) / np.sinh(4.8) * CM2
                  for v, start in ((V, -.93), (-V, .93)))
        I1 = np.r_[I3[h:], I2[h + 1:]]
        offset = I1.mean()
        P1, P2, P3 = (_charge(i - offset, t) / CM2 * 1e6 for i in (I1, I2, I3))
        up, down = V.argmax(), V.argmin()
        P1 -= (P1[up] + P1[down]) / 2
        P2 += P1[up] - P2[up]
        P3 += P1[down] - P3[up]
        out.append(f"\nTable {k}\n{NOTE}\nArea [mm2]: {MM2}\nThickness [nm]: {d}\nHysteresis Frequency [Hz]: {f}\n"
                   f"Hysteresis Amplitude [V]: {volts}\nTime [s]\tV+ [V]\tV- [V]\tI1 [A]\tP1 [uC/cm2]\tI2 [A]\tP2 [uC/cm2]\tI3 [A]\tP3 [uC/cm2]\n"
                   + _table([t, V, -V, I1 - offset, P1, I2 - offset, P2, I3 - offset, P3]))
    path.write_text("DynamicHysteresis\n" + "\n".join(out), encoding="utf-8")


def fm(path):
    n = np.array([.1, 1, 2, 5, 10, 22, 46, 100, 215, 464, 1e3, 2.15e3, 4.64e3, 1e4, 2.15e4, 4.64e4, 1e5, 2.15e5, 4.64e5, 1e6])
    wake, tired, rng = 1 / (1 + (30 / n) ** 0.8), 1 / (1 + n / 3e6), np.random.default_rng(5)
    pr, ec = (92 + 24 * wake) * tired, 4.7 - 0.35 * wake

    def j(k):
        return 1 + rng.normal(0, k, n.size)
    vp, vm = ec * 6 * j(.004), -ec * 6 * .96 * j(.004)
    pp, pm = pr * j(.006), -pr * 1.01 * j(.006)
    pn = 14 * j(.01)
    sw, C = pp - pm + pn, 1.9e-12 * (1 + .05 * wake) * j(.004)
    columns = [n, 0 * n, vp, vm, pp, pm, pp * .94, pm * .94, sw, pn, sw - pn, 2.6 * pr * ec * 4, (vp + vm) / 2, 3e7 / (1 + n / 2e5), C,
               C * 60e-9 / (8.8541878e-12 * MM2 * 1e-6), 36 + 0 * n, -36 + 0 * n, pr * 1.08, -pr * 1.08, 5.4e-5 * pr / 110, -5.5e-5 * pr / 110]
    names = ("Vc+ [V]|Vc- [V]|Pr+ [uC/cm2]|Pr- [uC/cm2]|Prrel+ [uC/cm2]|Prrel- [uC/cm2]|Psw [uC/cm2]|Pnsw [uC/cm2]|dPsw [uC/cm2]|Wloss [uJ/cm2]|"
             "VcShift [V]|Rav [Ohm]|Cls [F]|Epsls [1]|Vmax+ [V]|Vmax- [V]|Pvmax+ [uC/cm2]|Pvmax- [uC/cm2]|Ipk+ [A]|Ipk- [A]").split("|")
    path.write_text(f"{NOTE}\nArea [mm2]: {MM2}\nThickness [nm]: 60\nFatigue Amplitude [V]: 36\nFatigue Offset [V]: 0\nFatigue Frequency [Hz]: 10000\n"
                    "Total Cycles: 1000000\nMeasurement Status: 0\nCycles [n]\tMeasurement Status [1]\t"
                    + "\t".join("1-DHM " + x for x in names) + "\n" + _table(columns), encoding="utf-8")


def cv(path):
    V = np.r_[np.linspace(.2, 30, 41), np.linspace(29.3, -30, 81), np.linspace(-29.3, .1, 40)]
    rng, peak = np.random.default_rng(6), np.where(np.gradient(V) > 0, 24., -24.)
    bump = np.exp(-((V - peak) / 4.2) ** 2)
    C = (15.5 * (1 - .0028 * abs(V)) + 3.2 * bump) * 8.8541878e-12 * MM2 * 1e-6 / 60e-9 * (1 + rng.normal(0, .0015, V.size))
    tan = (.012 + .009 * bump + .00035 * np.exp(abs(V) / 5.4)) * (1 + rng.normal(0, .015, V.size))
    path.write_text(f"{NOTE}\nArea [mm2]: {MM2}\nThickness [nm]: 60\nSsFrequency [Hz]: 10000\nSsAmplitude [V]: 0.5\nMax. Voltage [V]: 30\n"
                    "Measurement Status: 0\nBias [V]\tC [F]\ttan(delta) [1]\n" + _table([V, C, tan]), encoding="utf-8")


# --------------------------------------------------------------------------
# Keithley 4200A
# --------------------------------------------------------------------------
def _short(x):
    return float(f"{x:.6g}")


def _film(rng, t, V, state, pr=19.0, vc=1.35, w=0.32, cap=1.7):
    """Current of a film that starts in this state (-1 to 1)"""
    P = np.empty_like(V)
    for i, v in enumerate(V):
        if i and v > V[i - 1]:
            state = max(state, np.tanh((v - vc) / w))
        elif i and v < V[i - 1]:
            state = min(state, np.tanh((v + vc) / w))
        P[i] = pr * state + cap * v
    current = np.gradient(P * 1e-6 * CM2, t)
    return current + rng.normal(0, 0.004 * np.abs(current).max(), current.size)


def _book(path, run, module, inputs, head, rows):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = run
    ws.append([module, *head])
    for i, r in enumerate(rows):
        ws.append([1 if i == 0 else None, *r])
    wb.create_sheet("Calc")
    s = wb.create_sheet("Settings")
    for r in ([run], ["Last Executed", "made up"], ["Module Name", module], ["Parameter Name", "In/Out", "Type", "Value"],
              *([k, "Input", "DOUBLE", v] for k, v in (*inputs, ("Area [um2]", UM2), ("Thickness [nm]", 10)))):
        s.append(r)
    wb.save(path)


def keithley_cv(path):
    """A sweep of the capacitance unit (CVU): parallel capacitance and conductance of a 10 nm film at 100 kHz"""
    V = np.round(np.r_[np.arange(0, 3, .05), np.arange(3, -3, -.05), np.arange(-3, .01, .05)], 4)
    rng, f = np.random.default_rng(9), 1e5
    bump = np.exp(-((V - np.where(np.gradient(V) > 0, 1.1, -1.1)) / .55) ** 2)
    C = (27 * (1 - .03 * abs(V)) + 9 * bump) * 8.8541878e-12 * UM2 * 1e-12 / 10e-9 * (1 + rng.normal(0, .001, V.size))
    tan = (.008 + .006 * bump + .0004 * np.exp(abs(V) / .8)) * (1 + rng.normal(0, .01, V.size))
    _book(path, "Run13", "cv-cap", [("AC Drive (mV RMS)", "30")], ["Time", "Cp_GB", "Gp_GB", "DCV_GB", "F_GB", "CVU1S"],
          [[_short(.2 * i), _short(c), _short(2 * np.pi * f * c * d), v, f, 0] for i, (v, c, d) in enumerate(zip(V.tolist(), C, tan))])


def keithley(folder):
    rng = np.random.default_rng(7)
    t = np.linspace(0, 1e-3, 801)
    V = 3 * np.interp(t / 1e-3, [0, .25, .75, 1], [0, 1, -1, 0])
    current = _film(rng, t, V, -0.98)
    _book(folder / "Keithley_DHM.xlsx", "Run11", "doubleSweepSeg", [("riseTime", "2.5e-4"), ("V1", "3"), ("V2", "-3")],
          ["Vforce", "Imeas", "Charge", "Time"], [list(map(_short, r)) for r in zip(V, current, _charge(current, t), t)])

    rise, wait = 2.5e-4, 1e-4
    x, y, k = [0], [0], wait
    for s in (1, 1, -1, -1):
        x += [k, k + rise, k + 2 * rise]
        y += [0, 3 * s, 0]
        k += 2 * rise + wait
    t = np.linspace(0, k, 3001)
    V = np.interp(t, x + [k], y + [0])
    current = _film(rng, t, V, -0.98)

    def charge(a, b):
        use = (t >= a) & (t <= b)
        return float(_charge(current[use], t[use])[-1])
    c = []
    for n in range(4):
        a = wait + n * (2 * rise + wait)
        c += [charge(a, a + rise), charge(a + rise, a + 2 * rise)]
    c += [c[0] - c[2], ((c[0] - c[2]) - (c[4] - c[6])) / 2]
    names = ["P", "Pa", "U", "Ua", "N", "Na", "D", "Da", "Psw", "Qsw"]
    _book(folder / "Keithley_PUND.xlsx", "Run12", "pundTest", [("Vp", "3"), ("trf", "2.5e-4"), ("td", "1e-4")], ["V", "I", "t", *names],
          [[*map(_short, z), *(map(_short, c) if i == 0 else [])] for i, z in enumerate(zip(V, current, t))])

    n = np.unique(np.round(np.logspace(0, 9, 28)).astype(int))
    rows = []
    for a, b in zip(n, 30 + 6 / (1 + (2e3 / n) ** .8) - 22 / (1 + (2e8 / n) ** .9)):
        U, D = 12.4 + rng.normal(0, .05), -12.6 + rng.normal(0, .05)
        P, N = U + b * .98, D - b * 1.02
        values = [P, -11.9, U, -11.8, N, 12.1, D, 12.0, P - U, ((P - U) - (N - D)) / 2]
        rows.append("\t".join([str(a), *(f"{v * 1e-6 * CM2:.6g}" for v in values)]))
    (folder / "Keithley_Endurance.txt").write_text(
        "\n".join(["Made up, not measured data", f"Area [um2]: {UM2}", "\t".join(["iteration", *names]), *rows]) + "\n", encoding="utf-8")


def fm_dhm(folder, cycles=(0, 1, 10, 100, 1000), amp=5.0, points=2000):
    """Files of the custom test FM-DHM: loops A, B, C at every cycle number, and what the test calculates from them.
    The film switches 2·pr and leaks more at negative voltage; all its values are made up."""
    folder.mkdir(parents=True, exist_ok=True)
    rng, area = np.random.default_rng(11), UM2 * 1e-8
    t = np.arange(points) * 1e-4 / points
    tri = amp * np.interp(t / 1e-4, [0, .25, .75, 1], [0, 1, -1, 0])
    summary, book, loops = [], [], []
    for k, n in enumerate(cycles):
        pr = 20 - 1.5 * k
        lines, I = ["loop,index,time_s,V_drive,I_drive_A,V_sense,I_sense_A"], {}
        for j, (name, V, start) in enumerate((("A", tri, -0.98), ("B", -tri, -0.98), ("C", -tri, 0.98))):
            leak = 2e-5 * np.where(V > 0, 1, -1.6) * (np.exp(np.abs(V) / 1.2) - 1) / np.exp(amp / 1.2)
            I[name] = _film(rng, t, V, start, pr=pr) + leak
            lines += [f"{name},{j * points + i},{1 + a:.9g},{b:.6g},{c:.6g},0,{-c:.6g}" for i, (a, b, c) in enumerate(zip(t, V, I[name]))]
        (folder / f"dhm_{k:03d}_{n}cyc.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        off = {x: I[x].mean() for x in "AC"}
        off["B"] = (off["A"] + off["C"]) / 2
        q = {x: _charge(I[x] - off[x], t) * 1e6 / area for x in "ABC"}
        a = q["A"] - (q["A"].max() + q["A"].min()) / 2
        h, top = points // 2, points // 4
        up, down = np.flatnonzero((a[:top] < 0) & (a[1:top + 1] >= 0)), h + np.flatnonzero((a[h:h + top] > 0) & (a[h + 1:h + top + 1] <= 0))
        vc = [tri[i[0]] if i.size else 0 for i in (up, down)]
        psw, pnsw = q["B"][h + top] - q["B"][h], abs(q["B"][top])
        summary.append([n, a[h], a[0], *vc, psw, pnsw, psw - pnsw, np.abs(I["A"] - off["A"]).max()])
        i = np.round(np.linspace(0, points - 1, 200)).astype(int)
        loops += [[v, p, n] for v, p in zip(tri[i], a[i])]
    names = ["Cycles", "PrP", "PrN", "VcP", "VcN", "Psw", "Pnsw", "dPsw", "Ipk"]
    units = ["", *["_uCcm2"] * 2, *["_V"] * 2, *["_uCcm2"] * 3, "_A"]
    head = f"# FatAmp {amp - 1:g} V, FatFreq 5000 Hz, FatCycles {cycles[-1]}, DhmAmp {amp:g} V, DhmFreq 10000 Hz, DhmWait 1 s, Area {UM2} um2"
    (folder / "summary.csv").write_text("\n".join([head, ",".join(a + b for a, b in zip(names, units)) + ",BaseCorr",
                                                   *(",".join(f"{x:.6g}" for x in r) + ",1" for r in summary)]) + "\n", encoding="utf-8")
    (folder / "progress.log").write_text("made up\n", encoding="utf-8")
    for i, x in enumerate(loops):
        book.append([*(map(_short, summary[i]) if i < len(summary) else [None] * len(names)), *map(_short, x)])
    _book(folder / "FM-DHM.xlsx", "Run5", "FE_FatigueDHM", [("FatAmp", amp - 1), ("FatFreq", 5000), ("DhmAmp", amp), ("DhmFreq", 10000),
                                                            ("AreaUm2", UM2)], [*names, "AllV", "AllP", "AllCyc"], book)


RAMP = 2.5e-4
WIDTHS = [1e-7, 2e-7, 5e-7, 1e-6, 2e-6, 5e-6, 1e-5, 2e-5, 1e-4, 1e-3, 1e-2]
_TIMES = dict(rise=RAMP, fall=RAMP, delay=RAMP)
WAVE = {"name": "Made up 2.5 V", "before": RAMP, "first": WIDTHS[0], "last": WIDTHS[-1], "n": len(WIDTHS), "spacing": "From the files", "pulses": {
    "Pre-pole": dict(_TIMES, V=-4, width=RAMP, saved=False), "Write": dict(V=2.5, rise=1e-7, width=None, fall=1e-7, delay=RAMP, saved=False),
    "Read 1": dict(_TIMES, V=-4, width=0, saved=True), "Read 2": dict(_TIMES, V=-4, width=0, saved=True)}}


def kinetics(folder):
    """An Excel file with one sheet per write pulse, and the text files made from it"""
    from openpyxl import Workbook
    import fe_split as ks
    rng, n = np.random.default_rng(7), 500
    dt = RAMP * 2 / n
    t = np.arange(n) * dt
    V = -4 * np.where(t < RAMP, t / RAMP, 2 - t / RAMP)
    wb = Workbook()
    wb.remove(wb.active)
    for k, w in enumerate(WIDTHS):
        part = .5 + np.arctan((np.log10(w) - np.log10(1.6e-6)) / .28) / np.pi
        peak = np.exp(-((t / RAMP - .33 - .012 * k) / .10) ** 2 / 2)
        peak *= 2 * 18e-6 * CM2 * part / (peak.sum() * dt)
        base = np.where(t < RAMP, 1, -1) * 2.2e-11 * 4 / RAMP * (1 - .9 * np.exp(-np.minimum(t, np.abs(t - RAMP)) / 5e-6))
        ws = wb.create_sheet(f"Run{101 + k}")
        ws.append(["PMU_SegArb_ExampleB", "VMeasCh1", "IMeasCh1", "VMeasCh2", "IMeasCh2", "TimeOutput"])
        for read, current in enumerate((base + peak, base)):
            for a, v, i in zip(5 * RAMP + 2e-7 + w + RAMP + read * 3 * RAMP + t, V, current):
                ws.append([None, _short(v + rng.normal(0, .0015)), _short(-i + rng.normal(0, 1.5e-8)), float(f"{rng.normal(0, .001):.4g}"),
                           _short(i + rng.normal(0, 1.5e-8)), float(f"{a:.10g}")])
    s = wb.create_sheet("Settings")
    for k in range(len(WIDTHS)):
        for r in ([f"Run{101 + k}"], ["Last Executed", f"1/1/2026 12:{k:02d}:00"], ["Parameter Name", "In/Out", "Type", "Value"],
                  ["IRangeCh1", "Input", "DOUBLE", "1E-5"], ["IRangeCh2", "Input", "DOUBLE", "1E-5"]):
            s.append(r)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "HZO.xlsx"
    wb.save(path)
    book = ks.KeithleyFile(path)
    times, ranges = book.times(), book.ranges()
    for sheet, w in zip(book.sheets, ks.clock_widths([ks.look(*book.table(x)) for x in book.sheets], WIDTHS[0])):
        book.save(sheet, 2.5, w, times[sheet], [f"Current range Ch{c} (A): {v:g}" for c, v in ranges[sheet].items()] + ks.describe(WAVE))


def leakage(V, d=60, seed=0):
    """Made-up current density (A/cm²) with ohmic and field-assisted parts and a little noise"""
    rng, E = np.random.default_rng(seed), V / d * 10
    J = 2e-9 * E + np.sign(E) * 6e-9 * np.abs(E) * (np.exp(5.4 * np.sqrt(np.abs(E))) - 1) * np.where(E < 0, .45, 1)
    return J * (1 + rng.normal(0, .02, len(V))) + rng.normal(0, 1.5e-9, len(V))


def dc_iv(folder):
    """A Keithley 4200A workbook (anode swept 0 → + → − → 0) and a text file of a Keithley 2636"""
    from openpyxl import Workbook
    V = np.concatenate([np.arange(0, 20, .2), np.arange(20, -20, -.2), np.arange(-20, .1, .2)])
    I = leakage(V, seed=4) * 1256.64e-8
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["AnodeI", "AnodeV", "CathodeI", "CathodeV", "Time"])
    for k, (v, i) in enumerate(zip(V, I)):
        ws.append([_short(i), _short(v), _short(-i), 0, _short(.12 * k)])
    s = wb.create_sheet("Settings")
    for row in (["Test Name", "vfd#1@1"], ["Mode", "Sweeping"], ["Device Terminal", "Anode", "Cathode"], ["Start/Bias", 0, 0], ["Compliance", .1, .1]):
        s.append(row)
    wb.save(folder / "IV_4200A.xlsx")
    V = np.round(np.arange(0, 24.01, .25), 3)
    I = leakage(V, seed=5) * 3.2 * 1256.64e-8
    with open(folder / "IV_2636.txt", "w", encoding="utf-8", newline="\r\n") as f:    # no header, a remark in the first line
        for k, (v, i) in enumerate(zip(V, I)):
            f.write(f"\t{v:g}\t{i:.5E}" + ("\tIV data: Voltage(V), Current(A).Testing time:2026/1/1/12:00:00" if k == 0 else "") + "\n")


def dc_loops(folder, name="IV_loops_1.5V_Delay-0.2", top=1.5, step=.025, loops=3, delay=.2, points=None, seed=0):
    """Loops 0 → + → − → 0 of a made-up thin film, as the LabVIEW program for the Keithley 2636 saves them with the time: no header, a remark
    in the first line. points: the measurement was stopped after so many points"""
    rng, n = np.random.default_rng(seed), round(top / step)
    one = np.r_[np.arange(0, n), np.arange(n, -n, -1), np.arange(-n, 1)] * step
    V = np.round(np.tile(one, loops), 4)[:points]
    way = np.sign(np.diff(V, prepend=V[0] - step, append=V[-1]))[1:]                                   # the current is higher on the way up
    later = 1 + .5 * (np.arange(len(V)) // len(one))                                                   # and grows from loop to loop
    I = 6e-10 * np.sinh(np.abs(V) / .28) * np.sign(V) * (1 + .22 * way) * later + 3e-11 * way
    I = I * (1 + rng.normal(0, .01, len(V))) + rng.normal(0, 2e-12, len(V))
    t = np.cumsum(np.r_[0, .204 + delay + rng.normal(0, 3e-4, len(V) - 1)])
    path = Path(folder) / f"{name}.txt"
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        for k, row in enumerate(zip(t, V, I)):
            f.write("\t{:.10g}\t{:g}\t{:.5E}".format(*row) + ("\tIV data: Time(s), Voltage(V), Current(A).Testing time:2026/1/1/12:00:00" if k == 0 else "") + "\n")
    return path


# highest write voltage of the R-V loops of one made-up tunnel junction
JUNCTION = (1, 1.5, 2)


def rv(folder, top=2.0, loops=2, step=.05, read=-.1, low=60e6, high=190e6, seed=0, name="A1", remark=True, uneven=False,
       pulse=.001, wait=.001, length=.3, stop=None):
    """R-V loops as our LabVIEW program saves them: the waveform in two columns, the reads in three more, filled up with zeros, and a
    Chinese remark in the first line. Positive pulses set the low resistance, both states switch at 0.85 V. uneven: write pulses of 1 to 3 ms.
    pulse, wait, length: of the write pulse, the pause and the read, s. stop: the measurement was stopped after so many reads"""
    from math import erf
    rng, n = np.random.default_rng(seed), round(top / step)
    one = np.r_[np.arange(0, n), np.arange(n, -n, -1), np.arange(-n, 1)] * step
    part = lambda v: .5 + .5 * erf((v - .85) / .22 / 2 ** .5)            # of the film that a pulse of this height switches
    t, wave, reads, state = .0, [], [], .35
    for k in range(loops):
        for v in one:
            state = max(state, part(v)) if v > 0 else min(state, 1 - part(-v))
            R = low * (high / low) ** (1 - state) * (1 + rng.normal(0, .012))
            a = t + (pulse if not uneven else rng.choice([.001, .002, .003], p=[.7, .25, .05]))
            b, c = a + wait, a + wait + length
            wave += [(t, 0), (t, 0), (t, v), (a, v), (a, 0), (b, 0), (b, read), (c, read), (c, 0)]
            reads.append((c, v, read / R))
            t = c + rng.uniform(-.0009, .0018)                            # the clock of the program: a write can begin before the read ends
    reads = reads[:stop]
    path = Path(folder) / f"{name}_10nA_10uA_{top:g}V_{step:g}_{pulse * 1000:g}ms_{read:g}V_1ms_1ms_{loops}.txt"
    with open(path, "w", encoding="gb18030", newline="\r\n") as f:
        for i, (x, u) in enumerate(wave):
            t, v, c = reads[i] if i < len(reads) else (0, 0, 0)
            f.write(f"\t{x:.10g}\t{u:.4g}\t{t:.10g}\t{v:.4g}\t{c:.5E}" + "\tRV测试数据，时间(s)，输出电压(V)；时间(s)，输出电压(V),测试电流(A)。    测试时间：2026/1/1/12:00:00" * (remark and i == 0) + "\n")
    return path


def r_cycles(folder, name="R_cycles_A", high=2.2e7, low=1.6e3, wear=6e5, last=6.3, seed=0, names=True):
    """Both states of a made-up junction against the cycles. They come closer after so many cycles"""
    rng, n = np.random.default_rng(seed), np.unique(np.round(np.logspace(0, last, 45)))
    good = 1 / (1 + (n / wear) ** 1.2)
    a = high * 10 ** (-.8 * (1 - good)) * (1 + rng.normal(0, .05, len(n)))
    b = low * 10 ** (1.3 * (1 - good)) * (1 + rng.normal(0, .04, len(n)))
    path = Path(folder) / f"{name}.txt"
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("Cycles\tHRS (Ohm)\tLRS (Ohm)\n" * names + "".join(f"{x:.0f}\t{y:.4e}\t{z:.4e}\n" for x, y, z in zip(n, a, b)))
    return path


# voltage, log t1, w of the processed curves
FITS = ((18, -3.6, .42), (20, -4.4, .30), (22, -5.1, .21), (24, -5.7, .14))


def processed(path):
    """Switching curves of one film at four voltages, as Export… saves them"""
    import fe_export as fx
    import fe_fit as ff
    rng, t, cols = np.random.default_rng(11), np.logspace(-7, -1, 43), []
    for v, z, w in FITS:
        p = 210 * (ff.nls(np.log10(t), z, w) + rng.normal(0, .006, len(t)))
        a, b = p * CM2 * 1e3 + .4, np.full(len(t), .4)
        cols += [("Write width", "s", f"Film A {v} V", t), ("Q Read 1", "nC", f"Film A {v} V", a), ("Q Read 2", "nC", f"Film A {v} V", b),
                 ("ΔQ", "nC", f"Film A {v} V", a - b), ("Psw", "µC/cm²", f"Film A {v} V, ΔQ/A", p), ("Write voltage", "V", f"Film A {v} V", np.full(len(t), v))]
    fx.save_origin_xlsx([("Kinetics", cols)], path)


# voltage, log10 of α^(−1/m), log10 of t_imp of the abrupt curves
ABRUPT = ((30, -4.9, -4.35), (33, -5.15, -5.05), (36, -5.5, -5.75))


def abrupt(path):
    """Switching that gets steeper with the voltage: SNNG with m = 5"""
    import fe_export as fx
    import fe_fit as ff
    rng, t, cols = np.random.default_rng(12), np.logspace(-7, -3, 49), []
    for v, a, imp in ABRUPT:
        y = 220 * (ff.snng(np.log10(t), a, imp, 5) + rng.normal(0, .004, len(t)))
        cols += [("Write width", "s", f"Film B {v} V", t), ("Psw", "µC/cm²", f"Film B {v} V, ΔQ/A", y), ("Write voltage", "V", f"Film B {v} V", np.full(len(t), v))]
    fx.save_origin_xlsx([("Kinetics", cols)], path)


def write_all(folder):
    """All files. Returns the ones to open: the kinetics workbook has to be split first"""
    folder = Path(folder)
    shutil.rmtree(folder / "kinetics", ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    pund(folder / "PUND_A.dat")
    pund(folder / "PUND_B.dat", ec=3.4, pr=95, seed=2)
    dhm(folder / "DHM.dat")
    fm(folder / "FM.dat")
    cv(folder / "CV.dat")
    keithley(folder)
    keithley_cv(folder / "Keithley_CV.xlsx")
    processed(folder / "Processed_kinetics.xlsx")
    abrupt(folder / "Processed_abrupt.xlsx")
    dc_iv(folder)
    dc_loops(folder)
    for k, top in enumerate(JUNCTION):
        rv(folder, top, seed=k)
    r_cycles(folder)
    r_cycles(folder, "R_cycles_B", 1.5e7, 5e3, 2e4, seed=1, names=False)
    kinetics(folder / "kinetics")
    fm_dhm(folder / "fatigue")
    return files(folder)


def files(folder):
    folder = Path(folder)
    return sorted(p for p in folder.iterdir() if p.is_file()) + sorted((folder / "kinetics").glob("*.txt")) + sorted((folder / "fatigue").glob("*.[cx]*"))


if __name__ == "__main__":
    print(len(write_all(sys.argv[1])), "files")
