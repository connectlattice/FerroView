# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""Ferroelectric tunnel junctions (FTJ): R-V loops, and the resistance of both states against the cycles (endurance). After every
write pulse the resistance is read at a small voltage.

The files of the LabVIEW program for our Keithley 2636 are text without column names. A remark at the end of the first line can say
in Chinese what the columns hold: "RV测试数据，时间(s)，输出电压(V)；时间(s)，输出电压(V),测试电流(A)" stands for time and voltage of the whole
waveform, then time, write voltage and current of every read, filled up with zeros. The read voltage and the lengths of the pulses are
then taken from the waveform.
What a column holds is found from the names above the numbers, from this remark, or from the numbers themselves, in this order.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

import fe_iv as iv
import fe_split as ks
from fe_core import DataError, Measurement, _num, _split
from fe_iv import _near, choices, pick, split                           # noqa: F401  the loops are found and chosen as in DC IV

# key, menu, axis title, unit, log scale
VIEWS = (("R", "R–V", "R", "Ω", False), ("logR", "R–V, log scale", "R", "Ω", True),
         ("RA", "RA–V", "RA", "Ω·cm²", False), ("logRA", "RA–V, log scale", "RA", "Ω·cm²", True),
         ("I", "Read current", "|I|", "A", False))
# the same for the endurance
CYCLES = (("logN", "R against cycles, log scale", "R", "Ω", True), ("N", "R against cycles", "R", "Ω", False),
          ("ratio", "HRS / LRS against cycles", "HRS / LRS", "", None), ("step", "R from state to state", "R", "Ω", True))
# key, name in the table, unit. HRS and LRS: high and low resistance state
VALUES = (("V_max", "V max", "V"), ("V_min", "V min", "V"), ("R_pos", "R after +V", "Ω"), ("R_neg", "R after −V", "Ω"),
          ("ratio", "HRS / LRS", ""), ("TER", "TER", "%"), ("V_pos", "V switch +", "V"), ("V_neg", "V switch −", "V"))
# What a column can hold: write voltage, read voltage, read current, resistance, cycles, high and low state, state after a positive and
# after a negative pulse, time. Names in small letters without spaces, English and Chinese
_ROLES = (("N", r"n|cycles?|cycle(?:number|no|count)|(?:number|no)of(?:cycles|pulses)|n_?cycles?|(?:循环|疲劳|脉冲|周期|翻转|擦写)?(?:次数|圈数|周期数)|循环数?|脉冲数"),
          ("high", r"(?:r_?)?(?:hrs|off|high)|highresistance(?:state)?|高阻(?:态|值)?(?:电阻|阻值)?|关态电阻"),
          ("low", r"(?:r_?)?(?:lrs|on|low)|lowresistance(?:state)?|低阻(?:态|值)?(?:电阻|阻值)?|开态电阻"),
          ("pos", r"r(?:esistance)?_?(?:after)?pos(?:itive)?\d*v?(?:pulses?)?|正(?:向|脉冲|写入?|电压)*后?的?(?:电阻|阻值)"),
          ("neg", r"r(?:esistance)?_?(?:after)?neg(?:ative)?\d*v?(?:pulses?)?|负(?:向|脉冲|写入?|电压)*后?的?(?:电阻|阻值)"),
          ("read", r"v_?r(?:ead)?|readvoltage|voltageread|读取?电压"),
          ("V", r"v_?w(?:rite)?|(?:write|program(?:ming)?|pulse)(?:voltage|amplitude|v)|v(?:pulse|prog(?:ram)?)|voltage(?:write|pulse)|(?:写入?|输出|脉冲|编程|施加)电压"),
          ("I", r"i|current|i_?r(?:ead)?|readcurrent|currentread|(?:测试|读取?|测量|输出)?电流"),
          ("R", r"r\d?|resistance\d?|r(?:read|meas)|(?:read|junction)resistance|(?:测试|读取?|测量|隧穿|结)?(?:电阻|阻值)\d?"),
          ("t", r"time|t|(?:测试|读取?)?时间"))
