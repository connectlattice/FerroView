# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""Drawing functions shared by the screen and by the exported figures."""
from __future__ import annotations

from dataclasses import dataclass, field as _field, replace
from functools import lru_cache

import matplotlib
import numpy as np
from matplotlib import font_manager
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from matplotlib.markers import MarkerStyle
from matplotlib.path import Path
from matplotlib.textpath import TextPath
from matplotlib.ticker import AutoMinorLocator, LogFormatterSciNotation, LogLocator, MaxNLocator, MultipleLocator
from matplotlib.transforms import Affine2D

from fe_colors import PALETTES, curve_colors
import fe_fit as ff
import fe_rv as fr
import fe_iv as iv
import fe_kinetics as fk
import fe_split as ks
from fe_core import CV_QUANTITIES, ENDURANCE, curve_name, pulse_train, pulse_vs_time

BLUE, RED, INK = "#1F5FA8", "#C4401F", "#1E2329"
DASHES = (0, (4, 1.5))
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


# The symbols of Origin, with their numbers there (LabTalk: set -k). STROKES have no inside
SHAPES = {"s": 1, "o": 2, "^": 3, "v": 4, "D": 5, "<": 15, ">": 16, "h": 17, "*": 18, "p": 19}
STROKES = {"+": 6, "x": 7, "a": 8, "_": 9, "|": 10}
# what is inside a symbol (set -kf): filled, empty, a dot, +, ×, − or |, or one half filled
FILLS = {"solid": 0, "open": 1, "dot": 2, "+": 4, "x": 5, "-": 6, "|": 7, "top": 8, "right": 9, "bottom": 10, "left": 11}


@dataclass
class Mark:
    """How the curves of one kind of plot are drawn: the tab Lines and symbols of the window Graph properties"""
    plot: str = "line"         # "line", "scatter" or "both"
    symbol: str = "o"          # one of SHAPES or STROKES
    fill: str = "solid"        # one of FILLS
    each: bool = False         # the next symbol for every curve
    size: float = 4            # of the symbols, points
    edge: float = 0            # of the symbols, points. 0 = automatic
    every: int = 0             # 1 = a symbol at every point, 5 = at one of five points, 0 = automatic
    width: float = 0           # of the line, points. 0 = as in the Export window

    @property
    def rim(self):
        """Thickness of the edge in points. The automatic one grows with the symbol"""
        return self.edge or min(1.5, 0.3 + 0.16 * self.size)


# kind of plot: its usual look
MARKS = {"loop": Mark(), "time": Mark(size=3), "fm": Mark("both", size=5, every=1), "cv": Mark("both", size=3, every=1), "iv": Mark(),
         "rv": Mark("both", size=3, every=1), "rc": Mark("both", size=4, every=1),
         "kin": Mark("both", size=5, every=1), "fit": Mark("scatter", every=1), "fwhm": Mark("both", size=5, each=True, every=1)}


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
    loop_x: str = "E"         # hysteresis and PUND loops against "E" or "V"
    axes: dict = _field(default_factory=dict)      # axis name: Axis
    marks: dict = _field(default_factory=dict)     # kind of plot: Mark, only those the user has changed
    small: float = 1          # symbols of the small plots on the screen, compared with their size in points
    frame: bool = False       # width_mm and height_mm are those of the frame of the axes, not of the whole figure

    def mark(self, kind, own=None):
        """own: the settings of one file, {field of Mark: value}"""
        return replace(self.marks.get(kind) or MARKS[kind], **(own or {}))

    @property
    def size_in(self):
        return self.width_mm / 25.4, self.height_mm / 25.4


SCREEN = Style(label_pt=12, tick_pt=10, frame_lw=1.2, line_lw=1.6)
SCREEN_MID = Style(label_pt=11, tick_pt=9.5, frame_lw=1.1, line_lw=1.4, small=0.9)
SCREEN_SMALL = Style(label_pt=9, tick_pt=8, frame_lw=1.0, line_lw=1.2, small=0.75)


def _dress(ax, st: Style, xlabel, ylabel, ycolor=INK, nx=5, ny=5):
    for sp in ax.spines.values():
        sp.set_linewidth(st.frame_lw)
        sp.set_color(INK)
    ax.tick_params(labelsize=st.tick_pt, width=st.frame_lw * 0.75, length=max(3, st.tick_pt * 0.35),
                   direction="in", color=INK)
    ax.tick_params(axis="y", labelcolor=ycolor)
    ax.set_axisbelow(False)          # ticks stay visible on shaded areas
    if st.frame:
        ax.tick_params(which="both", pad=NUMBERS)
    ax.set_xlabel(xlabel, fontsize=st.label_pt, color=INK, labelpad=3 if st.frame else 2)
    ax.set_ylabel(ylabel, fontsize=st.label_pt, color=ycolor, labelpad=3 if st.frame else 2)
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


