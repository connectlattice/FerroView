# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""DHM, PUND, endurance and C-V files of the Keithley 4200A, as Excel or text.

    doubleSweepSeg   one voltage loop         Vforce, Imeas, Time
    pundTest         P, U, N, D pulses        V, I, t, and the charges P, U, N, D, Psw, Qsw in the first row
    pundEndurance    charges against cycles   iteration, P, Pa, U, Ua, N, Na, D, Da, Psw, Qsw
                     the same after MATLAB    Cycles, P_C, Pa_C ... Psw_export_C, Qsw_export_C, ElectrodeArea_um2
    any PMU test     loop or P, U, N, D       VMeasCh1, IMeasCh2, TimeOutput
    any CVU sweep    capacitance              DCV_GB, Cp_GB, Gp_GB, F_GB (or Cp and D, Cs and Rs, Cs and D; other letters for the terminals)

These files hold no polarization, area or thickness. The charge is the integral of the current; it is divided by the
electrode area in fe_core.process(). Whether a file is DHM or PUND is seen from its voltage, not from its name.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import fe_split as ks
from fe_core import DataError, Measurement, PulseSet, _num, _read_text, _split

UNITS = {"time": {"s": 1.0, "sec": 1.0, "seconds": 1.0, "ms": 1e-3, "us": 1e-6, "ns": 1e-9},
         "current": {"a": 1.0, "ma": 1e-3, "ua": 1e-6, "na": 1e-9, "pa": 1e-12},
         "voltage": {"v": 1.0, "mv": 1e-3}}
NAMES = {"time": r"(?:time(?:output|stamp)?|t)(s|sec|seconds|ms|us|ns)?",
         "current": r"(?:imeas(?:ch[12])?|i(?:ch[12])?|current(?:ch[12])?|measuredcurrent)(a|ma|ua|na|pa)?",
         "voltage": r"(?:vmeas(?:ch[12])?|vforce|v(?:ch[12])?|voltage(?:ch[12])?|(?:applied|measured)voltage)(v|mv)?"}
CHARGES = ("p", "pa", "u", "ua", "n", "na", "d", "da", "psw", "qsw")
CYCLES = {"cycles": "iteration", "pswexportc": "psw", "qswexportc": "qsw", "electrodeareaum2": "area"}
CYCLES |= {k: k for k in ("iteration", *CHARGES)} | {k + "c": k for k in CHARGES}      # other names of these columns
# column names of the capacitance unit, without the two letters of the terminals at the end
CV = {"V": r"dc?v(?:olts?|oltage)?|dcbias|vbias|vdc|bias", "C": r"c[ps]", "G": r"gp?", "D": r"d|tand|tandelta|dissipation(?:factor)?", "R": r"rs",
      "F": r"f|freq(?:uency)?"}
SHOWN = dict(zip(CHARGES, ("P", "Pa", "U", "Ua", "N", "Na", "D", "Da", "Psw", "Qsw")))
OTHER = ("This Keithley file has voltage, current and time, but the voltage is neither one loop (DHM) nor the four pulses "
         "+ + − − (PUND). For switching kinetics use the menu Kinetics.")


@dataclass
class _Table:
    name: str            # sheet, "" for a text file
    head: list
    rows: list
    info: dict           # lines above the table, or the Settings sheet


def _key(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower().replace("µ", "u").replace("μ", "u"))


def _role(name):
    """("time" | "current" | "voltage" | "", factor to s, A, V)"""
    k = _key(name)
    for role, pattern in NAMES.items():
        if m := re.fullmatch(pattern, k):
            return role, UNITS[role].get(m[1] or "", 1.0)
    return "", 1.0


def _cv_columns(cells):
    """{"V": column, "C": ..., "G" or "D" or "R": ..., "F": ...} of a C-V sweep. "model" is "p" or "s", parallel or series"""
    out = {}
    for i, c in enumerate(cells):
        k = _key(re.sub(r"[\[(].*", "", str(c)))
        for role, pattern in CV.items():
            if role not in out and re.fullmatch(rf"(?:{pattern})(?:[a-z]{{2}})?", k):
                out[role] = i
                if role == "C":
                    out["model"] = k[1]
                break
    return out if {"V", "C"} <= set(out) else {}