_STATES = {"high": "HRS", "low": "LRS", "pos": "after +V", "neg": "after −V"}
_OHM = {"": 1.0, "k": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "m": 1e-3}
_WAVEFORM = ("t", "V", "t", "V", "I")                                   # the five columns of the LabVIEW program


@dataclass
class Reads:
    """Every read of a file, in the order of the measurement"""
    V: np.ndarray                 # write voltage, V
    R: np.ndarray                 # Ω. nan where the current is 0 or has the wrong sign
    I: np.ndarray                 # A. nan if the file holds only the resistance
    lengths: np.ndarray | None = None      # of the write pulses, s


@dataclass
class Loop:
    number: int
    V: np.ndarray
    R: np.ndarray
    I: np.ndarray
    values: dict                  # see VALUES. nan = not found

    @property
    def complete(self):
        """Has it been written with both signs, so that both states are known?"""
        return bool(np.isfinite(self.values["TER"]))


@dataclass
class RV:
    """R-V loops of one file"""
    loops: list
    area_cm2: float | None        # for RA = R times area
    notes: list


@dataclass
class Cycling:
    """Resistance of both states against the cycles. names: which state is the first one and which the second, for example ("HRS", "LRS")"""
    cycles: np.ndarray
    R: tuple                      # (first state, second state), Ω. nan = not measured
    names: tuple
    notes: list = field(default_factory=list)

    @property
    def ratio(self):
        return np.fmax(*self.R) / np.fmin(*self.R) if all(np.isfinite(r).any() for r in self.R) else np.full(len(self.cycles), np.nan)

    @property
    def both(self):
        return bool(np.isfinite(self.ratio).any())

    @property
    def states(self):
        """[(name, R), ...] of the states that were measured"""
        return [(("" if name in ("HRS", "LRS") else "R ") * bool(name) + name or "R", r) for name, r in zip(self.names, self.R) if np.isfinite(r).any()]


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------
def _decode(raw):
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "ignore")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("gb18030", "replace")                         # Chinese Windows


def _pulses(tw, vw, ends):
    """What the waveform says about every read: read voltage, write voltage, length of the write pulse, pause, length of the read, and
    how far the end of the read is from the next corner of the waveform. ends: when the reads end.
    The program takes the times one by one: a write can begin up to 1 ms before the read before it ends"""
    out, a = [], 0
    for end in ends:
        b, parts = a, []                                                # parts: [voltage, from, to] where the voltage is not 0
        while b < len(tw) - 1 and tw[b] < end - 1e-6:
            b += 1
        for i in range(a, b + 1):
            if vw[i] and i > a and vw[i - 1] == vw[i]:
                parts[-1][2] = tw[i]
            elif vw[i]:
                parts.append([vw[i], tw[i], tw[i]])
        read, write = parts[-1] if parts else (np.nan,) * 3, parts[-2] if len(parts) > 1 else (np.nan,) * 3
        out.append((read[0], write[0], write[2] - write[1], read[1] - write[2], read[2] - read[1], abs(tw[b] - end)))
        a = b + 1
    return np.array(out).T


def _role(text):
    """(role, factor to V, A, Ω or s) of a column with this name, or None"""
    m = re.fullmatch(r"(.+?)\s*[(（\[]\s*([^()（）\[\]]*)\s*[)）\]]", text.strip())
    name, unit = (m[1], m[2].strip()) if m else (text, "")
    name = re.sub(r"\+(?=[\d.]*\s*v?$)", "pos", re.sub(r"[-−–](?=[\d.]*\s*v?$)", "neg", name.strip().lower()))
    name = re.sub(r"[^a-z0-9_\u4e00-\u9fff]", "", name)
    key = next((k for k, pattern in _ROLES if re.fullmatch(pattern, name)), None)
    if key in (None, "N"):
        return (key, 1.0) if key else None
    if key in ("R", *_STATES):
        hit = re.fullmatch(r"([kMGTm]?)\s*(?:Ω|\u2126|[Oo]hms?|OHMS?|欧姆?)?", unit)
        f = _OHM[hit[1]] if hit else None
    else:
        f = {"t": iv._SEC, "I": iv._AMP}.get(key, iv._VOLT).get(unit.lower())
    return (key, f) if f else None


