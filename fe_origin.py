# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""Describe a finished figure in plain numbers, so that fe_send.py can rebuild it in Origin."""
from __future__ import annotations

import re

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.colors import to_hex, to_rgba

import fe_plots as pp


def rich(text):
    r"""Small letters the way Origin writes them: P$_{sw}$ becomes P\-(sw)"""
    text = re.sub("[₀-₉]", lambda m: f"\\-({ord(m[0]) - ord('₀')})", text)              # Arial has no such numbers
    if "$" in text:
        text = re.sub(r"([_^])(?:\{([^{}]*)\}|(\w))", lambda m: ("\\-(" if m[1] == "_" else "\\+(") + (m[2] or m[3]) + ")", text)
    return text.replace("$", "")


def flat(text):
    """Without small letters, for the names of columns and sheets"""
    return re.sub(r"[_^]\{?|\}", "", text).replace("$", "") if "$" in text else text


def _values(v):
    """None where there is no number: a gap in the curve"""
    return [float(f"{x:.12g}") if np.isfinite(x) else None for x in np.asarray(v, float)]


def _color(c):
    """Origin has no see-through lines here: the color as it looks on white"""
    r, g, b, a = to_rgba(c)
    return to_hex([1 - a + a * v for v in (r, g, b)])


def _middle(t, ax, seen, size=0.0, turn=0.0):
    """Middle of a text or legend in the numbers of the axes. size, turn: of the letters. Origin takes the middle of the line, with
    the room above the letters, so its letters stand 0.06 of their size lower than here"""
    b, up, a = t.get_window_extent(seen), 0.06 * size * ax.figure.dpi / 72, np.radians(turn)
    x, y = ax.transData.inverted().transform(((b.x0 + b.x1) / 2 - up * np.sin(a), (b.y0 + b.y1) / 2 + up * np.cos(a)))
    return {"x": float(x), "y": float(y)} if np.isfinite((x, y)).all() else {"x": None, "y": None}


def _text(t, ax, seen, **more):
    text = rich(t.get_text())
    return {"text": f"\\b({text})" if t.get_fontweight() == "bold" else text, "size": float(t.get_fontsize()), "color": _color(t.get_color()),
            "rotate": float(t.get_rotation()), **_middle(t, ax, seen, t.get_fontsize(), t.get_rotation()), **more}


def _head(label):
    """("P", "µC/cm²") of "P (µC/cm²)" """
    return re.fullmatch(r"(.*?)(?: \(([^()]*)\))?(?: - - -| [○●])?", flat(label)).groups(default="")


def _every(line, ax):
    """1: a symbol at every point, 5: at one of five points. Evenly spaced symbols become the same number of symbols"""
    n = line.get_markevery()
    if not isinstance(n, float):
        return n or 1
    p = line.get_transform().transform(np.column_stack(line.get_data()).astype(float))
    p = p[np.isfinite(p).all(axis=1)]
    a, b = ax.transAxes.transform([[0, 0], [1, 1]])
    symbols = np.hypot(*np.diff(p, axis=0).T).sum() / np.hypot(*(b - a)) / n
    return max(1, round(len(p) / max(1, symbols)))


