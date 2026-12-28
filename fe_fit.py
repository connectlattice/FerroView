# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""KAI, NLS and SNNG fits of switching curves (switched polarization against write width).

    KAI   f(t) = 1 − exp[−(t/t0)^n]                                     one switching time for the whole film
    NLS   f(t) = ∫ {1 − exp[−(t/t0)^2]} F(log t0) d(log t0)             many regions, each with its own switching time
          F(log t0) = (1/π) · w / [(log t0 − log t1)² + w²]              Lorentzian with the half width w (decades)

    SNNG  f(t) = 1 − exp[−K ∫ (dN/dτ)/N∞ · (t − τ)² dτ]                  nucleation and growth at the same time
          (dN/dτ)/N∞ = α m τ^(m−1) exp(−α τ^m)                           K = 2π d v² N∞ = π / (2 t_imp²)
          t_peak = [(m − 1)/(m α)]^(1/m)                                 time of the highest nucleation rate

The full integral of NLS is used, not its arctan approximation. Every curve is divided by its own last value before the fit.
FWHM is the full width at half maximum of df/dlog t, for both models: 0.53 decades for KAI with n = 2.
Y. Ishibashi, Y. Takagi, J. Phys. Soc. Jpn. 31, 506 (1971); J. Y. Jo et al., Phys. Rev. Lett. 99, 267602 (2007);
K. Yazawa et al., Mater. Horiz., 10.1039/D3MH00365E; R. Guido et al., Adv. Sci. 11, 2308797 (2024); Y. Yang et al., Adv. Funct. Mater., 10.1002/adfm.202511380.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

import fe_split as ks
from fe_core import DataError, Measurement, _num

# key, button, tip
MODELS = (("KAI2", "KAI, n = 2", "One switching time t₀ for the whole film. n is fixed to 2, as usual for thin films."),
          ("KAIn", "KAI, free n", "One switching time t₀ for the whole film. n is fitted too."),
          ("NLS", "NLS", "Many regions with different switching times: a Lorentzian around t₁ with the half width w. n = 2."),
          ("SNNG", "SNNG", "Simultaneous non-linear nucleation and growth: domains grow while the nucleation rate still changes.\n"
           "For abrupt switching at high fields, for example in AlScN. m can be fitted or fixed."))
# key, menu
VIEWS = (("all", "All plots"), ("fit", "Normalized polarization against log t"), ("F", "Distribution function F(log t₀), NLS"),
         ("N", "Nucleation rate, SNNG"), ("rate", "Rate of change df/dlog t"), ("fwhm", "FWHM of df/dlog t against voltage"), ("w2", "FWHM of F (2w) against voltage, NLS"))
FWHM_KAI2 = 0.5312
OWN = "own"                                # in place of a model: the fit that was saved with the curve
TITLE = "# FerroView fitted curve"
_NUMBER_V = r"(?<![\d.A-Za-z])([-−]?\d+(?:\.\d+)?)\s*V(?![A-Za-z0-9])"
_THETA = (np.arange(1500) + 0.5) / 1500 * np.pi - np.pi / 2
_TAN = np.tan(_THETA)                      # equal parts of the area of a Lorentzian


@dataclass
class Fit:
    model: str                             # see MODELS
    # "z" = log10 of t0 (KAI), t1 (NLS) or the time of half switching (SNNG) in s; KAI: "n"; NLS: "w" (decades);
    # SNNG: "m", "a" = log10 of α^(−1/m), "peak" = log10 of t_peak, "imp" = log10 of t_imp
    p: dict
    err: dict                              # standard errors, only of the fitted ones
    r2: float
    fwhm: float = np.nan                   # of df/dlog t, decades
    note: str = ""
    sure: bool = True                      # SNNG: are t_peak and t_imp fixed by the curve?

    @property
    def t0(self):
        return 10 ** self.p["z"]


@dataclass
class Raw:
    """One switching curve as it is in the processed file"""
    t: np.ndarray                          # s, write width
    y: np.ndarray
    what: str                              # "Psw", "ΔQ", ...
    voltage: float | None
    fits: dict = field(default_factory=dict)       # model: Fit, or the reason why there is none


