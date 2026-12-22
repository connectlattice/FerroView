# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""FerroView (PUND, DHM, endurance, C-V): desktop interface. Start with:  python app.py"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QPoint, QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (QAction, QActionGroup, QColor, QDesktopServices, QIcon, QImage, QKeySequence, QPainter, QPalette,
                           QPixmap)
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxyFactory, QNetworkReply, QNetworkRequest, QSslSocket
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QListWidget, QMainWindow, QMenu, QMenuBar, QMessageBox, QProgressDialog, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter,
    QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget)

import matplotlib
matplotlib.use("QtAgg")
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure

import fe_colors as fc
import fe_export as fx
import fe_plots as pp
from fe_core import (CV_PARAMETERS, CV_QUANTITIES, ENDURANCE, PARAMETERS, SUPPORTED, DataError, Options, load_file, process, save_cv_csv, save_loop_csv,
                     save_summary_csv, save_workbook)

APP = "FerroView"
VERSION = "1.9"
COPYRIGHT = "Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors"
WEBSITE = "https://connectlattice.net"
SOURCE = "https://github.com/connectlattice/FerroView"
RELEASES = "https://api.github.com/repos/connectlattice/FerroView/releases?per_page=20"
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))    # also right inside the .exe
STRIP = "#1B7F45"                      # green of the title strip
OWN_TAB = {"FM": 4, "CV": 5}          # kinds of data with a tab of their own
SHOW = (("P–E and J–E, two plots", "split"), ("P–E and J–E, one plot", "both"), ("P–E only", "P"), ("J–E only", "J"))
AMBER, REDTXT, GREEN = QColor("#8A5A00"), QColor("#B3261E"), QColor("#1E6B3C")


def to_number(text):
    """'1256.64', '10,000' and '0,5' all work. Returns None if it is not a positive number."""
    s = str(text).strip().replace(" ", "")
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    try:
        v = float(s.replace(",", "."))
    except ValueError:
        return None
    return v if 0 < v < float("inf") else None


def to_float(text):
    """Any number, '-4.5' or '1e-3' or '0,5'. None if it is not one."""
    try:
        v = float(str(text).strip().replace("−", "-").replace(",", "."))
    except ValueError:
        return None
    return v if abs(v) < float("inf") else None


def version_key(text):
    """'v1.10' gives (1, 10), so that 1.10 is newer than 1.9. None if it is not a version number."""
    m = re.fullmatch(r"v?(\d+(?:\.\d+)*)", str(text).strip())
    if not m:
        return None
    parts = [int(x) for x in m[1].split(".")]
    while len(parts) > 1 and parts[-1] == 0:      # 2.0 is the same as 2
        parts.pop()
    return tuple(parts)


def newest_release(releases):
    """Tag of the newest release on GitHub that has a Windows program to download. None if there is none."""
    tags = [r["tag_name"] for r in releases if not r.get("draft") and version_key(r["tag_name"])
            and any(a["name"].lower().endswith(".exe") for a in r.get("assets", []))]
    return max(tags, key=version_key, default=None)


def show_number(v):
    return "" if v is None else f"{v:.10g}"


def saved_settings():
    """Settings of this program; takes over those saved under its earlier name."""
    new, old = QSettings(APP, APP), QSettings("PUND DHM Analyzer", "PUND DHM Analyzer")
    if not new.allKeys():
        for k in old.allKeys():
            new.setValue(k, old.value(k))
    return new


def strip_icon(colors, w=76, h=16):
    """The colors side by side in one small picture."""
    pic = QPixmap(w, h)
    pic.fill(QColor("#B9C0C9"))
    p = QPainter(pic)
    n = len(colors)
    for i, c in enumerate(colors):
        a, b = 1 + (w - 2) * i // n, 1 + (w - 2) * (i + 1) // n
        p.fillRect(a, 1, b - a, h - 2, QColor(c))
    p.end()
    icon = QIcon(pic)
    icon.addPixmap(pic, QIcon.Selected)   # keep the true color in a selected row
    return icon


class ColorPopup(QFrame):
    """Color menu: the current palette with lighter and darker shades, recent colors, any other color."""
    recent: list = []

    def __init__(self, parent, palette, pick, automatic=""):
        super().__init__(parent, Qt.Popup)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setObjectName("popup")
        self.pick = pick
        name, colors = palette
        colors = colors[:16]
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 10)
        v.addWidget(QLabel(f"Palette: {name}"))
        g = QGridLayout()
        g.setSpacing(3)
        for i, c in enumerate(colors):
            g.addWidget(self.cell(c), 0, i)
            for r, s in enumerate(fc.shades(c), 2):
                g.addWidget(self.cell(s), r, i)
        g.setRowMinimumHeight(1, 5)
        g.setColumnStretch(len(colors), 1)
        v.addLayout(g)
        if ColorPopup.recent:
            v.addWidget(QLabel("Recent colors"))
            h = QHBoxLayout()
            h.setSpacing(3)
            for c in ColorPopup.recent:
                h.addWidget(self.cell(c))
            h.addStretch(1)
            v.addLayout(h)
        h = QHBoxLayout()
        b = QPushButton("More colors…")
        b.setToolTip("Any color, by hex code, or picked from the screen.")
        b.clicked.connect(self.more)
        h.addWidget(b)
        if automatic:
            b = QPushButton(automatic)
            b.clicked.connect(lambda: self.done(None))
            h.addWidget(b)
        h.addStretch(1)
        v.addLayout(h)

    def cell(self, c):
        b = QToolButton()
        b.setFixedSize(22, 22)
        b.setToolTip(c)
        b.setAccessibleName(c)
        b.setStyleSheet(f"QToolButton{{background:{c};border:1px solid #8D95A0;border-radius:0}}"
                        "QToolButton:hover,QToolButton:focus{border:2px solid #1E2329}")
        b.clicked.connect(lambda *_: self.done(c))
        return b

    def more(self):
        parent, pick = self.parentWidget(), self.pick
        self.close()
        c = QColorDialog.getColor(QColor(ColorPopup.recent[0] if ColorPopup.recent else "#1F5FA8"), parent, "Choose a color")
        if c.isValid():
            ColorPopup.use(c.name().upper(), pick)

    def done(self, c):
        pick = self.pick
        self.close()
        ColorPopup.use(c, pick)

    @staticmethod
    def use(c, pick):
        if c:
            ColorPopup.recent = [c, *(x for x in ColorPopup.recent if x != c)][:10]
        pick(c)


class ColorButton(QPushButton):
    """Shows one color; click to change it."""
    def __init__(self, win, field, text, tip):
        super().__init__(text)
        self.win, self.field, self.default = win, field, getattr(pp.Style(), field)
        self.color = win.settings.value(f"color/{field}", self.default)
        self.setToolTip(tip)
        self.setIconSize(QSize(16, 16))
        self.setIcon(strip_icon([self.color], 16))
        self.clicked.connect(self.menu)

    def menu(self):
        p = ColorPopup(self.win, self.win.palette_now(), self.set, "Default color")
        p.move(self.mapToGlobal(QPoint(0, self.height() + 2)))
        p.show()

    def set(self, c):
        self.color = c or self.default
        self.win.settings.setValue(f"color/{self.field}", self.color)
        self.setIcon(strip_icon([self.color], 16))
        self.win.refresh_plot()


class PaletteDialog(QDialog):
    """Make, change and delete the user's own palettes."""
    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle("My palettes")
        self.palettes = {k: list(v) for k, v in win.user_palettes.items()}
        self.last = None
        self.resize(560, 360)
        root = QHBoxLayout(self)
        lv = QVBoxLayout()
        self.list = QListWidget()
        self.list.setIconSize(QSize(76, 16))
        self.list.currentTextChanged.connect(self.show_one)
        lv.addWidget(self.list, 1)
        h = QHBoxLayout()
        for text, fn in (("New", self.new), ("Copy built-in…", self.copy_menu), ("Delete", self.delete)):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            h.addWidget(b)
        lv.addLayout(h)
        root.addLayout(lv, 1)
        rv = QVBoxLayout()
        rv.addWidget(QLabel("Name"))
        self.name = QLineEdit()
        self.name.editingFinished.connect(self.rename)
        rv.addWidget(self.name)
        rv.addWidget(QLabel("Colors (hex codes, in plotting order)"))
        self.codes = QLineEdit(placeholderText="#FF0000 #00A087 …")
        self.codes.textEdited.connect(self.codes_edited)
        rv.addWidget(self.codes)
        self.pic = QLabel()
        rv.addWidget(self.pic)
        h = QHBoxLayout()
        b = QPushButton("Add color…")
        b.setAutoDefault(False)
        b.clicked.connect(self.add)
        h.addWidget(b)
        b = QPushButton("Remove last")
        b.setAutoDefault(False)
        b.clicked.connect(lambda: self.set_colors(self.palettes.get(self.last, [])[:-1]))
        h.addWidget(b)
        h.addStretch(1)
        rv.addLayout(h)
        rv.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.finish)
        bb.rejected.connect(self.reject)
        rv.addWidget(bb)
        root.addLayout(rv, 1)
        self.fill(win.palette_now()[0])

    def fill(self, select=None):
        self.list.blockSignals(True)
        self.list.clear()
        for k, v in self.palettes.items():
            self.list.addItem(k)
            self.list.item(self.list.count() - 1).setIcon(strip_icon(v or ["#FFFFFF"]))
        self.list.blockSignals(False)
        keys = list(self.palettes)
        if keys:
            self.list.setCurrentRow(keys.index(select) if select in keys else 0)
        self.show_one(self.list.currentItem().text() if keys else "")

    def show_one(self, name):
        self.last = name or None
        colors = self.palettes.get(name, [])
        for w in (self.name, self.codes):
            w.setEnabled(bool(name))
        self.name.setText(name)
        self.codes.setText(" ".join(colors))
        self.pic.setPixmap(strip_icon(colors or ["#FFFFFF"], 250, 26).pixmap(250, 26))

    def unique(self, base):
        n, k = base, 2
        while n in self.palettes or n in fc.PALETTES:
            n, k = f"{base} {k}", k + 1
        return n

    def new(self):
        n = self.unique("New palette")
        self.palettes[n] = ["#FF0000"]
        self.fill(n)
        self.name.setFocus()
        self.name.selectAll()

    def copy_menu(self):
        m = QMenu(self)
        for k, v in fc.PALETTES.items():
            m.addAction(strip_icon(v), k, lambda k=k: self.copy(k))
        m.exec(self.sender().mapToGlobal(QPoint(0, 0)))

    def copy(self, k):
        n = self.unique(f"{k} copy")
        self.palettes[n] = list(fc.PALETTES[k])
        self.fill(n)

    def delete(self):
        if self.last:
            del self.palettes[self.last]
            self.fill()

    def rename(self):
        new = self.name.text().strip()
        if self.last and new and new != self.last:
            if new in self.palettes or new in fc.PALETTES:
                self.name.setText(self.last)
                return
            self.palettes = {new if k == self.last else k: v for k, v in self.palettes.items()}
            self.fill(new)

    def set_colors(self, colors, keep_text=False):
        if not self.last or not colors:
            return
        self.palettes[self.last] = colors
        if not keep_text:
            self.codes.setText(" ".join(colors))
        self.pic.setPixmap(strip_icon(colors, 250, 26).pixmap(250, 26))
        self.list.currentItem().setIcon(strip_icon(colors))

    def codes_edited(self, text):
        self.set_colors(fc.parse_colors(text), keep_text=True)

    def add(self):
        if not self.last:
            self.new()
        c = QColorDialog.getColor(QColor("#1F5FA8"), self, "Add a color")
        if c.isValid():
            self.set_colors(self.palettes[self.last] + [c.name().upper()])

    def finish(self):
        self.rename()
        self.accept()