def _curves(ax, name, xlabel):
    """Every curve once. The two branches of a loop (same gid) become one curve with a gap"""
    out, groups = [], {}
    back = ax.transData.inverted()
    (xname, xunit), (yname, yunit) = _head(xlabel), _head(ax.get_ylabel())
    head = {"xname": xname or "X", "xunit": xunit, "yname": yname or "Y", "yunit": yunit}
    shown = pp.has_legend(ax)
    order = {t: i for i, t in reversed(list(enumerate(ax.get_legend_handles_labels()[1])))}
    for line in sorted(ax.get_lines(), key=lambda v: v.get_zorder()):
        x, y = np.asarray(line.get_xdata(), float), np.asarray(line.get_ydata(), float)
        if not len(x) or not line.get_visible():
            continue
        if line.get_transform() != ax.transData:         # the line at zero runs from edge to edge
            x, y = back.transform(line.get_transform().transform(np.column_stack([x, y]))).T
        gid = line.get_gid()
        if gid in groups:
            groups[gid]["x"] += [None, *_values(x)]
            groups[gid]["y"] += [None, *_values(y)]
            continue
        label = str(line.get_label())
        auto = label.startswith("_")
        symbol, inside = getattr(line, "fv_symbol", ("", ""))
        style, size = line.get_linestyle(), float(line.get_markersize())
        c = {"color": _color(line.get_markeredgecolor() if style in ("None", "", " ") else line.get_color()), "width": float(line.get_linewidth()),
             "line": style not in ("None", "", " "), "style": style if style in ("-", ":", "-.") else "--",
             "symbol": symbol, "size": size, "inside": inside, "edge": min(100, round(200 * line.get_markeredgewidth() / size)), "every": _every(line, ax),
             "legend": "" if auto or not shown else rich(label), "order": order.get(label, 0),
             "name": flat(name if re.fullmatch(r"_|_child\d+", label) else label.lstrip("_")), "x": _values(x), "y": _values(y), **head}
        if gid:
            groups[gid] = c
        out.append(c)
    lo, hi = ax.get_xlim()
    edges = sorted({float(f"{v:.9g}") for a, b, *_ in getattr(ax, "fv_bands", ()) for v in (a, b) if lo < v < hi})
    if edges:                                            # shaded parts: thin lines at their ends
        lo, hi = map(float, ax.get_ylim())
        out.insert(0, {"color": "#8d95a0", "width": 0.75, "line": True, "style": "--", "symbol": "", "size": 0.0, "inside": "", "edge": 0, "every": 1, "legend": "", "order": 0,
                       "name": "Borders", "x": [w for v in edges for w in (v, v, None)][:-1], "y": [w for _ in edges for w in (lo, hi, None)][:-1], **head})
    return out


def _sign(line):
    """The symbol or line of a legend row as text"""
    shape, inside = line.fv_symbol
    if not shape:
        return "—" if line.get_linestyle() == "-" else "- -"
    both = {"s": "■□", "^": "▲△", "v": "▼▽", "D": "◆◇", "*": "★☆", "+": "+", "x": "×", "a": "∗", "_": "–", "|": "|"}.get(shape, "●○")
    return both[0] if inside in ("solid", "top", "right", "bottom", "left") else both[-1]


def _legend(leg, ax, seen):
    """keys: rows without a curve of their own, for example what filled and open symbols mean"""
    keys = []
    for i, (h, label) in enumerate(zip(*ax.get_legend_handles_labels())):
        if not len(getattr(h, "get_xdata", lambda: [0])()):
            keys.append([i, f"{_sign(h)} {rich(label)}"])
    return {"size": float(leg.get_texts()[0].get_fontsize()), "color": pp.INK, "columns": int(getattr(leg, "_ncols", 1)), "keys": keys, **_middle(leg, ax, seen)}