def _useful(roles):
    """Are these the columns of an R-V loop or of an endurance test?"""
    have = [r[0] for r in roles if r]
    return bool("V" in have and ("R" in have or {"I", "read"} <= set(have)) or tuple(have) == _WAVEFORM
                or "N" in have and ({"high", "low"} <= set(have) or {"pos", "neg"} <= set(have) or "R" in have or "I" in have))


def _from_names(cells):
    """Roles from a row of names"""
    roles = [_role(c) if c else None for c in cells]
    have = [r[0] for r in roles if r]
    if not {"R", *_STATES} & set(have):                                 # N alone can be the third pulse of a PUND test
        roles = [None if c.strip().lower() == "n" else r for c, r in zip(cells, roles)]
    if "V" not in have and "R" in have and "I" not in have and "N" not in have:           # only a voltage and a resistance: no DC I-V
        volts = [i for i, c in enumerate(cells) if c and (x := iv._role(c)) and x[0] == "V"]
        if len(volts) == 1:
            roles[volts[0]] = "V", iv._role(cells[volts[0]])[1]
    return roles


def _from_remark(remark, n):
    """Roles from a remark such as "RV测试数据，时间(s)，输出电压(V) ...", when it names all n columns"""
    text = re.split(r"测试时间|testing ?time", remark, flags=re.I)[0]
    parts = [re.sub(r"^.*(?:数据|data)\s*[:：]?", "", p, flags=re.I) for p in re.split(r"[，,；;。、\t]|\s{2,}", text) if p.strip()]
    roles = [_role(p) if p.strip() else None for p in parts]
    while roles and roles[0] is None and len(roles) > n:                # the title
        roles.pop(0)
    return roles if len(roles) == n else None


def _from_numbers(M):
    """Roles from the numbers of an endurance table without any names: a column that counts, and resistances"""
    roles = []
    for x in M.T:
        x = x[np.isfinite(x)]
        role = None
        if len(x) >= 3 and "N" not in [r and r[0] for r in roles] and np.allclose(x, np.round(x), atol=1e-6) and x[0] >= 0 and np.all(np.diff(x) >= 0) and x[-1] > x[0] + 1:
            role = "N"
        elif len(x) and x.min() > 0 and np.median(x) >= 100:
            role = "R"
        elif len(x) and len(two := np.unique(np.round(x, 6))) == 2 and two[0] < 0 < two[1] and two[1] < 50 < two[1] - two[0] + 50:
            role = "V"
        elif len(x) and np.ptp(x) == 0 and 0 < abs(x[0]) <= 1:
            role = "read"
        elif len(x) and np.any(x) and np.abs(x).max() < 0.05:
            role = "I"
        roles.append((role, 1.0) if role else None)
    have = [r[0] for r in roles if r]
    return roles if "N" in have and ("R" in have or {"V", "I", "read"} <= set(have)) else None


def _look(rows):
    """(what every column holds, first row with numbers, remark) of a table, or None. Only the first 200 rows are needed"""
    names_above = False
    for k, r in enumerate(rows[:200]):
        cells = [str("" if c is None else c).strip().strip('"') for c in r]
        numeric = [bool(np.isfinite(_num(c))) for c in cells]
        if sum(numeric) >= 2:
            a = numeric.index(True)
            n = next((i for i in range(a, len(cells)) if not numeric[i]), len(cells)) - a
            remark = " ".join(c for c in cells[a + n:] if c)
            roles = _from_remark(remark, n) if remark else None
            if roles is None and n == 5 and not names_above and (not remark or re.search("rv", remark, re.I)):
                roles, remark = [(x, 1.0) for x in _WAVEFORM], remark or "?"             # "?": the numbers must agree, see _measure
            if (roles is None or not _useful(roles)) and not names_above:
                M = np.array([[_num(c) for c in x[a:a + n]] for x in rows[k:200] if len(x) >= a + n])
                roles = _from_numbers(M)
            return ([None] * a + roles, k, remark) if roles and _useful(roles) else None
        if any(re.search(r"[^\W\d_]", c) for c in cells):
            roles = _from_names(cells)
            if _useful(roles):
                return roles, k + 1, ""
            names_above = True
    return None


