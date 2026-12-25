# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""Switching kinetics from write pulses of different width: switched charge = Read 1 − Read 2."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

import fe_split as ks
from fe_core import DataError, Measurement

# key, menu, axis label, unit
QUANTITIES = (("dQ", "Switched charge ΔQ", "ΔQ", "nC"), ("dP", "Switched polarization Psw = ΔQ/A", "Psw", "µC/cm²"),
              ("P", "ΔQ/2A (compare with Pr)", "ΔQ/2A", "µC/cm²"), ("f", "Switched fraction", "Fraction", ""))
# key, menu
VIEWS = (("diff|kin", "Switching current and kinetics, two plots"), ("kin", "Kinetics: against write width"),
         ("reads", "Read 1 and Read 2"), ("diff", "Switching current: Read 1 − Read 2"),
         ("diffV", "Read 1 − Read 2 against voltage"), ("charge", "Charge during the read"),
         ("wave_V|wave_I", "Waveform as saved: voltage and current"), ("wave_V", "Waveform as saved: voltage"),
         ("wave_I", "Waveform as saved: current"))


@dataclass
class Pulse:
    """One text file: the two reads after one write pulse."""
    path: Path
    sheet: str
    voltage: float | None      # V, write pulse
    width: float | None        # s, write pulse
    t: np.ndarray              # s, from the start of the read
    V: np.ndarray              # V, during Read 1
    I1: np.ndarray             # A, Read 1. Positive = the direction of the read voltage
    I2: np.ndarray             # A, Read 2
    note: str = ""             # clipped current
    bad: bool = False          # both channels clipped: the charge is too small
    info: dict = field(default_factory=dict)


@dataclass
class Kinetics:
    pulses: list               # sorted by write width
    width: np.ndarray          # s
    Q1: np.ndarray             # nC
    Q2: np.ndarray
    series: dict               # see QUANTITIES
    charge: list               # ΔQ during the read, nC, one array per pulse
    area_um2: float | None
    notes: list


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------
def is_pulse_file(path):
    if Path(path).suffix.lower() != ".txt":
        return False
    try:
        with open(path, encoding="utf-8") as f:
            return f.readline().strip() == ks.TITLE
    except (OSError, ValueError):
        return False


def _edge(t, v, start, end, top):
    """(time at 0 V, time at half height) of a rising or falling edge, from a straight line through its 20 to 80 %."""
    x = v[start:end] / top
    use = np.flatnonzero((x > 0.2) & (x < 0.8))
    if len(use) < 4:                                   # an edge of only a few samples
        k = start + int(np.argmin(np.abs(x - 0.5)))
        return t[k], t[k]
    slope, at0 = np.polyfit(x[use], t[start:end][use], 1)
    return at0, at0 + slope / 2


def _reads(t, v):
    """Positions of the two reads: (first sample of Read 1, first sample of Read 2, number of samples)"""
    p = ks._pulses(t, v)
    if len(p) < 2 or p[-1][0] != p[-2][0]:
        raise DataError("The two read pulses were not found.")
    step = float(np.median(np.diff(t)))
    gaps = np.flatnonzero(np.diff(t) > 5 * step) + 1
    out = []
    for _, a, b, top in p[-2:]:
        i, j = np.searchsorted(t, a), np.searchsorted(t, b)
        first = max([0, *gaps[gaps <= i]])             # recorded without a break from here ...
        last = min([len(t), *gaps[gaps > i]])          # ... to here
        peak = i + int(np.argmax(np.abs(v[i:j + 1])))
        lo = i
        while lo > first and v[lo - 1] / top > 0.05:
            lo -= 1
        hi = j
        while hi < last - 1 and v[hi + 1] / top > 0.05:
            hi += 1
        up0, up = _edge(t, v, lo, max(peak, lo + 1), top)
        down0, _ = _edge(t, v, min(peak, hi - 1), hi + 1, top)
        begin, end = max(first, int(np.searchsorted(t, up0))), min(last, int(np.searchsorted(t, down0)) + 1)
        slack = 0.005 * (end - begin)                  # saved from the start to the end of the read: use all of it
        out.append((first if begin - first < slack else begin, last if last - end < slack else end, up, first, last))
    (a, end, up1, _, _), (_, _, up2, first2, last2) = out
    b = a + int(np.searchsorted(t, up2) - np.searchsorted(t, up1))       # same point of the pulse, not only same length
    if abs(b - first2) <= 3 and (a == 0 or a in gaps):                   # both reads start with a saved segment
        b = first2
    n = min(end - a, last2 - b, b - a)
    if n < 10 or b < first2:
        raise DataError("The two read pulses are too short.")
    return a, b, n