def _axis(ax, which, seen):
    axis = ax.xaxis if which == "x" else ax.yaxis
    lo, hi = map(float, ax.get_xlim() if which == "x" else ax.get_ylim())
    kind = "log" if axis.get_scale() == "log" else "linear"
    if not axis.get_visible():
        return {"from": lo, "to": hi, "scale": kind, "hidden": True, "title": None, "tick_length": 0.0}
    right = which == "y" and axis.get_ticks_position() == "right"
    side = "bottom" if which == "x" else "right" if right else "left"
    big, small = axis.get_tick_params("major"), axis.get_tick_params("minor")
    major, minor = (np.array([v for v in f() if lo <= v <= hi]) for f in (axis.get_majorticklocs, axis.get_minorticklocs))
    scaled = np.log10(major) if kind == "log" and len(major) else major
    step = float(np.median(np.diff(scaled))) if len(major) > 1 else None
    between = 0
    if len(major) > 1 and len(minor):
        near = abs(major[1] - major[0]) * 1e-6
        between = int(max(((minor > a + near) & (minor < b - near)).sum() for a, b in zip(major, major[1:])))
        if kind == "log":                                # Origin counts them in every decade, also where a number is left out
            between = min(between, 8)
    ticks = 0
    if len(major) and big.get(side, True) and big.get("length", 1) > 0:
        ticks += {"in": 1, "out": 2, "inout": 3}[big.get("direction", "in")]
    if between and small.get(side, True) and small.get("length", 1) > 0:
        ticks += {"in": 4, "out": 8, "inout": 12}[small.get("direction", "in")]
    texts, frame = axis.get_ticklabels(), float(ax.spines[side].get_linewidth())
    return {"from": lo, "to": hi, "scale": kind, "right": right, "step": float(f"{step:.6g}") if step else None, "minor": between, "ticks": ticks,
            "numbers": bool(len(major) and big.get(f"label{side}", True)), "size": float(texts[0].get_fontsize()) if texts else 12.0,
            "color": _color(texts[0].get_color()) if texts else pp.INK, "frame": frame, "tick_width": float(big.get("width", frame * 0.75)),
            "tick_length": float(big.get("length", 4)), "title": _text(axis.label, ax, seen) if axis.label.get_text() else None}


def describe(fig, name, sheet, title, limits=None):
    """One graph page. title: name of curves that have none. limits: ranges from the screen, [(x, y) or None, ...], one per axes"""
    canvas = FigureCanvasAgg(fig)
    axes = list(fig.axes)
    for ax, lim in zip(axes, limits or ()):
        if lim:
            ax.set_xlim(lim[0])
            ax.set_ylim(lim[1])
    canvas.draw()
    seen, full, layers = canvas.get_renderer(), fig.bbox, []
    w, h = fig.get_size_inches() * 25.4
    for i, ax in enumerate(axes):
        b = ax.get_window_extent(seen)
        first = ax if ax.xaxis.get_visible() else axes[i - 1]                # a second y axis: its x axis is the one before
        texts = []
        for t in ax.texts:
            u, v = ax.transAxes.inverted().transform(t.get_window_extent(seen).corners().mean(axis=0))
            if t.get_text().strip() and -0.02 <= u <= 1.02 and -0.02 <= v <= 1.02:
                texts.append(_text(t, ax, seen, scales=True))
        twin = axes[i + 1] if i + 1 < len(axes) and not axes[i + 1].xaxis.get_visible() else None
        leg = ax.get_legend() or twin and twin.get_legend() if first is ax else None      # drawn on the upper axes, but it names the lower ones
        layers.append({"box": [w * (b.x0 - full.x0) / full.width, h * (full.y1 - b.y1) / full.height, w * b.width / full.width, h * b.height / full.height],     # mm
                       "x": _axis(ax, "x", seen), "y": _axis(ax, "y", seen), "curves": _curves(ax, title[min(i, len(title) - 1)], first.get_xlabel()),
                       "texts": texts, "legend": _legend(leg, ax, seen) if leg else None})
    for part in fig.subfigs:                             # the name above a panel
        for t in part.texts:
            if t.get_text().strip() and part.axes:
                ax = part.axes[0]
                layers[axes.index(ax)]["texts"].append(_text(t, ax, seen))
    return {"name": name, "sheet": sheet, "width": float(w), "height": float(h), "layers": layers}


def sheets(tables):
    """The tables of fe_export for the workbook. The first column of every file, or of every pair, is X"""
    out = []
    for name, columns in tables:
        rows = []
        for n, unit, note, v in columns:
            x = n in ("Time", "Cycles", "Write width") or (n == "E" and name in ("P-E", "J-E")) or (n == "V" and name in ("P-V", "J-V")) or (n == "V" and name == "C-V") or (n in ("V", "E") and name == "I-V") or (n == "Write voltage" and name in ("Parameters", "R-V")) or name.startswith("Reads") and n == "V"
            rows.append([flat(n), unit, flat(note), _values(v), "X" if x else "Y"])
        out.append({"name": f"All data {name}"[:31], "columns": rows})
    return out