def _name_voltage(path):
    """The read voltage in a file name such as T1_10nA_10uA_3V_1ms_-0.1V_1ms: the smallest voltage"""
    volts = [float(a) * (1e-3 if m else 1) for a, m in re.findall(r"(?:^|_)(-?\d+(?:\.\d+)?)\s*(m?)V(?=_|$)", path.stem)]
    volts = sorted((v for v in volts if v), key=abs)
    return volts[0] if volts and abs(volts[0]) <= (1 if len(volts) > 1 else 0.5) else None


def _measure(path, rows, roles, start, remark):
    """The measurement in this table, or None"""
    width = len(roles)
    M = np.array([[_num(c) for c in r[:width]] + [np.nan] * (width - len(r)) for r in rows[start:]]).reshape(-1, width)
    meta = {}
    if m := re.search(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})[/ T]*(\d{1,2}:\d{2}(?::\d{2})?)", remark):
        meta["Timestamp"] = f"{m[1]}-{int(m[2]):02}-{int(m[3]):02} {m[4]}"
    keys = [r[0] if r else "" for r in roles]
    wave = None
    if [k for k in keys if k][:2] == ["t", "V"] and len(set(keys[keys.index("V") + 1:]) - {""}) > 1:                # time and voltage of the waveform come first
        i, j = keys.index("t"), keys.index("V")
        W = M[np.isfinite(M[:, [i, j]]).all(axis=1)]
        wave = W[:, i] * roles[i][1], W[:, j] * roles[j][1]
        keys[i] = keys[j] = ""
    used = [i for i, k in enumerate(keys) if k]
    M = M[np.isfinite(M[:, used]).all(axis=1) | (np.isfinite(M[:, used]).sum(axis=1) > 1 if len(used) > 2 and "N" in keys else False)]
    if wave is not None:                                                # filled up with zeros
        there = np.flatnonzero(np.any(M[:, used] != 0, axis=1))
        M = M[:there[-1] + 1 if there.size else 0]
    col = {}
    for i in used:
        col.setdefault(keys[i], []).append(M[:, i] * roles[i][1])
    if len(M) < 2:
        return None
    N, V, t = (col.get(k, [None])[0] for k in ("N", "V", "t"))
    lengths = None
    if "R" not in col and "I" in col:                                   # R = read voltage / current
        read = col.get("read", [None])[0]
        if read is None and wave is not None and t is not None:
            # without the remark, these can be five columns of something else. Here every read ends at a corner of the waveform, and
            # the voltage before it is the write voltage
            if remark == "?" and (len(wave[0]) < 2 * len(t) or np.any(np.diff(t) <= 0)):
                return None
            read, level, lengths, pause, length, off = _pulses(*wave, t)
            if remark == "?" and (np.mean(off < 1e-5) < .95 or np.mean(np.abs(np.nan_to_num(level) - V) < 1e-6 + 1e-3 * np.ptp(V)) < .95):
                return None
            if not np.isfinite(read).any():
                raise DataError("The read voltage was not found in this R–V file.")
            read = np.where(np.isfinite(read), read, np.nanmedian(read))
            for name, v in (("Write pulse", lengths), ("Pause before the read", pause), ("Length of a read", length)):
                if (v := v[np.isfinite(v) & (v > 0)]).size:
                    meta[name] = ks.show_width(float(f"{np.median(v):.2g}"))
        elif read is None and wave is not None and np.any(wave[1]):
            read = wave[1][wave[1] != 0]
            read = read[np.abs(read).argmin()]
        elif read is None:
            read = _name_voltage(path)
        if read is None:
            raise DataError("This file has no read voltage. Add it to the file name, for example _0.1V, or add a column Read voltage (V).")
        meta["Read voltage"] = f"{np.median(read):g} V"
        with np.errstate(all="ignore"):
            col["R"] = [read / x for x in col["I"]]
    if remark not in ("", "?"):
        meta["Remark"] = remark
    both = next((p for p in (("high", "low"), ("pos", "neg")) if set(p) <= col.keys()), None)
    if N is not None and (both or len(col.get("R", ())) == 2):
        if both:
            both = sorted(both, key=keys.index)
            R, names = [col[k][0] for k in both], tuple(_STATES[k] for k in both)
        else:
            R = col["R"]
            names = ("HRS", "LRS") if np.nanmedian(R[0]) >= np.nanmedian(R[1]) else ("LRS", "HRS")
        R = [np.where(np.isfinite(r) & (r > 0), r, np.nan) for r in R]
        ok = np.isfinite(N) & (np.isfinite(R[0]) | np.isfinite(R[1]))
        order = np.argsort(N[ok], kind="stable")
        return _endurance(path, Cycling(N[ok][order], tuple(r[ok][order] for r in R), names), meta) if ok.sum() > 1 else None
    R = col["R"][0]
    if V is not None and len(V) > 4 and np.ptp(V):
        return _measurement(path, Reads(V, R, col["I"][0] if "I" in col else np.full(len(V), np.nan), lengths), meta, N)
    return _endurance(path, r, meta) if N is not None and (r := _one_column(N, R)) is not None else None


