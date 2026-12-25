# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""
PUND, DHM, endurance (FM) and C-V calculations: reading aixACCT files, loops, parameters, saving.
Keithley 4200A files are read in fe_keithley.py.

There is no interface code here, so it also works from a script or notebook:

    from fe_core import load_file, process, Options
    m = load_file("sample.dat")[0]
    r = process(m, area_um2=1256.64, thickness_nm=60, options=Options())
    print(m.kind, r.params["Pr_pos_uC_cm2"])
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

SUPPORTED = (".dat", ".csv", ".txt", ".tsv", ".xlsx", ".xlsm", ".xls")

# (key, short label, unit) -- order used in the results table and summary CSV
PARAMETERS = [
    ("Pr_pos_uC_cm2", "Pr+", "µC/cm²"),
    ("Pr_neg_uC_cm2", "Pr−", "µC/cm²"),
    ("TwoPr_uC_cm2", "2Pr", "µC/cm²"),
    ("Ec_pos_MV_cm", "Ec+", "MV/cm"),
    ("Ec_neg_MV_cm", "Ec−", "MV/cm"),
    ("EJpeak_pos_MV_cm", "E at J peak +", "MV/cm"),
    ("EJpeak_neg_MV_cm", "E at J peak −", "MV/cm"),
    ("Jpeak_pos_A_cm2", "J peak +", "A/cm²"),
    ("Jpeak_neg_A_cm2", "J peak −", "A/cm²"),
    ("Pmax_pos_uC_cm2", "Pmax+", "µC/cm²"),
    ("Pmax_neg_uC_cm2", "Pmax−", "µC/cm²"),
]


class DataError(Exception):
    """A problem worth showing to the user as it is."""


@dataclass
class PulseSet:
    t: np.ndarray  # s
    V: np.ndarray  # V
    I: np.ndarray  # A
    P: np.ndarray  # uC/cm^2


@dataclass
class Measurement:
    """One data table. An aixACCT file can hold several, e.g. a frequency series."""
    path: Path
    index: int
    count: int
    kind: str              # "PUND", "DHM", "FM" (fatigue / endurance), "CV", "KIN" (switching kinetics), "FIT" (a processed curve) or "IV" (DC I-V)
    sets: list             # PUND: the pulses in file order. DHM: loops 1, 2, 3
    meta: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    columns: dict = field(default_factory=dict)   # FM and CV: column name (as in the file) -> values, by cycle number
    tag: str = ""                                 # which measurement of the file, e.g. "1-DHM" of a fatigue run, or the sheet
    sample: str = ""                              # FIT: the name without the voltage. FM: a name better than that of the file
    charge: bool = False                          # Keithley: the P of the sets is charge in µC, not yet divided by the area

    @property
    def label(self) -> str:
        if self.kind == "FM":
            return self.sample or self.path.stem + (f"_{self.tag}" if self.tag else "")
        if self.kind in ("KIN", "FIT"):
            return self.tag
        return self.path.stem + (f"_{self.tag}" if self.tag else f"_T{self.index}" if self.count > 1 else "")

    @property
    def needs_thickness(self) -> bool:
        return not (self.kind in ("KIN", "FIT") or self.kind == "FM" and self.charge)

    @property
    def conditions(self) -> str:
        """For example "100 Hz, 8 V"."""
        out = []
        if self.kind == "KIN":
            return f"{len(self.sets)} run" + ("s" if len(self.sets) != 1 else "")
        if self.kind == "FIT":
            return f"{len(self.sets[0].t)} widths"
        if self.kind == "IV":
            lo, hi = (float(f(self.sets[0][0])) for f in (np.min, np.max))
            return f"±{hi:g} V" if abs(lo + hi) < 1e-6 else f"{lo:g} to {hi:g} V".replace("-", "−")
        fm = self.kind == "FM"
        if self.kind == "CV":
            for unit, start in (("Hz", "ssfrequency ["), ("V", "max. voltage [")):
                hit = self._meta_number(start)
                if hit:
                    k = unit == "Hz" and hit[1] >= 1000
                    out.append(f"{hit[1] / 1000 if k else hit[1]:.4g} {'kHz' if k else unit}")
            return ", ".join(out)
        cycles = next((_num(v) for k, v in self.meta.items() if k.lower() == "total cycles"), np.nan)
        if not fm and np.isfinite(cycles):
            out.append(f"{cycles:.6g} cycle{'' if cycles == 1 else 's'}")
        for unit, starts in (("Hz", ("fatigue frequency [",) if fm else ("hysteresis frequency [", "pund frequency [")),
                             ("V", ("fatigue amplitude [",) if fm else ("hysteresis amplitude [", "pund amplitude ["))):
            hit = self._meta_number(*starts)
            if hit:
                v = hit[1]
                k = unit == "Hz" and v >= 1000
                out.append(f"{v / 1000 if k else v:.4g} {'kHz' if k else unit}")
        if self.kind == "PUND" and self.charge:
            out.append(f"{self.meta['PUND Rise Time']} rise")
        return ", ".join(out)

    @property
    def tester_values(self) -> dict:
        """Parameters the tester wrote in the header, under this program's names."""
        names = {"Pr+ [uC/cm2]": "Pr_pos_uC_cm2", "Pr- [uC/cm2]": "Pr_neg_uC_cm2",
                 "Vc+ [V]": "Vc_pos_V", "Vc- [V]": "Vc_neg_V"}
        return {new: v for old, new in names.items() if np.isfinite(v := _num(self.meta.get(old)))}

    def _meta_number(self, *starts):
        for key, val in self.meta.items():
            if key.lower().startswith(starts):
                v = _num(val)
                if np.isfinite(v) and v > 0:
                    return key.lower(), v
        return None

    @property
    def file_area_um2(self):
        hit = self._meta_number("area [")
        if not hit:
            return None
        key, v = hit
        for unit, f in (("mm2", 1e6), ("mm^2", 1e6), ("cm2", 1e8), ("cm^2", 1e8),
                        ("um2", 1.0), ("um^2", 1.0), ("m2", 1e12)):
            if f"[{unit}]" in key:
                return v * f
        return None

    @property
    def file_thickness_nm(self):
        hit = self._meta_number("thickness [")
        if not hit:
            return None
        key, v = hit
        return v * {"[nm]": 1.0, "[um]": 1e3, "[mm]": 1e6}.get(key[key.find("["):], np.nan)


