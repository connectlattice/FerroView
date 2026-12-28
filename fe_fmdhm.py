# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""Files of the custom fatigue test FM-DHM (user module FE_FatigueDHM) of a Keithley 4200A.

At chosen cycle numbers the test measures three triangular loops A, B, C, with a pause before each of them:

    A   0 → +V → −V → 0     the test itself reads Pr and Vc here
    B   0 → −V → +V → 0     its negative half does not switch: A has already ended there
    C   0 → −V → +V → 0     its negative half switches: B ended at positive polarization

    dhm_NNN_Mcyc.csv   the three loops at M cycles   loop, index, time_s, V_drive, I_drive_A, V_sense, I_sense_A
    summary.csv        one row per cycle number      Cycles, PrP, PrN, VcP, VcN, Psw, Pnsw, dPsw, Ipk ...
    Excel of Clarius   the same table, and loop A at every cycle number as voltage and polarization

The current is measured on the sense side, so its sign is reversed here. FerroView joins the loops A and C as the TF3000 does it
(fe_core.join_loops) and takes Pr and Ec from there. The test itself uses loop A only and another zero of P, so the values in
summary.csv are slightly different. They are kept beside those of FerroView.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import numpy as np

import fe_split as ks
from fe_core import SWITCHED, DataError, Measurement, PulseSet, _num, _read_text, _split, dhm_loops, process

LOOPS = ["loop", "index", "times", "vdrive", "idrivea", "vsense", "isensea"]
# column of the module: name and unit used by FerroView (as in aixACCT endurance tables)
TABLE = {"prp": "Pr+ [uC/cm2]", "prn": "Pr- [uC/cm2]", "vcp": "Vc+ [V]", "vcn": "Vc- [V]", "psw": "Psw [uC/cm2]",
         "pnsw": "Pnsw [uC/cm2]", "dpsw": "dPsw [uC/cm2]", "ipk": "Ipk+ [A]"}
LOG = "progress.log"                  # written by the test into the same folder; it holds no measurement


def _key(x):
    k = re.sub(r"[^a-z0-9_]", "", str(x).lower())
    return re.sub(r"_(uccm2|v|a)$", "", k) if k.split("_")[0] in TABLE else k.replace("_", "")


def _is_table(cells):
    return {"cycles", "prp", "prn", "vcp", "vcn", "psw", "pnsw"} <= {_key(c) for c in cells}


def _read(path):
    """(rows of cells, settings, name of the sheet) for each table of this test in the file"""
    if path.suffix.lower() in ks.EXCEL:
        try:
            book = ks.KeithleyFile(path)
        except DataError:
            return
        info = None
        for name in book.sheets:
            rows = book.rows(name)
            if rows and _is_table(rows[0]):
                if info is None:
                    from fe_keithley import _settings
                    info = _settings(book)
                yield [[ks._text(c) for c in rows[0]]] + list(rows[1:]), info.get(name, {}), name
        return
    if path.suffix.lower() not in (".csv", ".txt", ".dat"):
        return
    with open(path, "rb") as f:                       # most text files are something else: look at the start only
        head = f.read(2000).lower()
    if b"v_drive" not in head and b"prp" not in head:
        return
    rows, info = [], {}
    for line in _read_text(path).splitlines():
        if line.startswith("#"):                      # FatAmp 25 V, FatFreq 5000 Hz, ...
            for part in line.lstrip("# ").split(","):
                if m := re.match(r"\s*(\w+)\s+(\S+)", part):
                    info[m[1]] = m[2]
        elif line.strip():
            rows.append([c.strip() for c in _split(line)])
    if rows and ([_key(c) for c in rows[0]] == LOOPS or _is_table(rows[0])):
        yield rows, info, ""


def load(path):
    """All measurements of a file of this test. None if it is another kind of file."""
    path, out = Path(path), []
    for rows, info, sheet in _read(path):
        if _is_table(rows[0]):
            out += _summary(path, rows, info, sheet)
        else:
            out.append(_loops(path, rows))
    for i, m in enumerate(out, 1):
        m.index, m.count = i, len(out)
    return out or None


def is_custom(table):
    return table.meta.get("Test", "").startswith("FM-DHM")


def _settings(info):
    out = {"Instrument": "Keithley 4200A", "Test": "FM-DHM (FE_FatigueDHM)"}
    for name, keys in (("Area [um2]", ("Area", "AreaUm2")), ("Fatigue Frequency [Hz]", ("FatFreq",)),
                       ("Fatigue Amplitude [V]", ("FatAmp",)), ("Hysteresis Frequency [Hz]", ("DhmFreq",)),
                       ("Hysteresis Amplitude [V]", ("DhmAmp",)), ("Pause before a loop [s]", ("DhmWait",))):
        v = next((x for k in keys if np.isfinite(x := _num(info.get(k)))), np.nan)
        if v > 0:
            out[name] = f"{v:.10g}"
    return out | {k: info[k] for k in ("Last Executed", "Site Coordinate") if k in info}


