# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""DC I-V sweeps, for example from a Keithley 2636 or 4200A. Only voltage and current are used; everything else in the file is ignored.

Files of our Keithley 2636 have no header. A remark at the end of their first line names the columns: "IV data: Voltage(V), Current(A).Testing
time: ..." or "IV data: Time(s), Voltage(V), Current(A).Testing time: ...".
Otherwise the columns are found by their names: AnodeV and AnodeI, Voltage (V) and Current (A), SMUA_V and SMUA_I, sourcevalues and readings ...
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

import fe_split as ks
from fe_core import DataError, Measurement, _num, _read_text, _split

# key, menu, axis title, unit, x, |y| on a log scale
VIEWS = (("logJ", "|J|–E, log scale", "|J|", "A/cm²", "E", True), ("J", "J–E", "J", "A/cm²", "E", False),
         ("logJV", "|J|–V, log scale", "|J|", "A/cm²", "V", True), ("JV", "J–V", "J", "A/cm²", "V", False),
         ("logI", "|I|–V, log scale", "|I|", "A", "V", True), ("I", "I–V", "I", "A", "V", False))
_VOLT = {"mv": 1e-3, "v": 1.0, "kv": 1e3, "volt": 1.0, "volts": 1.0, "": 1.0}
_AMP = {"a": 1.0, "ma": 1e-3, "ua": 1e-6, "µa": 1e-6, "μa": 1e-6, "na": 1e-9, "pa": 1e-12, "fa": 1e-15, "amp": 1.0, "amps": 1.0, "ampere": 1.0, "": 1.0}
_SEC = {"s": 1.0, "sec": 1.0, "seconds": 1.0, "ms": 1e-3, "us": 1e-6, "µs": 1e-6, "ns": 1e-9, "min": 60.0, "": 1.0}
_PLACE = r"(?:anode|cathode|gate|drain|source|bulk|substrate|top|bottom|te|be|smu(?:[ab]|\d+)?|ch(?:[ab]|\d+)|[abcdgs]|channel[ab12])"
_FORCE = r"(?:meas(?:ured?|urement)?|prog(?:rammed)?|force[ds]?|set|src|source[ds]?|bias|appl(?:ied)?|sweep|sense[d]?|reading|value|level)*"
_V = re.compile(rf"(?:{_PLACE}?{_FORCE}(?:v|voltages?|volts?|bias){_FORCE}{_PLACE}?|(?:.*nvbuffer\d)?sourcevalues?|{_PLACE}?bias)")
_I = re.compile(rf"(?:{_PLACE}?{_FORCE}(?:i|currents?|amps?|leakage(?:current)?){_FORCE}{_PLACE}?|(?:.*nvbuffer\d)?readings?|absi|leakage(?:current)?)")
_T = re.compile(r"(?:.*nvbuffer\d)?(?:time(?:output|stamps?)?|timestamps?|t|elapsedtime|relativetime|smu[ab]?time|time[ab12]?)")
# columns of other measurements: then it is not a plain I-V table
_OTHER = re.compile(r"polari[sz]ation|cycle|iteration|capacit|^c[ps]?$|frequen|tan(?!ce)|loss|^p[1-4+-]?$|charge|hysteresis|^[und]$")
_CHINESE = {"电流密度": "currentdensity", "时间": "time", "电压": "voltage", "电流": "current", "极化": "polarization", "电容": "capacitance",
            "频率": "frequency", "循环": "cycle", "次数": "cycle", "电荷": "charge", "（": "(", "）": ")"}


@dataclass
class IV:
    """The sweeps of one file, or one of its loops. J and E are None without area and thickness"""
    V: np.ndarray                 # V
    I: np.ndarray                 # A
    E: np.ndarray | None          # MV/cm
    J: np.ndarray | None          # A/cm²
    params: dict
    notes: list
    number: int = 1               # of this loop
    loops: list = field(default_factory=list)      # of a file: an IV for every loop. A sweep without a way back is one loop

    @property
    def complete(self):
        """Does this loop end where it began?"""
        return bool(abs(self.V[-1] - self.V[0]) <= _near(self.V))