@dataclass
class Options:
    pulse_order: str = "PUND"      # or "NDPU"
    centre_loop: bool = False      # remove a constant vertical offset
    rescale_area: bool = False     # correct P when the tester used another area
    matlab_parameters: bool = False  # PUND Pr/Ec exactly as in the MATLAB script
    kin_window: float | None = None  # kinetics: use only the first part of the reads, s
    kin_full: float | None = None    # kinetics: Psw = ΔQ/A that counts as 100 %, µC/cm²
    iv_field: float = 1.0          # DC IV: field at which J is listed, MV/cm
    dhm_loop: int = 1              # 1 = I1/P1 as in the MATLAB scripts, 2 or 3


@dataclass
class Result:
    """PUND: positive (P−U) and negative (N−D) branch. DHM: whole loop in *_pos, *_neg empty."""
    E_pos: np.ndarray
    P_pos: np.ndarray
    J_pos: np.ndarray
    E_neg: np.ndarray
    P_neg: np.ndarray
    J_neg: np.ndarray
    area_um2: float
    thickness_nm: float
    params: dict
    notes: list
    V: np.ndarray = None   # DHM only
    I: np.ndarray = None

    @property
    def E(self):
        return np.concatenate([self.E_pos, self.E_neg])

    @property
    def P(self):
        return np.concatenate([self.P_pos, self.P_neg])

    @property
    def J(self):
        return np.concatenate([self.J_pos, self.J_neg])


@dataclass
class Endurance:
    """Result of an FM table: every quantity against the number of cycles."""
    cycles: np.ndarray
    series: dict           # "Pr+" -> values, in the units of ENDURANCE
    area_um2: float
    thickness_nm: float
    notes: list


@dataclass
class CVResult:
    """Capacitance sweep. series: "C" pF, "Cd" µF/cm², "eps", "tan", "d33" pm/V."""
    V: np.ndarray
    E: np.ndarray
    series: dict
    area_um2: float
    thickness_nm: float
    params: dict
    notes: list


# key, name in menus, axis label, unit
CV_QUANTITIES = [
    ("C", "Capacitance", "C", "pF"),
    ("eps", "Relative permittivity", "ε$_r$", ""),
    ("tan", "Loss tan δ", "tan δ", ""),
    ("Cd", "Capacitance per area", "C/A", "µF/cm²"),
    ("d33", "d33", "d$_{33}$", "pm/V"),
]
CV_PARAMETERS = [
    ("C0_pF", "C at 0 V", "pF"), ("eps0", "εr at 0 V", ""), ("tan0", "tan δ at 0 V", ""),
    ("Cpeak_pos_pF", "C peak +", "pF"), ("eps_peak_pos", "εr peak +", ""), ("Epeak_pos_MV_cm", "E at peak +", "MV/cm"),
    ("Cpeak_neg_pF", "C peak −", "pF"), ("eps_peak_neg", "εr peak −", ""), ("Epeak_neg_MV_cm", "E at peak −", "MV/cm"),
    ("tan_max", "tan δ max", ""), ("E_tan1_MV_cm", "|E| where tan δ > 1", "MV/cm"),
]


# key, name in menus, axis label, unit, (curves), are the two curves told apart by their sign?
ENDURANCE = [
    ("Pr", "Pr+ and Pr−", "P$_r$", "µC/cm²", ("Pr+", "Pr-"), True),
    ("2Pr", "2Pr", "2P$_r$", "µC/cm²", ("2Pr",), True),
    ("Ec", "Ec+ and Ec−", "E$_c$", "MV/cm", ("Ec+", "Ec-"), True),
    ("Shift", "Shift of Ec (imprint)", "E$_{shift}$", "MV/cm", ("Eshift",), True),
    ("Prrel", "Pr,rel+ and Pr,rel−", "P$_{r,rel}$", "µC/cm²", ("Prrel+", "Prrel-"), True),
    ("Psw", "Psw and Pnsw", "P", "µC/cm²", ("Psw", "Pnsw"), False),
    ("dPsw", "Psw − Pnsw (switching polarization)", "P$_{sw}$ − P$_{nsw}$", "µC/cm²", ("dPsw",), True),
    ("Jpk", "Peak current density", "J$_{peak}$", "A/cm²", ("Jpk+", "Jpk-"), True),
    ("Pmax", "Pmax+ and Pmax−", "P$_{max}$", "µC/cm²", ("Pmax+", "Pmax-"), True),
    ("W", "Loss energy", "W$_{loss}$", "µJ/cm²", ("Wloss",), True),
    ("eps", "Relative permittivity", "ε$_r$", "", ("eps",), True),
    ("R", "Resistance", "R", "Ω", ("R",), True),
]


# --------------------------------------------------------------------------
# Reading files
# --------------------------------------------------------------------------
def _num(x) -> float:
    if x is None or isinstance(x, bool):
        return np.nan
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip()
    try:
        return float(s)
    except ValueError:
        # decimal comma, e.g. 1,234E-03
        if re.fullmatch(r"[+-]?\d*,\d+([eE][+-]?\d+)?", s):
            return float(s.replace(",", "."))
        return np.nan


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


def _split(line: str) -> list:
    """Keep empty cells when there is a real delimiter, so columns never shift."""
    for d in ("\t", ";"):
        if d in line:
            return [c.strip() for c in line.split(d)]
    if "," in line:
        return [c.strip() for c in next(csv.reader([line]))]
    if ":" in line:
        return [line.strip()]   # "Area [mm2]: 0.01"
    return re.findall(r"[^\s\[]+(?:\s*\[[^\]]*\])?|\[[^\]]*\]", line)   # keeps "Time [s]" together


def _read_rows(path: Path) -> list:
    ext = path.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        rows = [list(r) for ws in wb.worksheets for r in ws.iter_rows(values_only=True)]
        wb.close()
        return rows
    if ext == ".xls":
        import xlrd
        try:
            wb = xlrd.open_workbook(str(path))
            return [sh.row_values(r) for sh in wb.sheets() for r in range(sh.nrows)]
        except xlrd.XLRDError:
            pass  # many instruments write plain text with an .xls name
    return [_split(line) for line in _read_text(path).splitlines()]


def _cells(row) -> list:
    return ["" if c is None else str(c).strip() for c in row]