@dataclass
class Curve:
    """The same, normalized to its last point"""
    sample: str
    raw: Raw
    t: np.ndarray
    y: np.ndarray
    notes: list

    @property
    def voltage(self):
        return self.raw.voltage

    def fit(self, name):
        """Fit or None"""
        if name == OWN or OWN in self.raw.fits:
            return self.raw.fits.get(OWN)
        if name not in self.raw.fits:
            try:
                self.raw.fits[name] = fit(self.t, self.y, name)
            except (DataError, np.linalg.LinAlgError) as e:
                self.raw.fits[name] = str(e)
        f = self.raw.fits[name]
        return f if isinstance(f, Fit) else None


def from_kinetics(table, r, old=None):
    """The processed runs of the sub-tab Data as a curve for the sub-tab Fitting, or None if there are too few.
    old: the curve that was made from them before. It stays as it is, with its fits, if nothing changed"""
    if len(r.pulses) < 3:
        return None
    q, what = ("dP", "Psw") if "dP" in r.series else ("dQ", "ΔQ")
    t, y, v = np.asarray(r.width, float), np.asarray(r.series[q], float), r.pulses[0].voltage
    if old is not None:
        o = old.sets[0]
        v = o.voltage if v is None else v                      # typed in the sub-tab Fitting
        if o.what == what and o.voltage == v and np.array_equal(o.t, t) and np.array_equal(o.y, y):
            return old
    sample = re.sub(r"[\s_,]*" + _NUMBER_V, "", table.tag).strip(" _,-") or table.path.parent.name
    m = Measurement(table.path, 1, 1, "FIT", [Raw(t, y, what, v)], {"From": "sub-tab Data", "Curve": table.tag})
    m.tag, m.sample = f"{sample} {v:g} V" if v is not None else table.tag, sample
    return m


# --------------------------------------------------------------------------
# One file for every fitted curve, to compare them later without a new fit
# --------------------------------------------------------------------------
def save_fitted(curve, label, name, path, by=""):
    """The normalized curve and its fit as a text file, for Origin, Excel and the sub-tab Compare"""
    f = curve.fit(name)
    t = np.logspace(*np.log10(span([curve])), 400)
    times = {"z": {"NLS": "t1", "SNNG": "Time of half switching"}.get(f.model, "t0"), "peak": "Time of the highest nucleation rate", "imp": "Impingement time"}

    def line(k, v):
        e = f.err.get(k)
        if k in times:
            return f"# {times[k]} (s): {10 ** v:.4g}" + (f" (± {e:.2g} decades)" if e is not None else "")
        return f"# {'w (decades)' if k == 'w' else k}: {v:.4g}" + (f" (± {e:.2g})" if e is not None else "")
    head = [TITLE, f"# Curve: {label}", f"# Sample: {curve.sample}", f"# Voltage (V): {'' if curve.voltage is None else format(curve.voltage, 'g')}",
            f"# Model: {name_of(name)}", *(line(k, v) for k, v in f.p.items() if k != "a"),
            f"# FWHM of df/dlog t (decades): {f.fwhm:.4g}", f"# R²: {f.r2:.5f}", *([f"# Note: {f.note}"] if f.note else []),
            *(f"# {n}" for n in curve.notes[:1]), *([f"# Saved with: {by}"] if by else []),
            "# Read by FerroView: " + json.dumps({"name": name, "fit": asdict(f), "what": curve.raw.what, "voltage": curve.voltage, "sample": curve.sample})]
    ts, slope = slopes(curve.t, curve.y)
    cols = [("Write width (s)", curve.t), ("Normalized polarization", curve.y), ("Write width (s)", ts), ("df/dlog t", slope),
            ("Time (s)", t), ("Normalized polarization, fit", model(f, t)), ("df/dlog t, fit", rate(f, t))]
    with open(path, "w", encoding="utf-8-sig", newline="") as out:
        out.write("\r\n".join(head) + "\r\n" + "\t".join(n for n, _ in cols) + "\r\n")
        for i in range(max(len(v) for _, v in cols)):
            out.write("\t".join(f"{v[i]:.8g}" if i < len(v) else "" for _, v in cols) + "\r\n")