def _split_name(cell):
    """("anodev", "") of "AnodeV", ("current", "na") of "Current (nA)", ("voltage", "v") of "Voltage_V" """
    text = str(cell).strip().strip('"').strip()
    for a, b in _CHINESE.items():
        text = text.replace(a, b)
    m = re.fullmatch(r"(.*?)\s*[(\[]\s*([^()\[\]]*)\s*[)\]]\s*", text)
    if m and m[1] and (m[2].lower() in {**_VOLT, **_AMP, **_SEC} or not m[2].isdigit()):
        text, unit = m[1], m[2].lower()
    elif m := re.fullmatch(r"(.*(?:voltage|current|time|[vVItT]))[ _/,]+(m?V|kV|[munpfµμ]?A|m?s|us|µs)", text, re.I):
        text, unit = m[1], m[2].lower()
    else:
        unit = ""
    return re.sub(r"[^a-z0-9]", "", text.lower()), unit


def _role(cell):
    """("V", factor, place) or ("I", ...), ("t", ...), ("other", ...), None"""
    raw = re.fullmatch(r"\s*(.*?)\s*\(\s*(\d+)\s*\)\s*", str(cell))      # AnodeI(2): the second run in the same sheet
    name, unit = _split_name(raw[1] if raw else cell)
    if not name or len(name) > 40:
        return None
    run = raw[2] if raw else ""
    if "density" in name or _OTHER.search(name):
        return ("other", 1, "", run) if _OTHER.search(name) else None
    for kind, pattern, units in (("t", _T, _SEC), ("V", _V, _VOLT), ("I", _I, _AMP)):
        if pattern.fullmatch(name) and unit in units:
            place = re.sub(_FORCE + r"(?:voltages?|volts?|v|currents?|amps?|leakagecurrent|leakage|i|bias|sourcevalues?|readings?)" + _FORCE + "$", "", name)
            return kind, units[unit], place, run
    return None


def _instrument(path, rows):
    """"Keithley 2636", "Keithley 4200A" or "" if the file does not tell"""
    if path.suffix.lower() in ks.EXCEL:
        try:
            names = [n.strip().lower() for n in ks.KeithleyFile(path).all_names]
        except DataError:
            names = []
        if "settings" in names or "calc" in names:                      # Clarius adds these two sheets
            return "Keithley 4200A"
    top = " ".join(str(c) for r in rows[:30] for c in r)
    if re.search(r"IV data:\s*\w+\s*\(|IV测试数据|2636|nvbuffer|\bsmu[ab]", top, re.I):
        return "Keithley 2636"
    return "Keithley 4200A" if re.search(r"4200|clarius|\b(?:Anode|Cathode|Drain|Gate|Source|Bulk)[VI]\b", top) else ""


def _tables(path):
    """(sheet name, rows) one after the other"""
    if path.suffix.lower() in ks.EXCEL:
        try:
            book = ks.KeithleyFile(path)
        except DataError:
            if path.suffix.lower() != ".xls":                           # a text file with the ending .xls is usual
                raise
        else:
            for name in book.sheets:
                yield name, book.rows(name)
            return
    yield "", [[c.strip().strip('"').strip() for c in _split(line)] for line in _read_text(path).splitlines() if line.strip()]


def _numbers(rows):
    wide = max((len(r) for r in rows), default=0)
    M = np.full((len(rows), wide), np.nan)
    for i, r in enumerate(rows):
        M[i, :len(r)] = [_num(c) for c in r]
    M[np.abs(M) > 1e30] = np.nan                                        # overflow of the instrument
    return M


def _pairs(roles):
    """[(voltage column, current column, label), ...] of the candidates in one header"""
    volts = [(i, r) for i, r in enumerate(roles) if r and r[0] == "V"]
    amps = [(i, r) for i, r in enumerate(roles) if r and r[0] == "I"]
    return volts, amps