def _is_header(row, strict=True) -> bool:
    cells = [c.lower() for c in _cells(row)]
    if strict:
        # Must be a column that starts with "Time". The aixACCT summary table has
        # "Write Pulse Time [s]", which is not the start of the data.
        first = next((c for c in cells if c), "")
        return bool(re.match(r"time\s*([\[(]|$)", first))
    return "time [s]" in " ".join(cells)


def _n_numeric(row) -> int:
    return sum(np.isfinite(_num(c)) for c in row)


_SCALE = {
    "V": {"v": 1, "mv": 1e-3, "kv": 1e3},
    "I": {"a": 1, "ma": 1e-3, "ua": 1e-6, "na": 1e-9, "pa": 1e-12},
    "P": {"uc/cm2": 1, "c/m2": 100, "mc/m2": 0.1, "c/cm2": 1e6, "nc/cm2": 1e-3},
    "t": {"s": 1, "ms": 1e-3, "us": 1e-6, "ns": 1e-9},
}


def _scale(q, cell, notes):
    m = re.search(r"[\[(](.*?)[\])]", cell)
    unit = (m.group(1) if m else "").lower()
    for old, new in (("µ", "u"), ("μ", "u"), ("²", "2"), ("^", ""), (" ", "")):
        unit = unit.replace(old, new)
    if not unit:
        return 1.0
    f = _SCALE[q].get(unit)
    if f is None:
        notes.append(f'Unit "{unit}" not recognised in column "{cell}"; used without conversion.')
        return 1.0
    return float(f)