def load_fitted(path):
    """[Measurement (kind "DONE")] of a file made by save_fitted, or None for any other file"""
    path = Path(path)
    if path.suffix.lower() != ".txt":
        return None
    try:
        with open(path, encoding="utf-8-sig") as f:
            if f.readline().strip() != TITLE:
                return None
            lines = f.read().splitlines()
    except (OSError, ValueError):
        return None
    try:
        info = json.loads(next(x for x in lines if x.startswith("# Read by FerroView: ")).partition(": ")[2])
        k = next(i for i, x in enumerate(lines) if not x.startswith("#"))
        rows = [x.split("\t")[:2] for x in lines[k + 1:]]
        data = np.array([[_num(a), _num(b)] for a, b in (r for r in rows if len(r) == 2)])
        data = data[np.isfinite(data).all(axis=1)]
        fit_ = Fit(**info["fit"])
        name, v, sample = str(info["name"]), info["voltage"], str(info["sample"])
        if len(data) < 3 or kind(name) not in [m for m, *_ in MODELS]:
            raise ValueError
    except (StopIteration, ValueError, KeyError, TypeError):
        raise DataError("This file of a fitted curve was changed or is not complete. Save the fit again.") from None
    m = Measurement(path, 1, 1, "DONE", [Raw(data[:, 0], data[:, 1], info.get("what", ""), v, {OWN: fit_})], {"Model": name_of(name)})
    m.tag, m.sample = f"{sample} {v:g} V, {name_of(name)}" if v is not None else f"{path.stem}, {name_of(name)}", sample
    return [m]


# --------------------------------------------------------------------------
# Reading the files saved by Export…
# --------------------------------------------------------------------------
def _table(path):
    """Rows of the sheet "Kinetics", or None"""
    path = Path(path)
    if path.suffix.lower() == ".xlsx":
        from python_calamine import CalamineWorkbook
        try:
            book = CalamineWorkbook.from_path(str(path))
            if "Kinetics" not in book.sheet_names:
                return None
            rows = book.get_sheet_by_name("Kinetics").to_python(skip_empty_area=False)
        except Exception:                                      # not an Excel file: the other readers say why
            return None
    elif path.suffix.lower() == ".txt":
        try:
            with open(path, encoding="utf-8-sig") as f:
                first = f.readline()
                if not first.startswith("Write width\t"):
                    return None
                rows = [x.rstrip("\r\n").split("\t") for x in (first, *f)]
        except (OSError, ValueError):
            return None
    else:
        return None
    return rows if len(rows) > 3 and str(rows[0][0]).strip() == "Write width" else None


def load(path):
    """One Measurement (kind "FIT") for every sweep in a file that FerroView saved with Export…, or None for any other file"""
    rows = _table(path)
    if rows is None:
        return None
    path = Path(path)
    wide = max(map(len, rows))
    rows = [[*r, *[""] * (wide - len(r))] for r in rows]
    names, _, notes = ([str(v).strip() for v in r] for r in rows[:3])

    def column(i):
        out = []
        for r in rows[3:]:
            try:
                out.append(float(r[i]))
            except (TypeError, ValueError):
                out.append(np.nan)
        return np.array(out)
    starts = [i for i, n in enumerate(names) if n == "Write width"]
    folder = path.parent.parent if path.parent.name.lower() == "results" else path.parent
    out = []
    for a, b in zip(starts, [*starts[1:], wide]):
        where = {names[i]: i for i in range(a, b)}
        what = next((n for n in ("Psw", "ΔQ", "ΔQ/2A", "Fraction") if n in where), None)
        if what is None:
            continue
        t, y = column(a), column(where[what])
        ok = np.isfinite(t) & np.isfinite(y) & (t > 0)
        name = notes[a]
        volts = column(where["Write voltage"]) if "Write voltage" in where else np.array([])
        volts = volts[np.isfinite(volts)]
        hit = re.search(_NUMBER_V, name)
        v = float(volts[0]) if volts.size else float(hit[1].replace("−", "-")) if hit else None
        sample = re.sub(r"[\s_,]*" + _NUMBER_V, "", name).strip(" _,-") or folder.name
        tag = f"{sample} {v:g} V" if v is not None else name or sample
        order = np.argsort(t[ok], kind="stable")
        m = Measurement(path, 1, 1, "FIT", [Raw(t[ok][order], y[ok][order], what, v)], {"Processed file": path.name, "Curve": name})
        m.tag, m.sample = tag, sample
        out.append(m)
    if not out:
        raise DataError("The sheet “Kinetics” has no switched charge or polarization.")
    return out