class _SmallTicks(LogLocator):
    """The small ticks of a log axis: 2 to 9, and the decades where the number is left out"""
    def __init__(self):
        super().__init__(subs="auto")

    def tick_values(self, vmin, vmax):
        ticks = super().tick_values(vmin, vmax)
        lo, hi = sorted((vmin, vmax))
        if len(ticks) and lo > 0 and hi > 1000 * lo:
            ticks = np.sort(np.append(ticks, 10.0 ** np.arange(np.ceil(np.log10(lo)), np.floor(np.log10(hi)) + 1)))
        return ticks


class _SmallNumbers(LogFormatterSciNotation):
    """Small ticks have numbers only when the axis shows less than about one decade"""
    def __call__(self, x, pos=None):
        return "" if x > 0 and abs(np.log10(x) - round(np.log10(x))) < 1e-9 else super().__call__(x, pos)


def _log(ax, which):
    (ax.set_xscale if which == "x" else ax.set_yscale)("log")
    axis = ax.xaxis if which == "x" else ax.yaxis
    axis.set_minor_locator(_SmallTicks())
    axis.set_minor_formatter(_SmallNumbers())


def _log_range(ax, st, *arrays):
    """Switch to a log axis with a range that is not ruled by noise near zero."""
    y = np.abs(np.concatenate([a for a in arrays if a.size]))
    y = y[y > 0]
    _log(ax, "y")
    if y.size:
        top = y.max()
        ax.set_ylim(max(np.percentile(y, 2) / 2, top * 1e-6), top * 2)
    ax.tick_params(axis="y", which="both", direction="in", color=INK)
    ax.tick_params(axis="y", which="major", width=st.frame_lw * 0.75, length=max(3, st.tick_pt * 0.35),
                   labelsize=st.tick_pt)
    ax.tick_params(axis="y", which="minor", width=st.frame_lw * 0.5, length=max(2, st.tick_pt * 0.2))


@lru_cache(maxsize=None)
def symbol(shape, fill="solid"):
    """The marker of matplotlib for a symbol of Origin"""
    if shape in STROKES:
        return MarkerStyle((8, 2, 0) if shape == "a" else shape)
    if FILLS[fill] < 2:
        return MarkerStyle(shape)
    if FILLS[fill] > 7:
        return MarkerStyle(shape, fill)
    edge = MarkerStyle(shape)
    edge = edge.get_path().transformed(edge.get_transform())
    corners = edge.to_polygons()[0]
    a, b = corners, np.roll(corners, -1, axis=0)
    middle = corners[:-1].mean(axis=0) if np.allclose(corners[0], corners[-1]) else corners.mean(axis=0)

    def rim(angle):
        """Where a line from the middle in this direction leaves the symbol"""
        d, e = np.array([np.cos(angle), np.sin(angle)]), b - a
        with np.errstate(all="ignore"):
            det = d[0] * -e[:, 1] + d[1] * e[:, 0]
            v = a - middle
            t, u = (-v[:, 0] * e[:, 1] + v[:, 1] * e[:, 0]) / det, (d[0] * v[:, 1] - d[1] * v[:, 0]) / det
        return middle + d * max(t[(u >= -1e-9) & (u <= 1 + 1e-9) & (t > 0) & np.isfinite(t)])
    if fill == "dot":
        inside = [Path.unit_circle().transformed(Affine2D().scale(0.02).translate(*middle))]
    else:
        inside = [Path([rim(np.radians(k + 180)), rim(np.radians(k))]) for k in {"+": (0, 90), "x": (45, 135), "-": (0,), "|": (90,)}[fill]]
    path = Path.make_compound_path(edge, *inside)
    return MarkerStyle(path, transform=Affine2D().scale(2 * np.abs(path.vertices).max()))        # matplotlib makes it 1 wide: back to its size


def next_symbol(shape, i):
    """The symbol of curve i, when every curve has its own and the first one has this shape"""
    row = list(SHAPES if shape in SHAPES else STROKES)
    return row[(row.index(shape) + i) % len(row)]


def partner(shape, fill):
    """The symbol beside this one in the same color, for example of Pr− beside Pr+: open beside filled"""
    if shape in STROKES:
        return {"+": "x", "_": "|", "|": "_"}.get(shape, "+"), fill
    return shape, "solid" if fill == "open" else "open"