def _layout(header, width):
    """Decide PUND or DHM and where the columns are: kind, [{t,V,I,P: (column, scale)}], notes."""
    cells = _cells(header) if header else []
    starts = [i for i, c in enumerate(cells) if re.match(r"time\b", c, re.I)]
    notes = []

    if len(starts) >= 4:                         # PUND: Time V I P, repeated for every pulse
        out = []
        for s, a in enumerate(starts):
            found = {}
            for i in range(a, starts[s + 1] if s + 1 < len(starts) else len(cells)):
                q = {"t": "t", "v": "V", "i": "I", "c": "I", "p": "P"}.get(cells[i][:1].lower())
                if q and q not in found:
                    found[q] = (i, _scale(q, cells[i], notes))
            if len(found) == 4:
                out.append(found)
        if len(out) >= 4:
            return "PUND", out, list(dict.fromkeys(notes))

    if len(starts) == 1:                         # DHM: Time V+ V- I1 P1 I2 P2 I3 P3
        name = {re.sub(r"\s*[\[(].*", "", c).strip().upper(): i for i, c in enumerate(cells) if c}
        vp = name.get("V+", name.get("V"))
        vm = name.get("V-", vp)
        out = []
        for k, v in (("1", vp), ("2", vp), ("3", vm)):
            i, p = name.get("I" + k), name.get("P" + k)
            if k == "1":
                i, p = name.get("I", i) if i is None else i, name.get("P", p) if p is None else p
            if None not in (v, i, p):
                out.append({q: (c, _scale(q, cells[c], notes))
                            for q, c in (("t", starts[0]), ("V", v), ("I", i), ("P", p))})
        if out:
            return "DHM", out, list(dict.fromkeys(notes))

    if width >= 16:                              # no usable names: same fixed columns as MATLAB
        return "PUND", [{q: (4 * s + k, 1.0) for k, q in enumerate("tVIP")} for s in range(width // 4)], []
    if width >= 5:
        return "DHM", [dict(t=(0, 1.0), V=(1, 1.0), I=(3, 1.0), P=(4, 1.0))], []
    return None, [], []


def _repair_time(sets, notes):
    """The time column has 7 digits, so 1.000035 s is only good to 1 µs. In short pulses that
    start late, several points then share one time. Those pulses get the time steps of pulse 1."""
    base = sets[0].t
    good = np.isfinite(base)
    rel = base - _first_valid(base)
    if good.sum() < 3 or np.any(np.diff(base[good]) <= 0):
        return
    step = np.median(np.diff(base[good]))
    fixed = []
    for k, s in enumerate(sets[1:], 2):
        ok = np.isfinite(s.t)
        t = s.t[ok]
        if t.size < 3 or np.diff(t).min() > 0.8 * step:
            continue
        if np.array_equal(ok, good) and np.abs((t - t[0]) - rel[ok]).max() < 3e-6 * max(1.0, t[0]):
            s.t = t[0] + rel
        else:
            s.t = s.t.copy()
            s.t[ok] = np.linspace(t[0], t[-1], t.size)
        fixed.append(str(k))
    if fixed:
        notes.append(f"The file rounds the time of pulse {', '.join(fixed)} so strongly that several points share "
                     "one time. The time steps of pulse 1 are used there, and no points are lost.")


def load_file(path) -> list:
    """Read every measurement in a file."""
    path = Path(path)
    import fe_keithley                    # it needs the classes above
    if keithley := fe_keithley.load(path):
        return keithley
    rows = _read_rows(path)
    first = next((c for r in rows for c in _cells(r) if c), "")
    if first.lower().startswith("leakage"):
        raise DataError("This is a leakage (I–V) file. Only PUND and DHM files can be opened.")

    endurance = _load_endurance(path, rows)
    cv = _load_cv(path, rows)
    headers = [i for i, r in enumerate(rows) if _is_header(r)]
    if not headers and (endurance or cv):
        return endurance + cv
    if not headers:
        headers = [i for i, r in enumerate(rows) if _is_header(r, strict=False)][:1]

    blocks, prev_end = [], 0
    if headers:
        for n, h in enumerate(headers):
            stop = headers[n + 1] if n + 1 < len(headers) else len(rows)
            data, end = [], h + 1
            for i in range(h + 1, stop):
                if not any(_cells(rows[i])):
                    continue
                if _n_numeric(rows[i]) < 4:   # text: the next section begins
                    if data:
                        break
                    continue                  # e.g. a separate units row
                data.append(rows[i])
                end = i + 1
            meta = {}
            for r in rows[prev_end:h]:
                cells = [c for c in _cells(r) if c]
                m = re.match(r"([^:]+):\s*(.*)$", cells[0]) if cells else None
                if m and (m.group(2) or len(cells) > 1):
                    meta[m.group(1).strip()] = m.group(2).strip() or cells[1]
                elif len(cells) == 2 and not np.isfinite(_num(cells[0])):
                    meta[cells[0]] = cells[1]
            blocks.append((rows[h], data, meta))
            prev_end = end
    else:
        data = [r for r in rows if _n_numeric(r) >= 16]
        if data:
            blocks.append((None, data, {}))

    blocks = [b for b in blocks if b[1]]
    if not blocks:
        raise DataError('No measurement was recognised. aixACCT files need a header row that starts with "Time [s]"; Keithley files need '
                        "columns for time, voltage and current, or iteration, P, U, N and D.")

    found, numeric = [], 0
    for header, data, meta in blocks:
        M = np.full((len(data), max(len(r) for r in data)), np.nan)
        for i, r in enumerate(data):
            M[i, :len(r)] = [_num(c) for c in r]
        numeric = int(np.isfinite(M).any(axis=0).sum())
        kind, cmap, notes = _layout(header, numeric)
        if kind and max(m[q][0] for m in cmap for q in m) < M.shape[1]:
            sets = [PulseSet(*(M[:, m[q][0]] * m[q][1] for q in "tVIP")) for m in cmap]
            if kind == "PUND":
                named = sum(bool(re.match(r"time\b", c, re.I)) for c in _cells(header or [])) >= 4
                if not named and not _looks_like_pund(sets):
                    continue                      # many columns, but something else
                _repair_time(sets, notes)
            found.append(Measurement(path, 0, 0, kind, sets, meta, notes))
    if not found:
        raise DataError(f"No measurement was recognised. Found {numeric} numeric columns. PUND needs at least 16 (time, V, I, P for four pulses) "
                        "and DHM at least 5 (time, V+, V−, I1, P1).")
    for i, t in enumerate(found, 1):
        t.index, t.count = i, len(found)
    if len(endurance) == 1 and not endurance[0].tag:
        endurance[0].tag = "FM"          # tells it apart from the loops of the same file
    return endurance + cv + found


def _looks_like_pund(sets):
    """The voltage of the first four pulses is + + − − or − − + +."""
    tops = []
    for s in sets[:4]:
        v = s.V[np.isfinite(s.V)]
        tops.append(np.sign(v[np.argmax(np.abs(v))]) if v.size else 0)
    return tops in ([1, 1, -1, -1], [-1, -1, 1, 1])


def _load_cv(path, rows) -> list:
    """Tables with the columns Bias [V], C [F], tan(delta) [1] ..."""
    out, start = [], 0
    for h, row in enumerate(rows):
        cells = _cells(row)
        if not (cells and re.match(r"(dc )?(bias|voltage|v)\b.*[\[(]", cells[0], re.I)
                and any(re.match(r"c(p|s)?\s*[\[(]", c, re.I) for c in cells[1:])):
            continue
        data = []
        for r in rows[h + 1:]:
            if not any(_cells(r)):
                if data:
                    break
                continue
            if _n_numeric(r) < 2:
                break
            data.append(([_num(c) for c in r] + [np.nan] * len(cells))[:len(cells)])
        if len(data) < 3:
            continue
        M = np.array(data)
        meta = {}
        for r in rows[start:h]:
            m = re.match(r"([^:]+):\s*(.*)$", next((c for c in _cells(r) if c), ""))
            if m and m.group(2):
                meta[m.group(1).strip()] = m.group(2).strip()
        start = h + 1 + len(data)
        out.append(Measurement(path, 1, 1, "CV", [], meta, [], {c: M[:, i] for i, c in enumerate(cells) if c}))
    for i, m in enumerate(out, 1):
        m.index, m.count = i, len(out)
    return out


def _load_endurance(path, rows) -> list:
    """Tables that start with "Cycles [n]". One Measurement per kind of measurement in the run (1-DHM, 2-PM ...)."""
    out, start = [], 0
    for h, row in enumerate(rows):
        cells = _cells(row)
        if not (cells and re.match(r"cycles?\s*[\[(]", cells[0], re.I) and len([c for c in cells if c]) >= 3):
            continue
        data = []
        for r in rows[h + 1:]:
            if not any(_cells(r)):
                if data:
                    break
                continue
            if _n_numeric(r) < 3:
                break
            data.append([_num(c) for c in r] + [np.nan] * (len(cells) - len(r)))
        if not data:
            continue
        M = np.array([d[:len(cells)] for d in data])
        M = M[np.isfinite(M[:, 0])]
        M = M[np.argsort(M[:, 0], kind="stable")]
        meta = {}
        for r in rows[start:h]:
            m = re.match(r"([^:]+):\s*(.*)$", next((c for c in _cells(r) if c), ""))
            if m and m.group(2):
                meta[m.group(1).strip()] = m.group(2).strip()
        start = h + 1 + len(data)
        groups = {}
        for i, c in enumerate(cells):
            m = re.match(r"(\d+-\w+)\s+(.*)$", c)
            if i and c and not c.lower().startswith("measurement status"):
                groups.setdefault(m.group(1) if m else "", {})[m.group(2) if m else c] = M[:, i]
        notes = []
        status = _num(meta.get("Measurement Status"))
        if np.isfinite(status) and status:
            notes.append(f"The tester reports measurement status {status:g} for this run.")
        bad = [f"{c:.6g}" for c, v in zip(M[:, 0], M[:, 1]) if v] if "status" in cells[1].lower() else []
        if bad:
            notes.append(f"The tester flagged the measurement at {', '.join(bad)} cycles.")
        for tag, columns in groups.items():
            out.append(Measurement(path, 1, 1, "FM", [], meta, list(notes), {"Cycles": M[:, 0], **columns},
                                   tag if len(groups) > 1 else ""))
    if len({m.tag for m in out}) < len(out):          # several runs in one file
        for i, m in enumerate(out, 1):
            m.tag = f"{m.tag or 'FM'}_{i}"
    return out


# --------------------------------------------------------------------------
# Calculations
# --------------------------------------------------------------------------
def _first_valid(v):
    ok = np.flatnonzero(np.isfinite(v))
    return v[ok[0]] if ok.size else 0.0


def _interp_zero(x, y):
    """Linear y at x = 0 through two points."""
    return y[0] - x[0] * (y[1] - y[0]) / (x[1] - x[0]) if x[1] != x[0] else np.nan


def _matlab_at_zero(x, y):
    """Exact port of interpAtZero / interpXatYzero from the MATLAB script."""
    if x.size == 0:
        return np.nan
    hit = np.flatnonzero(x == 0)
    if hit.size:
        return y[hit[0]]
    i = np.flatnonzero(x[:-1] * x[1:] < 0)
    if i.size:
        return _interp_zero(x[i[0]:i[0] + 2], y[i[0]:i[0] + 2])
    k = np.argsort(np.abs(x), kind="stable")[:2]
    return _interp_zero(x[k], y[k]) if k.size == 2 else np.nan


def _remanent(E, P, s, name, notes):
    """P where the field first returns to zero *after* the peak of the pulse."""
    k = int(np.argmax(s * E))
    e, p = s * E[k:], P[k:]
    peak = e[0]
    tol = 0.002 * peak
    near = np.flatnonzero(e <= tol)
    if not near.size:
        j = int(np.argmin(e))
        if e[j] > 0.02 * peak:
            notes.append(f"{name}: the field does not return to zero in this pulse, so Pr cannot be read.")
            return np.nan
        return p[j]
    j = int(near[0])
    if j > 0 and e[j] <= 0 < e[j - 1]:
        return _interp_zero(e[j - 1:j + 1], p[j - 1:j + 1])
    if j + 1 < e.size and e[j] > 0 >= e[j + 1]:
        return _interp_zero(e[j:j + 2], p[j:j + 2])
    return p[j]


def _coercive(E, P, s, name, notes):
    """E where P crosses zero in the switching direction on the rising edge."""
    k = int(np.argmax(s * E))
    p = s * P[:k + 1]
    i = np.flatnonzero((p[:-1] < 0) & (p[1:] >= 0))
    if not i.size:
        notes.append(f"{name}: P does not cross zero on the rising edge. "
                     "The loop may be shifted vertically; try “Centre loop vertically”.")
        return np.nan
    i = i[0]
    return _interp_zero(p[i:i + 2], E[i:i + 2])


def _current_peak(E, J, s, name, notes):
    k = int(np.argmax(s * E))
    j = s * J[:k + 1]
    if j.size >= 5:   # light smoothing so one noisy sample is not called the peak
        j = np.convolve(np.pad(j, 2, mode="edge"), np.ones(5) / 5, mode="valid")
    i = int(np.argmax(j))
    if s * E[i] > 0.98 * s * E[k]:
        notes.append(f"{name}: the largest current is at the maximum field, so it is leakage or incomplete switching. "
                     "No switching peak is reported.")
        return np.nan, np.nan
    return E[i], J[i]


def _clean(*arrays):
    ok = np.all([np.isfinite(a) for a in arrays], axis=0)
    return [a[ok] for a in arrays]


def tester_area_um2(table: Measurement):
    """Area the tester divided by: from the header, else worked out from I(t) and P(t)."""
    if table.charge:
        return None, ""
    if table.file_area_um2:
        return table.file_area_um2, "stored in the file"
    if not table.sets:
        return None, ""
    q, p = [], []
    for s in table.sets[:4]:
        t, I, P = _clean(s.t, s.I, s.P)
        if t.size < 10:
            return None, ""
        Q = np.concatenate([[0], np.cumsum(np.diff(t) * (I[1:] + I[:-1]) / 2)]) * 1e6  # uC
        q.append(Q)
        p.append(P - P[0])
    q, p = np.concatenate(q), np.concatenate(p)
    if not np.any(p) or not np.any(q):
        return None, ""
    a = float(q @ p / (p @ p))                 # cm^2
    fit = 1 - np.sum((q - a * p) ** 2) / np.sum(q ** 2)
    if a <= 0 or fit < 0.98:
        return None, ""
    return a * 1e8, "worked out from the current and polarization columns"


def process(table: Measurement, area_um2: float, thickness_nm: float,
            options: Options | None = None) -> Result:
    opt = options or Options()
    if not (np.isfinite(area_um2) and area_um2 > 0):
        raise DataError("Enter an electrode area greater than 0 µm².")
    if not table.needs_thickness and thickness_nm is None:
        thickness_nm = np.nan
    elif not (np.isfinite(thickness_nm) and thickness_nm > 0):
        raise DataError("Enter a film thickness greater than 0 nm.")

    if table.kind == "CV":
        return _process_cv(table, area_um2, thickness_nm)
    if table.kind == "FM":
        return _process_endurance(table, area_um2, thickness_nm, opt)
    return (_process_dhm if table.kind == "DHM" else _process_pund)(table, area_um2, thickness_nm, opt)


def _area_factor(table, area_um2, thickness_nm, opt, notes):
    """The tester already divided by its own area to get P. Returns the correction, or 1.
    Keithley files hold charge: there the factor is 1/area."""
    if table.charge:
        return 1 / (area_um2 * 1e-8)
    factor = 1.0
    a_test, how = tester_area_um2(table)
    if a_test and abs(a_test / area_um2 - 1) > 0.03:
        if opt.rescale_area:
            factor = a_test / area_um2
            notes.append(f"Polarization rescaled by {factor:.4g} "
                         f"(tester area {a_test:.6g} µm² {how}, your area {area_um2:.6g} µm²).")
        else:
            notes.append(f"Area mismatch: the tester calculated P with {a_test:.6g} µm² ({how}), but you entered "
                         f"{area_um2:.6g} µm². J uses your area and P still uses the tester's. "
                         "If your value is the right one, tick “Correct P for my electrode area”.")
    t_file = table.file_thickness_nm
    if t_file and np.isfinite(t_file) and abs(t_file / thickness_nm - 1) > 0.03:
        notes.append(f"The file header says {t_file:.6g} nm; you entered {thickness_nm:.6g} nm. Your value is used.")
    return factor


def _process_cv(table, area_um2, thickness_nm):
    notes = list(table.notes)

    def column(pattern):
        for name, values in table.columns.items():
            if re.match(pattern, name, re.I):
                unit = re.search(r"[\[(]([^\])]*)[\])]\s*$", name)
                return values, (unit.group(1) if unit else "").replace("µ", "u").replace("μ", "u")
        return None, ""
    V, unit = column(r"(dc )?(bias|voltage|v)\b")
    V = V * {"mV": 1e-3, "kV": 1e3}.get(unit, 1.0)
    C, unit = column(r"c(p|s)?\s*[\[(]")
    C = C * {"pF": 1.0, "nF": 1e3, "uF": 1e6, "fF": 1e-3}.get(unit, 1e12)            # pF
    tan, _ = column(r"(tan|loss|d\s*\[)")
    d33, unit = column(r"d33")
    ok = np.isfinite(V) & np.isfinite(C)
    if ok.sum() < 3:
        raise DataError("No valid data points in the C-V table.")
    area = area_um2 * 1e-8
    V, C = V[ok], C[ok]
    E = V / thickness_nm * 10
    series = {"C": C, "Cd": C * 1e-6 / area, "eps": C * 1e-12 * thickness_nm * 1e-7 / (8.8541878e-14 * area)}
    if tan is not None:
        series["tan"] = tan[ok]
    if d33 is not None:
        series["d33"] = d33[ok] * {"nm/V": 1e3, "m/V": 1e12}.get(unit, 1.0)

    def at_zero(y):
        """Mean of all passes through 0 V."""
        hits = [_interp_zero(V[i:i + 2], y[i:i + 2]) for i in np.flatnonzero(V[:-1] * V[1:] < 0)]
        hits += list(y[V == 0])
        return float(np.mean(hits)) if hits else np.nan
    p = dict.fromkeys((k for k, *_ in CV_PARAMETERS), np.nan)
    p.update(C0_pF=at_zero(C), eps0=at_zero(series["eps"]))
    # the peak of each polarity is read while |V| rises, where the film switches
    for s, name in ((1, "pos"), (-1, "neg")):
        top = int(np.argmax(s * V))
        if s * V[top] <= 0:
            continue
        before = np.flatnonzero(s * V[:top + 1] <= 0)
        a = before[-1] + 1 if before.size else 0
        k = a + int(np.argmax(C[a:top + 1]))
        p[f"Cpeak_{name}_pF"], p[f"eps_peak_{name}"], p[f"Epeak_{name}_MV_cm"] = C[k], series["eps"][k], E[k]
    if "tan" in series:
        t = series["tan"]
        p.update(tan0=at_zero(t), tan_max=np.nanmax(t))
        lossy = np.abs(E[t > 1])
        if lossy.size:
            p["E_tan1_MV_cm"] = lossy.min()
            notes.append(f"tan δ is above 1 from |E| = {lossy.min():.3g} MV/cm ({lossy.min() * thickness_nm / 10:.3g} V) on: "
                         "leakage dominates there, so C and εr are not reliable.")
    ac, top = table._meta_number("ssamplitude ["), np.abs(V).max()
    if ac and ac[1] > 0.1 * top:
        notes.append(f"The header gives an AC amplitude of {ac[1]:.4g} V, {100 * ac[1] / top:.0f} % of the largest bias. "
                     "This is not a small signal: C is averaged over that voltage swing.")
    a_file, t_file = table.file_area_um2, table.file_thickness_nm
    for what, mine, theirs, u in (("area", area_um2, a_file, "µm²"), ("thickness", thickness_nm, t_file, "nm")):
        if theirs and np.isfinite(theirs) and abs(theirs / mine - 1) > 0.03:
            notes.append(f"The file header says {theirs:.6g} {u} for the {what}; you entered {mine:.6g} {u}. "
                         "Your value is used.")
    return CVResult(V, E, series, area_um2, thickness_nm, {k: float(v) for k, v in p.items()}, notes)


def _process_charges(table, area_um2, thickness_nm):
    """Keithley endurance: P, U, N, D in coulomb for every cycle number."""
    k = 1e6 / (area_um2 * 1e-8)           # C -> µC/cm²
    P, U, N, D, Q = (table.columns[f"{x} [C]"] * k for x in ("P", "U", "N", "D", "Qsw"))
    series = {"Pr+": (P - U) / 2, "Pr-": (N - D) / 2, "2Pr": Q, "Psw": (P - N) / 2, "Pnsw": (U - D) / 2, "dPsw": Q}
    return Endurance(table.columns["Cycles"], series, area_um2, thickness_nm, list(table.notes))


def _process_endurance(table, area_um2, thickness_nm, opt):
    if table.charge:
        return _process_charges(table, area_um2, thickness_nm)
    notes = list(table.notes)
    factor = _area_factor(table, area_um2, thickness_nm, opt, notes)
    field_, area = 10 / thickness_nm, area_um2 * 1e-8         # V -> MV/cm, cm²
    # name in the file (without unit): name here, factor
    known = {"Pr+": ("Pr+", factor), "Pr-": ("Pr-", factor), "Prrel+": ("Prrel+", factor), "Prrel-": ("Prrel-", factor),
             "Psw": ("Psw", factor), "Pnsw": ("Pnsw", factor), "dPsw": ("dPsw", factor),
             "Vc+": ("Ec+", field_), "Vc-": ("Ec-", field_), "VcShift": ("Eshift", field_),
             "Pvmax+": ("Pmax+", factor), "Pvmax-": ("Pmax-", factor), "Pmax": ("Pmax+", factor), "Pmax-": ("Pmax-", factor),
             "Ipk+": ("Jpk+", 1 / area), "Ipk-": ("Jpk-", 1 / area), "Wloss": ("Wloss", factor),
             "Cls": ("eps", thickness_nm * 1e-7 / (8.8541878e-14 * area)), "Rav": ("R", 1.0)}     # C d / (eps0 A)
    series = {}
    for name, values in table.columns.items():
        hit = known.get(re.sub(r"\s*[\[(].*", "", name).strip())
        if hit and hit[0] not in series:
            series[hit[0]] = values * hit[1]
    if "Pr+" in series and "Pr-" in series:
        series["2Pr"] = series["Pr+"] - series["Pr-"]
    if "dPsw" not in series and "Psw" in series and "Pnsw" in series:
        series["dPsw"] = series["Psw"] - series["Pnsw"]
    if not series:
        raise DataError("The endurance table has no column this program knows (Pr, Vc, Psw …).")
    return Endurance(table.columns["Cycles"], series, area_um2, thickness_nm, notes)


def _process_dhm(table, area_um2, thickness_nm, opt):
    notes = list(table.notes)
    if opt.dhm_loop > len(table.sets):
        raise DataError(f"This file has no DHM loop {opt.dhm_loop}.")
    d = table.sets[opt.dhm_loop - 1]
    V, I, P = _clean(d.V, d.I, d.P)
    if V.size < 5:
        raise DataError("No valid data points in this loop.")
    E = V / (thickness_nm * 1e-7) / 1e6
    J = I / (area_um2 * 1e-8)
    P = P * _area_factor(table, area_um2, thickness_nm, opt, notes)
    if table.charge:
        # the charge is counted from the first point, so its zero has no meaning: put it halfway between the extremes
        net = P[-1] - P[0]
        P = P - (P.max() + P.min()) / 2
        if abs(net) > 0.1 * np.ptp(P):
            notes.append(f"The loop does not close: {net:+.4g} µC/cm² is left at its end. This is leakage, or the film was not "
                         "poled before the loop. Pr and Ec are then only approximate.")

    if np.isfinite(q := _num(table.meta.get("Charge C-B [C]"))):
        notes.append(f"2Pr from loops C − B: {q * 1e6 / (area_um2 * 1e-8):.4g} µC/cm². Only the negative half of C switches, not that of "
                     "B, so leakage that is equal in both cancels. For a leaky film this is closer to the switched charge than Pr+ − Pr−.")

    # The loop visits one field peak first (k1, sign s1) and then the other (k2)
    k1, k2 = sorted((int(np.argmax(E)), int(np.argmin(E))))
    s1 = 1 if E[k1] > 0 else -1
    if not (E.max() > 0 > E.min()):
        raise DataError("The voltage does not reach both polarities, so this is not a full loop.")
    name = {1: "Positive side", -1: "Negative side"}

    def remanents(p, log):
        a = _remanent(E[:k2 + 1], p[:k2 + 1], s1, name[s1], log)
        b = _remanent(E[k1:], p[k1:], -s1, name[-s1], log)
        return (a, b) if s1 > 0 else (b, a)
    if opt.centre_loop:
        shift = float(np.mean(remanents(P, [])))
        if np.isfinite(shift):
            P = P - shift
            notes.append(f"Loop centred: {shift:+.4g} µC/cm² vertical offset removed.")
    pr_p, pr_n = remanents(P, notes)
    ec, pk = {}, {}
    for s, a, b in ((s1, 0, k1 + 1), (-s1, k1, k2 + 1)):
        ec[s] = _coercive(E[a:b], P[a:b], s, name[s], notes)
        pk[s] = _current_peak(E[a:b], J[a:b], s, name[s], notes)
    params = dict(zip((k for k, *_ in PARAMETERS), map(float, (
        pr_p, pr_n, pr_p - pr_n, ec[1], ec[-1], pk[1][0], pk[-1][0], pk[1][1], pk[-1][1], P.max(), P.min()))))
    none = np.array([])
    return Result(E, P, J, none, none, none, area_um2, thickness_nm, params, notes, V, I)


def _process_pund(table, area_um2, thickness_nm, opt):
    notes = list(table.notes)
    s = table.sets[:4]
    P, U, N, D = s if opt.pulse_order == "PUND" else (s[2], s[3], s[0], s[1])

    def peak(x):
        x = x[np.isfinite(x)]
        return x[np.argmax(np.abs(x))] if x.size else 0.0
    if not (peak(P.V) > 0 and peak(U.V) > 0 and peak(N.V) < 0 and peak(D.V) < 0):
        raise DataError("The pulse voltages are not in the order + + − − expected for "
                        f"{opt.pulse_order}. Check “PUND pulse order” and the Transient tab.")

    # Same steps as the MATLAB script
    P_pos = P.P - (U.P - _first_valid(U.P))
    P_neg = N.P - (D.P - _first_valid(D.P))
    area_cm2 = area_um2 * 1e-8
    J_pos = (P.I - U.I) / area_cm2
    J_neg = (N.I - D.I) / area_cm2
    E_pos = P.V / (thickness_nm * 1e-7) / 1e6
    E_neg = N.V / (thickness_nm * 1e-7) / 1e6

    E_pos, P_pos, J_pos = _clean(E_pos, P_pos, J_pos)
    E_neg, P_neg, J_neg = _clean(E_neg, P_neg, J_neg)
    if E_pos.size < 3 or E_neg.size < 3:
        raise DataError("No valid data points in one of the pulses.")

    factor = _area_factor(table, area_um2, thickness_nm, opt, notes)
    P_pos, P_neg = P_pos * factor, P_neg * factor
    if table.charge:                      # each branch runs from −Pr to +Pr, so 2Pr is the mean of P − U and N − D
        P_pos, P_neg = (x - (x[0] + x[-1]) / 2 for x in (P_pos, P_neg))
        qsw = _num(table.meta.get("Qsw [C]")) * 1e6 * factor
        if np.isfinite(qsw):
            notes.append(f"Qsw calculated by the Keithley: {qsw:.4g} µC/cm² with your area (compare with 2Pr).")

    if opt.centre_loop:
        shift = np.mean([P_pos[0], P_pos[-1], P_neg[0], P_neg[-1]])
        P_pos, P_neg = P_pos - shift, P_neg - shift
        notes.append(f"Loop centred: {shift:+.4g} µC/cm² vertical offset removed.")

    if opt.matlab_parameters:
        pr_p, pr_n = _matlab_at_zero(E_pos, P_pos), _matlab_at_zero(E_neg, P_neg)
        ec_p, ec_n = _matlab_at_zero(P_pos, E_pos), _matlab_at_zero(P_neg, E_neg)
        notes.append("Pr and Ec use the first zero crossing (old MATLAB method).")
    else:
        pr_p = _remanent(E_pos, P_pos, +1, "Positive branch", notes)
        pr_n = _remanent(E_neg, P_neg, -1, "Negative branch", notes)
        ec_p = _coercive(E_pos, P_pos, +1, "Positive branch", notes)
        ec_n = _coercive(E_neg, P_neg, -1, "Negative branch", notes)
    ej_p, j_p = _current_peak(E_pos, J_pos, +1, "Positive branch", notes)
    ej_n, j_n = _current_peak(E_neg, J_neg, -1, "Negative branch", notes)

    params = dict(zip((k for k, *_ in PARAMETERS), map(float, (
        pr_p, pr_n, pr_p - pr_n, ec_p, ec_n, ej_p, ej_n, j_p, j_n, P_pos.max(), P_neg.min()))))
    return Result(E_pos, P_pos, J_pos, E_neg, P_neg, J_neg, area_um2, thickness_nm, params, notes)


# --------------------------------------------------------------------------
# PUND against time
# --------------------------------------------------------------------------
def pulse_vs_time(pulse: PulseSet, field: str, width_s=None):
    """One pulse starting at t = 0. width_s stretches it to a given length (None = time in the file)."""
    t, y = _clean(pulse.t, getattr(pulse, field))
    if not t.size:
        return t, y
    t, first = np.unique(t - t[0], return_index=True)
    y = y[first]
    if width_s and t[-1] > 0:
        t = t / t[-1] * width_s
    return t, y


def pulse_train(table: Measurement, field: str, n: int, width_s=None, delay_s=None):
    """Pulses one after the other with an empty gap between them.

    The real waits between pulses are often a million times longer than the pulses,
    so the gap is drawn with length delay_s (None = half a pulse; Keithley files: the real wait).
    Returns t, y (NaN inside the gaps) and [(start, end), ...] of every pulse.
    """
    ts, ys, regions, cursor = [], [], [], 0.0
    for p in table.sets[:n]:
        t, y = pulse_vs_time(p, field, width_s)
        if t.size < 2:
            continue
        if regions:
            gap = delay_s if delay_s is not None else max(0.0, p.t[0] - last) if table.charge else t[-1] / 2
            ts.append(np.linspace(cursor, cursor + gap, 5))
            ys.append(np.full(5, np.nan))
            cursor += gap
        ts.append(cursor + t)
        ys.append(y)
        regions.append((cursor, cursor + t[-1]))
        cursor += t[-1]
        last = p.t[-1]
    if not regions:
        raise DataError("No valid pulses to plot.")
    return np.concatenate(ts), np.concatenate(ys), regions


# --------------------------------------------------------------------------
# Saving numbers
# --------------------------------------------------------------------------
def save_loop_csv(result: Result, path):
    """Field, polarization and current density of one loop."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Index", "ElectricField_MV_cm", "Polarization_uC_cm2", "CurrentDensity_A_cm2"])
        for i, row in enumerate(zip(result.E, result.P, result.J), 1):
            w.writerow([i, *(f"{v:.10g}" for v in row)])


def save_workbook(table: Measurement, r: Result, path, width_s=None, delay_s=None, order="PUND", loop=1):
    """One Excel file per measurement: data, pulse trains and file header."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    wb.remove(wb.active)

    def sheet(name, columns, text=False):
        ws = wb.create_sheet(name)
        ws.append(list(columns))
        n = max(len(c) for c in columns.values())
        cols = [list(c) + [None] * (n - len(c)) for c in columns.values()]
        for row in zip(*cols):
            ws.append([v if text else (None if v is None or not np.isfinite(v) else float(v)) for v in row])
        for i, h in enumerate(columns, 1):
            ws.cell(1, i).font = Font(bold=True)
            ws.column_dimensions[get_column_letter(i)].width = max(14, len(h) + 3)
        ws.freeze_panes = "A2"

    if table.kind == "DHM":
        sheet("Measurement Data", {"Voltage_V": r.V, "Electric_Field_MV_per_cm": r.E, f"Current_I{loop}_A": r.I,
                                   "Current_Density_A_per_cm2": r.J, f"Polarization_P{loop}_uC_per_cm2": r.P})
    else:
        sheet("Loop", {"ElectricField_MV_cm": r.E, "Polarization_uC_cm2": r.P, "CurrentDensity_A_cm2": r.J})
        t, v, _ = pulse_train(table, "V", 5, width_s, delay_s)
        sheet("Voltage_Train", {"Time_s": t, "Time_us": t * 1e6, "Voltage_V": v})
        t, i, _ = pulse_train(table, "I", 4, width_s, delay_s)
        sheet("Current_Train", {"Time_s": t, "Time_us": t * 1e6, "Current_A": i, "Current_mA": i * 1e3})
        for (a, b), name in ((("P", "U"), "P_vs_U_Compare"), (("N", "D"), "N_vs_D_Compare")):
            cols = {}
            for x in (a, b):
                t, i = pulse_vs_time(table.sets[order.index(x)], "I", width_s)
                cols |= {f"Time_{x}_s": t, f"Time_{x}_us": t * 1e6, f"Current_{x}_A": i, f"Current_{x}_mA": i * 1e3}
            sheet(name, cols)
    info = dict(table.meta) | {"User_Input_Thickness_nm": r.thickness_nm, "User_Input_Area_um2": r.area_um2}
    info |= {k: ("" if v != v else v) for k, v in r.params.items()}
    info |= {f"Note {i}": n for i, n in enumerate(r.notes, 1)}

    def cell(v):
        n = _num(v)
        return n if np.isfinite(n) else ("'" + v if str(v)[:1] == "=" else str(v))
    sheet("Header Info", {"Parameter": list(info), "Value": [cell(v) for v in info.values()]}, text=True)
    wb.save(path)


def save_cv_csv(rows, path):
    """rows: iterable of (table, area_um2, thickness_nm, CVResult)."""
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["File", "Conditions", "Area_um2", "Thickness_nm", *(k for k, *_ in CV_PARAMETERS), "Notes"])
        for table, area, thick, r in rows:
            w.writerow([table.path.name, table.conditions, area, thick,
                        *("" if v != v else f"{v:.6g}" for v in r.params.values()), " | ".join(r.notes)])


def save_summary_csv(rows, path):
    """rows: iterable of (table, area_um2, thickness_nm, Result or None, error text)."""
    extremes = (("Efield_min_MV_cm", "E", "min"), ("Efield_max_MV_cm", "E", "max"), ("P_min_uC_cm2", "P", "min"),
                ("P_max_uC_cm2", "P", "max"), ("J_min_A_cm2", "J", "min"), ("J_max_A_cm2", "J", "max"))
    tester = ("Pr_pos_uC_cm2", "Pr_neg_uC_cm2", "Vc_pos_V", "Vc_neg_V")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["File", "Table", "Type", "Conditions", "Area_um2", "Thickness_nm", *(k for k, *_ in PARAMETERS),
                    *(e[0] for e in extremes), *(f"Tester_{k}" for k in tester), "NumPoints", "Status", "Notes"])
        for table, area, thick, res, err in rows:
            vals = [("" if res.params[k] != res.params[k] else f"{res.params[k]:.6g}") if res else ""
                    for k, *_ in PARAMETERS]
            vals += [f"{getattr(getattr(res, a), fn)():.6g}" if res else "" for _, a, fn in extremes]
            vals += [table.tester_values.get(k, "") for k in tester]
            w.writerow([table.path.name, table.index, table.kind, table.conditions, area, thick, *vals,
                        res.E.size if res else "", "OK" if res else "FAILED",
                        " | ".join(res.notes) if res else err])