def _one_column(N, R):
    """Cycles and resistance without the write voltage. When high and low follow each other from row to row, they are the two states"""
    R = np.where(np.isfinite(R) & (R > 0), R, np.nan)
    ok = np.isfinite(N) & np.isfinite(R)
    N, R = N[ok], R[ok]
    if len(N) < 3:
        return None
    y, half = np.log(R), len(R) // 2
    a, b = y[0:2 * half:2], y[1:2 * half:2]
    if half >= 3 and np.mean((a > b) == (np.median(a) > np.median(b))) > .9 and abs(np.median(a) - np.median(b)) > 2 * max(np.std(np.diff(a)), np.std(np.diff(b))):
        return _states(np.where(np.arange(len(R)) % 2, -1.0, 1.0), R, N, ("HRS", "LRS") if np.median(a) > np.median(b) else ("LRS", "HRS"))
    return Cycling(N, (R, np.full(len(R), np.nan)), ("", ""))


def _measurement(path, reads, meta, cycles=None):
    """R-V loops, or an endurance test when the write voltage only goes back and forth between two values. cycles: of every read"""
    reads.R = np.where(np.isfinite(reads.R) & (reads.R > 0), reads.R, np.nan)
    if np.isfinite(reads.R).sum() < 5:
        raise DataError("This R–V file has no reads from which a resistance can be calculated.")
    meta = meta | {"Reads": str(len(reads.V))}
    if (r := _states(reads.V, reads.R, cycles)) is not None:
        return _endurance(path, r, {"Write voltages": f"{reads.V[0]:g} V and {reads.V[reads.V * reads.V[0] < 0][0]:g} V"} | meta)
    return Measurement(path, 1, 1, "RV", [reads], meta)


def _endurance(path, r, meta):
    return Measurement(path, 1, 1, "RC", [r], meta | {"Points": str(len(r.cycles))})