def _curve(ax, x, y, st, kind, look, i=0, pair=False, lw=1.0, only="", **more):
    """One curve as a line, as symbols, or both, as set in the window Graph properties.

    look: (color, line style) and perhaps the settings of this file alone. i: number of the curve. pair: the partner of a curve
    in the same color. lw: width of the line compared with other plots. only: "line" or "scatter", where the plot does not leave the choice."""
    color, ls, own = (*look, {})[:3]
    m = st.mark(kind, own)
    how = only or m.plot
    style = {"color": color, "ls": ls if how != "scatter" else "", "lw": m.width * st.small or st.line_lw * lw}
    shape = fill = ""
    if how != "line":
        shape, fill = next_symbol(m.symbol, i) if m.each and "symbol" not in own else m.symbol, m.fill
        if pair:
            shape, fill = partner(shape, fill)
        # automatic: every point, but on a line only so many that they do not touch, evenly spaced along the curve. As a part of the plot's diagonal
        n = m.every if m.every > 1 else None if m.every or how == "scatter" else 0.035 + 0.006 * m.size
        inside = color if fill == "solid" or FILLS[fill] > 7 else "white"
        style |= {"marker": symbol(shape, fill), "ms": m.size * st.small, "mew": m.rim * st.small,
                  "mec": color, "mfc": inside, "markerfacecoloralt": "white", "markevery": n}
    line, = ax.plot(x, y, **style, **more)
    line.fv_symbol = shape, fill                          # for Origin
    ax.fv_kinds = {**getattr(ax, "fv_kinds", {}), kind: True}
    return line


def _loop_x(st):
    """(function that turns the field of a loop into x, name of the axis, key and unit for _apply)"""
    if st.loop_x == "V":
        return lambda r, E: E * r.thickness_nm / 10, "V (V)", "loop_V", "V"
    return lambda r, E: E, LAB_E, "E", "MV/cm"


def draw_loop(ax, r, st: Style, show="both", own=None):
    """P-E and/or J-E of one measurement. Both zeros sit at the same height. own: see Style.mark"""
    compact = st.width_mm < 120 and st.label_pt > 14
    n = 3 if compact else 5

    log = _is_log(st, "J")
    lab_j = "|J| (A/cm²)" if log else LAB_J
    to_x, lab_x, key, unit = _loop_x(st)
    x1, x2 = to_x(r, r.E_pos), to_x(r, r.E_neg)

    def plot(a, y1, y2, color):
        for x, y in ((x1, y1), (x2, y2)):
            _curve(a, x, y, st, "loop", (color, "-", own or {}), gid="loop")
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
        current(ax, lab_x, INK)
    else:
        plot(ax, r.P_pos, r.P_neg, st.p_color)
        _dress(ax, st, lab_x, LAB_P, st.p_color if show == "both" else INK, nx=n + 1, ny=n + 1)
        _apply(ax, "y", "P", "µC/cm²", st)
        if show == "both":
            ax2 = ax.twinx()
            current(ax2, "", st.j_color)
            ax2.yaxis.set_label_position("right")
    _symmetric(ax, x1, x2, axis="x", pad=1.05)
    _apply(ax, "x", key, unit, st)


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
    to_x, lab_x, key, unit = _loop_x(st)
    ys, xs = [], []
    for i, (label, r) in enumerate(items):
        y1, y2 = (r.P_pos, r.P_neg) if main == "P" else (f(r.J_pos), f(r.J_neg))
        x1, x2 = to_x(r, r.E_pos), to_x(r, r.E_neg)
        for x, y, name in ((x1, y1, {"label": label}), (x2, y2, {})):
            _curve(ax, x, y, st, "loop", looks[i], i, gid=f"loop{i}", **name)
        ys += [y1, y2]
        xs += [x1, x2]
    _symmetric(ax, *ys)
    _dress(ax, st, lab_x, lab_j if main == "J" else LAB_P, nx=n, ny=n)
    limits(ax, main, ys)
    if quantity == "both":          # P solid on the left, J dashed on the right, one color per file. Symbols: filled and open
        ax2 = ax.twinx()
        for i, (label, r) in enumerate(items):
            for x, y in ((to_x(r, r.E_pos), r.J_pos), (to_x(r, r.E_neg), r.J_neg)):
                _curve(ax2, x, f(y), st, "loop", (looks[i][0], DASHES, *looks[i][2:]), i, True, 0.75, label=f"_{label}", gid=f"loop{i}")
        js = [r.J for _, r in items]
        _symmetric(ax2, *js)
        m = st.mark("loop")
        how = " - - -" if m.plot != "scatter" else "" if m.symbol in STROKES else " ●" if m.fill == "open" else " ○"
        _dress(ax2, st, "", lab_j + (how if st.label_pt <= 14 else ""), nx=n, ny=n)
        limits(ax2, "J", js)
        ax2.yaxis.set_label_position("right")
    _symmetric(ax, *xs, axis="x", pad=1.05)
    _apply(ax, "x", key, unit, st)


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
    big = max((v.get_markersize() for ax in axes for v in ax.get_lines() if v.get_marker() not in ("None", "", " ", None)), default=0)
    mx, my = (4 + max(1, big / 2)) / w_pt, (4 + max(1, big / 2)) / h_pt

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
                          columnspacing=0.8, markerscale=min(1, 0.9 * fs / max(big, 1)), framealpha=0.75, facecolor="white", edgecolor="none", fancybox=False)
    leg.set_in_layout(False)
    return leg