def _clipped(y, limit):
    """The current stops at the end of the range: many samples at the highest value, and without the usual noise.
    A steady charging current is also flat, but it keeps its noise."""
    size = np.abs(y)
    top = np.max(size)
    flat = size > 0.997 * top
    if np.sum(flat) < max(12, 0.002 * len(y)) or (limit is not None and top < 1.02 * limit):
        return False
    normal = ~(flat[1:] | flat[:-1])
    noise = np.median(np.abs(np.diff(y))[normal]) / 0.954 if normal.any() else 0.0
    return bool(np.std(size[flat]) <= 0.25 * noise)


def _read_file(path):
    """(header, time, {channel: voltage}, {channel: current}) as saved by the Keithley"""
    info, skip = {}, 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            skip += 1
            if not line.startswith("#"):
                names = [x.strip().lower() for x in line.rstrip("\n").split("\t")]
                break
            key, _, value = line[1:].partition(":")
            if value.strip():
                info[key.strip()] = value.strip()
        else:
            raise DataError("This file has no data.")
    try:
        data = np.loadtxt(path, skiprows=skip, delimiter="\t", ndmin=2, encoding="utf-8")
    except ValueError:
        data = np.genfromtxt(path, skip_header=skip, delimiter="\t", encoding="utf-8")
        data = data[np.isfinite(data).all(axis=1)]
    if len(data) < 10 or data.shape[1] != len(names):
        raise DataError("This file has too few data points.")

    def column(kind, ch):
        return next((data[:, i] for i, n in enumerate(names) if n.startswith(kind) and n.endswith(f"ch{ch}")), None)
    t = next((data[:, i] for i, n in enumerate(names) if n.startswith("time")), None)
    volts = {ch: v for ch in "12" if (v := column("v", ch)) is not None}
    if t is None or not volts:
        raise DataError("This file has no time or voltage column.")
    return info, t, volts, {ch: i for ch in "12" if (i := column("i", ch)) is not None}


@dataclass
class Waveform:
    """Everything the Keithley saved for one write pulse, not changed."""
    t: np.ndarray              # s, clock of the Keithley
    V: dict                    # {"1": V of channel 1, "2": ...}
    I: dict                    # A
    drive: str                 # the channel that makes the pulses
    gaps: list                 # [(from, to), ...] s, parts that were not saved


@lru_cache(maxsize=200)
def _waveform(path, _changed):
    _, t, volts, amps = _read_file(path)
    step = np.diff(t)
    k = np.flatnonzero(step > 5 * np.median(step))
    return Waveform(t, volts, amps, max(volts, key=lambda ch: np.ptp(volts[ch])), [(float(t[i]), float(t[i + 1])) for i in k])


def waveform(pulse) -> Waveform:
    """Read again from the text file when it is needed: 50 of them would fill the memory for nothing."""
    try:
        return _waveform(str(pulse.path), pulse.path.stat().st_mtime_ns)
    except OSError:
        raise DataError(f"{pulse.path.name} cannot be read. Was it moved or deleted?") from None