def _remark(r):
    """Roles of the columns from the words behind the numbers in this row: "IV data: Time(s), Voltage(V), Current(A).Testing time: ..." """
    text = ",".join(str(c) for c in r if c is not None and not np.isfinite(_num(c)))
    text = re.split(r"testing\s*time|测试时间", text, flags=re.I)[0]
    parts = [re.sub(r"^.*(?:data|数据)\s*[:：]?", "", p, flags=re.I).strip(" .。:：") for p in re.split(r"[,，;；、\t]", text)]
    return [_role(p) for p in parts if p]


def _timed(M):
    """Is the first of these columns the time or a counter, and the second one the voltage? The first one rises from row to row, the
    voltage goes in even steps, and the current is small"""
    M = M[np.isfinite(M).all(axis=1)]
    if M.shape[1] < 3 or len(M) < 5:
        return False
    step = np.abs(np.diff(M[:, 1]))
    usual = np.median(step[step > 0]) if step.any() else 0
    return bool(usual and np.all(np.diff(M[:, 0]) > 0) and np.mean(np.abs(step - usual) < 0.02 * usual) > 0.8
                and np.abs(M[:, 2]).max() < 0.1 * np.abs(M[:, 1]).max())


def _sweeps(sheet, rows, strict):
    """[(V, I, label), ...] of one table"""
    out, h = [], None
    for k, r in enumerate(rows[:400]):
        roles = [_role(c) for c in r]
        kinds = {x[0] for x in roles if x}
        if {"V", "I"} <= kinds and np.isfinite([_num(c) for c in r]).sum() == 0:
            h = k
            break
    if h is None:
        # no column names. A remark such as "IV data: Time(s), Voltage(V), Current(A)" can say what the columns hold
        named = next((x for x in map(_remark, rows[:30]) if {"V", "I"} <= {c[0] for c in x if c}), [])
        remark = next((str(c) for r in rows[:30] for c in r if re.search(r"voltage.*current|current.*voltage", str(c), re.I)), "") or bool(named)
        if strict and not remark and max((np.isfinite([_num(c) for c in r]).sum() for r in rows), default=0) != 2:
            return []
        numeric = [r for r in rows if np.isfinite([_num(c) for c in r]).sum() >= 2]
        M = _numbers(numeric)
        if len(M) < 5 or M.shape[1] < 2:
            return []
        M = M[:, np.isfinite(M).mean(axis=0) > 0.9]
        n = M.shape[1]
        if n < 2:
            return []
        while len(named) > n and named[0] is None:                      # the title
            named.pop(0)
        if len(named) != n:                                             # the time is named and not saved, or saved and not named
            named = [x for x in named if not x or x[0] != "t"]
        if len(named) == n:
            at = {q: [k for k, x in enumerate(named) if x and x[0] == q] for q in "tVI"}
            if strict and (len(at["V"]) > 1 or at["t"] and np.nanmedian(np.abs(np.diff(M[:, at["t"][0]] * named[at["t"][0]][1]))) < 1e-3):
                return []                                               # the waveform of a pulse measurement
            i, j = at["V"][0], at["I"][0]
            V, I = M[:, i] * named[i][1], M[:, j] * named[j][1]
        else:                                                           # the first two columns, or those behind the time
            k = 1 if _timed(M) else 0
            V, I = M[:, k], M[:, k + 1]
            if re.search(r"current.*voltage", str(remark), re.I) and not re.search(r"voltage.*current", str(remark), re.I):
                V, I = I, V
        ok = np.isfinite(V) & np.isfinite(I)
        V, I = V[ok], I[ok]
        if strict and not remark and not (np.abs(I).max() < 2 and np.ptp(V) > 0 and np.abs(I).max() < 0.1 * np.abs(V).max()):
            return []                                                   # two columns of something else
        return [(V, I, "")] if len(V) >= 5 and np.ptp(V) else []
    if strict and "other" in kinds:
        return []
    data = []
    for r in rows[h + 1:]:
        if np.isfinite([_num(c) for c in r]).sum() >= 2:
            data.append(r)
        elif data and any(str(c or "").strip() for c in r) and len([c for c in r if str(c or "").strip()]) >= 2 and _role(r[0]):
            break                                                       # the next table begins
    if len(data) < 5:
        return []
    M = _numbers(data)
    if M.shape[1] < len(roles):
        M = np.pad(M, ((0, 0), (0, len(roles) - M.shape[1])), constant_values=np.nan)
    if strict and "t" in kinds:                                         # a pulse or loop measurement, not DC
        i, r = next((i, r) for i, r in enumerate(roles) if r and r[0] == "t")
        t = M[np.isfinite(M[:, i]), i] * r[1]
        if t.size > 5 and np.median(np.abs(np.diff(t))) < 1e-3:
            return []
    volts, amps = _pairs(roles)

    def span(i):
        v = M[:, i]
        v = v[np.isfinite(v)]
        return np.ptp(v) if v.size else 0
    groups = {}
    for i, r in volts:                                                  # by run, or by repeated column name
        n = sum(x[2] == r[2] and x[3] == r[3] and str(rows[h][j]) == str(rows[h][i]) for j, x in volts if j < i)
        groups.setdefault((r[3], n), []).append((i, r))
    for (run, n), vs in groups.items():
        i, r = max(vs, key=lambda v: (span(v[0]) * v[1][1], -v[0]))     # the terminal that is swept
        same = [(j, a) for j, a in amps if a[3] == run]
        if n:
            same = [(j, a) for j, a in same if j > i] or same
        mine = [(j, a) for j, a in same if a[2] == r[2]] or same or amps
        after = [x for x in mine if x[0] > i]
        j, a = (after or mine)[0] if n or len(groups) > 1 else mine[0]
        if (drive := re.search(r"ch([12])", _split_name(rows[h][i])[0])) and "meas" in _split_name(rows[h][i])[0]:
            # pulse units of the 4200A: one channel applies the voltage, the other one, held at 0 V, measures the current
            other = f"ch{3 - int(drive[1])}"
            j, a = next(((k, x) for k, x in same if other in _split_name(rows[h][k])[0]), (j, a))
        V, I = M[:, i] * r[1], M[:, j] * a[1]
        if a[2] != r[2] and np.nansum(I * V) < 0:                       # measured at the other contact: the same current with the opposite sign
            I = -I
        ok = np.isfinite(V) & np.isfinite(I)
        if ok.sum() >= 5 and np.ptp(V[ok]):
            out.append((V[ok], I[ok], run or (str(n + 1) if len(groups) > 1 else "")))
    return out