class AxesDialog(QDialog):
    """Range, increment and minor ticks of the axes in the visible plot. Changes show at once."""
    NAMES = {"E": "E", "P": "P", "J": "J", "train_t": "Time, pulse trains", "train_V": "V, voltage train",
             "train_I": "I, current train", "pair_t": "Time, pulse comparison", "pair_I": "I, pulse comparison",
             "dhm_t": "Time", "dhm_V": "V", "dhm_I": "I", "dhm_P": "P", "fm_N": "Cycles"}
    NAMES |= {f"fm_{key}": menu for key, menu, *_ in ENDURANCE}
    NAMES |= {"cv_V": "V", "cv_E": "E"} | {f"cv_{key}": menu for key, menu, *_ in CV_QUANTITIES}

    def __init__(self, win):
        super().__init__(win)
        self.win, self.shown, self.rows = win, None, {}
        self.setWindowTitle("Axes")
        v = QVBoxLayout(self)
        info = QLabel("Empty fields are automatic; the gray number is the current value. "
                      "The settings apply to all measurements and to exported figures.", wordWrap=True)
        v.addWidget(info)
        self.box = QWidget()
        self.grid = QGridLayout(self.box)
        self.grid.setContentsMargins(0, 4, 0, 4)
        v.addWidget(self.box)
        self.error = QLabel(wordWrap=True)
        self.error.setStyleSheet("color:#B3261E")
        v.addWidget(self.error)
        h = QHBoxLayout()
        for text, tip, fn in (("Use zoomed view", "Take the ranges from the plot after zooming or moving it.", self.from_view),
                              ("Reset these axes", "Make all axes in this window automatic.", self.reset)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            h.addWidget(b)
        h.addStretch(1)
        b = QPushButton("Close")
        b.setAutoDefault(False)
        b.clicked.connect(self.close)
        h.addWidget(b)
        v.addLayout(h)
        v.addStretch(1)
        self.setMinimumWidth(560)

    def found(self):
        """{axis name: (unit, factor, low, high, step)} of the visible plot."""
        out = {}
        for ax in self.win.visible_plot().fig.axes:
            for which, (name, unit, k) in getattr(ax, "fv_axes", {}).items():
                lim = ax.get_xlim() if which == "x" else ax.get_ylim()
                ticks = ax.get_xticks() if which == "x" else ax.get_yticks()
                step = ticks[1] - ticks[0] if len(ticks) > 1 else 0
                out.setdefault(name, (unit, k, *lim, step))
        return out

    def sync(self):
        """Called after every redraw."""
        now = self.found()
        if (key := [(n, v[0]) for n, v in now.items()]) != self.shown:
            self.build(now)
            self.shown = key
        for n, (_, _, lo, hi, step) in now.items():
            log = self.is_log(n, self.win.axis.get(n, pp.Axis()).alt)
            for w, value in zip(self.rows[n][:3], (lo, hi, step)):
                w.setPlaceholderText("" if w is self.rows[n][2] and log else f"{value:.4g}")
            self.rows[n][2].setEnabled(not log)
            self.rows[n][3].setEnabled(not log)

    def is_log(self, name, alt):
        if name == "cv_tan":
            return self.win.tan_log.isChecked()
        return alt if name == "J" else not alt if name == "fm_N" else False

    def build(self, now):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        self.rows = {}
        for c, t in enumerate(("Axis", "From", "To", "Increment", "Minor ticks", "Scale")):
            self.grid.addWidget(QLabel(f"<b>{t}</b>"), 0, c)
        order = [n for n in self.NAMES if n in now]
        for r, n in enumerate(order, 1):
            unit, k = now[n][:2]
            a = self.win.axis.get(n, pp.Axis())
            self.grid.addWidget(QLabel(self.NAMES[n] + (f" ({unit})" if unit else "")), r, 0)
            edits = []
            for c, v in enumerate((a.lo, a.hi, a.step), 1):
                w = QLineEdit("" if v is None else f"{v * k:.6g}")
                w.setMinimumWidth(80)
                w.editingFinished.connect(self.apply)
                self.grid.addWidget(w, r, c)
                edits.append(w)
            minor = QSpinBox(minimum=0, maximum=9)
            minor.setValue(a.minor)
            minor.valueChanged.connect(self.apply)
            self.grid.addWidget(minor, r, 4)
            scale = QComboBox()
            scale.addItems({"J": ["Linear", "Log |J|"], "fm_N": ["Log", "Linear"], "cv_tan": ["Linear", "Log"]}.get(n, ["Linear"]))
            scale.setCurrentIndex(int(self.is_log(n, False) if n == "cv_tan" else a.alt))
            scale.currentIndexChanged.connect(self.apply)
            self.grid.addWidget(scale, r, 5)
            self.rows[n] = (*edits, minor, scale, k)

    def apply(self, *_):
        new, problems = {}, []
        for n, (lo, hi, step, minor, scale, k) in self.rows.items():
            name, vals = self.NAMES[n], []
            alt = scale.currentIndex() == 1
            if n == "cv_tan":
                if alt != self.win.tan_log.isChecked():
                    self.win.tan_log.click()
                    return self.apply()
                alt = False
            log = self.is_log(n, alt)
            for w, what in ((lo, "From"), (hi, "To"), (step, "Increment")):
                v = to_float(w.text()) if w.text().strip() else None
                if w.text().strip() and v is None:
                    problems.append(f"{name}: “{w.text()}” in {what} is not a number.")
                vals.append(v)
            a, b, s = vals
            low = a if a is not None else to_float(lo.placeholderText())
            high = b if b is not None else to_float(hi.placeholderText())
            if (a is not None or b is not None) and low is not None and high is not None and low >= high:
                problems.append(f"{name}: From must be smaller than To.")
                a = b = None
            if log and a is not None and a <= 0:
                problems.append(f"{name}: a log scale must start above 0.")
                a = None
            if s is not None and s <= 0:
                problems.append(f"{name}: the increment must be greater than 0.")
                s = None
            elif s and not log and None not in (low, high) and (high - low) / s > 100:
                problems.append(f"{name}: this increment would give more than 100 ticks, so it is not used.")
                s = None
            x = pp.Axis(*(None if v is None else v / k for v in (a, b, s)), minor.value(), alt)
            if x != pp.Axis():
                new[n] = x
        self.error.setText("\n".join(problems))
        rest = {n: a for n, a in self.win.axis.items() if n not in self.rows}
        if {**rest, **new} != self.win.axis:
            self.win.axis = {**rest, **new}
            self.win.refresh_plot()

    def from_view(self):
        for n, (_, _, lo, hi, _) in self.found().items():
            for w, v in zip(self.rows[n][:2], (lo, hi)):
                w.setText(f"{v:.4g}")
        self.apply()

    def reset(self):
        self.win.axis = {n: a for n, a in self.win.axis.items() if n not in self.rows}
        self.shown = None
        self.error.clear()
        self.win.refresh_plot()


class Calculator(QDialog):
    """Pad size, field, permittivity and frequency. Every field can be typed; the rest follows."""
    def __init__(self, win, entry):
        super().__init__(win)
        self.setWindowTitle("Calculator")
        area = entry.area if entry and entry.area else 1256.637
        thick = entry.thick if entry and entry.thick else 100
        self.f = {}
        v = QVBoxLayout(self)
        for title, rows in (
                ("Circular pad", (("d", "Diameter", "µm", 2 * (area / 3.141592653589793) ** 0.5), ("A", "Area", "µm²", area))),
                ("Field and voltage", (("t", "Film thickness", "nm", thick), ("V", "Voltage", "V", thick / 10),
                                       ("E", "Field", "MV/cm", 1))),
                ("Permittivity (uses the area and thickness above)",
                 (("C", "Capacitance", "pF", 8.8541878e-3 * 20 * area / thick), ("eps", "εr", "", 20))),
                ("Triangular pulse", (("r", "Rise time = fall time", "µs", 35), ("fr", "Equivalent triangle frequency", "kHz", 1000 / 140)))):
            box = QGroupBox(title)
            g = QGridLayout(box)
            for r, (key, name, unit, value) in enumerate(rows):
                w = QLineEdit(f"{value:.6g}")
                w.textEdited.connect(lambda _, k=key: self.changed(k))
                self.f[key] = w
                g.addWidget(QLabel(name), r, 0)
                g.addWidget(w, r, 1)
                g.addWidget(QLabel(unit), r, 2)
            g.setColumnMinimumWidth(0, 190)
            g.setColumnMinimumWidth(2, 50)
            v.addWidget(box)
        note = QLabel("Equivalent frequency = 1 / (4 × rise time): the triangle wave with the same dV/dt.", wordWrap=True)
        v.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def changed(self, key):
        x = {k: to_float(w.text()) for k, w in self.f.items()}
        for k in ("d", "A", "t", "r", "fr"):          # sizes and times must be positive
            if x[k] is not None and x[k] <= 0:
                x[k] = None

        def put(k, fn):
            try:
                x[k] = fn()
                text = f"{x[k]:.6g}"
            except (TypeError, ZeroDivisionError, ValueError):
                x[k], text = None, ""
            self.f[k].setText(text)
        if key == "d":
            put("A", lambda: 3.141592653589793 * x["d"] ** 2 / 4)
        if key == "A":
            put("d", lambda: 2 * (x["A"] / 3.141592653589793) ** 0.5)
        if key in ("t", "V"):
            put("E", lambda: x["V"] / x["t"] * 10)
        if key == "E":
            put("V", lambda: x["E"] * x["t"] / 10)
        if key in ("d", "A", "t", "C"):
            put("eps", lambda: x["C"] * x["t"] / (8.8541878e-3 * x["A"]))
        if key == "eps":
            put("C", lambda: x["eps"] * 8.8541878e-3 * x["A"] / x["t"])
        if key == "r":
            put("fr", lambda: 1000 / (4 * x["r"]))
        if key == "fr":
            put("r", lambda: 1000 / (4 * x["fr"]))


class HeaderDialog(QDialog):
    """Everything the tester wrote in the header of one measurement."""
    def __init__(self, win, entry):
        super().__init__(win)
        self.setWindowTitle(f"File header: {entry.label}")
        self.resize(560, 620)
        v = QVBoxLayout(self)
        path = QLabel(str(entry.table.path), wordWrap=True, textInteractionFlags=Qt.TextSelectableByMouse)
        v.addWidget(path)
        self.search = QLineEdit(placeholderText="Search")
        v.addWidget(self.search)
        meta = list(entry.table.meta.items())
        self.t = ResultsTable(len(meta), 2)
        self.t.setHorizontalHeaderLabels(["Parameter", "Value"])
        self.t.verticalHeader().hide()
        self.t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.t.setAlternatingRowColors(True)
        self.t.horizontalHeader().setStretchLastSection(True)
        for r, (k, x) in enumerate(meta):
            self.t.setItem(r, 0, QTableWidgetItem(k))
            self.t.setItem(r, 1, QTableWidgetItem(x))
        self.t.resizeColumnToContents(0)
        v.addWidget(self.t, 1)
        if not meta:
            v.addWidget(QLabel("This file has no header."))
        self.search.textChanged.connect(self.filter)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        b = bb.addButton("Copy all", QDialogButtonBox.ActionRole)
        b.clicked.connect(lambda: self.t.copy(True))
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def filter(self, text):
        for r in range(self.t.rowCount()):
            self.t.setRowHidden(r, not any(text.lower() in self.t.item(r, c).text().lower() for c in (0, 1)))


class GuideDialog(QDialog):
    def __init__(self, win, title=f"{APP} user guide", files=("GUIDE.md",)):
        super().__init__(win)
        self.setWindowTitle(title)
        self.resize(820, 700)
        v = QVBoxLayout(self)
        self.view = QTextBrowser(openExternalLinks=True)
        texts = [(HERE / f).read_text(encoding="utf-8") for f in files if (HERE / f).exists()]
        if not texts:
            self.view.setPlainText(f"{files[0]} is missing from the program folder. See {SOURCE}")
        elif files[0].endswith(".md"):
            self.view.setMarkdown(texts[0])
        else:
            self.view.setPlainText(("\n\n" + "=" * 78 + "\n\n").join(texts))
        self.search = QLineEdit(placeholderText="Search, then press Enter for the next hit")
        self.search.returnPressed.connect(self.find)
        v.addWidget(self.search)
        v.addWidget(self.view, 1)

    def find(self):
        if not self.view.find(self.search.text()):
            self.view.moveCursor(self.view.textCursor().MoveOperation.Start)
            self.view.find(self.search.text())

    def go_to(self, heading):
        self.view.moveCursor(self.view.textCursor().MoveOperation.End)
        self.view.moveCursor(self.view.textCursor().MoveOperation.Start)
        block = self.view.document().begin()
        while block.isValid():
            if block.blockFormat().headingLevel() and block.text().strip() == heading:
                c = self.view.textCursor()
                c.setPosition(block.position())
                self.view.setTextCursor(c)
                bar = self.view.verticalScrollBar()
                bar.setValue(bar.value() + self.view.cursorRect().top() - 8)
                return
            block = block.next()


class Entry:
    """One row in the file list."""
    def __init__(self, table):
        self.color = None      # chosen by hand; None = from the palette
        self.legend_text = ""  # typed by hand; empty = automatic
        self.table = table
        self.label = table.label
        self.area = table.file_area_um2
        t = table.file_thickness_nm
        self.thick = t if t and t == t else None
        self.use = True
        self.result = None
        self.error = "Not calculated yet"

    @property
    def legend(self):
        c = self.table.conditions
        return f"{self.label} ({c})" if self.table.count > 1 and c else self.label

    def run(self, options):
        self.result, self.error = None, ""
        if self.area is None or self.thick is None:
            self.error = "Enter " + " and ".join(
                n for n, v in (("electrode area", self.area), ("thickness", self.thick)) if v is None)
            return
        try:
            self.result = process(self.table, self.area, self.thick, options)
        except DataError as e:
            self.error = str(e)
        except Exception as e:  # keep the other files working
            self.error = f"Could not process this file ({type(e).__name__}: {e})"

    @property
    def needs_input(self):
        return self.area is None or self.thick is None


def color_title_bar(widget, background, text):
    """Color the window's own title bar. Works on Windows 11; returns False everywhere else."""
    if sys.platform != "win32" or sys.getwindowsversion().build < 22000:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        fn = ctypes.windll.dwmapi.DwmSetWindowAttribute
        fn.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        fn.restype = ctypes.c_long
        ok = True
        for attribute, color in ((35, background), (36, text), (34, background)):    # caption, text, border
            c = QColor(color)
            value = wintypes.DWORD(c.red() | c.green() << 8 | c.blue() << 16)
            ok &= fn(int(widget.winId()), attribute, ctypes.byref(value), ctypes.sizeof(value)) == 0
        return ok
    except Exception:                       # only decoration: never stop the program for it
        return False


class TitleStrip(QFrame):
    """Green strip at the top of the window: logo, file name, folder and program name."""
    def __init__(self, icon):
        super().__init__()
        self.setObjectName("strip")
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 4, 10, 4)
        h.setSpacing(8)
        pic = QLabel()
        pic.setPixmap(icon.pixmap(20, 20))
        self.label = QLabel()
        self.label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)      # long names never widen the window
        h.addWidget(pic)
        h.addWidget(self.label, 1)
        self.text = ""

    def set_text(self, text):
        self.text = text
        self.setToolTip(text)
        self.label.setText(self.label.fontMetrics().elidedText(text, Qt.ElideMiddle, max(50, self.width() - 50)))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.set_text(self.text)