# --------------------------------------------------------------------------
# Table against cycles
# --------------------------------------------------------------------------
def _numbers(rows):
    n = len(rows[0])
    return np.array([[_num(c) for c in r[:n]] + [np.nan] * (n - len(r)) for r in rows[1:]], float).reshape(-1, n)


def _table(rows):
    """(cycles, {column: values}, columns by key)"""
    M, keys = _numbers(rows), [_key(c) for c in rows[0]]
    col = {k: M[:, i] for i, k in enumerate(keys)}
    ok = np.isfinite(col["cycles"])
    if zeros := np.flatnonzero(ok & (col["cycles"] == 0))[1:].tolist():       # unused rows of the module stay 0
        ok[zeros[0]:] = False
    values = {name: col[k][ok].copy() for k, name in TABLE.items() if k in col}
    for name in ("Vc+ [V]", "Vc- [V]"):               # the module writes 0 where it found no zero crossing
        values[name][values[name] == 0] = np.nan
    return col["cycles"][ok], values, col, ok


def _summary(path, rows, info, sheet):
    cycles, values, col, ok = _table(rows)
    if not cycles.size:
        raise DataError("The table of this FM-DHM test is empty.")
    if np.any(cycles < 0) or np.any(np.diff(cycles) <= 0):
        raise DataError("The cycle numbers of the FM-DHM table must increase from row to row.")
    meta, notes = _settings(info), []
    if sheet:
        meta["Sheet"] = sheet
    joined = {} if sheet else _against_cycles(path, cycles, _num(meta.get("Area [um2]")))
    if "Pr+ [uC/cm2]" in joined:
        meta["Loops"] = "A and C joined"
        values |= {"Summary Pr+ [uC/cm2]": values["Pr+ [uC/cm2]"], "Summary Pr- [uC/cm2]": values["Pr- [uC/cm2]"]}
        notes.append("Pr+, Pr−, 2Pr and Ec come from the files dhm_….csv in this folder: loops A and C joined, as on the TF3000. They include leakage."
                     + (" In 2Pr (C − B), leakage that is the same in both loops is removed." if "2Pr C-B [uC/cm2]" in joined else ""))
        if (lost := cycles[np.isnan(joined["Pr+ [uC/cm2]"])]).size:
            notes.append(f"No file dhm_….csv with loops A and C for {', '.join(f'{x:g}' for x in lost)} cycles: these points are missing.")
        values |= joined
    else:
        meta["Loops"] = "loop A"
        notes.append("Pr and Ec are the values of the test itself, from loop A only. To see loops A and C joined as on the TF3000, and C − B, "
                     "open summary.csv in the folder that also holds the files dhm_….csv.")
    if cycles[0] == 0:
        notes.append("The point at 0 cycles is drawn at 0.1, as on the TF3000.")
    for name in ("Vc+", "Vc-"):
        lost = cycles[np.isnan(values[f"{name} [V]"])]
        if lost.size and meta["Loops"] == "loop A":
            notes.append(f"The test found no {name.replace('-', '−')} at {', '.join(f'{x:g}' for x in lost)} cycles (0 in the file). It is left out here.")
    if "psw" in col and "pnsw" in col:
        notes.append("Psw and Pnsw of this test belong to different polarities: Psw to the positive and Pnsw to the negative half of loop B. "
                     "Their difference still holds leakage and is no PUND result.")
    out = [Measurement(path, 1, 1, "FM", [], meta, notes, {"Cycles": cycles, **values}, "FM" if sheet else "",
                       "" if sheet or path.stem.lower() != "summary" else f"{path.parent.name}_summary")]
    if not {"allv", "allp", "allcyc"} <= set(col):
        return out
    f = _num(info.get("DhmFreq"))
    area = _num(info.get("AreaUm2")) * 1e-8
    if not (f > 0 and area > 0):
        out[0].notes.append("The loops of this sheet were left out: DhmFreq or AreaUm2 is missing in its settings.")
        return out
    for row, n in enumerate(cycles):
        here = (col["allcyc"] == n) & np.isfinite(col["allv"]) & np.isfinite(col["allp"])
        if n == 0 and len(cycles) > 1 and (later := np.flatnonzero(col["allcyc"] == cycles[1])).size:
            here[later[0]:] = False                   # behind the last loop: unused rows, all 0
        V, P = col["allv"][here], col["allp"][here]
        if V.size < 20:
            continue
        t = np.linspace(0, 1 / f, V.size)             # the module picks points at equal distances from the whole loop
        I = np.gradient(P, t) * area * 1e-6           # µC/cm² -> A
        out.append(Measurement(path, 1, 1, "DHM", [PulseSet(t, V, I, P)], meta | _at(values, row) | {"Total Cycles": f"{n:.10g}"}, [
            f"This sheet holds only {V.size} points of loop A, as voltage and polarization. The current shown here is the slope of the "
            "polarization, so sharp peaks are lower than measured. The dhm_….csv file of this cycle number holds all loops with the measured current."],
            tag=f"{n:g}cyc"))
    return out


def _at(values, row):
    """Pr and Vc of the test itself, shown beside FerroView's"""
    return {k: f"{v[row]:.6g}" for k, v in values.items() if k[:2] in ("Pr", "Vc") and np.isfinite(v[row])}