def draw_endurance(ax, items, st: Style, quantity="Pr", looks=None):
    """One quantity against cycles. items: [(legend text, Endurance), ...]
    Filled symbols: first curve (Pr+ ...); open symbols: second curve (Pr− ...). Lines alone: solid and dashed, where the sign does not tell"""
    _, _, lab, unit, curves, by_sign = next(q for q in ENDURANCE if q[0] == quantity)
    looks = looks or curve_colors(PALETTES["Default"], len(items))
    linear = bool(st.axes.get("fm_N") and st.axes["fm_N"].alt)
    seen = []
    for i, ((label, r), look) in enumerate(zip(items, looks)):
        for k, name in enumerate(curves):
            if name not in r.series:
                continue
            cycles = r.cycles if linear else r.shown_cycles                   # 0 cycles stands at 0.1 on the log axis
            ok = np.isfinite(r.series[name]) & ((cycles > 0) | linear)
            text = curve_name(name) if len(items) == 1 and len(curves) > 1 else label
            alone = k and not by_sign and st.mark("fm", (*look, {})[2]).plot == "line"
            _curve(ax, cycles[ok], r.series[name][ok], st, "fm", (look[0], DASHES, *look[2:]) if alone else look, i, k > 0,
                   label=text if k == 0 or len(items) == 1 else f"_{label}, {curve_name(name)}")
            seen.append(cycles[ok])
    if len(items) > 1 and not by_sign:
        lines = st.mark("fm").plot == "line"
        for k, name in enumerate(curves):
            _curve(ax, [], [], st, "fm", (INK, DASHES if k else "-"), pair=k > 0, only="line" if lines else "scatter", label=name)
    ax.margins(y=0.1)
    if not linear:
        _log(ax, "x")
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
        for i, ((label, r), look) in enumerate(zip(items, looks)):
            if q not in r.series:
                continue
            y = r.series[q]
            y = np.where(y > 0, y, np.nan) if log else y
            _curve(a, r.V if st.cv_x == "V" else r.E, y, st, "cv", (color or look[0], DASHES if dashed else look[1], *look[2:]), i, dashed, label=label)
        a.margins(x=0.03, y=0.08)
        _dress(a, st, ("V (V)" if st.cv_x == "V" else LAB_E) if not dashed else "",
               lab + (f" ({unit})" if unit else ""), color or INK, nx=n, ny=n)
        if log:
            _log(a, "y")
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
    n, lo, hi, top = 4 if st.label_pt > 14 else 6, [], [], [0]
    for i, ((label, r), look) in enumerate(zip(items, looks)):
        if quantity not in r.series:
            continue
        y, bad, how = r.series[quantity], np.array([p.bad for p in r.pulses]), st.mark("kin", (*look, {})[2]).plot
        if how != "scatter":
            _curve(ax, r.width, y, st, "kin", look, lw=0.7 if how == "both" else 1, only="line", label=label if how == "line" else f"_{label}, line")
        if how != "line":
            for part, pair in ((~bad, False), (bad, True)):
                _curve(ax, r.width[part], y[part], st, "kin", look, i, pair, only="scatter", label=f"_{label}, clipped current" if pair else label)
        lo.append(r.width.min()), hi.append(r.width.max()), top.append(np.max(y))
    _log(ax, "x")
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
    for i, ((p, x, y), look) in enumerate(zip(curves, looks)):
        _curve(ax, x * fx, y * fy, st, "time", look, i, lw=0.75 if k > 12 else 1, label=("" if i in named else "_") + ks.show_width(p.width))
    if second is not None:
        _curve(ax, second[0] * fx, second[1] * fy, st, "time", (INK, DASHES), pair=True, label="Read 2")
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
        _curve(ax, t * ft, y * fy, st, "time", (color, ls), i, lw=1 if len(lines) <= 12 else 0.75, label=label if i in named else f"_{label}")
    ax.margins(x=0.02, y=0.08)
    n = 4 if st.label_pt > 14 else 6
    _dress(ax, st, f"Time ({ut})", f"{field} ({uy})", nx=n, ny=n)
    _apply(ax, "x", "kin_wt", ut, st, ft)
    _apply(ax, "y", f"kin_w{field}", uy, st, fy)