def prepare(table) -> Curve:
    """Divide the curve by its own last value"""
    raw = table.sets[0]
    if OWN in raw.fits:                                        # saved with its fit: normalized before
        f = raw.fits[OWN]
        return Curve(table.sample, raw, raw.t, raw.y, [f"{table.meta['Model']}, saved with this curve. R² = {f.r2:.4f}." + (f" Note: {f.note}." if f.note else "")])
    if len(raw.t) < 3:
        raise DataError(f"Only {len(raw.t)} write widths: not enough for a curve.")
    last = raw.y[-1]
    if last <= 0:
        raise DataError("The value at the longest write width is not positive, so the curve cannot be normalized to it.")
    unit = {"ΔQ": "nC", "Fraction": ""}.get(raw.what, "µC/cm²")
    notes = [f"Normalized to the last point: {raw.what} = {last:.4g} {unit}".rstrip() + f" at {ks.show_width(raw.t[-1])}."]
    y = raw.y / last
    if y.max() > 1.1:
        notes.append(f"Check this curve: it goes up to {y.max():.2f} times its last value. All normalized values depend on that one point.")
    if raw.voltage is None:
        notes.append("The voltage of this curve is not known. Click its cell in the table below to enter it.")
    return Curve(table.sample, raw, raw.t, y, notes)


# --------------------------------------------------------------------------
# Models
# --------------------------------------------------------------------------
def kai(logt, z, n):
    return -np.expm1(-10.0 ** np.clip(n * (logt - z), -300, 3))


def nls(logt, z, w, n=2.0):
    return kai(np.asarray(logt, float)[..., None] - w * _TAN, z, n).mean(axis=-1)


def lorentz(logt0, z, w):
    return w / np.pi / ((logt0 - z) ** 2 + w ** 2)


def _kai_rate(logt, z, n):
    u = 10.0 ** np.clip(n * (logt - z), -300, 3)
    return n * np.log(10) * u * np.exp(-u)


# SNNG. With s = τ α^(1/m) and x = t α^(1/m) the integral is G(x) = 2 ∫ (x − s) [1 − exp(−s^m)] ds from 0 to x, and dG/dx = 2 A(x)
_NODES, _WEIGHTS = np.polynomial.legendre.leggauss(80)
_NODES, _WEIGHTS = (_NODES + 1) / 2, _WEIGHTS / 2


def _grown(x, m):
    """(G, A)"""
    end = 39 ** (1 / m)                                                 # from here on all nuclei are there
    b, rest = np.minimum(x, end), np.maximum(x - end, 0)
    s = b[..., None] * _NODES
    n = -np.expm1(-s ** m) * _WEIGHTS
    return 2 * b * ((x[..., None] - s) * n).sum(axis=-1) + rest ** 2, b * n.sum(axis=-1) + rest


def snng(logt, a, imp, m, slope=False):
    x = 10.0 ** np.clip(np.asarray(logt, float) - a, -30, 30)
    G, A = _grown(x, m)
    k = np.pi / 2 * 10.0 ** (2 * (a - imp))
    u = np.minimum(k * G, 700)
    return np.log(10) * k * 2 * A * x * np.exp(-u) if slope else -np.expm1(-u)


def nucleation(f: Fit, t):
    """The nucleation rate of SNNG divided by its highest value"""
    m, s = f.p["m"], 10.0 ** np.clip(np.log10(t) - f.p["a"], -30, 3)
    top = (m - 1) / m
    return np.exp((m - 1) * np.log(s) - s ** m) / (top ** top * np.exp(-top))


def kind(name):
    """"SNNG:5" is SNNG with m = 5"""
    return name.split(":")[0] if name else name


def model(f: Fit, t):
    x = np.log10(t)
    if f.model == "SNNG":
        return snng(x, f.p["a"], f.p["imp"], f.p["m"])
    return nls(x, f.p["z"], f.p["w"]) if f.model == "NLS" else kai(x, f.p["z"], f.p["n"])


def rate(f: Fit, t):
    """df/dlog t"""
    x = np.log10(t)
    if f.model == "SNNG":
        return snng(x, f.p["a"], f.p["imp"], f.p["m"], slope=True)
    if f.model != "NLS":
        return _kai_rate(x, f.p["z"], f.p["n"])
    # both forms of the integral are smooth sums only if the steps are finer than the narrower of the two functions
    if f.p["w"] < 0.1:
        return _kai_rate(x[..., None] - f.p["w"] * _TAN, f.p["z"], 2.0).mean(axis=-1)
    s = np.linspace(-6, 1, 1401)
    k = _kai_rate(s, 0.0, 2.0)
    return (lorentz(x[..., None] - s, f.p["z"], f.p["w"]) * k).sum(axis=-1) / k.sum()