def _kind_of_header(cells):
    """"cycles", "cv", "wave" or "" """
    keys = [_key(c) for c in cells]
    if _cv_columns(cells):
        return "cv"
    if {"iteration", "p", "u", "n", "d"} <= {CYCLES.get(k) for k in keys}:
        return "cycles"
    roles = [_role(c)[0] for c in cells]
    if any(re.match(r"\s*p\d?\s*[\[(]", str(c), re.I) for c in cells):        # polarization: an aixACCT file
        return ""
    return "wave" if roles.count("time") == 1 and "current" in roles else ""


def _find(rows):
    """Row of the column names, or None."""
    for i, r in enumerate(rows[:400]):
        cells = [c for c in r if isinstance(c, str) and c.strip()]
        if len(cells) >= 2 and _kind_of_header(cells):
            return i
    return None


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------
def _settings(book):
    """{run: {parameter: value}} from the Settings sheet"""
    out, run = {}, None
    name = next((n for n in book.all_names if n.strip().lower() == "settings"), None)
    try:
        for r in book.rows(name) if name else []:
            c = [ks._text(x) for x in r] + [""] * 4
            if c[0] in book.sheets:
                run = out.setdefault(c[0], {})
            elif run is None or not c[0].strip("= "):
                continue
            elif c[1] == "Input" and not c[0].lower().endswith("_size"):
                run[c[0]] = c[3]
            elif c[0] in ("Last Executed", "Module Name", "Library Name", "Clarius+ Version", "Site Coordinate") and c[1]:
                run[c[0]] = c[1]
    except Exception:                             # only extra information
        pass
    return out


def _tables(path):
    """The tables of a file one after the other. An Excel sheet is only read when it is needed."""
    if path.suffix.lower() in ks.EXCEL:
        try:
            book = ks.KeithleyFile(path)
        except DataError:
            if path.suffix.lower() != ".xls":
                raise
        else:
            info = _settings(book)
            for name in book.sheets:
                rows = book.rows(name)
                h = _find(rows)
                if h is not None:
                    yield _Table(name, [ks._text(c) for c in rows[h]], rows[h + 1:], dict(info.get(name, {})))
            return
    rows = [[c.strip().strip('"').strip() for c in _split(line)] for line in _read_text(path).splitlines() if line.strip()]
    h = _find(rows)
    if h is None:
        return
    info = {}
    for r in rows[:h]:
        key, _, value = " ".join(c for c in r if c).lstrip("# ").partition(":")
        if value.strip():
            info[key.strip()] = value.strip()
    yield _Table("", rows[h], rows[h + 1:], info)


def _numbers(table):
    n = len(table.head)
    out = np.array([([_num(c) for c in r[:n]] + [np.nan] * (n - len(r))) for r in table.rows], float).reshape(-1, n)
    return out[np.isfinite(out).any(axis=1)]


def load(path, strict=True):
    """All DHM, PUND, endurance and C-V measurements of a Keithley file. None if it is another kind of file.

    strict=False: also None for PMU data with another waveform, for example switching kinetics."""
    path = Path(path)
    import fe_fmdhm                               # the custom test FM-DHM has files of its own
    if custom := fe_fmdhm.load(path):
        return custom
    found, skipped, other, seen = [], [], False, 0
    for table in _tables(path):
        seen += 1
        try:
            kind = _kind_of_header(table.head)
            if kind == "cycles":
                found.append(_endurance(path, table))
            elif kind == "cv":
                found.append(_capacitance(path, table))
            elif (m := _wave(path, table)) is not None:
                found.append(m)
            else:
                other = True
                if not found:                     # a kinetics workbook: do not read all its sheets
                    break
        except DataError as e:
            skipped.append((table.name, str(e)))
    if not found:
        if skipped:
            raise DataError(skipped[0][1])
        if other and strict:
            raise DataError(OTHER)
        return None
    for i, m in enumerate(found, 1):
        m.index, m.count = i, len(found)
        if seen > 1:
            m.tag = m.meta.get("Sheet", str(i))
    for name, why in skipped:
        found[0].notes.append(f"{name} was left out. {why}")
    return found


def is_measurement(path):
    """Is this a DHM, PUND, endurance or C-V file of a Keithley?"""
    try:
        return bool(load(path, strict=False))
    except (DataError, OSError):
        return False


