# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""Keithley 4200A files. Split: every sheet of an Excel file (one write pulse) becomes one text file. Process: find the write
width of every text file and save it at the top of the file."""
from __future__ import annotations

import datetime
import os
import re
import shutil
from pathlib import Path

import numpy as np

from fe_core import DataError

EXCEL = (".xlsx", ".xlsm", ".xls")
TITLE = "# FerroView pulse file"
NOT_DATA = {"settings", "calc"}               # sheets Clarius adds to every file
UNITS = {"ns": 1e-9, "µs": 1e-6, "ms": 1e-3, "s": 1.0}
CLOCK = 2 ** 32 * 5e-9                      # s, the time column of the 4200A starts again after this (21.47 s)
MIN_ROWS = 10                                 # fewer rows of numbers than this is not a recorded pulse


def parse_width(text, unit="µs"):
    """Seconds from '100 ns', '10us', '1 ms', '1e-5 s'. A bare number is in the given unit. None if not understood."""
    m = re.fullmatch(r"([\d.,]+(?:[eE][+-]?\d+)?)\s*([nuµμm]?s)?", str(text).strip(), re.I)
    if not m:
        return None
    try:
        value = float(m[1].replace(",", "."))
    except ValueError:
        return None
    u = (m[2] or unit).lower().replace("μ", "µ").replace("us", "µs")
    value = float(f"{value * UNITS[u]:.12g}")          # 10 * 1e-6 gives 1e-05, without rounding noise
    return value if 0 < value < float("inf") else None


def show_width(seconds):
    """1e-05 gives '10 µs'."""
    if seconds is None:
        return ""
    if seconds == 0:
        return "0"
    unit = next((u for u in ("s", "ms", "µs") if seconds >= UNITS[u] * 0.9999999), "ns")
    return f"{seconds / UNITS[unit]:.7g} {unit}"


def _natural(name):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", name)]


def _text(v):
    """A cell as text. Numbers keep every digit."""
    if type(v) is float:                      # nearly all cells
        s = repr(v)
        return s[:-2] if s.endswith(".0") else s
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, (int, float)):
        s = repr(v)
        return s[:-2] if s.endswith(".0") else s
    if isinstance(v, (datetime.date, datetime.time)):
        return v.isoformat()
    return re.sub(r"\s+", " ", str(v)).strip()


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _pulses(t, v):
    """The recorded pulses: [(sign, start, end, plateau voltage)], start and end at half height."""
    high = np.abs(v) > 0.3 * np.max(np.abs(v))
    step = np.median(np.diff(t))
    cut = np.flatnonzero((np.diff(high.astype(int)) != 0) | (np.diff(np.sign(v)) * high[1:] * high[:-1] != 0)
                         | (np.diff(t) > 5 * step)) + 1
    out = []
    for a, b in zip([0, *cut], [*cut, len(t)]):
        if not high[a] or b - a < 4:
            continue
        top = float(np.median(v[a:b][np.abs(v[a:b]) > 0.9 * np.max(np.abs(v[a:b]))]))
        i, j = a, b - 1
        while i > 0 and abs(v[i]) > abs(top) / 2 and v[i] * top > 0:                # down both edges to half height
            i -= 1
        while i < j and abs(v[i]) < abs(top) / 2:
            i += 1
        while j < len(t) - 1 and abs(v[j]) > abs(top) / 2 and v[j] * top > 0:
            j += 1
        while j > i and abs(v[j]) < abs(top) / 2:
            j -= 1
        out.append((1 if top > 0 else -1, float(t[i]), float(t[j]), top))
    return out


def _tidy(seconds):
    """Steps of 10 ns, and at most 4 digits: the clock is not better than that."""
    return float(f"{round(seconds / 1e-8) * 1e-8:.4g}")


def _recorded(head, data):
    """(time, voltage, pulses, reason) of one sheet. The voltage is the channel that makes the pulses."""
    names = [h.lower() for h in head]
    time = next((i for i, h in enumerate(names) if h.startswith("time")), None)
    volts = [i for i, h in enumerate(names) if h.startswith("v")]
    if time is None or not volts:
        return None, None, [], "no time or voltage column"
    if isinstance(data, np.ndarray):                         # from a text file
        a = data[:, [time, *volts]]
    else:
        use = [r for r in data if all(_is_number(r[i]) for i in (time, *volts))]
        a = np.array([[r[i] for i in (time, *volts)] for r in use], float).reshape(len(use), 1 + len(volts))
    if len(a) < MIN_ROWS:
        return None, None, [], "no data"
    t, v = a[:, 0], a[:, 1 + int(np.argmax(np.ptp(a[:, 1:], axis=0)))]
    if not np.ptp(v):
        return t, v, [], "no pulses"
    return t, v, _pulses(t, v), ""


def look(head, data):
    """What one sheet tells about its write pulse: (kind, seconds, write voltage, after, sample time, start of Read 1).

    "write": the write pulse was saved; seconds = width at half height (flat top + one ramp)
    "gap":   pre-pole and both reads were saved; seconds = length of the part that was not (rise + width + fall)
    "reads": only the two reads were saved; seconds = first saved time
    after = first saved time after the write pulse. The clock of the 4200A also runs through the parts that are not
    saved, so from sheet to sheet this time grows by exactly as much as the write width.
    Any other kind is the reason why nothing was found."""
    t, _, p, why = _recorded(head, data)
    if why:
        return why, None, None, None
    signs = [x[0] for x in p]
    if len(p) == 2 and signs[0] == signs[1]:
        return "reads", float(t[0]), None, float(t[0])
    if len(p) == 4 and signs[0] == signs[2] == signs[3] == -signs[1]:
        return "write", p[1][2] - p[1][1], float(f"{p[1][3]:.3g}"), None, float(np.median(np.diff(t))), p[2][1]
    if len(p) == 3 and signs[0] == signs[1] == signs[2]:
        between = np.flatnonzero((t[:-1] >= p[0][2]) & (t[1:] <= p[1][1]))
        steps = np.diff(t)
        sample = float(np.median(steps))
        k = between[np.argmax(steps[between])] if len(between) else None
        if k is None or steps[k] < 5 * sample:
            return "no time gap", None, None, None
        return "gap", float(steps[k] - sample), None, float(t[k + 1]), sample, p[1][1]
    return "unexpected pulses", None, None, None


def find_write(head, data, ramp):
    """(voltage, width, reason) of the write pulse. ramp = its rise time and its fall time in seconds."""
    kind, seconds, volts = look(head, data)[:3]
    if kind == "reads":
        return None, None, "only two read pulses"
    if kind not in ("write", "gap"):
        return None, None, kind
    width = _tidy(seconds - (ramp if kind == "write" else 2 * ramp))
    return volts, width if width > 0 else None, "" if width > 0 else "ramp too long"


def unwrap(widths):
    """Add the lost 21.47 s when a sweep that only went up suddenly falls. Returns the widths and the changed positions."""
    out, changed, before = list(widths), [], []
    for i, w in enumerate(out):
        if w is None:
            continue
        if len(before) >= 3 and before == sorted(before) and before[-1] > 5 and w < before[-1]:
            while w < before[-1]:
                w += CLOCK
            out[i] = _tidy(w)
            changed.append(i)
        before.append(out[i])
    return out, changed


# --------------------------------------------------------------------------
# The waveform, as the user describes it
# --------------------------------------------------------------------------
PULSES = ("Pre-pole", "Write", "Read 1", "Read 2")
TIMES = ("rise", "width", "fall", "delay")
SPACINGS = ("From the files", "Logarithmic", "Linear", "1, 2, 5, 10 …")


def sweep(first, last, n, spacing="Logarithmic"):
    """The write widths of all files, in seconds. Not for "From the files": see clock_widths()."""
    if spacing.startswith("1, 2"):
        up = first <= last
        lo, hi = min(first, last), max(first, last)
        out = [float(f"{m}e{e}") for e in range(-10, 5) for m in (1, 2, 5)]
        out = [x for x in out if lo * 0.999 <= x <= hi * 1.001]
        return out if up else out[::-1]
    if n < 2:
        return [first]
    if spacing == "Linear":
        out = [first + (last - first) * k / (n - 1) for k in range(n)]
    else:
        out = [first * (last / first) ** (k / (n - 1)) for k in range(n)]
    return [first, *(float(f"{x:.4g}") for x in out[1:-1]), last]


def clean_wave(w):
    """A waveform from a file, checked. Raises DataError if it is not one."""
    def number(x, low=None):
        if x is None:
            return None
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not np.isfinite(x) or low is not None and x < low:
            raise ValueError
        return float(x)
    try:
        out = {"name": str(w["name"]).strip()[:80], "before": number(w.get("before"), 0), "pulses": {}}
        for name in PULSES:
            p = w["pulses"][name]
            out["pulses"][name] = {"saved": bool(p["saved"]), "V": number(p.get("V")), **{k: number(p.get(k), 0) for k in TIMES}}
        write = out["pulses"]["Write"]
        out |= {"first": number(w["first"], 1e-12), "last": number(w["last"], 1e-12), "n": min(5000, max(1, int(w["n"]))),
                "spacing": w["spacing"] if w.get("spacing") in SPACINGS else SPACINGS[0]}
        if not out["name"] or None in (out["first"], out["last"], write["rise"], write["fall"]):
            raise ValueError
        return out
    except (KeyError, TypeError, ValueError, AttributeError):
        raise DataError("This is not a FerroView waveform file.") from None


def name_voltage(path):
    """The voltage in a file name like HZO_2.6V.xlsx, None if there is none or more than one."""
    found = {float(x) for x in re.findall(r"(?<![\d.A-Za-z])(\d+(?:\.\d+)?)\s*V(?![A-Za-z0-9])", Path(path).stem)}
    return found.pop() if len(found) == 1 else None


def near(a, b):
    """The same width, within what the clock can tell."""
    return abs(a - b) <= max(0.02 * abs(b), 5e-8)


def describe(wave):
    """Lines about the waveform for the top of a text file."""
    out = [f"Waveform: {wave['name']}"]
    if wave.get("before") is not None:
        out.append(f"Delay before the first pulse: {show_width(wave['before']) if wave['before'] else '0 s'}")
    for name in PULSES:
        p = wave["pulses"][name]
        parts = [f"{p['V']:g} V"] if p.get("V") is not None else []
        parts += [k + " " + ("0 s" if p[k] == 0 else show_width(p[k])) for k in TIMES if p.get(k) is not None]
        out.append(f"{name}: " + ", ".join(parts + ["saved" if p["saved"] else "not saved"]))
    return out


FOUND = {"reads": ("Read 1", "Read 2"), "gap": ("Pre-pole", "Read 1", "Read 2"), "write": PULSES}


def moved(seen):
    """Sheets where the clock and the gap after the pre-pole do not grow alike: something before the write pulse was changed
    (a delay or the pre-pole). Only files with a saved pre-pole can show this. Returns positions."""
    if {s[0] for s in seen} != {"gap"}:
        return []
    gap, after = np.array([s[1] for s in seen]), np.array([s[3] for s in seen])
    d = (after - after[0]) - (gap - gap[0])
    d -= np.round(d / CLOCK) * CLOCK
    limit = np.array([max(5e-8, 3 * (s[4] if len(s) > 4 else 0)) for s in seen])
    return np.flatnonzero(np.abs(d) > limit).tolist()


def clock_widths(seen, first):
    """Write widths from the clock of the files. seen: look() of every sheet in the order of the runs; first: the width of
    the first one. None if the files do not show them."""
    kinds = {s[0] for s in seen}
    if kinds == {"write", "gap"}:                            # saved only in some runs: Read 1 starts later by the write width
        x = np.array([s[5] for s in seen])
    elif len(kinds) == 1 and kinds <= {"write", "gap", "reads"}:
        x = np.array([s[1] if s[0] == "write" else s[3] for s in seen])
    else:
        return None
    if len(x) > 1 and np.ptp(x) < 5e-9:
        return None                                          # this clock does not count the unsaved parts
    x = x - x[0] + first
    for i in moved(seen):                                    # the gap itself is right whatever happened before it
        x[i] = seen[i][1] - seen[0][1] + first
    out = [_tidy(v if v > 0 else v + CLOCK) for v in x]
    return unwrap(out)[0]


def start_differs(seen, first, wave):
    """How far the first file is from the times of the waveform, in seconds. 0 if it fits or if times are missing."""
    kind, seconds, _, after = seen[0][:4]
    a, b = wave["pulses"]["Pre-pole"], wave["pulses"]["Write"]
    ramps = b["rise"] + b["fall"]
    if kind == "write":
        d = [seconds - ramps / 2 - first]
    elif kind == "gap":
        d = [seconds - ramps - first, seconds - ramps - first - (b["delay"] or 0)]
    else:
        parts = [wave.get("before"), *(a[k] for k in TIMES)]
        if None in parts:
            return 0.0
        d = [after - sum(parts) - ramps - first - x for x in (0, b["delay"] or 0)]        # delay after the write: saved or not
    best = min(d, key=abs)
    return 0.0 if abs(best) <= max(5e-8, 0.002 * (after or 0)) else abs(best)


def compare(seen, widths, wave):
    """Check widths of a regular sweep against the clock of the files. Returns (state, text, wrong positions)."""
    clock = clock_widths(seen, widths[0])
    if clock is None:
        return "unknown", "The files show no trace of the write pulse, so the widths could not be checked.", []
    wrong = [i for i, (c, w) in enumerate(zip(clock, widths)) if not near(c, w)]
    if wrong:
        k = wrong[0]
        return "wrong", f"{show_width(widths[k])} was expected, but the time column gives {show_width(clock[k])}", wrong
    d = start_differs(seen, widths[0], wave)
    if d:
        return "shifted", (f"The widths grow as they should, but the start differs from the waveform by {show_width(d)}. "
                           "Check the delays, the rise and fall times and the first width."), []
    return "good", "The widths agree with the time column of the files.", []


class KeithleyFile:
    def __init__(self, path):
        from python_calamine import CalamineWorkbook
        self.path = Path(path)
        try:
            self.book = CalamineWorkbook.from_path(str(self.path))
        except PermissionError:
            raise DataError("The file cannot be opened. Close it in Excel and try again.") from None
        except Exception as e:
            raise DataError(f"This is not a readable Excel file ({e}).") from None
        self.all_names = list(self.book.sheet_names)
        # in measuring order: Run98, Run99, Run100
        self.results = {}                     # {sheet: {column: value}}, columns with one number, for example Psw of a PUND test
        self.sheets = sorted((n for n in self.all_names if n.strip().lower() not in NOT_DATA), key=_natural)

    def is_keithley(self):
        return any(re.fullmatch(r"run\s*\d+", n.strip(), re.I) for n in self.all_names)

    def rows(self, sheet):
        return self.book.get_sheet_by_name(sheet).to_python(skip_empty_area=False)

    def times(self):
        """When every run was measured, from the Settings sheet: {sheet: text}."""
        out, run = {}, None
        name = next((n for n in self.all_names if n.strip().lower() == "settings"), None)
        try:
            for r in self.rows(name) if name else []:
                cells = [_text(c) for c in r]
                if cells and cells[0] in self.sheets:
                    run = cells[0]
                elif len(cells) > 1 and cells[0].lower().rstrip(":") == "last executed" and run and cells[1]:
                    out.setdefault(run, cells[1])
        except Exception:                     # only extra information
            pass
        return out

    def ranges(self):
        """Current range of both channels of every run, from the Settings sheet: {sheet: {"1": A, "2": A}}."""
        out, run = {}, None
        name = next((n for n in self.all_names if n.strip().lower() == "settings"), None)
        try:
            for r in self.rows(name) if name else []:
                cells = [_text(c) for c in r]
                if cells and cells[0] in self.sheets:
                    run = cells[0]
                elif run and len(cells) > 3 and (m := re.fullmatch(r"IRangeCh([12])", cells[0])):
                    out.setdefault(run, {})[m[1]] = float(cells[3])
        except Exception:                     # only extra information
            pass
        return out

    def target(self, sheet):
        """HZO.xlsx, sheet Run101: HZO_Run101.txt in the same folder."""
        clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", sheet).strip(" .") or "sheet"
        return self.path.with_name(f"{self.path.stem}_{clean}.txt")

    def table(self, sheet):
        """Column names and rows of numbers. (None, []) if the sheet has no measurement."""
        rows = self.rows(sheet)
        first = next((i for i, r in enumerate(rows) if sum(map(_is_number, r)) >= 2), None)
        if first is None:
            return None, []
        endurance = any({"iteration", "Qsw"} <= (names := {_text(c) for c in r}) or {"Cycles", "P_C"} <= names for r in rows[:first])
        need = 2 if endurance else MIN_ROWS                       # a few cycle numbers are enough
        if sum(sum(map(_is_number, r)) >= 2 for r in rows[first:first + 4 * MIN_ROWS]) < need:
            return None, []
        width = max(map(len, rows))
        head = next(([_text(c) for c in r] for r in reversed(rows[:first]) if sum(bool(_text(c)) for c in r) >= 2), [])
        head += [""] * (width - len(head))
        data = [r if len(r) == width else list(r) + [""] * (width - len(r)) for r in rows[first:]]
        columns = list(zip(*data))
        # columns of numbers only: the first column and the status columns of a Keithley sheet are empty
        count = [sum(type(x) is float or _is_number(x) for x in y) for y in columns]
        used = [c for c in range(width) if count[c] >= need]
        self.results[sheet] = {head[c]: next(x for x in columns[c] if _is_number(x))
                               for c in range(width) if count[c] == 1 and head[c]}
        data = [r for r in zip(*(columns[c] for c in used)) if any(x is not None and x != "" for x in r)]
        return [head[c] or f"Column {c + 1}" for c in used], data

    def save(self, sheet, voltage=None, width=None, measured=None, more=()):
        """Write one sheet. Returns the number of points, 0 if the sheet has no measurement (then nothing is written)."""
        head, data = self.table(sheet)
        if not data:
            return 0
        info = [TITLE, f"# Source file: {self.path.name}", f"# Sheet: {sheet}"]
        if measured:
            info.append(f"# Measured: {measured}")
        if voltage is not None:
            info.append(f"# Write voltage (V): {voltage:.10g}")
        if width is not None:
            info.append(f"# Write width (s): {width!r}")
        info += [f"# Result {name}: {value!r}" for name, value in self.results.get(sheet, {}).items()]
        info += [f"# {line}" for line in more]
        target = self.target(sheet)
        part = target.with_name(target.name + ".part")          # a stopped save never leaves half a file
        try:
            with open(part, "w", encoding="utf-8") as f:
                f.write("\n".join(info) + "\n" + "\t".join(head) + "\n")
                f.writelines("\t".join(map(_text, r)) + "\n" for r in data)
            os.replace(part, target)
        finally:
            part.unlink(missing_ok=True)
        return len(data)


def read_info(path):
    """Write voltage and width saved in a text file made here: (V, s), None where missing."""
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            if f.readline().strip() != TITLE:
                return None, None
            for line in f:
                if not line.startswith("#"):
                    break
                key, _, value = line[1:].partition(":")
                out[key.strip()] = value.strip()
        return tuple(float(out[k]) if k in out else None for k in ("Write voltage (V)", "Write width (s)"))
    except (OSError, ValueError):
        return None, None


def read_sheet(path, key="Sheet"):
    """Name of the Excel sheet a text file was made from. key "Source file": name of the Excel file"""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not line.startswith("#"):
                    break
                if line.startswith(f"# {key}:"):
                    return line.partition(":")[2].strip()
    except (OSError, ValueError):
        pass
    return Path(path).stem


def read_table(path):
    """(column names, numbers) of a text file made here"""
    skip = 0
    with open(path, encoding="utf-8") as f:
        if f.readline().strip() != TITLE:
            raise DataError("This is not a text file split by FerroView.")
        for skip, line in enumerate(f, 2):
            if not line.startswith("#"):
                break
    return line.rstrip("\n").split("\t"), np.loadtxt(path, skiprows=skip, delimiter="\t", ndmin=2, encoding="utf-8")


def _processed(line):
    """Is this header line written by write_info()?"""
    return line.lstrip("# ").partition(":")[0] in ("Write voltage (V)", "Write width (s)", "Waveform", "Delay before the first pulse",
                                                    *PULSES)


def kept_info(path):
    """The lines of write_info() in a file that exists already, so that splitting again does not lose them."""
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            if f.readline().strip() == TITLE:
                for line in f:
                    if not line.startswith("#"):
                        break
                    if _processed(line):
                        out.append(line[1:].strip())
    except (OSError, ValueError):
        pass
    return out


def write_info(path, voltage=None, width=None, more=()):
    """Save the write pulse at the top of a text file. The measured data are copied unchanged."""
    path = Path(path)
    lines = [f"# Write voltage (V): {voltage:.10g}"] if voltage is not None else []
    lines += [f"# Write width (s): {width!r}"] if width is not None else []
    lines += [f"# {x}" for x in more]
    part = path.with_name(path.name + ".part")
    try:
        with open(path, "rb") as f, open(part, "wb") as out:
            line = f.readline()
            if line.decode("utf-8", "replace").strip() != TITLE:
                raise DataError("This is not a text file split by FerroView.")
            end = b"\r\n" if line.endswith(b"\r\n") else b"\n"
            while line.startswith(b"#"):
                if not _processed(line.decode("utf-8", "replace")):
                    out.write(line)
                line = f.readline()
            out.write(b"".join(x.encode("utf-8") + end for x in lines) + line)
            shutil.copyfileobj(f, out, 1 << 20)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def explain(path):
    """What to tell the user who opens a Keithley Excel file as a measurement. None if it is something else."""
    path = Path(path)
    if path.suffix.lower() in EXCEL:
        try:
            if KeithleyFile(path).is_keithley():
                return "This is a Keithley file with many runs. Use Kinetics → 1. Split Excel files."
        except DataError:
            pass
    return None