# --------------------------------------------------------------------------
# Loops A, B, C
# --------------------------------------------------------------------------
def _neighbour(path, cycles):
    """Settings and results from summary.csv in the same folder"""
    try:
        for rows, info, _ in _read(path.with_name("summary.csv")):
            n, values, _, _ = _table(rows)
            hit = np.flatnonzero(n == cycles)
            return _settings(info) | (_at(values, hit[0]) if hit.size else {})
    except (OSError, DataError, KeyError):
        pass
    return _settings({})


def _charge(t, y):
    return np.concatenate([[0.0], np.cumsum(np.diff(t) * (y[1:] + y[:-1]) / 2)])


def _three(rows):
    """{"A": (t, V, I), ...} as measured"""
    M, names = _numbers(rows), np.array([r[0].strip().strip('"') for r in rows[1:]])
    loops = {}
    A = M[names == "A"]
    sign = 1 if A.size and np.nansum(A[:, 3] * A[:, 6]) > 0 else -1           # a loop always takes up energy
    for k in "ABC":
        t, V, I = M[names == k][:, 2], M[names == k][:, 3], sign * M[names == k][:, 6]
        if t.size < 20:
            continue
        if not np.isfinite([t, V, I]).all():
            raise DataError(f"Values are missing in loop {k}, so its current cannot be integrated.")
        if np.any(np.diff(t) <= 0):
            raise DataError(f"The time of loop {k} does not increase from row to row, so its current cannot be integrated.")
        loops[k] = t, V, I
    if "A" not in loops:
        raise DataError("Loop A is missing in this file of the FM-DHM test.")
    return loops


def _cycles(path):
    m = re.search(r"_(\d+(?:\.\d+)?)cyc", path.stem, re.I)
    return float(m[1]) if m else np.nan


def _switched(loops):
    """2Pr times the area in C, from the loops C − B. NaN if they do not fit together"""
    # the negative halves of C (switching) and B (not switching) have the same voltage: leakage equal in both, and any offset, cancels
    if {"B", "C"} <= set(loops):
        (tb, vb, ib), (tc, vc, ic) = loops["B"], loops["C"]
        if len(tb) == len(tc) and np.max(np.abs(vb - vc)) < 0.03 * np.max(np.abs(vc)) and vc[len(vc) // 4] < 0:
            h = len(tc) // 2
            return float(_charge(tc[:h], (ib - ic)[:h])[-1])
    return np.nan


@lru_cache(maxsize=300)
def _file(path, _changed):
    """The loops of a file dhm_….csv, read once"""
    return next((_three(rows) for rows, _, _ in _read(path) if not _is_table(rows[0])), {})


def _against_cycles(path, cycles, area):
    """{column: value at every cycle number} from the files dhm_….csv beside summary.csv: loops A and C joined, and C − B"""
    names = {"Pr+ [uC/cm2]": "Pr_pos_uC_cm2", "Pr- [uC/cm2]": "Pr_neg_uC_cm2", "Vc+ [V]": "Ec_pos_MV_cm", "Vc- [V]": "Ec_neg_MV_cm",
             "2Pr C-B [uC/cm2]": SWITCHED[0]}
    out = {k: np.full(len(cycles), np.nan) for k in names}
    for p in path.parent.glob("dhm_*cyc.csv") if area > 0 else ():
        hit = np.flatnonzero(cycles == _cycles(p))
        if not hit.size:
            continue
        try:
            m = _measurement(p, _file(p, p.stat().st_mtime_ns), {})
            r = process(m, area, 10.0).params                 # 10 nm: E in MV/cm has the same number as V
        except (OSError, DataError, ValueError):              # this one point is left out
            continue
        for k, key in names.items():
            if "AC" in dhm_loops(m) or key == SWITCHED[0]:
                out[k][hit[0]] = r.get(key, np.nan)
    if not np.isfinite(out["Pr+ [uC/cm2]"]).any():
        return {}
    return {k: v for k, v in out.items() if k != "2Pr C-B [uC/cm2]" or np.isfinite(v).any()}


def _measurement(path, loops, meta):
    if np.isfinite(q := _switched(loops)):
        meta["Charge C-B [C]"] = f"{q:.8g}"
    return Measurement(path, 1, 1, "DHM", [PulseSet(t, V, I, _charge(t, I) * 1e6) for t, V, I in loops.values()], meta, [],
                       charge=True, loops=tuple(loops))


def _loops(path, rows):
    try:
        loops = _file(path, path.stat().st_mtime_ns)
    except OSError:
        loops = {}
    loops = loops or _three(rows)
    cycles = _cycles(path)
    meta = _neighbour(path, cycles)
    t, V, _ = loops["A"]
    meta.setdefault("Hysteresis Frequency [Hz]", f"{float(f'{1 / (t[-1] - t[0]):.2g}'):g}")
    meta.setdefault("Hysteresis Amplitude [V]", f"{float(f'{np.abs(V).max():.2g}'):g}")
    if np.isfinite(cycles):
        meta["Total Cycles"] = f"{cycles:.10g}"
    return _measurement(path, loops, meta)