def load_pulse(path) -> Pulse:
    path = Path(path)
    info, t, volts, amps = _read_file(path)
    drive = max(volts, key=lambda ch: np.ptp(volts[ch]))        # the channel that makes the pulses
    v = volts[drive]
    def number(key):
        try:
            return float(info[key])
        except (KeyError, ValueError):
            return None
    about = path, info.get("Sheet", path.stem), number("Write voltage (V)"), number("Write width (s)")
    try:
        if not np.ptp(v):
            raise DataError("no pulses")
        a, b, n = _reads(t, v)
    except (DataError, ValueError, IndexError):        # the waveform can be shown anyway
        none = np.array([])
        return Pulse(*about, none, none, none, none, "two read pulses not found", False, info)
    sign = np.sign(np.median(v[a:a + n]))
    # The channel held at 0 V does not see the charging of cables: better, if its range was large enough
    choices = []
    for ch in ("2" if drive == "1" else "1", drive):
        i = amps.get(ch)
        if i is None:
            continue
        y1, y2 = ((sign if ch == drive else -sign) * i[k:k + n] for k in (a, b))
        try:
            limit = float(info[f"Current range Ch{ch} (A)"])
        except (KeyError, ValueError):
            limit = None
        choices.append((ch, y1, y2, _clipped(y1, limit) or _clipped(y2, limit), limit))
    if not choices:
        raise DataError("This file has no current column.")
    first, note, bad = choices[0], "", False
    ch, y1, y2, clip, limit = first
    if clip:
        reach = f" (range {limit * 1e6:g} µA)" if limit else ""
        other = next((c for c in choices[1:] if not c[3]), None)
        if other:
            note = f"Ch{ch} clipped{reach}, Ch{other[0]} used"
            ch, y1, y2, _, _ = other
        else:
            note, bad = f"clipped{reach}", True

    return Pulse(*about, t[a:a + n] - t[a], v[a:a + n].copy(), y1.copy(), y2.copy(), note, bad, info)


def group(pulses) -> list:
    """One Measurement (kind "KIN") for every folder, waveform and write voltage."""
    groups = {}
    for p in pulses:
        # the whole waveform, not only its name: it may have been changed between two sweeps
        shape = tuple(p.info.get(k) for k in ("Delay before the first pulse", *ks.PULSES))
        groups.setdefault((p.path.parent, p.info.get("Waveform", ""), p.voltage, shape), []).append(p)
    out = []
    for (_, wave, volts, _), ps in groups.items():
        ps.sort(key=lambda p: ks._natural(p.sheet))
        m = Measurement(ps[0].path, 1, 1, "KIN", ps, {k: v for k, v in ps[0].info.items()
                                                      if k not in ("Source file", "Sheet", "Measured", "Write width (s)")})
        name = wave or Path(ps[0].info.get("Source file", ps[0].path.stem)).stem
        if volts is not None:                          # one waveform is used for many voltages: show the one of these files
            name = re.sub(r"[\s_,]*(?<![\d.A-Za-z])\d+(\.\d+)?\s*V(?![A-Za-z0-9])", "", name).strip() + f" {volts:g} V"
        if len(ps) == 1 and not ps[0].width:
            name = ps[0].path.stem
        m.tag = name
        m.meta = {"Files": f"{ps[0].path.name} to {ps[-1].path.name}, {len(ps)} files", **m.meta}
        out.append(m)
    return out


# --------------------------------------------------------------------------
# Calculation
# --------------------------------------------------------------------------
def _cumulative(y, t):
    return np.concatenate([[0.0], np.cumsum((y[1:] + y[:-1]) / 2 * np.diff(t))])