def width(f: Fit):
    """Full width at half maximum of df/dlog t, in decades"""
    reach = 3 if f.model == "SNNG" else 1.2 / f.p["n"] + 1.5 * f.p.get("w", 0)
    x = f.p["z"] + np.linspace(-reach, reach, 4001)
    y = rate(f, 10 ** x)
    k = int(y.argmax())
    return float(np.interp(-y[k] / 2, -y[k:], x[k:]) - np.interp(y[k] / 2, y[:k + 1], x[:k + 1]))


def slopes(t, y):
    """df/dlog t of the measured points: (t, slope) of straight lines through the points within ± 0.1 decade, at least three"""
    x = np.log10(t)
    out = []
    for i, c in enumerate(x):
        use = np.abs(x - c) <= 0.1
        if len(np.unique(x[use])) < 3:
            use = np.zeros(len(x), bool)
            use[max(0, min(i - 1, len(x) - 3)):][:3] = True
        if i in (0, len(x) - 1) or np.ptp(x[use]) < 1e-3:       # a slope needs points on both sides
            continue
        out.append((t[i], np.polyfit(x[use] - c, y[use], 1)[0]))
    return tuple(np.array(out).reshape(-1, 2).T)


def _least_squares(f, y, start):
    """Levenberg–Marquardt. Returns parameters, their covariance, sum of squares"""
    p, lam = np.array(start, float), 1e-2
    r = y - f(p)
    s = r @ r
    for _ in range(200):
        J = _slope(f, p)
        A, g = J.T @ J, J.T @ r
        for _ in range(30):
            step = np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-12), g)
            new = p + np.clip(step, -1, 1)
            rn = y - f(new)
            if np.isfinite(rn).all() and rn @ rn <= s:
                break
            lam *= 4
        else:
            break
        done = s - rn @ rn < 1e-12 * max(s, 1e-30) and np.abs(new - p).max() < 1e-9
        p, r, s, lam = new, rn, rn @ rn, lam / 5
        if done:
            break
    J = _slope(f, p)
    free = max(1, len(y) - len(p))
    val, vec = np.linalg.eigh(J.T @ J)                                  # a direction the data say nothing about gets a huge error, not 0
    return p, (vec / np.maximum(val, 1e-12 * max(val.max(), 1e-30))) @ vec.T * s / free, s


def _slope(f, p, h=1e-5):
    return np.column_stack([(f(p + h * e) - f(p - h * e)) / (2 * h) for e in np.eye(len(p))])


def fit(t, y, name) -> Fit:
    """name: see MODELS"""
    x = np.log10(t)
    if kind(name) == "SNNG":
        return _fit_snng(x, y, name)
    k = 1 if name == "KAI2" else 2
    if (have := len(np.unique(x))) < k + 2:
        raise DataError(f"{have} write widths are not enough for this fit")
    if name == "NLS":
        f = lambda p: nls(x, p[0], np.exp(np.clip(p[1], -7, 3)))                      # w stays above 0
        seconds = np.log([0.05, 0.2, 0.6, 1.5])
    elif name == "KAIn":
        f = lambda p: kai(x, p[0], np.exp(np.clip(p[1], -7, 5)))
        seconds = np.log([0.3, 0.7, 1.5, 3, 8])
    else:
        f, seconds = (lambda p: kai(x, p[0], 2.0)), [None]
    starts = [[z] if b is None else [z, b] for z in np.linspace(x.min() - 1, x.max() + 1, 25) for b in seconds]

    def best(g):
        first = sorted(starts, key=lambda p: np.sum((y - g(np.array(p))) ** 2))[:3]
        return min((_least_squares(g, y, q) for q in first), key=lambda v: v[2])
    p, cov, s = best(f)
    e = np.sqrt(np.diag(cov))
    spread = np.sum((y - y.mean()) ** 2)
    out = Fit(name, {"z": float(p[0]), "n": 2.0}, {"z": float(e[0])}, float(1 - s / spread) if spread else np.nan)
    if k == 2:
        q = "w" if name == "NLS" else "n"
        out.p[q], out.err[q] = float(np.exp(p[1])), float(np.exp(p[1]) * e[1])
    out.fwhm = width(out)
    if not x.min() <= p[0] <= x.max():
        out.note = f"{'t₁' if name == 'NLS' else 't₀'} is outside the measured write widths: not reliable"
    elif name == "NLS" and out.p["w"] < 0.02:
        out.note = "w is almost 0: the same as KAI with n = 2"
    elif name == "NLS":
        # the last point is 1 by definition, but the model reaches 1 only after a very long time. How much does that matter?
        def ends_at_1(p):
            w = np.exp(np.clip(p[1], -7, 3))
            return nls(x, p[0], w) / nls(x[-1:], p[0], w)
        w = float(np.exp(best(ends_at_1)[0][1]))
        if w > 1.15 * out.p["w"]:
            out.note = f"not saturated at the last point: w would be about {w:.2g} if the film switches further"
    return out