def _states(V, R, N=None, names=None):
    """Both states against the cycles, if the write voltage has only two values, one positive and one negative. Otherwise None"""
    near, a = 1e-6 + 0.02 * np.abs(V).max(), V[0]
    first = np.abs(V - a) <= near
    if first.all() or a * V[~first][0] >= 0 or np.ptp(V[~first]) > 2 * near:
        return None
    pair = np.r_[0, np.cumsum(first[1:] != first[:-1])] // 2            # equal pulses in a row belong to one state, two states to one cycle
    if N is None:
        N = 1.0 + pair
    elif not np.intersect1d(N[first], N[~first]).size:                  # every pulse has a number of its own
        N = N[np.searchsorted(pair, pair)]
    n = np.unique(N)
    if len(n) < 3:
        return None

    def state(rows):
        out, k, r = np.full(len(n), np.nan), np.searchsorted(n, N[rows]), R[rows]
        order = np.argsort(k, kind="stable")
        cuts = np.flatnonzero(np.diff(k[order])) + 1
        for i, part in zip(k[order][np.r_[0, cuts]], np.split(r[order], cuts)):
            if np.isfinite(part).any():
                out[i] = np.nanmedian(part)
        return out
    return Cycling(n, (state(first), state(~first)), names or (("after +V", "after −V") if a > 0 else ("after −V", "after +V")))


def load(path):
    """The R-V loops or the endurance test in this file: a list of measurements, one for every sheet, or None"""
    path, found = Path(path), []
    with open(path, "rb") as f:
        top = f.read(20000)
    if top[:4] in (b"PK\x03\x04", b"\xd0\xcf\x11\xe0"):             # a real Excel file. LabVIEW gives text files the ending .xls too
        tables = iv._tables(path)
    else:
        cells = lambda text: [line.split("\t") if "\t" in line else _split(line) for line in text.splitlines() if line.strip()]
        if _look(cells(_decode(top))) is None:                          # a long file of something else is not read to its end
            return None
        tables = [("", cells(_decode(path.read_bytes())))]
    for k, (sheet, rows) in enumerate(tables):
        if (look := _look(rows)) and (m := _measure(path, rows, *look)):
            m.tag = sheet
            found.append(m)
        elif k:
            break
    for m in found:
        m.count = len(found)
        if len(found) == 1:
            m.tag = ""
    return found or None


# --------------------------------------------------------------------------
# Loops and their values
# --------------------------------------------------------------------------
def _switching(v, y, old, new):
    """Write voltage at which y = ln R goes from the state old to the state new on the way from one turning point to the next: the
    place of the step that fits best. There y passes the middle between both states"""
    cost = np.r_[0, np.cumsum((y - old) ** 2)] + np.r_[np.cumsum((y[::-1] - new) ** 2)[::-1], 0]
    k, there = int(cost.argmin()), np.abs(y - new) < np.abs(y - old)    # the reads before k are in the old state, the others in the new one
    if k < 2 or k > len(y) - 2 or np.mean(there[:k]) > 1 / 3 or np.mean(there[k:]) < 2 / 3:
        return np.nan
    return float(v[k - 1] + (v[k] - v[k - 1]) * ((old + new) / 2 - y[k - 1]) / (y[k] - y[k - 1]))


def _values(v, r, a, b, near):
    """(values, are both states clearly different?) of the loop from read a to read b - 1. v, r: all reads of the file, because the
    way to the first switching can begin in the loop before"""
    out, back = dict.fromkeys([k for k, *_ in VALUES], np.nan), {}
    top, low = a + int(v[a:b].argmax()), a + int(v[a:b].argmin())
    out["V_max"], out["V_min"] = float(v[top]), float(v[low])
    for key, k, sign in (("R_pos", top, 1), ("R_neg", low, -1)):
        end = next((i for i in range(k, b) if sign * v[i] < -near), b)
        if sign * v[k] > near and end - k > 2:                          # the reads on the way back from the highest pulse to 0 V
            back[key] = r[k:end]
            out[key] = float(np.median(r[k:end]))
    if len(back) < 2:
        return out, None
    high, low_ = max(out["R_pos"], out["R_neg"]), min(out["R_pos"], out["R_neg"])
    out["ratio"], out["TER"] = high / low_, 100 * (high - low_) / low_
    if high - low_ <= 2 * max(1.4826 * np.median(np.abs(x - np.median(x))) for x in back.values()):
        return out, False
    y = np.log(r)
    for key, k, sign, old, new in (("V_pos", top, 1, "R_neg", "R_pos"), ("V_neg", low, -1, "R_pos", "R_neg")):
        first = k
        for i in range(k - 1, -1, -1):                                  # back to the turning point before
            if sign * (v[i] - v[first]) > near:
                break
            if sign * (v[i] - v[first]) <= 0:
                first = i
        out[key] = _switching(v[first:k + 1], y[first:k + 1], np.log(out[old]), np.log(out[new]))
    return out, True