# --------------------------------------------------------------------------
# Endurance
# --------------------------------------------------------------------------
def _endurance(path, table):
    M, keys = _numbers(table), [CYCLES.get(_key(h)) for h in table.head]
    for k in ("iteration", *CHARGES):
        if keys.count(k) > 1:
            raise DataError(f"The endurance table has more than one column {k}.")
    col = {k: M[:, keys.index(k)] for k in ("iteration", *CHARGES, "area") if k in keys}
    ok = np.isfinite(col["iteration"])
    col = {k: v[ok] for k, v in col.items()}
    n = col["iteration"]
    if n.size < 2:
        raise DataError("The endurance table has fewer than two measurements.")
    if np.any(n <= 0) or np.any(np.diff(n) <= 0):
        raise DataError("The cycle numbers (iteration) of the endurance table must be above 0 and increase from row to row.")
    if any(not np.isfinite(col[k]).all() for k in "pund"):
        raise DataError("Charges are missing in the endurance table.")
    notes = []
    mean = (col["p"] - col["u"] - col["n"] + col["d"]) / 2
    if "qsw" not in col or not np.isfinite(col["qsw"]).all():
        col["qsw"] = mean
    elif np.any(np.abs(col["qsw"] - mean) > 1e-4 * np.max(np.abs([col[k] for k in "pund"]), axis=0)):
        notes.append("Qsw in the file does not agree with [(P − U) − (N − D)]/2. Qsw of the file is used for 2Pr and Psw − Pnsw.")
    meta = _meta(table)
    if (v := _num(table.info.get("Vp"))) > 0:
        meta["Fatigue Amplitude [V]"] = f"{v:g}"
    if "area" in col and np.ptp(col["area"]) == 0 and col["area"][0] > 0:
        meta["Area [um2]"] = f"{col['area'][0]:.10g}"
    columns = {"Cycles": n} | {f"{SHOWN[k]} [C]": col[k] for k in CHARGES if k in col}
    return Measurement(path, 1, 1, "FM", [], meta, notes, columns, charge=True)


# --------------------------------------------------------------------------
# C-V
# --------------------------------------------------------------------------
def _small_signal(info):
    """Amplitude of the AC signal in V from the settings of the test, or None"""
    for name, value in info.items():
        k = _key(name)
        if re.search(r"^ac(?!q)|acv|acdrive|smallsignalampl|ssampl", k) and np.isfinite(v := _num(re.sub(r"[^\d.eE+-]", "", str(value)))) and v > 0:
            return v / 1000 if "mv" in k or "mv" in str(value).lower() or v >= 5 else v        # the unit gives 10 mV to 1 V
    return None


def _capacitance(path, table):
    """A sweep of the DC voltage. tan δ is calculated from the second value that the unit measured"""
    M, col = _numbers(table), _cv_columns(table.head)
    get = {k: M[:, i] for k, i in col.items() if k != "model"}
    ok = np.isfinite(get["V"]) & np.isfinite(get["C"])
    get = {k: v[ok] for k, v in get.items()}
    V, C, notes = get["V"], get["C"], []
    if V.size < 5:
        raise DataError("The C–V table has fewer than five points.")
    if not np.ptp(V):
        raise DataError("The voltage of this capacitance measurement does not change, so it is no C–V sweep.")
    unit = re.search(r"[\[(]\s*(\w+)\s*[\])]", str(table.head[col["C"]]).replace("µ", "u"))
    C = C * {"pf": 1e-12, "nf": 1e-9, "uf": 1e-6, "ff": 1e-15}.get(unit[1].lower() if unit else "", 1.0)
    f, columns = get.get("F"), {"Bias [V]": V, "C [F]": C}
    w = 2 * np.pi * f if f is not None else None
    if "D" in get:
        columns["tan(delta) [1]"] = get["D"]
    elif w is not None and ("G" in get and col["model"] == "p" or "R" in get and col["model"] == "s"):
        with np.errstate(divide="ignore", invalid="ignore"):
            columns["tan(delta) [1]"] = get["G"] / (w * C) if col["model"] == "p" else w * C * get["R"]
        notes.append("tan δ was calculated from " + ("Gp/(2πf·Cp)." if col["model"] == "p" else "2πf·Cs·Rs."))
    if col["model"] == "s":
        notes.append("This file holds the series capacitance Cs. For a leaky film the parallel capacitance Cp is the better choice.")
    meta = _meta(table)
    if f is not None and np.isfinite(f).any():
        meta["SsFrequency [Hz]"] = f"{np.nanmedian(f):.6g}"
        if np.nanmax(f) > 1.001 * np.nanmin(f):
            notes.append("The frequency changes in this sweep. Only its median is shown.")
    if ac := _small_signal(table.info):
        meta["SsAmplitude [V]"] = f"{ac:.6g}"
    meta["Max. Voltage [V]"] = f"{np.abs(V).max():.6g}"
    return Measurement(path, 1, 1, "CV", [], meta, notes, columns)