class Toolbar(NavigationToolbar2QT):
    """Home, back, forward, move, zoom. Saving and axis settings have their own windows here."""
    toolitems = [t for t in NavigationToolbar2QT.toolitems if t[0] in ("Home", "Back", "Forward", "Pan", "Zoom")]


class Plot(QWidget):
    def __init__(self):
        super().__init__()
        self.fig = Figure(layout="constrained", facecolor="white", dpi=100)
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.bar = Toolbar(self.canvas, self, coordinates=False)
        self.bar.setMinimumWidth(190)
        self.bar.setStyleSheet("QToolBar{border:0}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.top = QHBoxLayout()
        self.top.addWidget(self.bar, 1)
        lay.addLayout(self.top)
        self.second = QHBoxLayout()
        lay.addLayout(self.second)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setWidget(self.canvas)
        lay.addWidget(self.scroll, 1)

    def redraw(self, draw, message="", min_height=0):
        self.fig.clear()
        self.canvas.setMinimumHeight(min_height)
        if message:
            self.fig.text(0.5, 0.5, message, ha="center", va="center", fontsize=12, color="#5B6470", wrap=True)
        else:
            draw(self.fig)
        self.bar.update()          # forget the zoom history of the previous plot
        self.canvas.draw_idle()


class ResultsTable(QTableWidget):
    """Ctrl+C copies the selection with headers, ready for Origin or Excel."""
    def keyPressEvent(self, e):
        if e.matches(QKeySequence.Copy):
            self.copy()
        else:
            super().keyPressEvent(e)

    def copy(self, everything=False):
        rows = list(range(self.rowCount())) if everything else sorted({i.row() for i in self.selectedIndexes()})
        cols = list(range(self.columnCount())) if everything else sorted({i.column() for i in self.selectedIndexes()})
        if not rows:
            return
        lines = ["\t".join(self.horizontalHeaderItem(c).text().replace("\n", " ") for c in cols)]
        lines += ["\t".join(self.item(r, c).text() for c in cols) for r in rows]
        QApplication.clipboard().setText("\n".join(lines).replace("−", "-"))


class ExportDialog(QDialog):
    def __init__(self, win, entries, current):
        super().__init__(win)
        self.setWindowTitle("Export")
        self.win, self.entries, self.current = win, entries, current
        self.runs, self.sweeps = win.active_kind("FM"), win.active_kind("CV")
        s = win.settings
        root = QHBoxLayout(self)
        left = QVBoxLayout()
        root.addLayout(left)

        parts = [f"{len(group)} {name}" for name, group in
                 (("loops", entries), ("endurance", self.runs), ("C–V", self.sweeps)) if group]
        box = QGroupBox(f"What to save ({', '.join(parts)})")
        v = QVBoxLayout(box)
        v.setSpacing(2)
        self.checks = {}
        many = len(entries) > 1
        for key, text, on in (("origin_xlsx", "Plotted data for Origin, Excel (.xlsx)", True),
                              ("origin_txt", "Plotted data for Origin, text (.txt)", False),
                              ("summary", "Results table: Pr, Ec, εr, tan δ … (CSV)", True),
                              ("each", "P–E and J–E figures per measurement", True),
                              ("time", "Transient figure per measurement: voltage, current, P vs U", True),
                              ("fm", "Endurance figures: ticked runs together", True),
                              ("cv", "C–V figures: capacitance, εr, tan δ as chosen in the tab", True),
                              ("grid", "All measurements in one figure, 3 per row (P–E, J–E)", many),
                              ("overlay", "Comparison figures: P–E, J–E, and both together", many),
                              ("xlsx", "Full record per measurement with file header (.xlsx)", False),
                              ("csv", "Loop only, one file per measurement (.csv)", False)):
            c = QCheckBox(text)
            c.setChecked(on)
            self.checks[key] = c
            if key in ("each", "time", "grid", "overlay", "xlsx", "csv") and not entries \
                    or key == "fm" and not self.runs or key == "cv" and not self.sweeps \
                    or key == "summary" and not entries and not self.sweeps:
                c.setChecked(False)
                c.setEnabled(False)
            v.addWidget(c)
        left.addWidget(box)

        box = QGroupBox("Figure format")
        f = QFormLayout(box)
        d = pp.Style()

        def spin(name, default, lo, hi, step, suffix):
            w = QDoubleSpinBox(decimals=1, minimum=lo, maximum=hi, singleStep=step, suffix=suffix)
            w.setValue(float(s.value(f"style/{name}", default)))
            w.valueChanged.connect(lambda *_: self.timer.start(200))
            return w
        self.width = spin("width_mm", d.width_mm, 30, 400, 5, " mm")
        self.height_ = spin("height_mm", d.height_mm, 30, 400, 5, " mm")
        self.label = spin("label_pt", d.label_pt, 4, 40, 1, " pt")
        self.tick = spin("tick_pt", d.tick_pt, 4, 40, 1, " pt")
        self.frame = spin("frame_lw", d.frame_lw, 0.5, 6, 0.5, " pt")
        self.line = spin("line_lw", d.line_lw, 0.5, 6, 0.5, " pt")
        self.dpi = QSpinBox(minimum=72, maximum=1000, singleStep=100, suffix=" dpi")
        self.dpi.setValue(int(s.value("style/dpi", d.dpi)))
        saved = str(s.value("style/formats", d.fmt)).split(",")
        self.fmt = {}
        types = QWidget()
        tg = QGridLayout(types)
        tg.setContentsMargins(0, 0, 0, 0)
        for i, (name, key, tip) in enumerate((
                ("TIFF", "tiff", ""), ("JPG", "jpg", ""), ("PNG", "png", ""),
                ("PDF", "pdf", "Vector, can be edited"), ("SVG", "svg", "Vector, can be edited"),
                ("PowerPoint", "pptx", "One .pptx file with all figures, P–E and J–E side by side"))):
            c = QCheckBox(name)
            c.setToolTip(tip)
            c.setChecked(key in saved)
            self.fmt[key] = c
            tg.addWidget(c, i // 3, i % 3)
        self.show_ = QComboBox()
        for name, key in SHOW:
            self.show_.addItem(name, key)
        self.show_.setCurrentIndex(self.show_.findData(win.show_box.currentData()))
        self.show_.currentIndexChanged.connect(lambda *_: self.preview())
        def pair(a, b):
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(a)
            h.addWidget(b)
            return w
        for name, w in (("Curves", self.show_), ("Width, height", pair(self.width, self.height_)),
                        ("Text: labels, numbers", pair(self.label, self.tick)),
                        ("Lines: frame, curves", pair(self.frame, self.line)),
                        ("Resolution", self.dpi), ("File types", types)):
            f.addRow(name, w)
        b = QPushButton("Reset to defaults")
        b.clicked.connect(self.reset)
        f.addRow("", b)
        left.addWidget(box)

        box = QGroupBox("Save in")
        h = QHBoxLayout(box)
        self.folder = QLineEdit(str((entries or self.runs or self.sweeps)[0].table.path.parent / "Results"))
        self.folder.setMinimumWidth(320)
        b = QPushButton("Browse…")
        b.clicked.connect(self.browse)
        h.addWidget(self.folder, 1)
        h.addWidget(b)
        left.addWidget(box)
        left.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        ok = bb.addButton("Export", QDialogButtonBox.AcceptRole)
        ok.setDefault(True)
        ok.setObjectName("primary")
        bb.accepted.connect(self.go)
        bb.rejected.connect(self.reject)
        left.addWidget(bb)

        right = QGroupBox("Preview")
        rv = QVBoxLayout(right)
        self.which = QComboBox()
        for name, key in (("P–E and J–E", "loop"), ("Transient", "time"), ("Comparison, P–E", "P"),
                          ("Comparison, J–E", "J"), ("Comparison, both", "both"), ("Endurance", "fm"),
                          ("C–V", "cv")):
            if {"fm": self.runs, "cv": self.sweeps}.get(key, entries):
                self.which.addItem(name, key)
        if win.tabs.currentIndex() == 1:
            q = win.quantity.currentData()
            self.which.setCurrentIndex(max(0, self.which.findData("P" if q == "split" else q)))
        elif win.tabs.currentIndex() == 3:
            self.which.setCurrentIndex(1)
        elif win.tabs.currentIndex() == 4:
            self.which.setCurrentIndex(max(0, self.which.findData("fm")))
        elif win.tabs.currentIndex() == 5:
            self.which.setCurrentIndex(max(0, self.which.findData("cv")))
        self.which.currentIndexChanged.connect(lambda *_: self.preview())
        rv.addWidget(self.which)
        self.pic = QLabel(alignment=Qt.AlignCenter)
        self.pic.setMinimumSize(620, 420)
        self.pic.setStyleSheet("background:#E3E6EA")
        rv.addWidget(self.pic, 1)
        root.addWidget(right, 1)
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.preview)
        self.preview()

    def style_(self):
        return pp.Style(self.width.value(), self.height_.value(), self.label.value(), self.tick.value(),
                        self.frame.value(), self.line.value(), self.dpi.value(),
                        **self.win.colors())

    def reset(self):
        d = pp.Style()
        for w, v in ((self.width, d.width_mm), (self.height_, d.height_mm), (self.label, d.label_pt),
                     (self.tick, d.tick_pt), (self.frame, d.frame_lw), (self.line, d.line_lw), (self.dpi, d.dpi)):
            w.setValue(v)
        for k, c in self.fmt.items():
            c.setChecked(k == d.fmt)

    def preview(self):
        e = self.current if self.current in self.entries else (self.entries or [None])[0]
        st, key, show = self.style_(), self.which.currentData(), self.show_.currentData()
        if key == "loop":
            figs = [pp.loop_figure(e.result, st, part) for part in ("PJ" if show == "split" else [show])]
        elif key == "fm":
            figs = [pp.endurance_figure(self.win.legend_items(self.runs), st, q, self.win.looks(self.runs))
                    for q in self.fm_parts()]
        elif key == "cv":
            figs = [pp.cv_figure(self.win.legend_items(self.sweeps), st, q, self.win.looks(self.sweeps))
                    for q in self.cv_parts()]
        elif key == "time":
            figs = [pp.transient_figure(e.table, st, **self.win.time_options())]
        else:
            figs = [pp.overlay_figure(self.win.legend_items(), st, key, self.win.looks())]
        # separate figures are shown next to each other with a gap, because they are separate files
        gap = 10
        w, h = figs[0].get_size_inches()
        dpi = min((600 - gap * (len(figs) - 1)) / (w * len(figs)), 400 / h)
        pics = []
        for fig in figs:
            canvas = FigureCanvasAgg(fig)
            fig.set_dpi(dpi)
            canvas.draw()
            buf = canvas.buffer_rgba()
            pics.append(QImage(bytes(buf), buf.shape[1], buf.shape[0], buf.shape[1] * 4,
                               QImage.Format_RGBA8888).copy())
        sheet = QPixmap(sum(p.width() for p in pics) + gap * (len(pics) - 1), pics[0].height())
        sheet.fill(Qt.transparent)
        painter, x0 = QPainter(sheet), 0
        for p in pics:
            painter.drawImage(x0, 0, p)
            x0 += p.width() + gap
        painter.end()
        self.pic.setPixmap(sheet)

    def cv_parts(self):
        have = {q for e in self.sweeps for q in e.result.series}
        return [p for p in self.win.cv_show.currentData().split("|") if p in have or p == "eps+tan"] or ["C"]

    def fm_parts(self):
        q = self.win.fm_show.currentData()
        have = {c for e in self.runs for c in e.result.series}
        parts = [k for k, _, _, _, curves, _ in ENDURANCE
                 if k in (("Pr", "Ec") if q == "split" else (q,)) and have & set(curves)]
        return parts or ["Pr"]

    def browse(self):
        d = QFileDialog.getExistingDirectory(self, "Save in", str(Path(self.folder.text()).parent))
        if d:
            self.folder.setText(d)

    def go(self):
        st, show = self.style_(), self.show_.currentData()
        on = {k: c.isChecked() for k, c in self.checks.items()}
        formats = [k for k, c in self.fmt.items() if c.isChecked()]
        if not any(on.values()):
            QMessageBox.information(self, APP, "Tick at least one thing to save.")
            return
        if any(on[k] for k in ("each", "time", "grid", "overlay", "fm", "cv")) and not formats:
            QMessageBox.information(self, APP, "Tick at least one file type for the figures.")
            return
        out = Path(self.folder.text().strip())
        # unique, filesystem-safe names, also when two folders hold the same file name
        names, seen = [], set()
        for e in self.entries:
            base = re.sub(r'[<>:"/\\|?*]', "_", e.label)
            n, k = base, 2
            while n.lower() in seen:
                n, k = f"{base}_{k}", k + 1
            seen.add(n.lower())
            names.append(n)
        time, looks, curves = self.win.time_options(), self.win.looks(), self.win.legend_items()
        titles = [(pp.shorten(e.legend, 44), e.result) for e in self.entries]
        what = {"P": "P-E", "J": "J-E", "both": "P-E_and_J-E"}
        parts = "PJ" if show == "split" else [show]

        jobs = []                    # ([file names], function)
        slides = fx.Slides() if "pptx" in formats else None

        def data(name, fn):
            jobs.append(([name], lambda: fn(out / name)))

        def figure(name, title, make):
            files = [f"{name}.{x}" for x in formats if x != "pptx"]

            def job():
                pic = fx.Picture(make(), st.dpi)
                for f in files:
                    pic.save(out / f, f.rsplit(".", 1)[1])
                if slides:
                    slides.add(title, pic)
            jobs.append((files, job))

        if on["origin_xlsx"] or on["origin_txt"]:
            opt = {k: v for k, v in time.items() if k != "pair"}
            tables = fx.origin_tables([(name, e.table, e.result) for (name, _), e in zip(curves, self.entries)],
                                      **opt) if self.entries else []
            if self.runs:
                tables.append(("Endurance", fx.endurance_table(self.win.legend_items(self.runs))))
            if self.sweeps:
                tables.append(("C-V", fx.cv_table(self.win.legend_items(self.sweeps))))
            if on["origin_xlsx"]:
                data("Origin_data.xlsx", lambda p: fx.save_origin_xlsx(tables, p))
            if on["origin_txt"]:
                for sheet, columns in tables:
                    data(f"Origin_{sheet}.txt", lambda p, c=columns: fx.save_origin_txt(c, p))
        for n, e in zip(names, self.entries):
            if on["xlsx"]:
                data(f"{n}_data.xlsx", lambda p, e=e: save_workbook(
                    e.table, e.result, p, time["width_s"], time["delay_s"], time["order"], time["loop"]))
            if on["csv"]:
                data(f"{n}_E_P_J_combined.csv", lambda p, e=e: save_loop_csv(e.result, p))
            if on["each"]:
                for q in parts:
                    figure(f"{n}_{what[q]}", e.legend, lambda e=e, q=q: pp.loop_figure(e.result, st, q))
            if on["time"]:
                figure(f"{n}_transient", f"{e.legend}: transient",
                       lambda e=e: pp.transient_figure(e.table, st, **time))
        if on["overlay"]:
            for q in ("P", "J", "both"):
                figure(f"Compare_{what[q]}", "Comparison" + (", one plot" if q == "both" else ""),
                       lambda q=q: pp.overlay_figure(curves, st, q, looks))
        if on["fm"]:
            for q in self.fm_parts():
                figure(f"Endurance_{q}", "Endurance", lambda q=q: pp.endurance_figure(
                    self.win.legend_items(self.runs), st, q, self.win.looks(self.runs)))
        if on["cv"]:
            for q in self.cv_parts():
                name = {"eps": "permittivity", "tan": "tan_delta", "eps+tan": "permittivity_and_tan_delta"}.get(q, q)
                figure(f"CV_{name}", "C-V", lambda q=q: pp.cv_figure(self.win.legend_items(self.sweeps), st, q, self.win.looks(self.sweeps)))
        if on["grid"]:
            pages = [titles[i:i + 12] for i in range(0, len(titles), 12)]
            for q in parts:
                for i, page in enumerate(pages, 1):
                    tail = f"_{i}" if len(pages) > 1 else ""
                    figure(f"All_{what[q]}{tail}", f"All measurements, {what[q].replace('_', ' ')}{tail.replace('_', ' ')}",
                           lambda q=q, page=page: pp.grid_figure(page, st, q))
        if on["summary"]:
            rows = [(e.table, e.area, e.thick, e.result, e.error) for e in self.win.entries
                    if e.use and e.table.kind not in OWN_TAB]
            if rows:
                data("Summary_table.csv", lambda p: save_summary_csv(rows, p))
            if self.sweeps:
                data("CV_results.csv", lambda p: save_cv_csv(
                    [(e.table, e.area, e.thick, e.result) for e in self.sweeps], p))
        if slides and any(on[k] for k in ("each", "time", "grid", "overlay", "fm", "cv")):
            data("Figures.pptx", slides.save)

        files = [f for fs, _ in jobs for f in fs]
        exist = [f for f in files if (out / f).exists()]
        if exist and QMessageBox.question(
                self, APP, f"{len(exist)} file(s) with the same name are already in this folder, "
                f"for example {exist[0]}.\n\nReplace them?") != QMessageBox.Yes:
            return
        prog = QProgressDialog("Saving…", "Stop", 0, len(jobs), self)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(400)
        done = 0
        try:
            out.mkdir(parents=True, exist_ok=True)
            for i, (fs, job) in enumerate(jobs):
                prog.setLabelText(f"Saving {fs[0]}" if fs else "Drawing figures for PowerPoint")
                prog.setValue(i)
                QApplication.processEvents()
                if prog.wasCanceled():
                    break
                job()
                done += len(fs)
        except MemoryError:
            prog.close()
            QMessageBox.warning(self, APP, f"Saved {done} of {len(files)} files, then ran out of memory.\n\n"
                                "Choose a lower resolution or tick fewer measurements.")
            return
        except (OSError, ValueError, ImportError) as err:
            prog.close()
            QMessageBox.warning(self, APP, f"Saved {done} of {len(files)} files, then stopped:\n\n{err}\n\n"
                                "If the file is open in Excel or another program, close it and try again.")
            return
        prog.setValue(len(jobs))
        for k in ("width_mm", "height_mm", "label_pt", "tick_pt", "frame_lw", "line_lw", "dpi"):
            self.win.settings.setValue(f"style/{k}", getattr(st, k))
        self.win.settings.setValue("style/formats", ",".join(formats))
        self.win.exported(out, done)
        self.accept()


class Main(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.net = None                       # connection for the update check, made when needed
        self.settings = settings or saved_settings()
        self.entries: list[Entry] = []
        self.busy = False
        self.axis = {}              # axis name: pp.Axis, only the ones changed by the user
        self.axes_dialog = None
        try:
            self.user_palettes = json.loads(self.settings.value("palettes", "") or "{}")
            ColorPopup.recent = json.loads(self.settings.value("recent", "") or "[]")
        except ValueError:
            self.user_palettes = {}
        self.setWindowTitle(f"{APP} {VERSION}")
        self.setAcceptDrops(True)
        self.setWindowIcon(QIcon(str(HERE / "ferroview.ico")))
        room = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1480, room.width() - 20), min(860, room.height() - 50))

        # ---- left: files, geometry, options
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(10, 10, 6, 10)
        row = QHBoxLayout()
        b_open = QPushButton("Open files…")
        b_open.clicked.connect(self.open_dialog)
        self.b_remove = QPushButton("Remove")
        self.b_remove.setToolTip("Take the selected rows off the list. The files themselves are not touched.")
        self.b_remove.clicked.connect(self.remove)
        self.b_export = QPushButton("Export…")
        self.b_export.setObjectName("primary")
        self.b_export.clicked.connect(self.export)
        row.addWidget(b_open)
        row.addWidget(self.b_remove)
        row.addStretch(1)
        row.addWidget(self.b_export)
        lv.addLayout(row)

        self.files = QTableWidget(0, 6)
        self.files.setHorizontalHeaderLabels(["Measurement", "Type", "Area\n(µm²)", "Thickness\n(nm)", "Status", "Color"])
        self.files.verticalHeader().hide()
        self.files.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.files.setAlternatingRowColors(True)
        self.files.setTextElideMode(Qt.ElideMiddle)
        hh = self.files.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Interactive)
        self.files.setColumnWidth(0, 160)
        for c in (1, 2, 3, 4):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.Fixed)
        self.files.setColumnWidth(5, 48)
        hh.moveSection(5, 1)            # shown next to the name
        self.files.setIconSize(QSize(28, 14))
        self.files.cellClicked.connect(lambda r, c: self.color_menu([r], r) if c == 5 else None)
        self.files.setContextMenuPolicy(Qt.CustomContextMenu)
        self.files.customContextMenuRequested.connect(self.row_menu)
        self.files.itemChanged.connect(self.cell_edited)
        self.files.itemSelectionChanged.connect(self.selection_changed)
        lv.addWidget(self.files, 1)

        geo = QGroupBox("Set area and thickness")
        g = QGridLayout(geo)
        self.area = QLineEdit(self.settings.value("area", ""))
        self.diam = QLineEdit()
        self.thick = QLineEdit(self.settings.value("thick", ""))
        self.diam.setToolTip("For circular pads: type the diameter and the area is filled in.")
        self.thick.setToolTip("Used for E = V / thickness. If you measure two top pads in series through a floating\n"
                              "bottom electrode, enter twice the film thickness.")
        self.diam.textEdited.connect(self.from_diameter)
        self.area.textEdited.connect(lambda *_: self.diam.clear())
        for r, (t, w, u) in enumerate((("Electrode area", self.area, "µm²"),
                                       ("or pad diameter", self.diam, "µm"), ("Film thickness", self.thick, "nm"))):
            g.addWidget(QLabel(t), r, 0)
            g.addWidget(w, r, 1)
            g.addWidget(QLabel(u), r, 2)
        h = QHBoxLayout()
        for text, fn, tip in (("Apply to all", lambda: self.apply_geometry(True), ""),
                              ("Apply to selected", lambda: self.apply_geometry(False), ""),
                              ("Use file values", self.use_file_values,
                               "Go back to the area and thickness written in each file's header.")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            h.addWidget(b)
        g.addLayout(h, 3, 0, 1, 3)
        lv.addWidget(geo)

        opt = QGroupBox("Analysis")
        o = QFormLayout(opt)
        self.order = QComboBox()
        self.order.addItem("P, U, N, D", "PUND")
        self.order.addItem("N, D, P, U", "NDPU")
        self.method = QComboBox()
        self.method.addItem("Follow each pulse (recommended)", False)
        self.method.addItem("First zero crossing (old MATLAB method)", True)
        self.method.setToolTip(
            "Follow each pulse: Pr is read when the field returns to zero after the peak; Ec is read on the rising edge.\n"
            "First zero crossing: anywhere in the data, as in the MATLAB scripts FerroView grew from. Use it to compare with older results.")
        self.centre = QCheckBox("Centre loop vertically")
        self.rescale = QCheckBox("Correct P for my electrode area")
        self.rescale.setToolTip("The tester calculates polarization with the area typed into the tester.\n"
                                "Tick this if that area was wrong and the one entered here is right.")
        self.loop = QComboBox()
        for name, k in (("Loop 1: V+, I1, P1", 1), ("Loop 2: V+, I2, P2", 2), ("Loop 3: V−, I3, P3", 3)):
            self.loop.addItem(name, k)
        self.loop.setToolTip("The tester stores three loops per DHM measurement.")
        o.addRow("DHM loop", self.loop)
        o.addRow("PUND pulse order", self.order)
        o.addRow("PUND Pr and Ec", self.method)
        o.addRow(self.centre)
        o.addRow(self.rescale)
        for w in (self.order, self.method, self.loop):
            w.currentIndexChanged.connect(self.recalculate)
        for w in (self.centre, self.rescale):
            w.toggled.connect(self.recalculate)
        lv.addWidget(opt)

        # ---- right: plots over results
        self.show_box = QComboBox()
        for name, key in SHOW:
            self.show_box.addItem(name, key)
        self.quantity = QComboBox()
        for name, key in SHOW:
            self.quantity.addItem(name, key)
        self.fm_show = QComboBox()
        self.fm_show.setMaxVisibleItems(20)
        self.fm_show.addItem("Pr and Ec, two plots", "split")
        for key, menu, *_ in ENDURANCE:
            self.fm_show.addItem(menu, key)
        self.cv_show = QComboBox()
        for menu, key in (("C and tan δ, two plots", "C|tan"), ("εr and tan δ, two plots", "eps|tan"),
                          ("εr and tan δ, one plot", "eps+tan"), *((m, k) for k, m, *_ in CV_QUANTITIES)):
            self.cv_show.addItem(menu, key)
        self.cv_x = QComboBox()
        self.cv_x.addItem("against V", "V")
        self.cv_x.addItem("against E", "E")
        self.tan_log = QCheckBox("Log tan δ")
        self.tan_log.setToolTip("Log scale for tan δ. Switched on by itself when tan δ covers a wide range.")
        self.tan_log.clicked.connect(self.tan_log_clicked)
        self.tan_auto = True
        self.pair = QComboBox()
        self.pair.addItem("P vs U", "PU")
        self.pair.addItem("N vs D", "ND")
        self.pwidth = QDoubleSpinBox(decimals=2, minimum=0, maximum=1e9, singleStep=5, suffix=" µs")
        self.pwidth.setSpecialValueText("From file")
        self.pwidth.setToolTip("Length of one pulse on the time axis. “From file” uses the recorded time (set to 0).\n"
                               "Type a value, for example 70, to stretch every pulse to that length.")
        self.pdelay = QDoubleSpinBox(decimals=2, minimum=0, maximum=1e9, singleStep=5, suffix=" µs")
        self.pdelay.setSpecialValueText("Half a pulse")
        self.pdelay.setToolTip("Gap drawn between the pulses (not the real waiting time).\n"
                               "Half a pulse is 35 µs for 70 µs pulses.")
        for w in (self.pwidth, self.pdelay):
            w.setKeyboardTracking(False)
            w.setFixedWidth(112)
            w.valueChanged.connect(self.refresh_plot)
        for w in (self.show_box, self.quantity, self.pair, self.fm_show, self.cv_show, self.cv_x):
            w.currentIndexChanged.connect(self.refresh_plot)
        self.tabs = QTabWidget()
        self.plots = {}
        for key, name in (("loop", "Loop"), ("compare", "Compare"), ("all", "All"), ("time", "Transient"), ("fm", "Endurance"),
                          ("cv", "C–V")):
            self.plots[key] = Plot()
            self.tabs.addTab(self.plots[key], name)
        self.tabs.currentChanged.connect(self.tab_changed)
        self.fit = QTimer(self, singleShot=True, interval=150)
        self.fit.timeout.connect(lambda: self.tabs.currentIndex() in (1, 4, 5) and self.refresh_plot())
        for key in ("compare", "fm", "cv"):
            self.plots[key].canvas.mpl_connect("resize_event", lambda *_: self.fit.start())
        corner = QWidget()
        ch = QHBoxLayout(corner)
        ch.setContentsMargins(0, 2, 6, 2)
        row2 = QWidget()                  # colors and pulse timing
        ch2 = QHBoxLayout(row2)
        ch2.setContentsMargins(0, 0, 6, 2)
        ch2.addStretch(1)
        self.show_label = QLabel("Show")
        ch.addWidget(self.show_label)
        ch.addWidget(self.show_box)
        ch.addWidget(self.quantity)
        for w in (self.fm_show, self.cv_show, self.cv_x, self.tan_log):
            ch.addWidget(w)
        self.time_labels = [QLabel("Pulse width"), QLabel("Gap")]
        ch.addWidget(self.pair)
        for w in (self.time_labels[0], self.pwidth, self.time_labels[1], self.pdelay):
            ch2.addWidget(w)
        self.pal = QComboBox()
        self.pal.setIconSize(QSize(76, 16))
        self.pal.setFixedWidth(165)
        self.pal.view().setMinimumWidth(220)
        self.pal.setMaxVisibleItems(32)
        self.pal.setToolTip("Colors for the curves in this plot, in the order of the file list.\n"
                            "To color one curve yourself, click its color in the file list.")
        self.spread = QCheckBox("Spread")
        self.spread.setToolTip("On: space the colors evenly over the whole palette (good for a series, e.g. frequency).\n"
                               "Off: take the colors one after the other.")
        self.reverse = QCheckBox("Reverse")
        self.pal_label = QLabel("Colors")
        for w in (self.pal_label, self.pal, self.spread, self.reverse):
            ch2.addWidget(w)
        self.c_p = ColorButton(self, "p_color", "P", "Color of the polarization curve")
        self.c_j = ColorButton(self, "j_color", "J", "Color of the current curve")
        self.c_a = ColorButton(self, "a_color", "P", "Color of the first pulse in the comparison")
        self.c_b = ColorButton(self, "b_color", "U", "Color of the second pulse in the comparison")
        for w in (self.c_p, self.c_j, self.c_a, self.c_b):
            ch2.addWidget(w)
        self.b_axes = QPushButton("Axes…")
        self.b_axes.setToolTip("Range, increment and minor ticks of the x and y axes, and log scale for J")
        self.b_axes.clicked.connect(self.open_axes)
        ch.addWidget(self.b_axes)
        self.fill_palettes(self.settings.value("palette", "Default"))
        self.spread.setChecked(self.settings.value("spread", "false") in (True, "true"))
        self.reverse.setChecked(self.settings.value("reverse", "false") in (True, "true"))
        self.pal.activated.connect(self.palette_chosen)
        for w in (self.spread, self.reverse):
            w.toggled.connect(self.colors_changed)
        self.controls, self.controls2 = corner, row2        # moved into the visible tab

        bottom = QWidget()
        bv = QVBoxLayout(bottom)
        bv.setContentsMargins(0, 4, 0, 0)
        self.note = QLabel(wordWrap=True, textInteractionFlags=Qt.TextSelectableByMouse)
        self.note.setObjectName("note")
        bv.addWidget(self.note)
        self.table = ResultsTable(0, 1 + len(PARAMETERS))
        self.table.setHorizontalHeaderLabels(["Measurement"] + [f"{a}\n({u})" for _, a, u in PARAMETERS])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        bv.addWidget(self.table, 1)
        cr = QHBoxLayout()
        b = QPushButton("Copy table")
        b.setToolTip("Copy all results, ready to paste into Origin or Excel.")
        b.clicked.connect(lambda: (self.table.copy(True), self.statusBar().showMessage("Results copied", 4000)))
        cr.addStretch(1)
        cr.addWidget(b)
        bv.addLayout(cr)

        vs = QSplitter(Qt.Vertical)
        vs.addWidget(self.tabs)
        vs.addWidget(bottom)
        vs.setSizes([590, 240])
        vs.setCollapsible(0, False)
        hs = QSplitter()
        hs.addWidget(left)
        hs.addWidget(vs)
        hs.setSizes([588, 892])
        hs.setStretchFactor(1, 1)
        hs.setCollapsible(0, False)
        self.setCentralWidget(hs)
        act = QAction(self, shortcut=QKeySequence.Delete)
        act.setShortcutContext(Qt.WidgetShortcut)
        act.triggered.connect(self.remove)
        self.files.addAction(act)
        self.statusBar()
        self.build_menus()
        self.rebuild()

    # ---- menus ----------------------------------------------------------
    def build_menus(self):
        # the green strip sits above the menus
        bar = QMenuBar()
        self.strip = TitleStrip(self.windowIcon())
        top = QWidget()
        v = QVBoxLayout(top)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self.strip)
        v.addWidget(bar)
        self.setMenuWidget(top)

        def add(menu, text, fn, key=None, tip=""):
            a = menu.addAction(text)
            a.triggered.connect(lambda *_: fn())
            if key:
                a.setShortcut(key)
            a.setStatusTip(tip)
            return a
        m = bar.addMenu("&File")
        self.a_export = add(m, "&Export…", self.export, QKeySequence.Save, "Figures, data for Origin, PowerPoint, results table")
        m.addSeparator()
        self.a_remove = add(m, "&Remove selected from list", self.remove, None, "The files themselves are not touched")
        self.a_clear = add(m, "Remove &all from list", self.remove_all, None, "The files themselves are not touched")
        m.addSeparator()
        add(m, "E&xit", self.close, QKeySequence.Quit)

        m = bar.addMenu("&Import")
        add(m, "&Files…", self.open_dialog, QKeySequence.Open, "PUND, DHM, endurance (FM) and C–V files")
        add(m, "F&older…", self.open_folder, "Ctrl+Shift+O", "All measurement files in one folder")
        self.m_recent = m.addMenu("&Recent files")
        self.m_recent.aboutToShow.connect(self.fill_recent)
        if (HERE / "demo").is_dir():
            m.addSeparator()
            add(m, "&Demo data (synthetic)", lambda: self.add_files(sorted((HERE / "demo").glob("*.dat")), remember=False))

        m = bar.addMenu("&Edit")
        self.a_copy = add(m, "Copy results &table", lambda: self.table.copy(True), "Ctrl+Shift+C", "Ready to paste into Origin or Excel")
        self.a_copyplot = add(m, "Copy &plot as picture", self.copy_plot, "Ctrl+Shift+P", "The visible plot, at 300 dpi")
        m.addSeparator()
        self.a_legend = add(m, "&Legend text…", lambda: self.edit_legend(self.selected()[0]))
        self.a_color = add(m, "&Color of selected…", lambda: self.color_menu(self.selected(), self.selected()[0]))
        add(m, "All colors from pale&tte", self.reset_colors)
        m.addSeparator()
        add(m, "Use area and thickness from &files", self.use_file_values)

        m = bar.addMenu("&View")
        group = QActionGroup(self)
        self.a_tabs = []
        for i in range(self.tabs.count()):
            a = add(m, self.tabs.tabText(i), lambda i=i: self.tabs.setCurrentIndex(i), f"Ctrl+{i + 1}")
            a.setCheckable(True)
            group.addAction(a)
            self.a_tabs.append(a)
        self.tabs.currentChanged.connect(lambda i: self.a_tabs[i].setChecked(True))
        self.a_tabs[self.tabs.currentIndex()].setChecked(True)
        m.addSeparator()
        self.a_axes = add(m, "&Axes…", self.open_axes, "Ctrl+Shift+A", "Range, increment, minor ticks and scale")
        add(m, "All axes a&utomatic", self.reset_axes)
        add(m, "Reset &zoom", lambda: self.visible_plot().bar.home(), "Ctrl+0")

        m = bar.addMenu("&Tools")
        add(m, "&Calculator…", self.open_calculator, "Ctrl+K", "Pad area, field, permittivity, pulse frequency")
        self.a_header = add(m, "File &header…", lambda: HeaderDialog(self, self.current()).exec(), "Ctrl+I",
                            "All settings and values the tester wrote in the selected file")
        add(m, "My &palettes…", self.edit_palettes)
        m.addSeparator()
        add(m, "&Reset all settings…", self.reset_settings)

        m = bar.addMenu("&Help")
        add(m, "&User guide", lambda: self.open_guide(), QKeySequence.HelpContents)
        add(m, "How the &values are calculated", lambda: self.open_guide("Calculations"))
        add(m, "&Keyboard shortcuts", self.show_shortcuts)
        m.addSeparator()
        self.a_update = add(m, "&Check for updates…", self.check_updates)
        add(m, "&Report a problem", lambda: QDesktopServices.openUrl(QUrl(f"{SOURCE}/issues")))
        add(m, "&Licenses", self.show_licenses)
        add(m, f"&About {APP}", self.about)
        self.menus = bar

    def show_title(self):
        """File, folder and program name, in the window title and in the green strip."""
        cur = self.current()
        name = f"{APP} {VERSION} {'64' if sys.maxsize > 2 ** 32 else '32'}-bit"
        if cur is not None:
            name = f"{cur.table.path.name} - {cur.table.path.parent} - {name}"
        self.setWindowTitle(name)
        self.strip.set_text(name)

    def showEvent(self, e):
        super().showEvent(e)
        # Windows 11 can color the title bar itself, so a second strip is not needed there
        self.strip.setVisible(not color_title_bar(self, STRIP, "#FFFFFF"))

    def sync_menus(self):
        self.show_title()
        cur = self.current() is not None
        for a in (self.a_remove, self.a_legend, self.a_color, self.a_header):
            a.setEnabled(cur)
        self.a_export.setEnabled(self.b_export.isEnabled())
        self.a_clear.setEnabled(bool(self.entries))
        self.a_copy.setEnabled(self.table.rowCount() > 0)

    def open_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Import a folder", self.settings.value("dir", ""))
        if d:
            files = sorted(p for p in Path(d).iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED)
            if not files:
                QMessageBox.information(self, APP, "This folder has no .dat, .csv, .txt or Excel files.")
            self.add_files(files, folder=True)

    def recent_files(self):
        try:
            return [p for p in json.loads(self.settings.value("recent_files", "") or "[]") if isinstance(p, str)]
        except ValueError:
            return []

    def fill_recent(self):
        self.m_recent.clear()
        files = self.recent_files()
        for i, p in enumerate(files, 1):
            a = self.m_recent.addAction(f"&{i % 10}  {Path(p).name}")
            a.setStatusTip(p)
            a.setToolTip(p)
            a.setEnabled(Path(p).exists())
            a.triggered.connect(lambda *_, p=p: self.add_files([p]))
        if files:
            self.m_recent.addSeparator()
            self.m_recent.addAction("Clear this list").triggered.connect(lambda *_: self.settings.remove("recent_files"))
        else:
            self.m_recent.addAction("No recent files").setEnabled(False)

    def remove_all(self):
        self.entries = []
        self.rebuild()

    def copy_plot(self):
        pic = fx.Picture(self.visible_plot().fig, 300).pixels()
        img = QImage(pic.tobytes(), pic.width, pic.height, pic.width * 3, QImage.Format_RGB888).copy()
        self.visible_plot().canvas.draw_idle()
        QApplication.clipboard().setImage(img)
        self.statusBar().showMessage("Plot copied", 4000)

    def reset_axes(self):
        self.axis = {}
        if self.axes_dialog is not None:
            self.axes_dialog.shown = None
        self.refresh_plot()

    def open_calculator(self):
        self.calculator = Calculator(self, self.current())
        self.calculator.show()

    def open_guide(self, heading=None):
        self.guide = GuideDialog(self)
        self.guide.show()
        if heading:
            QTimer.singleShot(0, lambda: self.guide.go_to(heading))

    def show_licenses(self):
        self.licenses = GuideDialog(self, "Licenses", ("LICENSE", "THIRD_PARTY_NOTICES.txt"))
        self.licenses.show()

    def shortcuts(self):
        out = []
        for m in self.menus.actions():
            for a in m.menu().actions():
                if not a.shortcut().isEmpty():
                    out.append((a.shortcut().toString(QKeySequence.NativeText), a.text().replace("&", "").rstrip("…")))
        return out + [("Delete", "Remove selected from list (when the list is active)"), ("Ctrl+C", "Copy selected cells of a table")]

    def show_shortcuts(self):
        rows = "".join(f"<tr><td style='padding:3px 18px 3px 0'><b>{k}</b></td><td>{t}</td></tr>" for k, t in self.shortcuts())
        box = QMessageBox(QMessageBox.NoIcon, "Keyboard shortcuts", f"<table>{rows}</table>", QMessageBox.Close, self)
        box.exec()

    def about_text(self):
        import PySide6
        return (f"<h2 style='margin-bottom:0'>{APP}</h2><p style='margin-top:2px'>Version {VERSION}</p>"
                "<p>Analysis and plotting of ferroelectric measurements from aixACCT testers: "
                "PUND, dynamic hysteresis (DHM), endurance (FM) and capacitance (C–V).</p>"
                f"<p>Developed by Team connectlattice.net<br>{COPYRIGHT}</p>"
                f"<p>Free software under the GNU GPL, version 3. It comes with no warranty. "
                f"<a href='{SOURCE}'>Source code</a></p>"
                f"<p style='color:#5B6470'>Python {sys.version.split()[0]}, Qt for Python {PySide6.__version__}, "
                f"Matplotlib {matplotlib.__version__}<br>Independent software, not a product of aixACCT Systems.</p>"
                f"<p>Website: <a href='{WEBSITE}'>{WEBSITE}</a></p>")

    def check_updates(self):
        """Asks GitHub for the newest version. Runs only when the user asks for it, and sends nothing about the user."""
        if self.net is None:
            QNetworkProxyFactory.setUseSystemConfiguration(True)
            self.net = QNetworkAccessManager(self)
        request = QNetworkRequest(QUrl(RELEASES))
        request.setHeader(QNetworkRequest.UserAgentHeader, APP)
        request.setRawHeader(b"Accept", b"application/vnd.github+json")
        request.setTransferTimeout(20000)
        self.a_update.setEnabled(False)
        reply = self.net.get(request)
        wait = QProgressDialog("Checking for updates…", "Cancel", 0, 0, self)
        wait.setWindowTitle(APP)
        wait.setWindowModality(Qt.WindowModal)
        wait.setMinimumDuration(400)
        wait.setValue(0)                        # starts the clock for showing it
        stopped = []
        wait.canceled.connect(lambda: (stopped.append(True), reply.abort()))
        reply.finished.connect(lambda: self.updates_checked(reply, wait, stopped))

    def updates_checked(self, reply, wait, stopped):
        self.a_update.setEnabled(True)
        wait.blockSignals(True)                 # closing it must not count as Cancel
        wait.close()
        wait.deleteLater()
        reply.deleteLater()
        if stopped:
            return
        page = f"{SOURCE}/releases"
        try:
            if reply.error() != QNetworkReply.NoError:
                raise ValueError(reply.errorString())
            tag = newest_release(json.loads(bytes(reply.readAll())))
        except (ValueError, KeyError, TypeError, AttributeError):
            self.update_box("Could not check for updates.", "GitHub did not answer. Check your internet connection and try "
                            "again, or look at the releases page yourself.", "Open releases page", page)
            return
        if tag and version_key(tag) > version_key(VERSION):
            self.update_box(f"{APP} {tag.lstrip('v')} is available.", f"You have version {VERSION}. Download the new Setup file, "
                            f"close {APP} and run it. Your settings are kept.", "Open download page", f"{page}/tag/{tag}")
        else:
            self.update_box(f"{APP} is up to date.", f"You have version {VERSION}.")

    def update_box(self, title, text, button=None, url=None):
        box = QMessageBox(self)
        box.setWindowTitle("Check for updates")
        box.setIconPixmap(self.windowIcon().pixmap(48, 48))
        box.setText(f"<b>{title}</b>")
        box.setInformativeText(text)
        go = box.addButton(button, QMessageBox.AcceptRole) if button else None
        box.addButton(QMessageBox.Close)
        box.exec()
        if go is not None and box.clickedButton() is go:
            QDesktopServices.openUrl(QUrl(url))

    def about(self):
        box = QMessageBox(self)
        box.setWindowTitle(f"About {APP}")
        box.setIconPixmap(self.windowIcon().pixmap(72, 72))
        box.setTextFormat(Qt.RichText)
        box.setText(self.about_text())
        box.setStandardButtons(QMessageBox.Close)
        box.exec()

    def reset_settings(self):
        if QMessageBox.question(self, APP, "Reset colors, axes, figure format and the recent file list to the defaults, "
                                "and delete your own palettes?\n\nThe open measurements stay in the list. "
                                "This cannot be undone.") != QMessageBox.Yes:
            return
        self.settings.clear()
        self.user_palettes, self.axis, self.tan_auto, ColorPopup.recent = {}, {}, True, []
        for b in (self.c_p, self.c_j, self.c_a, self.c_b):
            b.set(None)
        self.fill_palettes("Default")
        self.spread.setChecked(False)
        self.reverse.setChecked(False)
        self.reset_colors()

    # ---- colors ---------------------------------------------------------
    def palette_now(self):
        name = self.pal.currentData() or "Default"
        return name, self.user_palettes.get(name) or fc.PALETTES.get(name) or fc.PALETTES["Default"]

    def fill_palettes(self, select):
        self.pal.clear()
        for k, v in fc.PALETTES.items():
            self.pal.addItem(strip_icon(v), k, k)
        if self.user_palettes:
            self.pal.insertSeparator(self.pal.count())
        for k, v in self.user_palettes.items():
            self.pal.addItem(strip_icon(v), k, k)
        self.pal.insertSeparator(self.pal.count())
        self.pal.addItem("My palettes…", None)
        self.pal.setCurrentIndex(max(0, self.pal.findData(select)))
        self.pal_last = self.pal.currentData()

    def palette_chosen(self, *_):
        name = self.pal.currentData()
        if name is None:                      # "My palettes…"
            self.pal.setCurrentIndex(max(0, self.pal.findData(self.pal_last)))
            if not self.edit_palettes(False):
                return
        if self.pal.currentData() != self.pal_last or name is None:
            self.pal_last = self.pal.currentData()
            self.spread.blockSignals(True)
            self.spread.setChecked(self.pal_last in fc.GRADIENTS)
            self.spread.blockSignals(False)
        self.colors_changed()

    def edit_palettes(self, apply=True):
        d = PaletteDialog(self)
        if d.exec() != QDialog.Accepted:
            return False
        self.user_palettes = d.palettes
        self.settings.setValue("palettes", json.dumps(d.palettes))
        last = self.pal_last
        self.fill_palettes(d.last if d.last else last)
        if apply:                             # from the menu
            self.spread.setChecked(self.pal_last in fc.GRADIENTS)
            self.colors_changed()
        return True

    def colors_changed(self, *_):
        self.settings.setValue("palette", self.pal_last)
        self.settings.setValue("spread", self.spread.isChecked())
        self.settings.setValue("reverse", self.reverse.isChecked())
        self.refresh_view()

    def colors(self):
        """Colors and axis settings, as arguments for pp.Style."""
        return {b.field: b.color for b in (self.c_p, self.c_j, self.c_a, self.c_b)} | {
            "axes": self.axis, "tan_log": self.tan_log.isChecked(), "cv_x": self.cv_x.currentData()}

    def visible_plot(self):
        return list(self.plots.values())[self.tabs.currentIndex()]

    def open_axes(self):
        if self.axes_dialog is None:
            self.axes_dialog = AxesDialog(self)
        self.axes_dialog.shown = None
        self.axes_dialog.sync()
        self.axes_dialog.show()
        self.axes_dialog.raise_()

    def looks(self, good=None):
        """(color, line style) of every curve in the comparison (or of the given entries)."""
        good = self.active() if good is None else good
        auto = fc.curve_colors(self.palette_now()[1], len(good), self.spread.isChecked(), self.reverse.isChecked())
        return [(e.color, "-") if e.color else a for e, a in zip(good, auto)]

    def legend_items(self, good=None):
        """[(legend text, result), ...] of the comparison. Parts that all names share are left out."""
        good = self.active() if good is None else good
        names = [e.label for e in good]
        cond = [e.table.conditions for e in good]
        if len(good) > 1:
            k = min(map(len, names))
            while k and (len({n[:k] for n in names}) > 1 or names[0][k - 1] not in "_- ."):
                k -= 1
            if all(len(n) > k for n in names):
                names = [n[k:] for n in names]
        if len(set(cond)) > 1:
            # only the conditions that differ, for example the cycle number
            split = [c.split(", ") for c in cond]
            if len({len(c) for c in split}) == 1:
                keep = [i for i in range(len(split[0])) if len({c[i] for c in split}) > 1]
                cond = [", ".join(c[i] for i in keep) for c in split]
            names = [f"{n} ({c})" if c else n for n, c in zip(names, cond)]
        return [(e.legend_text or pp.shorten(n, 44), e.result) for e, n in zip(good, names)]

    def edit_legend(self, row):
        e = self.entries[row]
        text, ok = QInputDialog.getText(self, "Legend text", f"Legend text for {e.label}\n(leave empty for automatic):",
                                        text=e.legend_text)
        if ok:
            e.legend_text = text.strip()
            self.refresh_view()

    def color_menu(self, rows, at):
        def pick(c):
            for r in rows:
                self.entries[r].color = c
            self.settings.setValue("recent", json.dumps(ColorPopup.recent))
            self.refresh_view()
        p = ColorPopup(self, self.palette_now(), pick, "From palette")
        rect = self.files.visualItemRect(self.files.item(at, 5))
        p.move(self.files.viewport().mapToGlobal(rect.bottomLeft() + QPoint(0, 2)))
        p.show()

    def row_menu(self, pos):
        rows = self.selected()
        if not rows:
            return
        m = QMenu(self)
        m.addAction("Set color…", lambda: self.color_menu(rows, rows[0]))
        m.addAction("Legend text…", lambda: self.edit_legend(rows[0]))
        m.addAction("Set all colors from palette", self.reset_colors)
        m.addSeparator()
        m.addAction("Remove", self.remove)
        m.exec(self.files.viewport().mapToGlobal(pos))

    def reset_colors(self):
        for e in self.entries:
            e.color = None
        self.refresh_view()

    # ---- files ----------------------------------------------------------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = []
        for u in e.mimeData().urls():
            p = Path(u.toLocalFile())
            paths += sorted(q for q in p.iterdir() if q.suffix.lower() in SUPPORTED) if p.is_dir() else [p]
        self.add_files(paths)

    def open_dialog(self):
        pats = " ".join("*" + s for s in SUPPORTED)
        files, _ = QFileDialog.getOpenFileNames(self, "Open measurement files", self.settings.value("dir", ""),
                                                f"Measurement files ({pats});;All files (*)")
        self.add_files(files)

    def add_files(self, paths, folder=False, remember=True):
        failed, first_new = [], len(self.entries)
        have = {e.table.path for e in self.entries}
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for p in map(Path, paths):
                p = p.resolve()
                if p in have:
                    continue
                try:
                    new = [Entry(t) for t in load_file(p)]
                except DataError as e:
                    failed.append(f"{p.name}: {e}")
                    continue
                except Exception as e:
                    failed.append(f"{p.name}: could not be read ({type(e).__name__}: {e})")
                    continue
                self.entries += new
                have.add(p)
                if remember:
                    self.settings.setValue("dir", str(p.parent))
                    recent = [str(p)] + [x for x in self.recent_files() if x != str(p)]
                    self.settings.setValue("recent_files", json.dumps(recent[:10]))
        finally:
            QApplication.restoreOverrideCursor()
        self.rebuild(select=first_new if len(self.entries) > first_new else None)
        if failed and folder:                 # other text files in a folder are normal
            n = len({e.table.path for e in self.entries[first_new:]})
            self.statusBar().showMessage(f"{n} measurement file(s) imported, {len(failed)} other file(s) skipped", 10000)
        elif failed:
            QMessageBox.warning(self, APP, f"{len(failed)} file(s) could not be opened:\n\n" + "\n\n".join(failed[:12]))

    def selected(self):
        return sorted({i.row() for i in self.files.selectedIndexes()})

    def current(self):
        rows = self.selected()
        return self.entries[rows[0]] if rows and rows[0] < len(self.entries) else None

    def remove(self):
        rows = set(self.selected())
        if rows:
            self.entries = [e for i, e in enumerate(self.entries) if i not in rows]
            self.rebuild(select=min(min(rows), len(self.entries) - 1))

    # ---- geometry -------------------------------------------------------
    def from_diameter(self, text):
        d = to_number(text)
        self.area.setText(show_number(round(3.141592653589793 * d * d / 4, 4)) if d else "")

    def apply_geometry(self, everything):
        area = to_number(self.area.text()) if self.area.text().strip() else None
        thick = to_number(self.thick.text()) if self.thick.text().strip() else None
        bad = [n for n, w, v in (("Electrode area", self.area, area), ("Film thickness", self.thick, thick))
               if w.text().strip() and v is None]
        if bad or (area is None and thick is None):
            QMessageBox.information(self, APP, (" and ".join(bad) + " must be a number greater than 0.") if bad
                                    else "Type an area, a thickness, or both first.")
            return
        rows = range(len(self.entries)) if everything else self.selected()
        for i in rows:
            if area is not None:
                self.entries[i].area = area
            if thick is not None:
                self.entries[i].thick = thick
        self.settings.setValue("area", self.area.text())
        self.settings.setValue("thick", self.thick.text())
        self.recalculate()

    def use_file_values(self):
        missing = 0
        for e in self.entries:
            fresh = Entry(e.table)
            e.area, e.thick = fresh.area or e.area, fresh.thick or e.thick
            missing += fresh.needs_input
        self.recalculate()
        if missing:
            self.statusBar().showMessage(
                f"{missing} measurement(s) have no area or thickness in the file; their values were kept.", 8000)

    def cell_edited(self, item):
        if self.busy:
            return
        e, c = self.entries[item.row()], item.column()
        if c == 0:
            e.use = item.checkState() == Qt.Checked
            self.refresh_view()
        elif c in (2, 3):
            v = to_number(item.text())
            if v is None:
                self.statusBar().showMessage("Enter a number greater than 0.", 5000)
            elif c == 2:
                e.area = v
            else:
                e.thick = v
            self.recalculate()

    # ---- calculate and show ---------------------------------------------
    def options(self):
        return Options(self.order.currentData(), self.centre.isChecked(), self.rescale.isChecked(),
                       self.method.currentData(), self.loop.currentData())

    def time_options(self):
        return dict(order=self.order.currentData(), pair=self.pair.currentData(), loop=self.loop.currentData(),
                    width_s=self.pwidth.value() * 1e-6 or None, delay_s=self.pdelay.value() * 1e-6 or None)

    def rebuild(self, select=None):
        self.busy = True
        self.files.setRowCount(len(self.entries))
        for i, e in enumerate(self.entries):
            it = QTableWidgetItem(e.label)
            it.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if e.use else Qt.Unchecked)
            tip = [str(e.table.path)]
            tip += [f"{k}: {v}" for k, v in e.table.meta.items()
                    if k.lower().startswith(("samplename", "timestamp", "pulse seq", "area", "thick", "pund", "hyst", "fatigue", "total cycles", "waveform", "ss", "max. v"))]
            it.setToolTip("\n".join(tip))
            self.files.setItem(i, 0, it)
            kind = QTableWidgetItem(e.table.kind + (f", {e.table.conditions}" if e.table.conditions else ""))
            kind.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
            self.files.setItem(i, 1, kind)
            for c in (2, 3, 4):
                self.files.setItem(i, c, QTableWidgetItem())
            it = QTableWidgetItem()
            it.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
            it.setToolTip("Color when several measurements are plotted together. Click to change.")
            self.files.setItem(i, 5, it)
        if select is not None and self.entries:
            self.files.selectRow(max(0, select))
            self.tabs.setCurrentIndex(self.tab_for(self.current()))
        self.busy = False
        self.recalculate()

    def recalculate(self, *_):
        opt = self.options()
        self.busy = True
        for i, e in enumerate(self.entries):
            e.run(opt)
            for c, v in ((2, e.area), (3, e.thick)):
                it = self.files.item(i, c)
                it.setText(show_number(v))
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            it = self.files.item(i, 4)
            it.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
            warn = e.result and any(k in n for n in e.result.notes for k in ("mismatch", "cannot", "does not", "Unit", "No switching", "not reliable", "not a small"))
            text, color = (("Check note", AMBER) if warn else ("OK", GREEN)) if e.result else \
                (("Needs values", AMBER) if e.needs_input else ("Error", REDTXT))
            it.setText(text)
            it.setForeground(color)
            it.setToolTip("\n".join(e.result.notes) if e.result else e.error)
        self.busy = False
        self.refresh_view()

    def active(self):
        """Ticked PUND and DHM measurements that could be calculated."""
        return [e for e in self.entries if e.use and e.result and e.table.kind not in OWN_TAB]

    def active_kind(self, kind):
        return [e for e in self.entries if e.use and e.result and e.table.kind == kind]

    def tab_for(self, entry):
        """The tab that can show this entry: the visible one if possible."""
        tab = self.tabs.currentIndex()
        return OWN_TAB.get(entry.table.kind, tab if tab not in OWN_TAB.values() else 0)

    def tan_log_clicked(self, *_):
        self.tan_auto = False
        self.axis.pop("cv_tan", None)            # a range for one scale rarely fits the other
        self.refresh_plot()

    def selection_changed(self):
        """Loops, endurance and C-V data have different tabs: show one that fits the selected row."""
        if self.busy:
            return
        cur = self.current()
        if cur is not None and self.tab_for(cur) != self.tabs.currentIndex():
            self.busy = True
            self.tabs.setCurrentIndex(self.tab_for(cur))
            self.busy = False
        self.refresh_view()

    def refresh_view(self):
        if self.busy:
            return
        good, fm, cv, cur = self.active(), self.active_kind("FM"), self.active_kind("CV"), self.current()
        if self.tan_auto:
            def wide(t):
                t = t[t > 0]
                return t.size and t.max() > 50 * t.min()
            self.tan_log.setChecked(any(wide(e.result.series["tan"]) for e in cv if "tan" in e.result.series))
        self.b_export.setEnabled(bool(good or fm or cv))
        self.b_remove.setEnabled(cur is not None)
        self.busy = True
        used = {id(e): c for group in (good, fm, cv) for e, (c, _) in zip(group, self.looks(group))}
        for i, e in enumerate(self.entries):
            c = used.get(id(e)) or e.color
            self.files.item(i, 5).setIcon(strip_icon([c], 28, 14) if c else QIcon())
        self.busy = False
        self.fill_table()
        notes = [] if cur is None else (cur.result.notes if cur.result else [cur.error])
        self.note.setVisible(bool(notes))
        self.sync_menus()
        self.note.setText("" if cur is None else f"<b>{cur.label}</b>: " + "<br>".join(notes))
        self.refresh_plot()

    def fill_table(self):
        """Results of the loops or C-V sweeps; in the Endurance tab, the cycles of the selected run."""
        def text(v):
            return "–" if v != v else f"{v:.4g}".replace("-", "−")
        cur = self.current()
        if self.tabs.currentIndex() == 4:
            r = cur.result if cur and cur.table.kind == "FM" else None
            cols = [(c, unit) for _, _, _, unit, curves, _ in ENDURANCE for c in curves if r and c in r.series]
            heads = ["Cycles"] + [c.replace("-", "−") + (f"\n({u})" if u else "") for c, u in cols]
            rows = [[f"{n:.6g}"] + [text(r.series[c][i]) for c, _ in cols] for i, n in enumerate(r.cycles)] if r else []
            bold, tips = None, {}
        elif self.tabs.currentIndex() == 5:
            heads = ["Measurement"] + [a + (f"\n({u})" if u else "") for _, a, u in CV_PARAMETERS]
            runs = self.active_kind("CV")
            rows = [[e.label] + [text(e.result.params[k]) for k, *_ in CV_PARAMETERS] for e in runs]
            bold, tips = runs.index(cur) if cur in runs else None, {}
        else:
            good = self.active()
            heads = ["Measurement"] + [f"{a}\n({u})" for _, a, u in PARAMETERS]
            rows = [[e.label] + [text(e.result.params[k]) for k, *_ in PARAMETERS] for e in good]
            bold = good.index(cur) if cur in good else None
            tips = {(r, c): f"Value written by the tester: {e.table.tester_values[k]:.4g}"
                    for r, e in enumerate(good) if e.table.kind == "DHM"
                    for c, (k, *_) in enumerate(PARAMETERS, 1) if k in e.table.tester_values}
        self.table.clear()
        self.table.setColumnCount(len(heads))
        self.table.setHorizontalHeaderLabels(heads)
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, t in enumerate(row):
                it = QTableWidgetItem(t)
                if c or self.tabs.currentIndex() == 4:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if (r, c) in tips:
                    it.setToolTip(tips[r, c])
                if r == bold:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self.table.setItem(r, c, it)

    def tab_changed(self, *_):
        if not self.busy:
            self.fill_table()
            self.sync_menus()
            self.refresh_plot()

    def refresh_plot(self, *_):
        key = list(self.plots)[self.tabs.currentIndex()]
        self.show_box.setVisible(key in ("loop", "all"))
        self.quantity.setVisible(key == "compare")
        self.fm_show.setVisible(key == "fm")
        self.cv_show.setVisible(key == "cv")
        self.cv_x.setVisible(key == "cv")
        self.tan_log.setVisible(key == "cv" and "tan" in self.cv_show.currentData())
        self.plots[key].top.addWidget(self.controls)
        self.plots[key].second.addWidget(self.controls2)
        self.controls.show()
        self.controls2.show()
        pund_time = key == "time" and self.current() is not None and self.current().table.kind == "PUND"
        self.show_label.setVisible(key != "time")
        for w in (self.pair, self.pwidth, self.pdelay, *self.time_labels, self.c_a, self.c_b):
            w.setVisible(pund_time)
        for w in (self.pal_label, self.pal, self.spread, self.reverse):
            w.setVisible(key in ("compare", "fm", "cv"))
        self.c_p.setVisible(key in ("loop", "all") or key == "time" and not pund_time)
        self.c_j.setVisible(key not in ("compare", "fm", "cv"))
        self.c_j.setText("I" if key == "time" else "J")
        self.c_a.setText(self.pair.currentData()[0])
        self.c_b.setText(self.pair.currentData()[1])
        plot, cur, good, show = self.plots[key], self.current(), self.active(), self.show_box.currentData()
        if not self.entries:
            plot.redraw(None, "Open PUND, DHM, endurance (FM) or C–V files, or drop them here.\n\n.dat   .csv   .txt   .xlsx   .xls")
        elif key == "fm":
            runs = self.active_kind("FM")
            q = self.fm_show.currentData()
            parts = ["Pr", "Ec"] if q == "split" else [q]
            names = {k: curves for k, _, _, _, curves, _ in ENDURANCE}
            parts = [p for p in parts if any(c in e.result.series for e in runs for c in names[p])]

            def endurance(f):
                w, h = f.get_size_inches() * 72
                st = replace(pp.SCREEN, **self.colors())
                items = self.legend_items(runs)
                if len(runs) == 1:
                    f.suptitle(runs[0].legend, fontsize=11, color=pp.INK)
                for i, part in enumerate(parts, 1):
                    ax = f.add_subplot(1, len(parts), i)
                    pp.draw_endurance(ax, items, st, part, self.looks(runs))
                    if pp.has_legend(ax):
                        pp.legend_inside([ax], w / len(parts) - 60, h - 65, st)
            plot.redraw(endurance, "" if parts else
                        "This quantity is not in the ticked files." if runs else
                        "Open or tick an endurance (FM) file to see it here.")
        elif key == "cv":
            sweeps = self.active_kind("CV")
            parts = self.cv_show.currentData().split("|")
            have = {q for e in sweeps for q in e.result.series}
            parts = [p for p in parts if p in have or p == "eps+tan"]

            def cv(f):
                w, h = f.get_size_inches() * 72
                st = replace(pp.SCREEN, **self.colors())
                items = self.legend_items(sweeps)
                if len(sweeps) == 1:
                    f.suptitle(sweeps[0].legend, fontsize=11, color=pp.INK)
                for i, part in enumerate(parts, 1):
                    before = len(f.axes)
                    ax = f.add_subplot(1, len(parts), i)
                    pp.draw_cv(ax, items, st, part, self.looks(sweeps))
                    if pp.has_legend(ax):
                        pp.legend_inside(f.axes[before:], w / len(parts) - (110 if part == "eps+tan" else 60), h - 65, st)
            plot.redraw(cv, "" if parts and sweeps else
                        "This quantity is not in the ticked files." if sweeps else
                        "Open or tick a C–V file to see it here.")
        elif key in ("loop", "time") and cur is not None and cur.table.kind in OWN_TAB:
            plot.redraw(None, f"This file is shown in the {'Endurance' if cur.table.kind == 'FM' else 'C–V'} tab.")
        elif key in ("loop", "time") and cur is None:
            plot.redraw(None, "Select a measurement in the list.")
        elif key == "time":
            def time(f):
                f.suptitle(cur.legend, fontsize=11, color=pp.INK)
                gs = f.add_gridspec(2, 2)
                axes = [f.add_subplot(gs[0, 0]), f.add_subplot(gs[1, 0]), f.add_subplot(gs[:, 1])]
                pp.draw_transient(axes, cur.table, replace(pp.SCREEN_MID, **self.colors()), **self.time_options())
            plot.redraw(time)
        elif key == "loop":
            def one(f):
                f.suptitle(cur.legend, fontsize=11, color=pp.INK)
                parts = "PJ" if show == "split" else [show]
                for ax, part in zip(f.subplots(1, len(parts), squeeze=False)[0], parts):
                    pp.draw_loop(ax, cur.result, replace(pp.SCREEN, **self.colors()), part)
            plot.redraw(one, "" if cur.result else cur.error)
        elif not good:
            plot.redraw(None, "No finished measurements are ticked.\nCheck the Status column.")
        elif key == "compare":
            def many(f):
                q = self.quantity.currentData()
                parts = "PJ" if q == "split" else [q]
                w, h = f.get_size_inches() * 72
                st = replace(pp.SCREEN, **self.colors())
                for i, part in enumerate(parts, 1):
                    ax = f.add_subplot(1, len(parts), i)
                    before = len(f.axes) - 1
                    pp.draw_overlay(ax, self.legend_items(), st, part, self.looks())
                    pp.legend_inside(f.axes[before:], w / len(parts) - (110 if part == "both" else 60), h - 45, st)
            plot.redraw(many)
        else:
            # two plots: P–E and J–E of one measurement side by side, two measurements per row
            split = show == "split"
            panels = [(e, part) for e in good for part in ("PJ" if split else [show])]
            cols = min(4 if split else 3, len(panels))
            rows = -(-len(panels) // cols)

            def grid(f):
                axs = f.subplots(rows, cols, squeeze=False).ravel()
                for ax, (e, part) in zip(axs, panels):
                    pp.draw_loop(ax, e.result, replace(pp.SCREEN_SMALL, **self.colors()), part)
                    ax.set_title(pp.shorten(e.legend, 28 if split else 40), fontsize=9, color=pp.INK)
                for ax in axs[len(panels):]:
                    ax.set_axis_off()
            plot.redraw(grid, min_height=230 * rows)
        self.b_axes.setEnabled(any(getattr(a, "fv_axes", None) for a in plot.fig.axes))
        self.b_axes.setText("Axes (set)…" if self.axis else "Axes…")
        if self.axes_dialog is not None and self.axes_dialog.isVisible():
            self.axes_dialog.sync()

    # ---- export ---------------------------------------------------------
    def export(self):
        if self.active() or self.active_kind("FM") or self.active_kind("CV"):
            ExportDialog(self, self.active(), self.current()).exec()

    def exported(self, folder, n):
        self.statusBar().showMessage(f"Saved {n} files in {folder}", 15000)
        box = QMessageBox(QMessageBox.Information, APP, f"Saved {n} files in:\n{folder}", parent=self)
        b = box.addButton("Open folder", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Close)
        box.exec()
        if box.clickedButton() is b:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


QSS = """
* { font-size: 10pt; }
QGroupBox { font-weight: 600; border: 1px solid #D3D8DE; border-radius: 6px; margin-top: 10px; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
QPushButton { padding: 5px 12px; border: 1px solid #B9C0C9; border-radius: 5px; background: #FFFFFF; }
QPushButton:hover { background: #EEF3F9; }
QPushButton:focus { border-color: #1F5FA8; }
QPushButton:disabled { color: #8D95A0; background: #F1F3F5; }
QPushButton#primary { background: #1F5FA8; color: white; border-color: #1F5FA8; font-weight: 600; }
QPushButton#primary:hover { background: #184E8C; }
QPushButton#primary:disabled { background: #AFC2D8; border-color: #AFC2D8; }
QHeaderView::section { background: #EEF1F4; border: 0; border-right: 1px solid #D3D8DE;
                       border-bottom: 1px solid #D3D8DE; padding: 4px 6px; font-weight: 600; }
QFrame#strip { background: #1B7F45; }
QFrame#strip QLabel { color: #FFFFFF; font-weight: 600; }
QMenuBar { background: #FFFFFF; border-bottom: 1px solid #D3D8DE; }
QMenuBar::item { padding: 5px 11px; background: transparent; }
QMenuBar::item:selected { background: #E3ECF7; }
QMenu { background: #FFFFFF; border: 1px solid #B9C0C9; padding: 4px 0; }
QMenu::item { padding: 5px 30px 5px 26px; }
QMenu::item:selected { background: #CFE0F3; }
QMenu::item:disabled { color: #8D95A0; }
QMenu::separator { height: 1px; background: #E4E7EB; margin: 4px 8px; }
QTableWidget { border: 1px solid #D3D8DE; gridline-color: #E4E7EB; }
QFrame#popup { background: #FFFFFF; border: 1px solid #8D95A0; }
QLabel#note { background: #FFF7E3; border: 1px solid #EBD9A6; border-radius: 5px; padding: 6px 8px; color: #4A3A0A; }
"""


def light_palette():
    p = QPalette()
    for role, c in ((QPalette.Window, "#F7F8FA"), (QPalette.Base, "#FFFFFF"), (QPalette.AlternateBase, "#F6F8FA"),
                    (QPalette.Text, "#1E2329"), (QPalette.WindowText, "#1E2329"), (QPalette.ButtonText, "#1E2329"),
                    (QPalette.Button, "#FFFFFF"), (QPalette.Highlight, "#CFE0F3"), (QPalette.HighlightedText, "#1E2329"),
                    (QPalette.ToolTipBase, "#FFFFFF"), (QPalette.ToolTipText, "#1E2329"),
                    (QPalette.PlaceholderText, "#7A828D")):
        p.setColor(role, QColor(c))
    return p


def self_test():
    """FerroView --selftest: opens the demo files and saves every kind of output. Exit code 0 = all fine."""
    import os
    import tempfile
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication(sys.argv[:1])
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "out"
        win = Main(QSettings(str(Path(d) / "test.ini"), QSettings.IniFormat))
        win.add_files(sorted((HERE / "demo").glob("*.dat")), remember=False)
        win.show()
        assert win.entries[0].table.path.name in win.windowTitle()
        kinds = {e.table.kind for e in win.entries if e.result}
        assert kinds == {"PUND", "DHM", "FM", "CV"}, f"demo files: {kinds}"
        for i in range(win.tabs.count()):
            win.tabs.setCurrentIndex(i)
            app.processEvents()
        box = ExportDialog(win, win.active(), win.current())
        for c in (*box.checks.values(), *box.fmt.values()):
            c.setChecked(True)
        box.dpi.setValue(100)
        box.folder.setText(str(out))
        win.exported = lambda *_: None

        def fail(*args):
            raise RuntimeError(args[-1])     # no window to click on during a test
        QMessageBox.warning = QMessageBox.information = QMessageBox.question = fail
        box.go()
        files = list(out.iterdir())
        assert len(files) > 60 and all(f.stat().st_size for f in files), f"only {len(files)} files saved"
        assert {f.suffix for f in files} == {".xlsx", ".txt", ".csv", ".tiff", ".jpg", ".png", ".pdf", ".svg", ".pptx"}
        assert QSslSocket.supportsSsl(), "no secure connection for the update check"
        for name in ("GUIDE.md", "LICENSE", "THIRD_PARTY_NOTICES.txt", "ferroview.ico"):
            assert (HERE / name).exists(), f"{name} is missing"
        if sys.stdout:                      # None in a windowed .exe
            print(f"{APP} {VERSION}: self test passed, {len(files)} files")


def main():
    if "--selftest" in sys.argv:
        try:
            self_test()
        except Exception:                   # a windowed .exe has no console, so keep the reason in a file
            import traceback
            Path("ferroview_selftest.log").write_text(traceback.format_exc(), encoding="utf-8")
            sys.exit(1)
        sys.exit(0)
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setStyle("Fusion")
    app.setPalette(light_palette())
    app.setStyleSheet(QSS)
    win = Main()
    win.show()
    if len(sys.argv) > 1:
        win.add_files(sys.argv[1:])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