def process(table, area_um2=None, window_s=None, full=None) -> Kinetics:
    """window_s: use only the first part of the reads. full: Psw = ΔQ/A (µC/cm²) that counts as 100 %, default the longest write."""
    notes = []
    ps = [p for p in table.sets if p.width and len(p.t)]
    unread = sum(not len(p.t) for p in table.sets)
    without = len(table.sets) - len(ps) - unread
    if unread:
        notes.append(f"The two read pulses were not found in {unread} files. FerroView does not calculate them, but shows their waveform.")
    if without and not ps:
        notes.append("Not processed: this is the waveform as saved. For Psw, use Kinetics → 2. Process text files.")
    elif without:
        notes.append(f"{without} files have no write width and are left out. Add it with Kinetics → 2. Process text files.")
    if not ps:                                                    # only the waveform can be shown
        none = np.array([])
        return Kinetics([], none, none, none, {}, [], area_um2, notes)
    ps.sort(key=lambda p: (p.width, ks._natural(p.sheet)))
    Q1, Q2, charge, rising = [], [], [], []
    for p in ps:
        k = len(p.t) if not window_s else max(2, int(np.searchsorted(p.t, window_s * (1 + 1e-9), "right")))
        t = p.t[:k]
        c = _cumulative(p.I1[:k] - p.I2[:k], t) * 1e9
        charge.append(c)
        Q1.append(np.trapezoid(p.I1[:k], t) * 1e9 if hasattr(np, "trapezoid") else np.trapz(p.I1[:k], t) * 1e9)
        Q2.append(Q1[-1] - c[-1])
        late = c[int(0.8 * len(c))]
        rising.append((c[-1] - late) / c[-1] if c[-1] > 0 else 0)
    Q1, Q2 = np.array(Q1), np.array(Q2)
    dQ = Q1 - Q2
    series = {"dQ": dQ}
    if area_um2:
        series["dP"] = dQ * 1e-3 / (area_um2 * 1e-8)              # nC -> µC, µm² -> cm²
        series["P"] = series["dP"] / 2
    if full and area_um2:
        series["f"] = series["dP"] / full
    elif not full and dQ[-1] > 0:
        series["f"] = dQ / dQ[-1]
        notes.append(f"Switched fraction: 100 % is the longest write, {ks.show_width(ps[-1].width)}.")
    if not area_um2:
        notes.append("Enter the electrode area to get µC/cm².")
    used = [p for p in ps if p.note and not p.bad]
    if used:
        notes.append(f"Clipped current in {', '.join(p.sheet for p in used[:6])}{' …' if len(used) > 6 else ''}: "
                     f"{used[0].note}{' in these runs' if len(used) > 1 else ''}.")
    bad = [p.sheet for p in ps if p.bad]
    if bad:
        notes.append(f"Clipped current in {', '.join(bad[:6])}{' …' if len(bad) > 6 else ''}: the charge is too small there and "
                     "not reliable. These points are open.")
    slow = [p for p, x in zip(ps, rising) if x > 0.05]
    if len(slow) > len(ps) / 4:
        notes.append(f"In {len(slow)} of {len(ps)} runs the charge still rises in the last fifth of the read, by up to "
                     f"{max(rising):.0%}. This is usually leakage, so ΔQ is not reliable. Try a shorter part of the read.")
    return Kinetics(ps, np.array([p.width for p in ps]), Q1, Q2, series, charge, area_um2, notes)