def _fit_snng(x, y, name):
    fixed = float(name.split(":")[1]) if ":" in name else None
    k = 2 if fixed else 3
    if (have := len(np.unique(x))) < k + 2:
        raise DataError(f"{have} write widths are not enough for this fit")
    # p = log10 of α^(−1/m), log10 of (α^(−1/m) / t_imp), ln(m − 1)

    def parts(p):
        rho = float(np.clip(p[1], -2, 2))
        return p[0], p[0] - rho, fixed or 1 + float(np.exp(np.clip(p[2], -4, 3)))

    def f(p):
        return snng(x, *parts(p))
    grid = np.linspace(-5, 5, 1001)
    order = np.argsort(y, kind="stable")
    half = float(np.interp(0.5, y[order], x[order]))                    # every start goes through the point of half switching
    starts = []
    for rho in (-1.5, -0.7, -0.3, 0, 0.3, 0.7, 1.2):
        for m in (fixed,) if fixed else (1.5, 2.5, 5, 9):
            at = float(np.interp(0.5, snng(grid, 0, -rho, m), grid))
            starts.append([half - at, rho] + ([] if fixed else [np.log(m - 1)]))
    starts.sort(key=lambda p: np.sum((y - f(np.array(p))) ** 2))
    p, cov, s = min((_least_squares(f, y, q) for q in starts[:5]), key=lambda v: v[2])
    a, imp, m = parts(p)

    def results(p):
        a, imp, m = parts(p)
        return np.array([a + np.log10((m - 1) / m) / m, imp, m])
    J = _slope(results, p)
    err = np.sqrt(np.maximum(np.diag(J @ cov @ J.T), 0))
    peak = float(results(p)[0])
    z = a + float(np.interp(0.5, snng(grid, 0, imp - a, m), grid))
    spread = np.sum((y - y.mean()) ** 2)
    out = Fit("SNNG", {"z": z, "m": m, "a": float(a), "peak": peak, "imp": float(imp)}, {"peak": float(err[0]), "imp": float(err[1])},
              float(1 - s / spread) if spread else np.nan)
    if not fixed:
        out.err["m"] = float(err[2])
    out.fwhm = width(out)
    out.sure = bool(max(err[:2]) < 0.3 and abs(p[1]) < 1.95)
    if not x.min() <= z <= x.max():
        out.note, out.sure = "half switching is outside the measured write widths: not reliable", False
    elif not out.sure and p[1] < -0.2:
        out.note = "nucleation ends before the growth: the same as KAI with n = 2; τpeak and t̄imp are not reliable"
    elif not out.sure:
        out.note = f"nucleation still increases during the switching: like KAI with n ≈ {1.0624 / out.fwhm:.2g}; τpeak and t̄imp are not reliable"
    elif not fixed and err[2] > 0.5 * m:
        out.note = "m is not well determined. Compare with a fixed m"
    return out


# --------------------------------------------------------------------------
# Tables
# --------------------------------------------------------------------------
def span(curves):
    """The time axis of the plots"""
    return min(c.t.min() for c in curves) / 2, max(c.t.max() for c in curves) * 2


def by_sample(items, name=None):
    """{sample: [Curve, ...]} in the order of the voltage, only curves with a voltage. Saved fits: by model too, if there are several"""
    out, models = {}, {model_of(c, name) for _, c in items} if name == OWN else set()
    for _, c in items:
        if c.voltage is not None:
            out.setdefault(c.sample + (f", {name_of(model_of(c, name))}" if len(models) > 1 else ""), []).append(c)
    return {k: sorted(v, key=lambda c: c.voltage) for k, v in out.items()}