def _process_cycling(r) -> Cycling:
    def say(x):
        return f"{float(f'{x:.3g}'):g}".replace("e+0", "e").replace("e+", "e")
    n, q = r.cycles, r.ratio
    notes = [f"{len(n)} points, {say(n.min())} to {say(n.max())} cycles."]
    if r.both:
        ok = np.isfinite(q)
        start, end = q[ok][0], q[ok][-1]
        notes.append(f"HRS / LRS: {say(start)} at the start, {say(end)} at the end.")
        enough = np.flatnonzero(ok & (q >= start / 2))
        if enough[-1] < np.flatnonzero(ok)[-1]:
            notes.append(f"HRS / LRS is less than half of its first value after {say(n[enough[-1]])} cycles.")
    return Cycling(n, r.R, r.names, notes)


def process(table, area_um2=None):
    """RV for R-V loops, Cycling for the endurance"""
    if table.kind == "RC":
        return _process_cycling(table.sets[0])
    s = table.sets[0]
    good, near, loops, notes, clear = np.isfinite(s.R), _near(s.V), [], [], []
    before = np.r_[0, np.cumsum(good)]                                  # number of good reads before every read
    for a, b in split(s.V):
        if before[b] - before[a] < 3:
            continue
        values, sure = _values(s.V[good], s.R[good], before[a], before[b], near)
        clear.append(sure)
        loops.append(Loop(len(loops) + 1, s.V[a:b], s.R[a:b], s.I[a:b], values))
    if not loops:
        raise DataError("This R–V file has no reads from which a resistance can be calculated.")
    steps, read, width = np.abs(np.diff(s.V)), table.meta.get("Read voltage"), table.meta.get("Write pulse")
    lo, hi, step = (f"{v:g}" for v in (s.V.min(), s.V.max(), float(f"{np.median(steps[steps > 1e-9]):.3g}")))
    first = f"{len(s.V)} reads at {read}, loops: {len(loops)}." if read else f"{len(s.V)} reads, loops: {len(loops)}."
    pulses = f"Write pulses of {width}: {lo} V to {hi} V in steps of {step} V." if width else f"Write pulses: {lo} V to {hi} V in steps of {step} V."
    notes.append(f"{first} {pulses}".replace("-", "−"))
    known = [x for x, sure in zip(loops, clear) if sure]
    if False in clear:
        notes.append("The two states are not clearly different: the reads scatter about as much as the states differ.")
    elif known:
        notes.append("Positive pulses set the low resistance, negative pulses the high one." if known[-1].values["R_pos"] < known[-1].values["R_neg"] else
                     "Positive pulses set the high resistance, negative pulses the low one.")
    if s.lengths is not None and (w := s.lengths[np.isfinite(s.lengths) & (s.lengths > 0)]).size and w.max() > 1.5 * np.median(w):
        notes.append(f"The write pulses are not equally long in the file: {ks.show_width(float(f'{w.min():.2g}'))} to {ks.show_width(float(f'{w.max():.2g}'))}.")
    if bad := int(np.sum(~good)):
        notes.append(f"{bad} reads cannot be used: the current is 0 or has the wrong sign.")
    if not area_um2:
        notes.append("Enter the electrode area if you need RA, the resistance times the area.")
    return RV(loops, area_um2 * 1e-8 if area_um2 else None, notes)


# --------------------------------------------------------------------------
# For the plot, the lists and the exported files
# --------------------------------------------------------------------------
def views(results):
    """[(key, menu), ...] of the plots that these files have"""
    loops, cycling = [r for r in results if isinstance(r, RV)], [r for r in results if isinstance(r, Cycling)]
    has = {"R": bool(loops), "RA": any(r.area_cm2 for r in loops), "I": any(np.isfinite(x.I).any() for r in loops for x in r.loops),
           "N": bool(cycling), "ratio": any(r.both for r in cycling), "step": any(r.both and len(r.cycles) <= 1000 for r in cycling)}
    return [(k, menu) for k, menu, *_ in VIEWS + CYCLES if has[k.removeprefix("log")]]