def _loops_of(items, loop, there):
    """[(number of the file, legend text, result, loop, name of the curve), ...] of the loops that are shown. One file: the legend names
    the loops, at most eight of them. Several files: it names the files. A name that begins with _ is not in the legend.
    there: does this loop have values for the plot?"""
    shown = [(i, label, r, x) for i, (label, r) in enumerate(items) for x in iv.pick(r, loop) if there(r, x)]
    one, out = len(items) == 1, []
    named = set(np.unique(np.linspace(0, len(shown) - 1, min(len(shown), 8)).round().astype(int))) if shown else set()
    for k, (i, label, r, x) in enumerate(shown):
        name = (f"Loop {x.number}" if len(shown) > 1 else label) if one else label
        out.append((i, label, r, x, name if (k in named if one else not out or i != out[-1][0]) else f"_{name}" + (f", loop {x.number}" if not one else "")))
    return out


def draw_iv(ax, items, st: Style, view="logJ", looks=None, loop="all"):
    """DC sweeps. items: [(legend text, fe_iv.IV), ...], loop: see fe_iv.pick
    One file: a curve for every loop, looks: one for every loop. Several files: one color for every file"""
    _, _, lab, unit, x_is, log = next(v for v in iv.VIEWS if v[0] == view)
    looks = looks or curve_colors(PALETTES["Default"], len(items[0][1].loops) if len(items) == 1 else len(items))
    n, xs, ys = 4 if st.label_pt > 14 else 7, [], []
    for i, _, _, part, name in _loops_of(items, loop, lambda r, part: iv.series(part, view) is not None):
        x, y = iv.series(part, view)
        if log:                                      # the current goes through 0 there: a gap instead of a spike to nowhere
            y = np.where(y > 0, y, np.nan)
        at = part.number - 1 if len(items) == 1 else i
        _curve(ax, x, y, st, "iv", looks[at % len(looks)], at, label=name)
        xs.append(x), ys.append(y[np.isfinite(y)])
    _dress(ax, st, "V (V)" if x_is == "V" else LAB_E, f"{lab} ({unit})", nx=n, ny=n)
    if xs:
        lo, hi = min(x.min() for x in xs), max(x.max() for x in xs)
        ax.set_xlim(lo - 0.03 * (hi - lo), hi + 0.03 * (hi - lo))
        y = np.concatenate(ys)
        if log and y.size:
            _log(ax, "y")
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


def iv_figure(items, st: Style, view="logJ", looks=None, loop="all") -> Figure:
    return _single(st, lambda ax: draw_iv(ax, items, st, view, looks, loop))


def _y_range(ax, y, st, log, n):
    """The y axis from a little below the lowest to a little above the highest value"""
    y = y[np.isfinite(y)]
    lo, hi = y.min(), y.max()
    if not log:
        ax.set_ylim(lo - 0.08 * (hi - lo or abs(hi)), hi + 0.08 * (hi - lo or abs(hi)))
        return
    _log(ax, "y")
    room = max((hi / lo) ** 0.1, 1.1)
    a, b = np.log10(lo / room), np.log10(hi * room)
    if np.floor(b) - np.ceil(a) < 1:                                    # fewer than two powers of ten to write at the axis: whole decades
        a, b = np.floor(a), np.ceil(b)
        b += 0.04 * (b - a)                                             # room for the uppermost number
    ax.set_ylim(10 ** a, 10 ** b)
    ax.yaxis.set_major_locator(LogLocator(numticks=n + 2))
    ax.tick_params(axis="y", which="major", direction="in", width=st.frame_lw * 0.75, length=max(3, st.tick_pt * 0.35), labelsize=st.tick_pt)
    ax.tick_params(axis="y", which="minor", direction="in", width=st.frame_lw * 0.5, length=max(2, st.tick_pt * 0.2), labelsize=st.tick_pt)


def draw_rv(ax, items, st: Style, view="R", looks=None, loop="all"):
    """R-V loops of tunnel junctions. items: [(legend text, fe_rv.RV), ...], loop: see fe_rv.pick
    One file: a curve for every loop, looks: one for every loop. Several files: one color for every file"""
    _, _, lab, unit, log = next(v for v in fr.VIEWS if v[0] == view)
    shown = _loops_of(items, loop, lambda r, x: fr.series(r, x, view) is not None)
    one = len(items) == 1
    looks = looks or curve_colors(PALETTES["Default"], len(items[0][1].loops) if one else len(items))
    ys = [fr.series(r, x, view) for _, _, r, x, _ in shown]
    y = np.concatenate(ys) if ys else np.array([])
    f, pre = fr.ohms(y) if view != "I" and not log else (1.0, "")      # a log axis has powers of ten and needs no kΩ or MΩ
    if view == "I" and y.size:
        f, unit = (1e12, "pA") if np.nanmax(y) < 1e-10 else _current_unit(y)
    for (i, _, _, x, name), v in zip(shown, ys):
        at = x.number - 1 if one else i
        _curve(ax, x.V, v * f, st, "rv", looks[at % len(looks)], at, label=name)
    n = 4 if st.label_pt > 14 else 6
    _dress(ax, st, "Write voltage (V)", f"{lab} ({pre}{unit})", nx=n if n == 4 else 7, ny=n)
    if shown:
        lo, hi = min(x.V.min() for *_, x, _ in shown), max(x.V.max() for *_, x, _ in shown)
        ax.set_xlim(lo - 0.04 * (hi - lo), hi + 0.04 * (hi - lo))
        _y_range(ax, y * f, st, log, n)
    _apply(ax, "x", "rv_V", "V", st)
    _apply(ax, "y", f"rv_{view}", pre + unit, st, f)