def load(path, strict=True):
    """One Measurement (kind "IV") for every sweep, or None. strict: only if the column names leave no doubt"""
    path, found = Path(path), []
    for k, (sheet, rows) in enumerate(_tables(path)):
        if sheet.lower() in ("settings", "calc"):
            continue
        for V, I, run in _sweeps(sheet, rows, strict):
            name = found[0].meta.get("Instrument", "") if found else _instrument(path, rows)
            m = Measurement(path, 1, 1, "IV", [(V, I)], {**({"Instrument": name} if name else {}), **({"Sheet": sheet} if sheet else {}), "Points": str(len(V))})
            m.tag = "_".join(x for x in (sheet, run) if x)
            found.append(m)
        if not found and strict and k >= 1:                             # a workbook with something else
            break
    for m in found:
        m.count = len(found)
        if len(found) == 1:
            m.tag = ""
    return found or None


# --------------------------------------------------------------------------
# Loops
# --------------------------------------------------------------------------
def _near(V):
    """Voltages that are closer together than this are the same"""
    steps = np.abs(np.diff(V))
    return 0.25 * float(np.median(steps[steps > 1e-9])) if np.any(steps > 1e-9) else 0.0


def _turns(V, near):
    """The points at which the voltage turns round"""
    out, last, way = [], 0, 0                                           # last: the farthest point on this way. way: 1 up, -1 down
    for i in range(1, len(V)):
        d = V[i] - V[last]
        if abs(d) > near and way * d <= 0:
            if way:
                out.append(last)
            last, way = i, 1 if d > 0 else -1
        elif way * d > 0:
            last = i
    return out