# --------------------------------------------------------------------------
# DHM and PUND
# --------------------------------------------------------------------------
def _meta(table):
    out = {"Instrument": "Keithley 4200A"}
    if table.name:
        out["Sheet"] = table.name
    return out | table.info


def _nice(x):
    """99.75 Hz was set as 100 Hz, 2.491 V as 2.5 V."""
    r = float(f"{x:.2g}")
    return f"{r:g}" if abs(r / x - 1) < 0.012 else f"{x:.4g}"


def _columns(table, M):
    """(t, V, I) in s, V, A"""
    roles = [_role(h) for h in table.head]
    enough = np.isfinite(M).sum(axis=0) >= 2

    def pick(role):
        return [i for i, (r, _) in enumerate(roles) if r == role and enough[i]]
    time, volts, amps = pick("time"), pick("voltage"), pick("current")
    if not time or not amps:
        raise DataError("The time or current column is empty.")
    if not volts:
        raise DataError("This Keithley file has no voltage column, which is needed for P–E and to tell DHM from PUND.")
    v = max(volts, key=lambda i: np.nanmax(np.abs(M[:, i])))          # the other channel is held at 0 V
    channel = re.search(r"ch([12])", _key(table.head[v]))
    i = amps[0]
    if channel and len(amps) > 1:                                     # current of the channel at 0 V, IMeasCh2 as a rule
        i = next((c for c in amps if (m := re.search(r"ch([12])", _key(table.head[c]))) and m[1] != channel[1]), i)
    return [M[:, c] * roles[c][1] for c in (time[0], v, i)]


def _sum(t, y):
    return np.concatenate([[0.0], np.cumsum(np.diff(t) * (y[1:] + y[:-1]) / 2)])


def _ends(t, v, a, b, top):
    """Start and end of one pulse at 0 V, from straight lines through 20 and 80 % of its edges; and its rise time"""
    x = v[a:b] / top
    k = int(np.argmax(x))

    def cross(level, side):
        idx = np.arange(k, -1, -1) if side < 0 else np.arange(k, len(x))
        below = np.flatnonzero(x[idx] <= level)
        if not below.size:
            return t[a + idx[-1]]
        j, i = idx[below[0]], idx[below[0]] - side                    # below and above the level
        return t[a + j] + (level - x[j]) / (x[i] - x[j]) * (t[a + i] - t[a + j])
    r2, r8, f8, f2 = cross(0.2, -1), cross(0.8, -1), cross(0.8, 1), cross(0.2, 1)
    return r2 - (r8 - r2) / 3, f2 + (f2 - f8) / 3, (r8 - r2) / 0.6