def usual(results):
    """The plot that is shown first: the endurance on a log scale only when the states are far apart"""
    if any(isinstance(r, RV) for r in results):
        return "R"
    r = np.concatenate([x for c in results for x in c.R]) if results else np.array([np.nan])
    r = r[np.isfinite(r)]
    return "logN" if r.size and r.max() > 5 * r.min() else "N"


def is_cycling(view):
    return any(view == k for k, *_ in CYCLES)


def series(r: RV, loop: Loop, view):
    """The y values of one loop, or None"""
    key = view.removeprefix("log")
    if key == "RA":
        return loop.R * r.area_cm2 if r.area_cm2 else None
    return loop.R if key == "R" else np.abs(loop.I) if np.isfinite(loop.I).any() else None


def ohms(v):
    """(factor, prefix) with which these resistances are easy to read, for example (1e-6, "M")"""
    v = np.abs(np.asarray(v, float))
    top = v[np.isfinite(v)].max(initial=0)
    return next(((1 / f, p) for f, p in ((1e12, "T"), (1e9, "G"), (1e6, "M"), (1e3, "k")) if top >= f), (1.0, ""))


def prefixes(*columns):
    """(factor, prefix) for several columns of resistances: the same for all, unless they are far apart"""
    tops = [np.nanmax(np.abs(c)) if np.isfinite(c).any() else np.nan for c in map(lambda c: np.asarray(c, float), columns)]
    if np.isfinite(tops).any() and np.nanmax(tops) > 100 * np.nanmin(tops):
        return [ohms([t]) for t in tops]
    return [ohms(tops)] * len(columns)


def table(items):
    """Columns for the sheet "R-V". items: [(legend text, RV), ...]"""
    out = []
    for name, r in items:
        for x in r.loops:
            note = f"{name}, loop {x.number}" if len(r.loops) > 1 else name
            out += [("Write voltage", "V", note, x.V), ("R", "Ω", note, x.R)]
            out += [("RA", "Ω·cm²", note, x.R * r.area_cm2)] if r.area_cm2 else []
            out += [("Read current", "A", note, x.I)] if np.isfinite(x.I).any() else []
    return out


def cycling_table(items):
    """Columns for the sheet "R-Endurance". items: [(legend text, Cycling), ...]"""
    out = []
    for name, r in items:
        out += [("Cycles", "", name, r.cycles), *((state.replace("−", "-"), "Ω", name, y) for state, y in r.states)]
        out += [("HRS / LRS", "", name, r.ratio)] if r.both else []
    return out


def save_csv(rows, path):
    """One row for every loop. rows: iterable of (table, area_um2, RV)"""
    import csv
    heads = {"V_max": "V_max_V", "V_min": "V_min_V", "R_pos": "R_after_+V_Ohm", "R_neg": "R_after_-V_Ohm", "ratio": "HRS/LRS", "TER": "TER_percent",
             "V_pos": "V_switch_+_V", "V_neg": "V_switch_-_V"}
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["File", "Loop", "Read_voltage", "Write_pulse", "Area_um2", *(heads[k] for k, *_ in VALUES), "RA_after_+V_Ohm_cm2", "RA_after_-V_Ohm_cm2", "Notes"])
        for t, area, r in rows:
            for x in r.loops:
                v = [x.values[k] for k, *_ in VALUES] + [x.values[k] * (r.area_cm2 or np.nan) for k in ("R_pos", "R_neg")]
                w.writerow([t.label, x.number, t.meta.get("Read voltage", ""), t.meta.get("Write pulse", ""), area or "",
                            *("" if y != y else f"{y:.6g}" for y in v), " | ".join(r.notes)])