def rv_figure(items, st: Style, view="R", looks=None, loop="all") -> Figure:
    return _single(st, lambda ax: draw_rv(ax, items, st, view, looks, loop))


def draw_rc(ax, items, st: Style, view="logN", looks=None):
    """Resistance of a tunnel junction against the cycles. items: [(legend text, fe_rv.Cycling), ...]
    One file: a color for each state, looks: one for each state. Several files: a color for every file, open symbols for the second state"""
    _, _, lab, unit, log = next(v for v in fr.CYCLES if v[0] == view)
    one = len(items) == 1
    looks = looks or curve_colors(PALETTES["Default"], 2 if one else len(items))
    linear = view == "step" or bool(st.axes.get("rc_N") and st.axes["rc_N"].alt)
    all_ = [r.ratio for _, r in items] if view == "ratio" else [x for _, r in items for x in r.R]
    y = np.concatenate(all_) if all_ else np.array([])
    y = y[np.isfinite(y)]
    if log is None:                                                     # HRS / LRS: a log axis only when it falls or rises much
        log = bool(y.size and y.max() > 20 * y.min())
    f, pre = fr.ohms(y) if unit and not log else (1.0, "")
    xs = []
    for i, (label, r) in enumerate(items):
        n = r.cycles if linear else np.where(r.cycles > 0, r.cycles, 0.1)          # 0 cycles stands at 0.1 on the log axis
        if view == "ratio":
            curves = [(n, r.ratio, label, False)]
        elif view == "step":                                            # one state after the other, joined by the line
            curves = [(np.column_stack([r.cycles, r.cycles + 0.5]).ravel(), np.column_stack(r.R).ravel(), label, False)]
        else:
            curves = [(n, v, name.removeprefix("R ") if one else label, k > 0) for k, (name, v) in enumerate(r.states)]
        for k, (x, v, name, second) in enumerate(curves):
            ok = np.isfinite(v)
            if not ok.any():
                continue
            look = looks[k % len(looks)] if one else looks[i]
            _curve(ax, x[ok], v[ok] * f, st, "rc", look, k if one else i, second and not one, label=f"_{name}, {r.states[k][0]}" if second and not one else name)
            xs.append(x[ok])
    n = 4 if st.label_pt > 14 else 6
    _dress(ax, st, "Cycles", lab + (f" ({pre}{unit})" if unit else ""), nx=n if linear else 5, ny=n)
    if xs:
        x = np.concatenate(xs)
        if linear:
            ax.set_xlim(x.min() - 0.03 * np.ptp(x), x.max() + 0.03 * np.ptp(x))
        else:
            _log(ax, "x")
            ax.xaxis.set_major_locator(LogLocator(numticks=n + 2))
            ax.tick_params(axis="x", which="minor", direction="in", width=st.frame_lw * 0.5, length=max(2, st.tick_pt * 0.2))
            ax.set_xlim(x.min() / 1.7, x.max() * 1.7)
        _y_range(ax, y * f, st, log, n)
    _apply(ax, "x", "rc_step" if view == "step" else "rc_N", "", st)
    _apply(ax, "y", f"rc_{'log' if log else ''}{'ratio' if view == 'ratio' else 'R'}", pre + unit, st, f)


def rc_figure(items, st: Style, view="logN", looks=None) -> Figure:
    return _single(st, lambda ax: draw_rc(ax, items, st, view, looks))


def _short_if(st, text, short):
    """The short form when the text is longer than the axis of a small figure with large letters"""
    return short if _text_width(text, st.label_pt) > (1 if st.frame else 0.72) * st.height_mm / 25.4 * 72 else text


