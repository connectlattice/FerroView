# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""Drawing functions shared by the screen and by the exported figures."""
from __future__ import annotations

from dataclasses import dataclass, field as _field

import matplotlib
import numpy as np
from matplotlib import font_manager
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from matplotlib.textpath import TextPath
from matplotlib.ticker import AutoMinorLocator, LogLocator, MaxNLocator, MultipleLocator

from fe_colors import PALETTES, curve_colors
import fe_fit as ff
import fe_iv as iv
import fe_kinetics as fk
import fe_split as ks
from fe_core import CV_QUANTITIES, ENDURANCE, curve_name, pulse_train, pulse_vs_time

BLUE, RED, INK = "#1F5FA8", "#C4401F", "#1E2329"
PULSE, GAP = "#EEF0F3", "#E3D8EA"      # shading in the pulse trains

_installed = {f.name for f in font_manager.fontManager.ttflist}
_chinese = [f for f in ("Microsoft YaHei", "DengXian", "SimHei", "PingFang SC", "Hiragino Sans GB", "Noto Sans CJK SC", "Noto Sans CJK JP",
                        "WenQuanYi Zen Hei") if f in _installed][:1]
matplotlib.rcParams["font.family"] = ["sans-serif", *_chinese]      # the second one only for letters that the first one does not have
matplotlib.rcParams["font.sans-serif"] = [
    f for f in ("Arial", "Helvetica", "Liberation Sans", "DejaVu Sans") if f in _installed]
matplotlib.rcParams["mathtext.default"] = "regular"
matplotlib.rcParams["axes.unicode_minus"] = True
matplotlib.rcParams["svg.fonttype"] = "none"   # text stays editable
matplotlib.rcParams["pdf.fonttype"] = 42

LAB_E, LAB_P, LAB_J = "E (MV/cm)", "P (µC/cm²)", "J (A/cm²)"


@dataclass
class Axis:
    """User settings of one axis, in base units (s, V, A, MV/cm ...). None = automatic."""
    lo: float | None = None
    hi: float | None = None
    step: float | None = None
    minor: int = 0             # minor ticks between two major ticks
    alt: bool = False          # the other scale: log for J, linear for cycles


@dataclass
class Style:
    """Defaults for exported figures."""
    width_mm: float = 80
    height_mm: float = 60
    label_pt: float = 18
    tick_pt: float = 12
    frame_lw: float = 2
    line_lw: float = 1.5
    dpi: int = 600
    fmt: str = "tiff"
    p_color: str = BLUE       # polarization
    j_color: str = RED        # current
    a_color: str = RED        # P (or N) pulse in the pulse comparison
    b_color: str = BLUE       # U (or D) pulse
    tan_log: bool = False     # tan δ on a log scale
    cv_x: str = "V"           # C-V plots against "V" or "E"
    axes: dict = _field(default_factory=dict)      # axis name: Axis

    @property
    def size_in(self):
        return self.width_mm / 25.4, self.height_mm / 25.4


SCREEN = Style(label_pt=12, tick_pt=10, frame_lw=1.2, line_lw=1.6)
SCREEN_MID = Style(label_pt=11, tick_pt=9.5, frame_lw=1.1, line_lw=1.4)
SCREEN_SMALL = Style(label_pt=9, tick_pt=8, frame_lw=1.0, line_lw=1.2)


def _dress(ax, st: Style, xlabel, ylabel, ycolor=INK, nx=5, ny=5):
    for sp in ax.spines.values():
        sp.set_linewidth(st.frame_lw)
        sp.set_color(INK)
    ax.tick_params(labelsize=st.tick_pt, width=st.frame_lw * 0.75, length=max(3, st.tick_pt * 0.35),
                   direction="in", color=INK)
    ax.tick_params(axis="y", labelcolor=ycolor)
    ax.set_axisbelow(False)          # ticks stay visible on shaded areas
    ax.set_xlabel(xlabel, fontsize=st.label_pt, color=INK, labelpad=2)
    ax.set_ylabel(ylabel, fontsize=st.label_pt, color=ycolor, labelpad=2)
    ax.xaxis.set_major_locator(MaxNLocator(nx, steps=[1, 2, 2.5, 5, 10]))
    ax.yaxis.set_major_locator(MaxNLocator(ny, steps=[1, 2, 2.5, 5, 10]))


def _symmetric(ax, *arrays, axis="y", pad=1.12):
    m = max((abs(a).max() for a in arrays if a.size), default=1) * pad or 1
    (ax.set_ylim if axis == "y" else ax.set_xlim)(-m, m)


def _apply(ax, which, name, unit, st: Style, factor=1.0):
    """Range, increment and minor ticks chosen by the user. factor: base unit to shown unit."""
    # remembered, so the axis window can show and read the current range
    ax.fv_axes = {**getattr(ax, "fv_axes", {}), which: (name, unit, factor)}
    a = st.axes.get(name)
    if not a:
        return
    get, put = (ax.get_xlim, ax.set_xlim) if which == "x" else (ax.get_ylim, ax.set_ylim)
    lo, hi = get()
    lo = a.lo * factor if a.lo is not None else lo
    hi = a.hi * factor if a.hi is not None else hi
    log = (ax.get_xscale() if which == "x" else ax.get_yscale()) == "log"
    if lo < hi and not (log and lo <= 0):
        put(lo, hi)
    axis = ax.xaxis if which == "x" else ax.yaxis
    if log:
        return
    lo, hi = get()
    if a.step and (hi - lo) / (a.step * factor) <= 100:
        axis.set_major_locator(MultipleLocator(a.step * factor))
    if a.minor:
        axis.set_minor_locator(AutoMinorLocator(a.minor + 1))
        ax.tick_params(axis=which, which="minor", direction="in", width=st.frame_lw * 0.6,
                       length=max(2, st.tick_pt * 0.2), color=INK)