def split(V):
    """[(first, last + 1), ...]: where the loops begin and end. A loop is over when the voltage has turned twice and is back where it
    began. The end of the file counts as a turn. Points that are left over at the end are a loop of their own"""
    n, near, out, a = len(V), _near(V), [], 0
    corners = [*_turns(V, near), n - 1]
    while n - a > 2:
        later = [k for k in corners if k > a]
        k = later[min(1, len(later) - 1)]
        end = next((i for i in range(k, n) if abs(V[i] - V[a]) <= near or (V[i] - V[a]) * (V[i - 1] - V[a]) < 0), None)
        if end is None:
            out.append((a, n))
            break
        out.append((a, end + 1))
        a = end + 1 if end + 1 < n and abs(V[end + 1] - V[a]) <= near else end
    return out if out and np.median([b - a for a, b in out]) > 4 else [(0, n)]


def _loops(V):
    """The same for a DC measurement. A single loop is the whole file"""
    parts, step = split(V), np.abs(np.diff(V))
    if len(parts) < 2:
        return [(0, len(V))]
    jump = 5 * np.median(step[step > 0])                                # the same sweep again and again: the voltage jumps back
    return [(a, b - 1 if b - a > 2 and step[b - 2] > jump else b) for a, b in parts]


def choices(results):
    """[(key, text), ...] of the loops that can be shown. A single loop is no choice"""
    n = max((len(getattr(r, "loops", ())) for r in results), default=0)
    return [("all", "All loops"), ("last", "Last loop"), *((k, f"Loop {k}") for k in range(1, n + 1))] if n > 1 else []


def pick(r, loop="all"):
    """The loops to show. loop: "all", "last" (the last complete one) or a number"""
    if loop == "last":
        return [next((x for x in reversed(r.loops) if x.complete), r.loops[-1])]
    return [x for x in r.loops if loop in ("all", None, x.number)]


def _values(V, I, E, J, at):
    """The numbers for the table"""
    def read(x, y, where):
        """|y| where x passes this value for the first time"""
        k = np.flatnonzero((x[:-1] - where) * (x[1:] - where) <= 0)
        if not k.size:
            return np.nan
        k = k[0]
        a, b = np.abs(y[k]), np.abs(y[k + 1])
        f = 0 if x[k + 1] == x[k] else (where - x[k]) / (x[k + 1] - x[k])
        return float(10 ** (np.log10(a) * (1 - f) + np.log10(b) * f)) if a > 0 and b > 0 else float(a * (1 - f) + b * f)
    hi, lo = int(V.argmax()), int(V.argmin())
    p = {"V_max": float(V[hi]), "I_max": float(I[hi]), "V_min": float(V[lo]), "I_min": float(I[lo])}
    p |= {"E_max": E[hi] if E is not None else np.nan, "J_max": J[hi] if J is not None else np.nan,
          "E_min": E[lo] if E is not None else np.nan, "J_min": J[lo] if J is not None else np.nan}
    both = E is not None and J is not None
    return p | {"J_at_pos": read(E, J, at) if both else np.nan, "J_at_neg": read(E, J, -at) if both else np.nan}