def draw_fit(ax, items, st: Style, view="fit", name=None, looks=None):
    """Fitting tab. items: [(legend text, fe_fit.Curve), ...], name: model or None, view: see fe_fit.VIEWS
    Measured data are symbols, fits are always solid lines."""
    looks = looks or curve_colors(PALETTES["Default"], len(items))
    n = 4 if st.label_pt > 14 else 6
    if view in ("fwhm", "w2"):
        groups = {k: [(c.voltage, f.fwhm if view == "fwhm" else 2 * f.p["w"]) for c in v if (f := c.fit(name))] for k, v in ff.by_sample(items, name).items()}
        groups = {k: v for k, v in groups.items() if v}
        colors = [(st.p_color, "-")] if len(groups) == 1 else curve_colors(PALETTES["Default"], len(groups))
        for i, ((sample, v), (color, _)) in enumerate(zip(groups.items(), colors)):
            _curve(ax, *zip(*v), st, "fwhm", (color, "-"), i, lw=0.7, label=sample)
        top = max((y for v in groups.values() for _, y in v), default=1)
        if view == "fwhm":
            ax.axhline(ff.FWHM_KAI2, color="#5B6470", ls=DASHES, lw=st.line_lw * 0.7, zorder=1, label="KAI, n = 2")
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
    for i, ((label, c), (color, _, *own)) in enumerate(zip(items, looks)):
        f = c.fit(name) if name else None
        if view == "N":                              # only where the curve fixes the time of the peak
            f = f if f and f.sure else None
        x, y = (c.t, c.y) if view == "fit" else ff.slopes(c.t, c.y) if view == "rate" else ([], [])
        if len(x):
            _curve(ax, x, y, st, "fit", (color, "-", *own), i, view != "fit", only="scatter", label=label)
            top.append(np.max(y))
        if f:
            y = ff.model(f, t) if view == "fit" else ff.rate(f, t) if view == "rate" else ff.nucleation(f, t) if view == "N" else ff.lorentz(np.log10(t), f.p["z"], f.p["w"])
            _curve(ax, t, y, st, "fit", (color, "-", *own), only="line", zorder=3, label=label if view in ("F", "N") else f"_{label}, {ff.name_of(name)}")
            top.append(np.max(y))
    _log(ax, "x")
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
    size = _place(fig, [fig.axes], st)
    if has_legend(ax):
        legend_inside(fig.axes, *size, st)
        _place(fig, [fig.axes], st)             # the numbers can change when the range grew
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
    _curve(ax, t * ft, y, st, "time", (INK if field == "V" else st.j_color, "-"), label="_Voltage" if field == "V" else "_Current")
    n = 4 if st.label_pt > 14 else 6
    _dress(ax, st, f"Time ({ut})", f"{field} ({uy})", nx=n, ny=6)
    _apply(ax, "x", "train_t", ut, st, ft)
    _apply(ax, "y", f"train_{field}", uy, st, fy)


def _pair(ax, table, a, b, order, st, width_s):
    curves = [(x, *pulse_vs_time(table.sets[order.index(x)], "I", width_s)) for x in (a, b)]
    ft, ut = _time_unit(max(t[-1] for _, t, _ in curves))
    fy, uy = _current_unit(np.concatenate([y for *_, y in curves]))
    for i, ((x, t, y), look) in enumerate(zip(curves, ((st.a_color, "-"), (st.b_color, DASHES)))):
        _curve(ax, t * ft, y * fy, st, "time", look, i, label=x)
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
        _curve(ax, t * ft, y * fy, st, "time", (color, "-"), label={"V": "_Voltage", "I": "_Current", "P": "_Charge" if charge else "_Polarization"}[field])
        ax.margins(x=0.02, y=0.08)
        n = 4 if st.label_pt > 14 else 6
        field = "Q" if field == "P" and charge else field
        _dress(ax, st, f"Time ({ut})", f"{field} ({uy})", nx=n, ny=n)
        _apply(ax, "x", "dhm_t", ut, st, ft)
        _apply(ax, "y", f"dhm_{field}", uy, st, fy)


def _tick_chars(ax):
    """Length of the longest number at the y axis"""
    texts, (lo, hi) = [], ax.get_ylim()
    for ticks, write in ((ax.get_yticks(), ax.yaxis.get_major_formatter()), (ax.get_yticks(minor=True), ax.yaxis.get_minor_formatter())):
        texts += [t for t in write.format_ticks([v for v in ticks if lo <= v <= hi]) if t]
    # "$" = power of ten, with "times" for example 2 × 10⁸. A point is half as wide
    return max((5.9 if "times" in t else 3.2 if "$" in t else len(t) - t.count(".") / 2 for t in texts), default=3)


# Graphs in Origin: room around the frame in mm (left, right, bottom, top). With a frame of 80 x 60 mm this is a page of 4.092 x 3.252 inch
ROOM = 19.219, 4.718, 18.876, 3.725
NUMBERS = 4.7           # points from the frame to the numbers in Origin: 1.13 times the length of the ticks, also when they point inwards. Measured in Origin 2024


