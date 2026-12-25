# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""Files of the custom fatigue test FM-DHM (user module FE_FatigueDHM) of a Keithley 4200A.

At chosen cycle numbers the test measures three triangular loops A, B, C, with a pause before each of them:

    A   0 → +V → −V → 0     gives Pr and Vc
    B   0 → −V → +V → 0     its negative half does not switch: A has already ended there
    C   0 → −V → +V → 0     its negative half switches: B ended at positive polarization

    dhm_NNN_Mcyc.csv   the three loops at M cycles   loop, index, time_s, V_drive, I_drive_A, V_sense, I_sense_A
    summary.csv        one row per cycle number      Cycles, PrP, PrN, VcP, VcN, Psw, Pnsw, dPsw, Ipk ...
    Excel of Clarius   the same table, and loop A at every cycle number as voltage and polarization

The current is measured on the sense side, so its sign is reversed here. The test module takes the mean current of a
loop for an offset and subtracts it before it integrates (BaseCorr = 1). This is repeated here in the same way.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

import fe_split as ks
from fe_core import DataError, Measurement, PulseSet, _num, _read_text, _split

LOOPS = ["loop", "index", "times", "vdrive", "idrivea", "vsense", "isensea"]
# column of the module: name and unit used by FerroView (as in aixACCT endurance tables)
TABLE = {"prp": "Pr+ [uC/cm2]", "prn": "Pr- [uC/cm2]", "vcp": "Vc+ [V]", "vcn": "Vc- [V]", "psw": "Psw [uC/cm2]",
         "pnsw": "Pnsw [uC/cm2]", "dpsw": "dPsw [uC/cm2]", "ipk": "Ipk+ [A]"}
LOG = "progress.log"                  # written by the test into the same folder; it holds no measurement
OFFSET = 0.1                          # offset charge, as part of the height of the loop, worth a note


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
    if cycles[0] == 0:
        notes.append("The values at 0 cycles have no place on a logarithmic axis. To see them, set the scale of the cycle axis to Linear.")
    for name in ("Vc+", "Vc-"):
        lost = cycles[np.isnan(values[f"{name} [V]"])]
        if lost.size:
            notes.append(f"The test found no {name.replace('-', '−')} at {', '.join(f'{x:g}' for x in lost)} cycles (0 in the file). It is left out here.")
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
        V, P = col["allv"][here], col["allp"][here]
        if V.size < 20:
            continue
        t = np.linspace(0, 1 / f, V.size)             # the module picks points at equal distances from the whole loop
        I = np.gradient(P, t) * area * 1e-6           # µC/cm² -> A
        out.append(Measurement(path, 1, 1, "DHM", [PulseSet(t, V, I, P)], meta | _at(values, row) | {"Total Cycles": f"{n:.10g}"}, [
            f"This sheet holds only {V.size} points of loop A, as voltage and polarization. The current shown here is the slope of the "
            "polarization, so sharp peaks are lower than measured. The dhm_….csv file of this cycle number holds the measured current."],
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
            n, values, col, ok = _table(rows)
            hit = np.flatnonzero(n == cycles)
            if hit.size:
                base = col["basecorr"][ok][hit[0]] if "basecorr" in col else np.nan
                return _settings(info) | _at(values, hit[0]), base
            return _settings(info), np.nan
    except (OSError, DataError, KeyError):
        pass
    return _settings({}), np.nan


def _charge(t, y):
    return np.concatenate([[0.0], np.cumsum(np.diff(t) * (y[1:] + y[:-1]) / 2)])


def _loops(path, rows):
    M, names = _numbers(rows), np.array([r[0].strip().strip('"').upper() for r in rows[1:]])
    loops = {}
    for k in "ABC":
        t, V, I = M[names == k][:, 2], M[names == k][:, 3], -M[names == k][:, 6]
        if t.size < 20:
            continue
        if not np.isfinite([t, V, I]).all():
            raise DataError(f"Values are missing in loop {k}, so its current cannot be integrated.")
        if np.any(np.diff(t) <= 0):
            raise DataError(f"The time of loop {k} does not increase from row to row, so its current cannot be integrated.")
        loops[k] = [t, V, I]
    if "A" not in loops:
        raise DataError("Loop A is missing in this file of the FM-DHM test.")
    m = re.search(r"_(\d+(?:\.\d+)?)cyc", path.stem, re.I)
    cycles = float(m[1]) if m else np.nan
    meta, base = _neighbour(path, cycles)
    # the negative halves of C (switching) and B (not switching) have the same voltage: leakage equal in both, and any offset, cancels
    if {"B", "C"} <= set(loops):
        (tb, vb, ib), (tc, vc, ic) = loops["B"], loops["C"]
        if len(tb) == len(tc) and np.max(np.abs(vb - vc)) < 0.03 * np.max(np.abs(vc)) and vc[len(vc) // 4] < 0:
            h = len(tc) // 2
            meta["Charge C-B [C]"] = f"{float(_charge(tc[:h], (ib - ic)[:h])[-1]):.6g}"
    notes = []
    if base != 0:
        mean = {k: float(np.mean(x[2])) for k, x in loops.items()}
        off = dict(mean)
        if {"A", "C"} <= set(mean):                   # as in the test: B gets the average of A and C
            off["B"] = (mean["A"] + mean["C"]) / 2
        for k, x in loops.items():
            x[2] = x[2] - off[k]
        t, _, I = loops["A"]
        part = abs(off["A"]) * (t[-1] - t[0]) / np.ptp(_charge(t, I))
        text = f"A mean current of {off['A'] * 1e6:.3g} µA was subtracted from loop A, as the test does."
        if part > OFFSET:
            text += (f" Its charge is {100 * part:.0f} % of the height of the loop, so the film leaks more in one direction than in the "
                     "other. Subtracting a constant closes the loop but does not remove leakage: Pr is too high.")
        notes.append(text)
    t, V, _ = loops["A"]
    meta.setdefault("Hysteresis Frequency [Hz]", f"{float(f'{1 / (t[-1] - t[0]):.2g}'):g}")
    meta.setdefault("Hysteresis Amplitude [V]", f"{float(f'{np.abs(V).max():.2g}'):g}")
    if np.isfinite(cycles):
        meta["Total Cycles"] = f"{cycles:.10g}"
    return Measurement(path, 1, 1, "DHM", [PulseSet(t, V, I, _charge(t, I) * 1e6) for t, V, I in loops.values()],
                       meta, notes, charge=True)