def process(table, area_um2=None, thickness_nm=None, at=1.0) -> IV:
    """at: field (MV/cm) at which J is read for the table"""
    V, I = table.sets[0]
    E = V / thickness_nm * 10 if thickness_nm else None                 # 1 V/nm = 10 MV/cm
    J = I / (area_um2 * 1e-8) if area_um2 else None
    loops = []
    for k, (a, b) in enumerate(_loops(V), 1):
        part = [None if x is None else x[a:b] for x in (V, I, E, J)]
        loops.append(IV(*part, _values(*part, at), [], k))
    notes, turns = [], np.sign(np.diff(V))
    turns = turns[turns != 0]
    n = 1 + int(np.sum(turns[1:] != turns[:-1])) if turns.size else 1
    notes.append(f"{V.min():g} V to {V.max():g} V, {len(V)} points, ".replace("-", "−") + (
        f"loops: {len(loops)}." if len(loops) > 1 else "one direction." if n == 1 else f"the direction changes {'once' if n == 2 else f'{n - 1} times'}."))
    if E is None and J is not None:
        notes.append("Enter the thickness for E. Until then the plot shows J–V.")
    elif J is None:
        notes.append("Enter " + " and ".join(n for n, v in (("electrode area", J), ("thickness", E)) if v is None) + " for J and E. Until then the plot shows I–V.")
    size = np.abs(I)
    top = size.max()
    flat = size > 0.995 * top
    limited = bool(top and np.sum(flat) >= max(4, 0.02 * len(I)) and np.std(size[flat]) < 0.002 * top)
    # A jump: more than 30 times from one point to the next, and far more than the usual step. Switching of a film that is swept
    # in small steps stays below that
    floor = max(np.percentile(size, 10), top * 1e-12, 1e-30)
    rise = np.diff(np.log10(np.maximum(size, floor)))
    k = int(rise.argmax())
    usual = np.median(np.abs(rise[size[1:] > 100 * floor])) if np.any(size[1:] > 100 * floor) else 0
    if len(I) > 10 and rise[k] > max(1.5, 4 * usual) and size[k + 1] > 1e3 * floor:
        notes.append(f"The current rises {float(f'{10 ** rise[k]:.2g}'):g} times from {V[k]:g} V to {V[k + 1]:g} V"
                     + (" and then stays at the limit. This looks like a breakdown." if limited and size[k + 1] > 0.9 * top else ". This can be a breakdown or resistive switching."))
    if limited:
        notes.append(f"The current stays at {top:.3g} A at {np.sum(flat)} points: probably the compliance limit, not the film.")
    return IV(V, I, E, J, _values(V, I, E, J, at), notes, loops=loops)


def series(r: IV, view):
    """(x, y) of a view, or None"""
    _, _, name, _, x, log = next(v for v in VIEWS if v[0] == view)
    a, b = r.V if x == "V" else r.E, r.J if "J" in name else r.I
    return None if a is None or b is None else (a, np.abs(b) if log else b)


def table(items):
    """Columns for the sheet "I-V". items: [(legend text, IV), ...]"""
    out = []
    for text, r in items:
        for x in r.loops:
            name = f"{text}, loop {x.number}" if len(r.loops) > 1 else text
            out += [("V", "V", name, x.V), ("I", "A", name, x.I), ("|I|", "A", name, np.abs(x.I))]
            if x.J is not None:
                out += [("J", "A/cm²", name, x.J), ("|J|", "A/cm²", name, np.abs(x.J))]
            if x.E is not None and x.J is not None:
                out += [("E", "MV/cm", name, x.E), ("J", "A/cm²", name, x.J), ("|J|", "A/cm²", name, np.abs(x.J))]
    return out


def save_csv(rows, path, at):
    """One row for every loop. rows: iterable of (table, area_um2, thickness_nm, IV)"""
    import csv
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        keys = ("V_max", "I_max", "V_min", "I_min", "E_max", "J_max", "E_min", "J_min", "J_at_pos", "J_at_neg")
        units = {"V": "V", "I": "A", "E": "MV_cm", "J": "A_cm2"}
        w.writerow(["File", "Loop", "Area_um2", "Thickness_nm", *(f"{k}_{units[k[0]]}" if "at" not in k else f"absJ_at_{'+' if k.endswith('pos') else '-'}{at:g}_MV_cm_{units['J']}" for k in keys), "Notes"])
        for t, area, thick, r in rows:
            for x in r.loops:
                w.writerow([t.label, x.number, area, thick, *("" if x.params[k] != x.params[k] else f"{x.params[k]:.6g}" for k in keys), " | ".join(r.notes)])