def _margins(axes, st: Style, top_pt=0.0):
    """Left, right, bottom and top of the frame in points, worked out from the text size, so panels line up and nothing is cut off"""
    if st.frame:                                          # always the same page. Only long numbers or a second y axis need more
        left, right, bottom, top = (v / 25.4 * 72 for v in ROOM)

        def side(ax):
            return max(left, NUMBERS + st.tick_pt * 0.556 * _tick_chars(ax) + 3 + st.label_pt * 0.94 + 3)
        return side(axes[0]), side(axes[1]) if len(axes) > 1 else right, bottom, top_pt + top

    def side(ax):
        return st.label_pt * 1.3 + st.tick_pt * (0.56 * _tick_chars(ax) + 0.5) + 6
    return (side(axes[0]), side(axes[1]) if len(axes) > 1 else st.tick_pt * 0.9, st.label_pt * 1.4 + st.tick_pt * 1.4 + 2,
            top_pt + st.frame_lw + 2)


def _place(fig, panels, st: Style, cols=1, top_pt=0.0):
    """Gives the figure its size and every frame its place. panels: the axes of every panel. Returns the size of a frame in points"""
    w, h = (v * 72 for v in st.size_in)
    m = [_margins(axes, st, top_pt) for axes in panels]
    pw = w + max(a + b for a, b, _, _ in m) if st.frame else w                   # one panel
    ph = h + max(c + d for _, _, c, d in m) if st.frame else h + top_pt
    fig.set_size_inches(pw * cols / 72, ph * -(-len(panels) // cols) / 72)
    for axes, (left, right, bottom, top) in zip(panels, m):
        size = (w, h) if st.frame else (max(0.05 * pw, pw - left - right), max(0.05 * ph, ph - bottom - top))
        for a in axes:
            a.set_position([left / pw, (bottom if not st.frame else ph - top - h) / ph, size[0] / pw, size[1] / ph])
    return size


def loop_figure(r, st: Style, show="both", own=None) -> Figure:
    fig = Figure(figsize=st.size_in)
    draw_loop(fig.add_axes([0, 0, 1, 1]), r, st, show, own)
    _place(fig, [fig.axes], st)
    return fig


def overlay_figure(items, st: Style, quantity="P", looks=None) -> Figure:
    fig = Figure(figsize=st.size_in)
    draw_overlay(fig.add_axes([0, 0, 1, 1]), items, st, quantity, looks)
    legend_inside(fig.axes, *_place(fig, [fig.axes], st), st)
    _place(fig, [fig.axes], st)
    return fig


def transient_figure(table, st: Style, **kw) -> Figure:
    """Three panels side by side; every panel has the requested size."""
    w, h = st.size_in
    fig = Figure(figsize=(w * 3, h))
    subs = fig.subfigures(1, 3)
    axes = [f.add_axes([0, 0, 1, 1]) for f in subs]
    draw_transient(axes, table, st, **kw)
    _place(fig, [[a] for a in axes], st, 3)
    return fig


def draw_any(ax, kind, r, st: Style, show="P", own=None):
    """One file as a small plot, for the tab All. kind: see fe_core.Measurement"""
    one, look = [("", r)], [(st.p_color, "-", own or {})]
    if kind in ("PUND", "DHM"):
        draw_loop(ax, r, st, show, own)
    elif kind == "FM":
        draw_endurance(ax, one, st, next((k for k, *_ in ENDURANCE if r.has(k)), "Pr"), look)
    elif kind == "CV":
        draw_cv(ax, one, st, "C", look)
    elif kind == "IV":
        draw_iv(ax, one, st, "logJ" if iv.series(r, "logJ") else "logI", look)
    elif kind == "RV":
        draw_rv(ax, one, st, "R", look)
    elif kind == "RC":
        draw_rc(ax, one, st, fr.usual([r]), look)
    elif kind == "KIN":
        draw_kinetics(ax, one, st, "dP" if "dP" in r.series else "dQ", look)
    else:
        draw_fit(ax, one, st, "fit", ff.OWN if kind == "DONE" else None, look)


def grid_figure(items, st: Style, show="P") -> Figure:
    """Up to three panels per row; every panel has the requested size. items: [(title, kind, result, own settings), ...]"""
    n = len(items)
    cols = min(3, n)
    rows = -(-n // cols)
    w, h = st.size_in
    title_h = 0.22
    fig = Figure(figsize=(w * cols, (h + title_h) * rows))
    subs, panels = fig.subfigures(rows, cols, squeeze=False), []
    for k in range(rows * cols):
        sf = subs[k // cols][k % cols]
        if k >= n:
            continue
        label, kind, r, *own = items[k]
        sf.text(0.5, 1 - 0.02, shorten(label, int(w * 72 / 5.2)), ha="center", va="top", fontsize=9, color=INK)
        ax = sf.add_axes([0, 0, 1, 1])
        draw_any(ax, kind, r, st, show, *own)
        panels.append(sf.axes)
    _place(fig, panels, st, cols, title_h * 72)
    return fig


def shorten(text, n):
    return text if len(text) <= n else text[: n // 2 - 1] + "…" + text[-(n // 2 - 1):]