def _band(ax, a, b, color):
    """Shaded part of the time axis. Remembered for Origin, which gets lines at its ends"""
    ax.axvspan(a, b, color=color, lw=0, zorder=0)
    ax.fv_bands = [*getattr(ax, "fv_bands", ()), (a, b)]


def _is_log(st, name):
    return bool(st.axes.get(name) and st.axes[name].alt)


def _log_range(ax, st, *arrays):
    """Switch to a log axis with a range that is not ruled by noise near zero."""
    y = np.abs(np.concatenate([a for a in arrays if a.size]))
    y = y[y > 0]
    ax.set_yscale("log")
    if y.size:
        top = y.max()
        ax.set_ylim(max(np.percentile(y, 2) / 2, top * 1e-6), top * 2)
    ax.tick_params(axis="y", which="both", direction="in", color=INK)
    ax.tick_params(axis="y", which="major", width=st.frame_lw * 0.75, length=max(3, st.tick_pt * 0.35),
                   labelsize=st.tick_pt)
    ax.tick_params(axis="y", which="minor", width=st.frame_lw * 0.5, length=max(2, st.tick_pt * 0.2))


def draw_loop(ax, r, st: Style, show="both", markers=False):
    """P-E and/or J-E of one measurement. Both zeros sit at the same height."""
    mk = dict(marker="o", markersize=st.line_lw * 2, markevery=max(1, r.E_pos.size // 40)) if markers else {}
    compact = st.width_mm < 120 and st.label_pt > 14
    n = 3 if compact else 5

    log = _is_log(st, "J")
    lab_j = "|J| (A/cm²)" if log else LAB_J

    def plot(a, y1, y2, color):
        a.plot(r.E_pos, y1, color=color, lw=st.line_lw, gid="loop", **mk)
        a.plot(r.E_neg, y2, color=color, lw=st.line_lw, gid="loop", **mk)
        _symmetric(a, y1, y2)

    def current(a, xlabel, color):
        if log:
            plot(a, np.abs(r.J_pos), np.abs(r.J_neg), st.j_color)
        else:
            plot(a, r.J_pos, r.J_neg, st.j_color)
        _dress(a, st, xlabel, lab_j, color, nx=n + 1, ny=n + 1)
        if log:
            _log_range(a, st, r.J_pos, r.J_neg)
        _apply(a, "y", "J", "A/cm²", st)

    if show == "J":
        current(ax, LAB_E, INK)
    else:
        plot(ax, r.P_pos, r.P_neg, st.p_color)
        _dress(ax, st, LAB_E, LAB_P, st.p_color if show == "both" else INK, nx=n + 1, ny=n + 1)
        _apply(ax, "y", "P", "µC/cm²", st)
        if show == "both":
            ax2 = ax.twinx()
            current(ax2, "", st.j_color)
            ax2.yaxis.set_label_position("right")
    _symmetric(ax, r.E_pos, r.E_neg, axis="x", pad=1.05)
    _apply(ax, "x", "E", "MV/cm", st)


def draw_overlay(ax, items, st: Style, quantity="P", looks=None):
    """items: [(label, Result), ...] on one pair of axes. looks: [(color, line style), ...]"""
    looks = looks or curve_colors(PALETTES["Default"], len(items))
    log = _is_log(st, "J")
    f = np.abs if log else (lambda v: v)
    lab_j = "|J| (A/cm²)" if log else LAB_J
    n = 4 if st.label_pt > 14 else 5

    def limits(a, name, arrays):
        if name == "J" and log:
            _log_range(a, st, *arrays)
        _apply(a, "y", name, "A/cm²" if name == "J" else "µC/cm²", st)

    main = "J" if quantity == "J" else "P"
    ys, xs = [], []
    for i, (label, r) in enumerate(items):
        y1, y2 = (r.P_pos, r.P_neg) if main == "P" else (f(r.J_pos), f(r.J_neg))
        c, ls = looks[i]
        ax.plot(r.E_pos, y1, color=c, ls=ls, lw=st.line_lw, label=label, gid=f"loop{i}")
        ax.plot(r.E_neg, y2, color=c, ls=ls, lw=st.line_lw, gid=f"loop{i}")
        ys += [y1, y2]
        xs += [r.E_pos, r.E_neg]
    _symmetric(ax, *ys)
    _dress(ax, st, LAB_E, lab_j if main == "J" else LAB_P, nx=n, ny=n)
    limits(ax, main, ys)
    if quantity == "both":          # P solid on the left, J dashed on the right, one color per file
        ax2 = ax.twinx()
        for i, (label, r) in enumerate(items):
            for x, y in ((r.E_pos, r.J_pos), (r.E_neg, r.J_neg)):
                ax2.plot(x, f(y), color=looks[i][0], ls=(0, (4, 1.5)), lw=st.line_lw * 0.75, label=f"_{label}", gid=f"loop{i}")
        js = [r.J for _, r in items]
        _symmetric(ax2, *js)
        _dress(ax2, st, "", lab_j + (" - - -" if st.label_pt <= 14 else ""), nx=n, ny=n)
        limits(ax2, "J", js)
        ax2.yaxis.set_label_position("right")
    _symmetric(ax, *xs, axis="x", pad=1.05)
    _apply(ax, "x", "E", "MV/cm", st)


def _text_width(text, size):
    return TextPath((0, 0), text or " ", size=size, prop=FontProperties()).get_extents().width


def _occupied(axes, nx=160, ny=120):
    """Running count of the plot cells that a curve passes through."""
    grid = np.zeros((nx + 1, ny + 1))
    f = np.linspace(0, 1, 8)[:, None, None]
    for ax in axes:
        for line in ax.get_lines():
            xy = np.column_stack([np.asarray(v, float) for v in line.get_data()])
            if not len(xy):
                continue
            if len(xy) == 1:                             # a single point counts too
                xy = np.repeat(xy, 2, axis=0)
            with np.errstate(all="ignore"):
                p = ax.transLimits.transform(ax.transScale.transform(xy)) * (nx, ny)
            p = (p[:-1] * (1 - f) + p[1:] * f).reshape(-1, 2)
            p = p[np.isfinite(p).all(axis=1)].astype(int)
            p = p[((p >= 0) & (p < (nx, ny))).all(axis=1)]
            grid[p[:, 0] + 1, p[:, 1] + 1] = 1
    return grid.cumsum(0).cumsum(1), nx, ny


def _free_spot(count, w, h, mx, my, any_spot=False):
    """Lower left corner of an empty place of size w x h (plot fractions), nearest to a corner; or None.
    any_spot: when nothing is empty, take the place with the fewest curves."""
    grid, nx, ny = count
    if w + 2 * mx > 1 or h + 2 * my > 1:
        return None
    x, y = np.meshgrid(np.linspace(mx, 1 - w - mx, 40), np.linspace(my, 1 - h - my, 40), indexing="ij")

    def cell(v, n):
        return np.clip(v * n, 0, n).astype(int)
    i0, i1 = cell(x - mx * 0.7, nx), np.minimum(cell(x + w + mx * 0.7, nx) + 1, nx)
    j0, j1 = cell(y - my * 0.7, ny), np.minimum(cell(y + h + my * 0.7, ny) + 1, ny)
    hits = grid[i1, j1] - grid[i0, j1] - grid[i1, j0] + grid[i0, j0]
    if hits.min() > 0 and not any_spot:
        return None
    far = np.minimum(x, 1 - w - x) + np.minimum(y, 1 - h - y) - 0.001 * y     # equal corners: take the top one
    far[hits > hits.min()] = np.inf
    k = np.unravel_index(np.argmin(far), far.shape)
    return x[k], y[k]


def legend_inside(axes, w_pt, h_pt, st: Style):
    """Legend inside the plot without covering a curve.

    axes: the axes and, with two y axes, its twin. Takes the largest text that fits in an
    empty place; when there is none, the y range grows to make room above the curves.
    """
    handles, labels = axes[0].get_legend_handles_labels()
    n = len(labels)
    unit = max(_text_width(t, 10) for t in labels) / 10       # width of the longest name at 1 pt
    mx, my = 5 / w_pt, 5 / h_pt

    def size(fs, cols):
        return ((cols * (unit + 2.1) + (cols - 1) * 0.8 + 0.4) * fs / w_pt,
                (-(-n // cols) * 1.24 + 0.4) * fs / h_pt)

    count, spot = _occupied(axes), None
    top = max(6.0, round(st.tick_pt * 0.85 * 2) / 2)
    for fs in np.arange(top, 5.9, -0.5):
        for cols in (1, 2, 3):
            if cols <= n:
                spot = _free_spot(count, *size(fs, cols), mx, my)
            if spot:
                break
        if spot:
            break
    fixed = any(st.axes.get(ax.fv_axes["y"][0]) and st.axes[ax.fv_axes["y"][0]].hi is not None for ax in axes)
    if not spot and fixed:                                   # the user's range is not changed
        for fs in np.arange(6, 3.9, -0.5):
            for cols in (1, 2, 3):
                spot = spot or _free_spot(count, *size(fs, cols), mx, my, any_spot=True)
            if spot:
                cols = next(c for c in (1, 2, 3) if _free_spot(count, *size(fs, c), mx, my, any_spot=True))
                break
    if not spot:
        for fs in np.arange(min(top, 8), 3.9, -0.5):
            cols = max([c for c in range(1, min(n, 8) + 1) if size(fs, c)[0] + 2 * mx <= 1], default=1)
            if size(fs, cols)[1] <= 0.36:
                break
        w, h = size(fs, cols)
        room = min(0.6, h + 2.2 * my)
        for ax in axes:                                  # same factor for both, so the zeros stay level
            lo, hi = ax.get_ylim()
            if ax.get_yscale() == "log":
                ax.set_ylim(lo, lo * (hi / lo) ** (0.95 / (1 - room)))
            else:
                ax.set_ylim(lo, lo + (hi - lo) * 0.95 / (1 - room))     # the curves end at 95 %
        spot = mx, 1 - h - my
    leg = axes[-1].legend(handles, labels, loc="lower left", bbox_to_anchor=spot, fontsize=fs, ncols=cols,
                          borderaxespad=0, borderpad=0.2, labelspacing=0.22, handlelength=1.5, handletextpad=0.5,
                          columnspacing=0.8, framealpha=0.75, facecolor="white", edgecolor="none", fancybox=False)
    leg.set_in_layout(False)
    return leg


def draw_endurance(ax, items, st: Style, quantity="Pr", looks=None):
    """One quantity against cycles. items: [(legend text, Endurance), ...]
    Filled points: first curve (Pr+ ...); open points: second curve (Pr− ...)."""
    _, _, lab, unit, curves, by_sign = next(q for q in ENDURANCE if q[0] == quantity)
    looks = looks or curve_colors(PALETTES["Default"], len(items))
    size = st.line_lw * 2.6 + 1
    linear = bool(st.axes.get("fm_N") and st.axes["fm_N"].alt)
    seen = []
    for (label, r), (color, ls) in zip(items, looks):
        for k, name in enumerate(curves):
            if name not in r.series:
                continue
            cycles = r.cycles if linear else r.shown_cycles                   # 0 cycles stands at 0.1 on the log axis
            ok = np.isfinite(r.series[name]) & ((cycles > 0) | linear)
            text = curve_name(name) if len(items) == 1 and len(curves) > 1 else label
            ax.plot(cycles[ok], r.series[name][ok], color=color, ls=ls, lw=st.line_lw, marker="o", ms=size,
                    mew=st.line_lw * 0.8, mfc=color if k == 0 else "white",
                    label=text if k == 0 or len(items) == 1 else f"_{label}, {curve_name(name)}")
            seen.append(cycles[ok])
    if len(items) > 1 and not by_sign:
        for k, name in enumerate(curves):
            ax.plot([], [], color=INK, ls="", marker="o", ms=size, mfc=INK if k == 0 else "white",
                    label=name)
    ax.margins(y=0.1)
    if not linear:
        ax.set_xscale("log")
    n = 4 if st.label_pt > 14 else 6
    _dress(ax, st, "Cycles", lab + (f" ({unit})" if unit else ""), nx=n if linear else 5, ny=n)
    if not linear:
        ax.xaxis.set_major_locator(LogLocator(numticks=n + 2))
        ax.tick_params(axis="x", which="minor", direction="in", width=st.frame_lw * 0.5, length=max(2, st.tick_pt * 0.2))
        x = np.concatenate(seen) if seen else np.array([1.0])
        if x.size:
            ax.set_xlim(x.min() / 1.7, x.max() * 1.7)
    _apply(ax, "x", "fm_N", "", st)
    _apply(ax, "y", f"fm_{quantity}", unit, st)


def draw_cv(ax, items, st: Style, quantity="C", looks=None):
    """Sweep of one quantity. quantity "eps+tan": permittivity (left) and tan δ (right, dashed)."""
    looks = looks or curve_colors(PALETTES["Default"], len(items))
    n = 4 if st.label_pt > 14 else 6
    two = quantity == "eps+tan"

    def one(a, q, dashed, color):
        _, _, lab, unit = next(x for x in CV_QUANTITIES if x[0] == q)
        log = q == "tan" and st.tan_log
        for (label, r), (c, ls) in zip(items, looks):
            if q not in r.series:
                continue
            y = r.series[q]
            y = np.where(y > 0, y, np.nan) if log else y
            a.plot(r.V if st.cv_x == "V" else r.E, y, color=color or c, ls=(0, (4, 1.5)) if dashed else ls,
                   lw=st.line_lw, marker="o", ms=st.line_lw * 1.6 + 0.6, mfc="white" if dashed else None,
                   mew=st.line_lw * 0.6, label=label)
        a.margins(x=0.03, y=0.08)
        _dress(a, st, ("V (V)" if st.cv_x == "V" else LAB_E) if not dashed else "",
               lab + (f" ({unit})" if unit else ""), color or INK, nx=n, ny=n)
        if log:
            a.set_yscale("log")
            a.tick_params(axis="y", which="minor", direction="in", width=st.frame_lw * 0.5,
                          length=max(2, st.tick_pt * 0.2), color=INK)
        a.autoscale_view()
        if not dashed:
            _apply(a, "x", f"cv_{st.cv_x}", "V" if st.cv_x == "V" else "MV/cm", st)
        _apply(a, "y", f"cv_{q}", unit, st)

    if not two:
        one(ax, quantity, False, None)
        return
    single = len(items) == 1             # one file: color by quantity; several: color by file
    one(ax, "eps", False, st.p_color if single else None)
    if any("tan" in r.series for _, r in items):
        ax2 = ax.twinx()
        one(ax2, "tan", True, st.j_color if single else None)
        ax2.yaxis.set_label_position("right")


def draw_kinetics(ax, items, st: Style, quantity="dQ", looks=None):
    """Switched charge, polarization or fraction against the write width. items: [(legend text, Kinetics), ...]"""
    _, _, lab, unit = next(q for q in fk.QUANTITIES if q[0] == quantity)
    looks = looks or curve_colors(PALETTES["Default"], len(items))
    size, n = st.line_lw * 2.6 + 1, 4 if st.label_pt > 14 else 6
    lo, hi, top = [], [], [0]
    for (label, r), (color, ls) in zip(items, looks):
        if quantity not in r.series:
            continue
        y, bad = r.series[quantity], np.array([p.bad for p in r.pulses])
        ax.plot(r.width, y, color=color, ls=ls, lw=st.line_lw * 0.7, label=f"_{label}, line")
        for part, face in ((~bad, color), (bad, "white")):
            ax.plot(r.width[part], y[part], ls="", marker="o", ms=size, mec=color, mfc=face, mew=st.line_lw * 0.8,
                    label=label if face == color else f"_{label}, clipped current")
        lo.append(r.width.min()), hi.append(r.width.max()), top.append(np.max(y))
    ax.set_xscale("log")
    lab = "$P_{sw}$" if lab == "Psw" else lab
    _dress(ax, st, "Write width (s)", lab + (f" ({unit})" if unit else ""), ny=n)
    decades = np.log10(max(hi, default=1) / min(lo, default=0.1))
    ax.xaxis.set_major_locator(LogLocator(numticks=max(4, min(n + 1, int(decades) + 2))))
    ax.tick_params(axis="x", which="minor", direction="in", width=st.frame_lw * 0.5, length=max(2, st.tick_pt * 0.2))
    if lo:
        ax.set_xlim(min(lo) / 2, max(hi) * 2)
    ax.set_ylim(0, max(top) * 1.1 or 1)
    _apply(ax, "x", "kin_w", "s", st)
    _apply(ax, "y", f"kin_{quantity}", unit, st)


def draw_reads(ax, r, st: Style, view="diff", looks=None):
    """The reads after every write pulse, colored by write width. looks: one per pulse. At most 7 widths in the legend."""
    nx, ux, fx, ny, uy, fy, curves, second = fk.curves(r, view)
    looks = looks or curve_colors(PALETTES["Viridis"], len(curves), True)
    k = len(curves)
    named = set(np.unique(np.linspace(0, k - 1, min(k, 6 if second is None else 5)).round().astype(int)))
    lw = st.line_lw * (0.75 if k > 12 else 1)
    for i, ((p, x, y), (color, ls)) in enumerate(zip(curves, looks)):
        ax.plot(x * fx, y * fy, color=color, ls=ls, lw=lw, label=("" if i in named else "_") + ks.show_width(p.width))
    if second is not None:
        ax.plot(second[0] * fx, second[1] * fy, color=INK, ls=(0, (4, 1.5)), lw=st.line_lw, label="Read 2")
    n = 4 if st.label_pt > 14 else 6
    ax.margins(x=0, y=0.06)
    _dress(ax, st, f"{nx} ({ux})", f"{ny} ({uy})", nx=n, ny=n)
    ax.autoscale_view()
    if view != "diffV":
        ax.set_xlim(0, max(x[-1] for _, x, _ in curves) * fx)
    _apply(ax, "x", "kin_V" if view == "diffV" else "kin_t", ux, st, fx)
    _apply(ax, "y", f"kin_{view.rstrip('V')}", uy, st, fy)


def draw_waveform(ax, runs, st: Style, field="V", channel="both", from_zero=False, looks=None):
    """Voltage or current as saved. runs: [(legend text, Waveform), ...]. One run: channel 1 and 2 in two colors, and gray
    where nothing was saved. Several runs: one color per run, averaged, because millions of points cannot be drawn."""
    one = len(runs) == 1
    shift = [w.t[0] if from_zero else 0.0 for _, w in runs]
    end = max(w.t[-1] - s for (_, w), s in zip(runs, shift))
    ft, ut = (1e6, "µs") if end < 1e-3 else _time_unit(max(end, 5e-3))
    lines, length = [], end - min(w.t[0] - s for (_, w), s in zip(runs, shift))
    for i, ((label, w), s) in enumerate(zip(runs, shift)):
        data, other = (w.V, w.I)[field == "I"], next((c for c in "21" if c != w.drive and c in w.I), w.drive)
        if one:
            chs = [c for c in data if channel == "both" or c == (w.drive if field == "V" else channel)] or list(data)[:1]
        else:
            chs = [w.drive if field == "V" else channel if channel in data else other]
        for c in chs:
            t, y = fk.segments(w, data[c], None if one else 400)
            color, ls = ((st.p_color if c == "1" else st.j_color), "-") if one else looks[i]
            lines.append((t - s, y, color, ls, f"Ch{c}" if one else label))
        if one:
            for a, b in w.gaps:
                _band(ax, (a - s) * ft, (b - s) * ft, PULSE)
                if field == "V" and b - a > 0.15 * length:
                    ax.text(((a + b) / 2 - s) * ft, 0.5, "not saved", transform=ax.get_xaxis_transform(), ha="center",
                            va="center", fontsize=st.tick_pt * 0.9, color="#5B6470", clip_on=True)
    fy, uy = (1, "V") if field == "V" else _current_unit(np.concatenate([y for _, y, *_ in lines]))
    named = set(np.unique(np.linspace(0, len(lines) - 1, min(len(lines), 6)).round().astype(int)))
    ax.axhline(0, color="#8D95A0", lw=0.8, zorder=1, label="_Zero")
    for i, (t, y, color, ls, label) in enumerate(lines):
        ax.plot(t * ft, y * fy, color=color, ls=ls, lw=st.line_lw * (1 if len(lines) <= 12 else 0.75),
                label=label if i in named else f"_{label}")
    ax.margins(x=0.02, y=0.08)
    n = 4 if st.label_pt > 14 else 6
    _dress(ax, st, f"Time ({ut})", f"{field} ({uy})", nx=n, ny=n)
    _apply(ax, "x", "kin_wt", ut, st, ft)
    _apply(ax, "y", f"kin_w{field}", uy, st, fy)


def draw_iv(ax, items, st: Style, view="logJ", looks=None):
    """DC sweeps. items: [(legend text, fe_iv.IV), ...]"""
    _, _, lab, unit, x_is, log = next(v for v in iv.VIEWS if v[0] == view)
    looks = looks or curve_colors(PALETTES["Default"], len(items))
    n, xs, ys = 4 if st.label_pt > 14 else 6, [], []
    for (label, r), (color, ls) in zip(items, looks):
        if (xy := iv.series(r, view)) is None:
            continue
        x, y = xy
        if log:                                      # the current goes through 0 there: a gap instead of a spike to nowhere
            y = np.where(y > 0, y, np.nan)
        ax.plot(x, y, color=color, ls=ls, lw=st.line_lw, label=label)
        xs.append(x), ys.append(y[np.isfinite(y)])
    _dress(ax, st, "V (V)" if x_is == "V" else LAB_E, f"{lab} ({unit})", nx=n, ny=n)
    if xs:
        lo, hi = min(x.min() for x in xs), max(x.max() for x in xs)
        ax.set_xlim(lo - 0.03 * (hi - lo), hi + 0.03 * (hi - lo))
        y = np.concatenate(ys)
        if log and y.size:
            ax.set_yscale("log")
            lo, hi = max(np.percentile(y, 0.5) / 3, y.max() * 1e-14), y.max() * 5
            ax.set_ylim(lo, hi)
            ax.yaxis.set_major_locator(LogLocator(numticks=max(4, min(n + 2, int(np.log10(hi / lo)) + 2))))
            ax.tick_params(axis="y", which="major", direction="in", width=st.frame_lw * 0.75, length=max(3, st.tick_pt * 0.35), labelsize=st.tick_pt)
            ax.tick_params(axis="y", which="minor", direction="in", width=st.frame_lw * 0.5, length=max(2, st.tick_pt * 0.2))
        elif y.size:
            lo, hi = min(y.min(), 0), max(y.max(), 0)
            ax.set_ylim(lo - 0.06 * (hi - lo), hi + 0.06 * (hi - lo) or 1)
    _apply(ax, "x", f"iv_{x_is}", "V" if x_is == "V" else "MV/cm", st)
    _apply(ax, "y", f"iv_{view}", unit, st)


def iv_figure(items, st: Style, view="logJ", looks=None) -> Figure:
    return _single(st, lambda ax: draw_iv(ax, items, st, view, looks))


def _short_if(st, text, short):
    """The short form when the text is longer than the axis of a small figure with large letters"""
    return short if _text_width(text, st.label_pt) > 0.72 * st.height_mm / 25.4 * 72 else text


def draw_fit(ax, items, st: Style, view="fit", name=None, looks=None):
    """Fitting tab. items: [(legend text, fe_fit.Curve), ...], name: model or None, view: see fe_fit.VIEWS
    Measured data are symbols, fits are always solid lines."""
    looks = looks or curve_colors(PALETTES["Default"], len(items))
    n = 4 if st.label_pt > 14 else 6
    if view in ("fwhm", "w2"):
        groups = {k: [(c.voltage, f.fwhm if view == "fwhm" else 2 * f.p["w"]) for c in v if (f := c.fit(name))] for k, v in ff.by_sample(items, name).items()}
        groups = {k: v for k, v in groups.items() if v}
        colors = [(st.p_color, "-")] if len(groups) == 1 else curve_colors(PALETTES["Default"], len(groups))
        for (sample, v), (color, _), m in zip(groups.items(), colors, "osD^vP*X" * 9):
            ax.plot(*zip(*v), color=color, lw=st.line_lw * 0.7, marker=m, ms=st.line_lw * 2.6 + 1, label=sample)
        top = max((y for v in groups.values() for _, y in v), default=1)
        if view == "fwhm":
            ax.axhline(ff.FWHM_KAI2, color="#5B6470", ls=(0, (4, 1.5)), lw=st.line_lw * 0.7, zorder=1, label="KAI, n = 2")
            top = max(top, ff.FWHM_KAI2)
        volts = [x for v in groups.values() for x, _ in v] or [0]
        pad = 0.12 * np.ptp(volts) or 0.5
        _dress(ax, st, "Voltage (V)", _short_if(st, "FWHM (decades)", "FWHM (dec)") if view == "fwhm" else "2w (decades)", nx=n, ny=n)
        ax.set_xlim(min(volts) - pad, max(volts) + pad)
        ax.set_ylim(0, top * 1.25)
        _apply(ax, "x", "fit_V", "V", st)
        _apply(ax, "y", f"fit_{view}", "decades", st)
        return
    lo, hi = ff.span([c for _, c in items])
    t, top = np.logspace(np.log10(lo), np.log10(hi), 400), [0]
    for (label, c), (color, _) in zip(items, looks):
        f = c.fit(name) if name else None
        if view == "N":                              # only where the curve fixes the time of the peak
            f = f if f and f.sure else None
        x, y = (c.t, c.y) if view == "fit" else ff.slopes(c.t, c.y) if view == "rate" else ([], [])
        if len(x):
            ax.plot(x, y, ls="", marker="o", ms=st.line_lw * 1.9 + 1, mec=color, mfc=color if view == "fit" else "white", mew=st.line_lw * 0.5, label=label)
            top.append(np.max(y))
        if f:
            y = ff.model(f, t) if view == "fit" else ff.rate(f, t) if view == "rate" else ff.nucleation(f, t) if view == "N" else ff.lorentz(np.log10(t), f.p["z"], f.p["w"])
            ax.plot(t, y, color=color, ls="-", lw=st.line_lw, zorder=3, label=label if view in ("F", "N") else f"_{label}, {ff.name_of(name)}")
            top.append(np.max(y))
    ax.set_xscale("log")
    _dress(ax, st, "$t_0$ (s)" if view == "F" else "t (s)", {
        "fit": _short_if(st, "Normalized polarization", "$P$ / $P_{last}$"), "rate": "df/dlog t", "N": _short_if(st, "Nucleation rate", "Nucl. rate")}.get(view, _short_if(st, "Distribution function", "F(log $t_0$)")), ny=n)
    ax.xaxis.set_major_locator(LogLocator(numticks=max(4, min(n + 1, int(np.log10(hi / lo)) + 2))))
    ax.tick_params(axis="x", which="minor", direction="in", width=st.frame_lw * 0.5, length=max(2, st.tick_pt * 0.2))
    ax.set_xlim(lo, hi)
    if view == "fit":
        ax.set_ylim(min(-0.05, min(c.y.min() for _, c in items) * 1.1), max(top) * 1.08)
        ax.set_yticks(np.arange(0, max(top) * 1.08, 0.2 if max(top) < 1.6 else 0.5))
    else:
        ax.set_ylim(0, max(top) * 1.12 or 1)
    _apply(ax, "x", "fit_t", "s", st)
    _apply(ax, "y", f"fit_{view}", "", st)


def fit_figure(items, st: Style, view="fit", name=None, looks=None) -> Figure:
    return _single(st, lambda ax: draw_fit(ax, items, st, view, name, looks))


def waveform_figure(runs, st: Style, field="V", **kw) -> Figure:
    return _single(st, lambda ax: draw_waveform(ax, runs, st, field, **kw))


def kinetics_figure(items, st: Style, quantity="dQ", looks=None) -> Figure:
    return _single(st, lambda ax: draw_kinetics(ax, items, st, quantity, looks))


def reads_figure(r, st: Style, view="diff", looks=None) -> Figure:
    return _single(st, lambda ax: draw_reads(ax, r, st, view, looks))


def cv_figure(items, st: Style, quantity="C", looks=None) -> Figure:
    return _single(st, lambda ax: draw_cv(ax, items, st, quantity, looks))


def _single(st, draw):
    """One panel of the exact size, with the legend inside if there is more than one curve."""
    fig = Figure(figsize=st.size_in)
    ax = fig.add_axes([0, 0, 1, 1])
    draw(ax)
    w, h = (v * 72 for v in st.size_in)
    _place(fig.axes, w, h, st)
    if has_legend(ax):
        box = ax.get_position()
        legend_inside(fig.axes, box.width * w, box.height * h, st)
        _place(fig.axes, w, h, st)
    return fig


def endurance_figure(items, st: Style, quantity="Pr", looks=None) -> Figure:
    return _single(st, lambda ax: draw_endurance(ax, items, st, quantity, looks))


def has_legend(ax):
    """A single unnamed curve needs no legend."""
    return len(ax.get_legend_handles_labels()[1]) > 1


def _time_unit(t_end):
    return (1e6, "µs") if t_end < 5e-3 else (1e3, "ms") if t_end < 5 else (1, "s")


def _current_unit(y):
    m = np.nanmax(np.abs(y)) if y.size else 0
    return (1e3, "mA") if m >= 1e-4 else (1e6, "µA") if m >= 1e-7 else (1e9, "nA")


def charge_unit(y):
    """For charge in µC"""
    m = np.nanmax(np.abs(y)) if y.size else 0
    return (1, "µC") if m >= 1 else (1e3, "nC") if m >= 1e-4 else (1e6, "pC")


def _train(ax, table, field, names, st, width_s, delay_s):
    t, y, regions = pulse_train(table, field, 5 if field == "V" else 4, width_s, delay_s)
    ft, ut = _time_unit(t[-1])
    fy, uy = (1, "V") if field == "V" else _current_unit(y)
    y = y * fy
    lo, hi = np.nanmin(y), np.nanmax(y)
    span = (hi - lo) or 1
    ax.set_ylim(lo - 0.24 * span, hi + 0.08 * span)
    ax.set_xlim(0, t[-1] * ft)
    for i, (a, b) in enumerate(regions):
        ax.axvspan(a * ft, b * ft, color=PULSE, lw=0, zorder=0)
        if i:
            _band(ax, regions[i - 1][1] * ft, a * ft, GAP)
        if i < 4:
            ax.text((a + b) / 2 * ft, 0.076, names[i], ha="center", va="center", clip_on=True,
                    transform=ax.get_xaxis_transform(), fontsize=st.tick_pt, fontweight="bold", color=INK)
    ax.axhline(0, color="#8D95A0", lw=0.8, label="_Zero")
    ax.plot(t * ft, y, color=INK if field == "V" else st.j_color, lw=st.line_lw, label="_Voltage" if field == "V" else "_Current")
    n = 4 if st.label_pt > 14 else 6
    _dress(ax, st, f"Time ({ut})", f"{field} ({uy})", nx=n, ny=6)
    _apply(ax, "x", "train_t", ut, st, ft)
    _apply(ax, "y", f"train_{field}", uy, st, fy)


def _pair(ax, table, a, b, order, st, width_s):
    curves = [(x, *pulse_vs_time(table.sets[order.index(x)], "I", width_s)) for x in (a, b)]
    ft, ut = _time_unit(max(t[-1] for _, t, _ in curves))
    fy, uy = _current_unit(np.concatenate([y for *_, y in curves]))
    for (x, t, y), c, ls in zip(curves, (st.a_color, st.b_color), ("-", (0, (4, 1.5)))):
        ax.plot(t * ft, y * fy, color=c, ls=ls, lw=st.line_lw, label=x)
    ax.margins(x=0.02, y=0.08)
    ax.autoscale_view()
    ax.legend(frameon=False, fontsize=st.tick_pt, loc="best", handlelength=1.6, borderaxespad=0.3)
    n = 4 if st.label_pt > 14 else 6
    _dress(ax, st, f"Time ({ut})", f"I ({uy})", nx=n, ny=n)
    _apply(ax, "x", "pair_t", ut, st, ft)
    _apply(ax, "y", "pair_I", uy, st, fy)


def draw_transient(axes, table, st: Style, order="PUND", pair="PU", width_s=None, delay_s=None, result=None):
    """PUND: voltage train, current train, P vs U (or N vs D). DHM: V, I and P of the chosen loop against time."""
    if table.kind == "PUND":
        _train(axes[0], table, "V", order, st, width_s, delay_s)
        _train(axes[1], table, "I", order, st, width_s, delay_s)
        _pair(axes[2], table, *pair, order, st, width_s)
        return
    s = result if result is not None else table.sets[0]        # without area and thickness: the first loop as measured
    charge = table.charge and result is None
    for ax, field, color in zip(axes, "VIP", (INK, st.j_color, st.p_color)):
        t, y = pulse_vs_time(s, field)
        ft, ut = _time_unit(t[-1])
        fy, uy = {"V": (1, "V"), "P": charge_unit(y) if charge else (1, "µC/cm²")}.get(field) or _current_unit(y)
        ax.axhline(0, color="#8D95A0", lw=0.8, label="_Zero")
        ax.plot(t * ft, y * fy, color=color, lw=st.line_lw, label={"V": "_Voltage", "I": "_Current", "P": "_Charge" if charge else "_Polarization"}[field])
        ax.margins(x=0.02, y=0.08)
        n = 4 if st.label_pt > 14 else 6
        field = "Q" if field == "P" and charge else field
        _dress(ax, st, f"Time ({ut})", f"{field} ({uy})", nx=n, ny=n)
        _apply(ax, "x", "dhm_t", ut, st, ft)
        _apply(ax, "y", f"dhm_{field}", uy, st, fy)


def _tick_chars(ax):
    ticks = [v for v in ax.get_yticks() if ax.get_ylim()[0] <= v <= ax.get_ylim()[1]]
    texts = ax.yaxis.get_major_formatter().format_ticks(ticks)
    return max((3.2 if "$" in t else len(t) for t in texts), default=3)      # "$" = power of ten


def _place(axes, w_pt, h_pt, st: Style, top_pt=0.0):
    """Margins worked out from the text size, so panels line up and nothing is cut off."""
    def side(ax):
        return (st.label_pt * 1.3 + st.tick_pt * (0.56 * _tick_chars(ax) + 0.5) + 6) / w_pt
    left = side(axes[0])
    right = side(axes[1]) if len(axes) > 1 else (st.tick_pt * 0.9) / w_pt
    bottom = (st.label_pt * 1.4 + st.tick_pt * 1.4 + 2) / h_pt
    top = (top_pt + st.frame_lw + 2) / h_pt
    for a in axes:
        a.set_position([left, bottom, max(0.05, 1 - left - right), max(0.05, 1 - bottom - top)])


def loop_figure(r, st: Style, show="both") -> Figure:
    fig = Figure(figsize=st.size_in)
    draw_loop(fig.add_axes([0, 0, 1, 1]), r, st, show)
    _place(fig.axes, st.width_mm / 25.4 * 72, st.height_mm / 25.4 * 72, st)
    return fig


def overlay_figure(items, st: Style, quantity="P", looks=None) -> Figure:
    fig = Figure(figsize=st.size_in)
    draw_overlay(fig.add_axes([0, 0, 1, 1]), items, st, quantity, looks)
    w, h = (v * 72 for v in st.size_in)
    _place(fig.axes, w, h, st)
    box = fig.axes[0].get_position()
    legend_inside(fig.axes, box.width * w, box.height * h, st)
    _place(fig.axes, w, h, st)          # tick labels can change when the range grew
    return fig


def transient_figure(table, st: Style, **kw) -> Figure:
    """Three panels side by side; every panel has the requested size."""
    w, h = st.size_in
    fig = Figure(figsize=(w * 3, h))
    subs = fig.subfigures(1, 3)
    axes = [f.add_axes([0, 0, 1, 1]) for f in subs]
    draw_transient(axes, table, st, **kw)
    for a in axes:
        _place([a], w * 72, h * 72, st)
    return fig


def draw_any(ax, kind, r, st: Style, show="P"):
    """One file as a small plot, for the tab All. kind: see fe_core.Measurement"""
    one, look = [("", r)], [(st.p_color, "-")]
    if kind in ("PUND", "DHM"):
        draw_loop(ax, r, st, show)
    elif kind == "FM":
        draw_endurance(ax, one, st, next((k for k, *_ in ENDURANCE if r.has(k)), "Pr"), look)
    elif kind == "CV":
        draw_cv(ax, one, st, "C", look)
    elif kind == "IV":
        draw_iv(ax, one, st, "logJ" if iv.series(r, "logJ") else "logI", look)
    elif kind == "KIN":
        draw_kinetics(ax, one, st, "dP" if "dP" in r.series else "dQ", look)
    else:
        draw_fit(ax, one, st, "fit", ff.OWN if kind == "DONE" else None, look)


def grid_figure(items, st: Style, show="P") -> Figure:
    """Up to three panels per row; every panel has the requested size. items: [(title, kind, result), ...]"""
    n = len(items)
    cols = min(3, n)
    rows = -(-n // cols)
    w, h = st.size_in
    title_h = 0.22
    fig = Figure(figsize=(w * cols, (h + title_h) * rows))
    subs = fig.subfigures(rows, cols, squeeze=False)
    for k in range(rows * cols):
        sf = subs[k // cols][k % cols]
        if k >= n:
            continue
        label, kind, r = items[k]
        sf.text(0.5, 1 - 0.02, shorten(label, int(w * 72 / 5.2)), ha="center", va="top", fontsize=9, color=INK)
        ax = sf.add_axes([0, 0, 1, 1])
        draw_any(ax, kind, r, st, show)
        _place(sf.axes, w * 72, (h + title_h) * 72, st, title_h * 72)
    return fig


def shorten(text, n):
    return text if len(text) <= n else text[: n // 2 - 1] + "…" + text[-(n // 2 - 1):]