def model_of(c, name):
    """The model of this curve: name, or the one that was saved with it"""
    if name != OWN:
        return name
    f = c.raw.fits[OWN]
    return f"SNNG:{f.p['m']:g}" if f.model == "SNNG" and "m" not in f.err else f.model


def tables(items, name):
    """Sheets for Excel and Origin. items: [(legend text, Curve), ...], name: model, OWN or None"""
    if name == OWN:                                            # saved curves can have different models: their parameters stand side by side
        groups = {}
        for x in items:
            groups.setdefault(model_of(x[1], name), []).append(x)
        parts = [dict(_tables(v, k)) for k, v in groups.items()]
        return [(s, [c for p in parts for c in p.get(s, [])]) for s in ("Normalized", "Fit", "Parameters") if any(s in p for p in parts)]
    return _tables(items, name)


def _tables(items, name):
    data, lines, pars = [], [], []
    grid = np.logspace(*np.log10(span([c for _, c in items])), 400)
    for label, c in items:
        ts, slope = slopes(c.t, c.y)
        data += [("Write width", "s", label, c.t), ("Normalized polarization", "", label, c.y),
                 ("Write width", "s", label, ts), ("df/dlog t", "", label, slope)]
        if name and (f := c.fit(name)):
            text = f"{label}, {name_of(name)}"
            lines += [("Time", "s", text, grid), ("Normalized polarization, fit", "", text, model(f, grid)), ("df/dlog t, fit", "", text, rate(f, grid))]
            if f.model == "SNNG" and f.sure:
                lines.append(("Nucleation rate / highest rate", "", text, nucleation(f, grid)))
            if name == "NLS":
                lines.append(("F(log t0)", "", text, lorentz(np.log10(grid), f.p["z"], f.p["w"])))
    out = [("Normalized", data)]
    if not name:
        return out
    if lines:
        out.append(("Fit", lines))
    samples = {}
    for _, c in items:
        if c.fit(name):
            samples.setdefault(c.sample, []).append(c)
    for sample, cs in samples.items():
        cs.sort(key=lambda c: np.inf if c.voltage is None else c.voltage)
        text, fits = f"{sample}, {name_of(name)}", [c.fit(name) for c in cs]
        cols = [("Write voltage", "V", [np.nan if c.voltage is None else c.voltage for c in cs])]
        if kind(name) == "SNNG":
            cols += [("m", "", [f.p["m"] for f in fits])] + ([] if ":" in name else [("m error", "", [f.err["m"] for f in fits])])
            for q, long in (("peak", "t peak"), ("imp", "t impingement")):
                cols += [(long, "s", [10 ** f.p[q] for f in fits]), (f"log {long} error", "decades", [f.err[q] for f in fits])]
        else:
            z = "t1" if name == "NLS" else "t0"
            cols += [("n", "", [f.p["n"] for f in fits])] + ([("n error", "", [f.err["n"] for f in fits])] if name == "KAIn" else [])
            cols += [(z, "s", [f.t0 for f in fits]), (f"log {z} error", "decades", [f.err["z"] for f in fits])]
        if name == "NLS":
            cols += [("w", "decades", [f.p["w"] for f in fits]), ("w error", "decades", [f.err["w"] for f in fits]),
                     ("FWHM of F = 2w", "decades", [2 * f.p["w"] for f in fits])]
        cols += [("FWHM of df/dlog t", "decades", [f.fwhm for f in fits]), ("R²", "", [f.r2 for f in fits])]
        pars += [(n, u, text, np.array(v, float)) for n, u, v in cols]
    return [*out, ("Parameters", pars)] if pars else out


def views(name, curves):
    """[(key, menu), ...] of the plots that this model has, or that all saved curves have"""
    models = {kind(model_of(c, name)) for c in curves} if name == OWN else {kind(name)} if name else set()
    only = lambda m: models == {m}
    fits = {"F": only("NLS"), "w2": only("NLS"), "N": only("SNNG"), "fwhm": bool(models)}
    volts = len({c.voltage for c in curves if c.voltage is not None}) > 0
    return [(k, text) for k, text in VIEWS if fits.get(k, True) and (volts or k not in ("fwhm", "w2"))]


def name_of(name):
    if name == OWN:
        return "saved fits"
    text = next(b for k, b, _ in MODELS if k == kind(name))
    return text + (f", m = {float(name.split(':')[1]):g}" if ":" in name else "")