# --------------------------------------------------------------------------
# Plotted data
# --------------------------------------------------------------------------
def thin(*arrays, points=700):
    """Averages of neighbouring samples, so that a curve has at most this many points."""
    n = len(arrays[0])
    k = max(1, -(-n // points))
    if k == 1:
        return arrays
    m = n // k * k
    return tuple(a[:m].reshape(-1, k).mean(axis=1) for a in arrays)


def curves(r: Kinetics, view):
    """(x name, x unit, x factor, y name, y unit, y factor, [(pulse, x, y), ...], mean Read 2 or None) of a view of the reads."""
    out = []
    for p, c in zip(r.pulses, r.charge):
        if view == "charge":
            k = len(c)
            out.append((p, *thin(p.t[:k], c)))
        elif view == "reads":
            out.append((p, *thin(p.t, p.I1)))
        elif view == "diffV":
            k = int(np.argmax(np.abs(p.V))) + 1               # only while the voltage grows
            out.append((p, *thin(p.V[:k], p.I1[:k] - p.I2[:k])))
        else:
            out.append((p, *thin(p.t, p.I1 - p.I2)))
    end = max(p.t[-1] for p in r.pulses)
    fx, ux = (1, "V") if view == "diffV" else next(((f, u) for f, u, lim in ((1e6, "µs", 1e-3), (1e3, "ms", 1.0)) if end < lim * 0.999), (1, "s"))
    top = max(np.max(np.abs(y)) for _, _, y in out)
    fy, uy = (1, "nC") if view == "charge" else next(((f, u) for f, u, lim in ((1e9, "nA", 1e-6), (1e6, "µA", 1e-3), (1e3, "mA", 1.0)) if top < lim), (1, "A"))
    second = None
    if view == "reads" and len({len(p.t) for p in r.pulses}) == 1:
        second = thin(r.pulses[-1].t, np.mean([p.I2 for p in r.pulses], axis=0))
    name = {"charge": "ΔQ", "reads": "I", "diff": "I₁ − I₂", "diffV": "I₁ − I₂"}[view]
    return ("V" if view == "diffV" else "Time", ux, fx, name, uy, fy, out, second)


def segments(w: Waveform, y, points=None):
    """(t, y) with an empty point at every gap, so that no line is drawn there. points: average each part to this many."""
    cuts = [0, *(int(np.searchsorted(w.t, b)) for _, b in w.gaps), len(w.t)]
    ts, ys = [], []
    for a, b in zip(cuts, cuts[1:]):
        t, v = thin(w.t[a:b], y[a:b], points=points) if points else (w.t[a:b], y[a:b])
        ts += [t, [np.nan]]
        ys += [v, [np.nan]]
    return np.concatenate(ts[:-1]), np.concatenate(ys[:-1])


def waveform_table(name, p):
    """Sheet for Origin: one run as saved. Empty rows are parts that were not saved."""
    w = waveform(p)
    label = f"{name}, {p.sheet}" + (f", {ks.show_width(p.width)}" if p.width else "")
    cols = [("Time", "s", label, segments(w, w.t)[1])]
    cols += [(f"V Ch{ch}", "V", label, segments(w, y)[1]) for ch, y in w.V.items()]
    cols += [(f"I Ch{ch}", "A", label, segments(w, y)[1]) for ch, y in w.I.items()]
    return "Waveform", cols


def tables(items):
    """Sheets for Origin: [(sheet, [(long name, unit, comment, values), ...]), ...]. items: [(legend text, Kinetics), ...]"""
    kin = []
    for name, r in items:
        kin += [("Write width", "s", name, r.width), ("Q Read 1", "nC", name, r.Q1), ("Q Read 2", "nC", name, r.Q2)]
        kin += [(lab, unit, name + (", ΔQ/A" if q == "dP" else ""), r.series[q]) for q, _, lab, unit in QUANTITIES if q in r.series]
        if r.pulses and r.pulses[0].voltage is not None:                      # for the Fitting tab
            kin.append(("Write voltage", "V", name, np.full(len(r.width), float(r.pulses[0].voltage))))
    out = [("Kinetics", kin)]
    for n, (name, r) in enumerate(items, 1):
        for view, sheet in (("reads", "Read1"), ("diff", "Read1-Read2"), ("charge", "Charge")):
            nx, ux, fx, ny, uy, fy, cs, second = curves(r, view)
            cols = [(nx, ux, name, cs[-1][1] * fx)]
            same = all(len(x) == len(cs[-1][1]) for _, x, _ in cs)
            for p, x, y in cs:
                if not same:
                    cols.append((nx, ux, name, x * fx))
                cols.append((ny, uy, f"{ks.show_width(p.width)}, {p.sheet}", y * fy))
            if second is not None:
                cols.append((ny, uy, "Read 2, mean of all runs", second[1] * fy))
            out.append((sheet if len(items) == 1 else f"{sheet}_{n}", cols))
    return out