def _wave(path, table):
    """A DHM or PUND measurement. None if the voltage of a PMU test has another shape."""
    M = _numbers(table)
    if len(M) < ks.MIN_ROWS:
        raise DataError("The table has fewer than 10 points.")
    single = np.isfinite(M).sum(axis=0) == 1
    saved = {_key(h): M[np.isfinite(M[:, c]), c][0] for c, h in enumerate(table.head) if single[c] and _key(h) in CHARGES}
    for k in CHARGES:                                                  # kept there by “Split Excel files”
        if np.isfinite(x := _num(table.info.get(f"Result {SHOWN[k]}"))):
            saved[k] = x
    pmu = any(re.search(r"ch[12]", _key(h)) for h in table.head)

    def unknown():
        if not pmu:
            raise DataError(OTHER)
    t, V, I = _columns(table, M)
    ok = np.isfinite(t) & np.isfinite(V) & np.isfinite(I)
    used = np.flatnonzero(ok)
    if used.size < ks.MIN_ROWS:
        raise DataError("The table has fewer than 10 points with time, voltage and current.")
    if not ok[used[0]:used[-1] + 1].all():
        raise DataError("Values are missing in the middle of the measurement, so the current cannot be integrated.")
    t, V, I = t[ok], V[ok], I[ok]
    if not np.ptp(V):
        return unknown()
    if np.any(np.diff(t) <= 0):
        if pmu:
            return None
        raise DataError("The time does not increase from row to row, so the current cannot be integrated.")
    pulses = ks._pulses(t, V)
    signs = [p[0] for p in pulses]
    notes, meta = [], _meta(table)
    if float(np.sum(np.diff(t) * (I * V)[1:])) < 0:                    # a loop always takes up energy
        I = -I
        notes.append("The current had the opposite sign of the voltage (current measured into the other channel). It was reversed.")
    if (gap := np.diff(t).max()) > 10 * np.median(np.diff(t)):
        notes.append(f"The time column has a gap of {ks.show_width(float(gap))}. The current is taken as a straight line across it.")
    amplitude = _nice(float(np.max(np.abs(V))))

    four = next((k for k in range(len(signs) - 4, -1, -1) if signs[k:k + 4] in ([1, 1, -1, -1], [-1, -1, 1, 1])), None)
    if four is not None:
        sets, rise = _four(t, V, I, pulses[four:four + 4], pulses)
        meta |= {"PUND Amplitude [V]": amplitude, "PUND Rise Time": ks.show_width(float(_nice(rise)))}
        meta |= {f"{SHOWN[k]} [C]": f"{saved[k]:.6g}" for k in CHARGES if k in saved}
        return Measurement(path, 1, 1, "PUND", sets, meta, notes, charge=True)

    turns = len(signs) >= 2 and all(a == -b for a, b in zip(signs, signs[1:]))
    if not turns or pmu and any(_flat(t, V, p) > 0.4 for p in pulses):             # flat pulses: pre-pole and read
        return unknown()
    cuts = [t[0]] + [(a[2] + b[1]) / 2 for a, b in zip(pulses, pulses[1:])] + [t[-1]]
    first = len(signs) % 2
    if first:
        notes.append("The first half loop is taken as the pre-pole pulse and left out.")
    sets = []
    for k in range(first, len(signs), 2):
        a, b = np.searchsorted(t, cuts[k]), np.searchsorted(t, cuts[k + 2], side="right")
        sets.append(PulseSet(t[a:b], V[a:b], I[a:b], _sum(t[a:b], I[a:b]) * 1e6))
    x, y = pulses[first], pulses[first + 1]
    half = abs((y[1] + y[2]) - (x[1] + x[2])) / 2                      # s, from the middle of one half to the other
    meta |= {"Hysteresis Frequency [Hz]": _nice(1 / (2 * half)), "Hysteresis Amplitude [V]": amplitude}
    return Measurement(path, 1, 1, "DHM", sets, meta, notes, charge=True)


def _flat(t, v, pulse):
    """Part of a pulse spent above 90 % of its height: 0.2 for a triangle, 0.6 for a sine, 1 for a square pulse"""
    _, start, end, _ = pulse
    x = np.abs(v[(t >= start) & (t <= end)])
    return float(np.mean(x > 0.9 * x.max())) if x.size else 1.0


def _four(t, V, I, chosen, pulses):
    """Four pulses with the same time steps, each from its own start, so that U can be subtracted from P point by point."""
    edges = []
    for p in chosen:
        k = pulses.index(p)
        lo = (pulses[k - 1][2] + p[1]) / 2 if k else t[0]
        hi = (pulses[k + 1][1] + p[2]) / 2 if k + 1 < len(pulses) else t[-1]
        a, b = np.searchsorted(t, lo), np.searchsorted(t, hi, side="right")
        edges.append(_ends(t, V, a, b, float(V[a:b][np.argmax(np.abs(V[a:b]))])))
    length = max(e - s for s, e, _ in edges)
    s, e, rise = edges[0]
    inside = t[(t >= s) & (t <= e)]
    if inside.size < 8:
        raise DataError("The PUND pulses have fewer than 8 points each.")
    n = int(round(length / np.median(np.diff(inside)))) + 1
    grid = np.linspace(0, length, n)
    sets = []
    for start, _, _ in edges:
        x = start + grid
        i = np.interp(x, t, I)
        sets.append(PulseSet(x, np.interp(x, t, V), i, _sum(grid, i) * 1e6))
    return sets, rise
