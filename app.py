# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""FerroView (PUND, DHM, endurance, C-V): desktop interface. Start with:  python app.py"""
from __future__ import annotations

import sys

if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--origin":       # the helper that talks to Origin, see fe_send.py
    import fe_send
    sys.exit(fe_send.main(sys.argv[2]))

import html
import json
import re
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QPoint, QProcess, QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (QAction, QActionGroup, QColor, QDesktopServices, QIcon, QImage, QKeySequence, QPainter, QPalette,
                           QPixmap)
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxyFactory, QNetworkReply, QNetworkRequest, QSslSocket
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QButtonGroup, QFileDialog, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QListWidget, QMainWindow, QMenu, QMenuBar, QMessageBox, QProgressDialog, QPushButton, QRadioButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter,
    QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget)

APP = "FerroView"
VERSION = "1.11"
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))    # also right inside the .exe
START = None
if __name__ == "__main__" and "--selftest" not in sys.argv:               # visible while the imports below are loading
    from fe_start import StartScreen
    START = StartScreen(QApplication(sys.argv), APP, VERSION, HERE / "ferroview.ico")

import matplotlib
matplotlib.use("QtAgg")
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure

import fe_colors as fc
import fe_export as fx
import fe_keithley as kd
import fe_fit as ff
import fe_fmdhm as fd
import fe_iv as iv
import fe_kinetics as fk
import fe_origin as fo
import fe_plots as pp
import fe_split as ks
from fe_core import (CV_PARAMETERS, CV_QUANTITIES, ENDURANCE, PARAMETERS, SUPPORTED, DataError, Options, load_file, process, save_cv_csv, save_loop_csv,
                     save_summary_csv, save_workbook)

COPYRIGHT = "Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors"
WEBSITE = "https://connectlattice.net"
EMAIL = "shahbazafzal2216@gmail.com"
MANUAL = "FerroView_Manual.pdf"
SOURCE = "https://github.com/connectlattice/FerroView"
RELEASES = "https://api.github.com/repos/connectlattice/FerroView/releases?per_page=20"
STRIP = "#1B7F45"                      # green of the title strip
OWN_TAB = {"FM": 4, "CV": 5, "IV": 6, "KIN": 7, "FIT": 8}          # kinds of data with a tab of their own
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
             "dhm_t": "Time", "dhm_V": "V", "dhm_I": "I", "dhm_P": "P", "dhm_Q": "Q", "fm_N": "Cycles"}
    NAMES |= {f"fm_{key}": menu for key, menu, *_ in ENDURANCE}
    NAMES |= {"cv_V": "V", "cv_E": "E"} | {f"cv_{key}": menu for key, menu, *_ in CV_QUANTITIES}
    NAMES |= {"kin_w": "Write width", "kin_t": "Time", "kin_V": "V", "kin_reads": "I", "kin_diff": "I₁ − I₂", "kin_charge": "ΔQ during the read",
              "kin_wt": "Time", "kin_wV": "V", "kin_wI": "I"}
    NAMES |= {f"kin_{key}": menu for key, menu, *_ in fk.QUANTITIES}
    NAMES |= {"fit_t": "t", "fit_fit": "Normalized polarization", "fit_F": "Distribution function", "fit_rate": "df/dlog t",
              "fit_V": "Voltage", "fit_fwhm": "FWHM", "fit_w2": "2w", "fit_N": "Nucleation rate"}
    NAMES |= {"iv_V": "V", "iv_E": "E"} | {f"iv_{key}": menu for key, menu, *_ in iv.VIEWS}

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
            log = n in ("kin_w", "fit_t", "iv_logJ", "iv_logI") or self.is_log(n, self.win.axis.get(n, pp.Axis()).alt)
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
            scale.addItems({"J": ["Linear", "Log |J|"], "fm_N": ["Log", "Linear"], "cv_tan": ["Linear", "Log"], "kin_w": ["Log"], "fit_t": ["Log"], "iv_logJ": ["Log"], "iv_logI": ["Log"]}.get(n, ["Linear"]))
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
            log = n in ("kin_w", "fit_t", "iv_logJ", "iv_logI") or self.is_log(n, alt)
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
                ("Permittivity, with this area and thickness",
                 (("C", "Capacitance", "pF", 8.8541878e-3 * 20 * area / thick), ("eps", "εr", "", 20))),
                ("Triangular pulse", (("r", "Rise time = fall time", "µs", 35), ("fr", "Equivalent triangle frequency", "kHz", 1000 / 140)))):
            box = QGroupBox(title)
            g = QGridLayout(box)
            for r, (key, name, unit, value) in enumerate(rows):
                w = QLineEdit(f"{value:.6g}")
                w.textEdited.connect(lambda _, k=key: self.changed(k))
                self.f[key] = w
                w.setMinimumWidth(120)            # room for every digit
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


class PulseTable(QTableWidget):
    """Ctrl+V pastes a column of values, Delete clears the selected ones."""
    def __init__(self, rows, cols, dialog):
        super().__init__(rows, cols)
        self.dialog = dialog

    def keyPressEvent(self, e):
        if e.matches(QKeySequence.Paste):
            self.dialog.paste(QApplication.clipboard().text())
        elif e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            for i in self.selectedItems():
                if i.column():
                    i.setText("")
        else:
            super().keyPressEvent(e)


class WaveformDialog(QDialog):
    """The pulses of a Keithley test: voltages, times, which pulses were saved, and the sweep of the write width."""
    COLUMNS = ("Saved", "Voltage (V)", "Rise", "Width", "Fall", "Delay after")

    def __init__(self, parent, settings, name="", saved=("Read 1", "Read 2")):
        super().__init__(parent)
        self.setWindowTitle("Waveform")
        self.resize(740, 680)
        self.settings, self.busy = settings, True
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        self.name = QComboBox(editable=True)
        self.name.setInsertPolicy(QComboBox.NoInsert)
        self.name.lineEdit().setPlaceholderText("Name, for example HZO 3 V")
        self.name.setMinimumWidth(260)
        self.name.activated.connect(lambda i: self.load(self.name.itemText(i)))
        self.b_delete = QPushButton("Delete")
        self.b_delete.clicked.connect(self.delete)
        top.addWidget(QLabel("Waveform"))
        top.addWidget(self.name)
        top.addWidget(self.b_delete)
        b_in, b_out = QPushButton("Import…"), QPushButton("Export…")
        b_in.setToolTip("Load waveforms from a file, for example from another computer")
        b_out.setToolTip("Save this waveform to a file. FerroView also remembers every saved waveform by itself.")
        b_in.clicked.connect(self.import_file)
        b_out.clicked.connect(self.export_file)
        top.addWidget(b_in)
        top.addWidget(b_out)
        top.addStretch(1)
        v.addLayout(top)
        self.canvas = FigureCanvasQTAgg(Figure(figsize=(7, 2.3), dpi=96))
        self.canvas.setMinimumHeight(200)
        v.addWidget(self.canvas, 1)
        v.addWidget(QLabel("Enter the pulses as in your 4200A test, and tick the ones that were saved. Type times like 100 ns or 1 ms. "
                           "Numbers without a unit are µs.", wordWrap=True))
        line = QHBoxLayout()
        self.before = QLineEdit(placeholderText="for example 10 µs")
        self.before.setMaximumWidth(150)
        self.before.editingFinished.connect(lambda: self.tidy(self.before))
        self.before.textChanged.connect(lambda: self.busy or self.draw())
        line.addWidget(QLabel("Delay before the first pulse"))
        line.addWidget(self.before)
        line.addStretch(1)
        v.addLayout(line)
        self.t = PulseTable(len(ks.PULSES), len(self.COLUMNS), self)
        self.t.setHorizontalHeaderLabels(self.COLUMNS)
        self.t.setVerticalHeaderLabels(ks.PULSES)
        self.t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for r in range(4):
            for c in range(6):
                item = QTableWidgetItem("")
                if c == 0:
                    item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                    item.setCheckState(Qt.Checked if ks.PULSES[r] in saved else Qt.Unchecked)
                elif (r, c) == (1, 3):
                    item.setFlags(Qt.NoItemFlags)
                    item.setText("sweep")
                self.t.setItem(r, c, item)
        self.t.setFixedHeight(self.t.horizontalHeader().sizeHint().height() + 4 * self.t.rowHeight(0) + 6)
        self.t.itemChanged.connect(self.changed)
        v.addWidget(self.t)
        box = QGroupBox("Sweep of the write width (can be changed for every set of files)")
        g = QGridLayout(box)
        self.first, self.last = QLineEdit(placeholderText="for example 100 ns"), QLineEdit(placeholderText="for example 10 ms")
        self.n = QSpinBox(minimum=1, maximum=5000, value=1)
        self.spacing = QComboBox()
        self.spacing.addItems(ks.SPACINGS)
        for c, (text, w) in enumerate((("First width", self.first), ("Last width", self.last), ("Number of files", self.n),
                                       ("Steps", self.spacing))):
            g.addWidget(QLabel(text), 0, c)
            g.addWidget(w, 1, c)
        self.list = QLabel(wordWrap=True)
        g.addWidget(self.list, 2, 0, 1, 4)
        for w in (self.first, self.last):
            w.editingFinished.connect(lambda w=w: self.tidy(w))
            w.textChanged.connect(self.show_sweep)
        self.n.valueChanged.connect(self.show_sweep)
        self.spacing.currentIndexChanged.connect(self.show_sweep)
        v.addWidget(box)
        self.note = QLabel(wordWrap=True)
        v.addWidget(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        save = bb.addButton("Save waveform", QDialogButtonBox.ActionRole)
        save.setObjectName("primary")
        save.clicked.connect(self.save)
        bb.rejected.connect(self.reject)
        for b in (*bb.buttons(), self.b_delete, b_in, b_out):
            b.setAutoDefault(False)
        v.addWidget(bb)
        self.saved_name = None
        self.fill_names(name)
        self.busy = False
        if name in self.stored(settings):
            self.load(name)
        self.show_sweep()
        self.draw()

    @staticmethod
    def stored(settings):
        """All saved waveforms: {name: waveform}"""
        try:
            out = json.loads(settings.value("waveforms", "") or "{}")
            return {k: w for k, w in out.items() if set(ks.PULSES) <= set(w["pulses"]) and w.get("n")}
        except (ValueError, AttributeError, KeyError, TypeError):
            return {}

    def fill_names(self, current=""):
        self.name.clear()
        self.name.addItems(sorted(self.stored(self.settings), key=str.lower))
        self.name.setCurrentIndex(self.name.findText(current) if current else -1)
        self.name.setEditText(current)
        self.b_delete.setEnabled(self.name.count() > 0)

    def paste(self, text):
        """Values copied from Excel, rows and columns."""
        cells = self.t.selectedIndexes()
        if cells:
            top, left = min(i.row() for i in cells), max(1, min(i.column() for i in cells))
            for r, line in enumerate(text.replace("\r\n", "\n").rstrip("\n").split("\n")[:4 - top], top):
                for c, part in enumerate(line.split("\t")[:6 - left], left):
                    if (r, c) != (1, 3):
                        self.t.item(r, c).setText(part.strip())

    @staticmethod
    def time(text):
        """(understood, seconds). Zero is a valid rise time or delay."""
        if not text.strip():
            return True, None
        if re.fullmatch(r"0+([.,]0*)?\s*([nuµμm]?s)?", text.strip(), re.I):
            return True, 0.0
        x = ks.parse_width(text)
        return x is not None, x

    def changed(self, item):
        if self.busy:
            return
        c, text = item.column(), item.text()
        self.busy = True
        self.say("")
        if c == 1:
            x = to_float(text) if text.strip() else None
            if text.strip() and x is None:
                self.say(f"“{text}” is not a voltage.", REDTXT)
            item.setText("" if x is None else f"{x:g}")
        elif c > 1:
            ok, x = self.time(text)
            if not ok:
                self.say(f"“{text}” was not understood. Type for example 100 ns, 1 µs or 1 ms.", REDTXT)
            item.setText("0" if x == 0 else ks.show_width(x))
        self.busy = False
        self.draw()

    def tidy(self, w):
        ok, x = self.time(w.text())
        if ok and x is not None:
            w.setText("0" if x == 0 else ks.show_width(x))

    def widths(self):
        a, b = ks.parse_width(self.first.text()), ks.parse_width(self.last.text())
        if self.spacing.currentIndex() == 0:
            return [a, b] if a and b else []
        return ks.sweep(a, b, self.n.value(), self.spacing.currentText()) if a and b else []

    def show_sweep(self):
        w = self.widths()
        free = self.spacing.currentIndex() == 0
        if not w:
            self.list.setText("Type the first and the last width.")
        elif free:
            self.list.setText(f"{ks.show_width(w[0])} to {ks.show_width(w[1])}. The widths in between are read from the time "
                              "column of the files, so they can have any steps.")
        else:
            some = [ks.show_width(x) for x in (w if len(w) <= 9 else w[:5] + w[-2:])]
            if len(w) > 9:
                some.insert(5, "…")
            text = ", ".join(some)
            if len(w) != self.n.value():
                text = f"These steps give {len(w)} files, not {self.n.value()}: {text}"
            self.list.setText(text)
        bad = bool(w) and not free and len(w) != self.n.value()
        self.list.setStyleSheet(f"color: {AMBER.name()};" if bad else "")

    def values(self):
        pulses = {}
        for r, name in enumerate(ks.PULSES):
            p = {"saved": self.t.item(r, 0).checkState() == Qt.Checked, "V": to_float(self.t.item(r, 1).text())}
            for c, k in enumerate(ks.TIMES, 2):
                p[k] = None if (r, c) == (1, 3) else self.time(self.t.item(r, c).text())[1]
            pulses[name] = p
        return {"name": self.name.currentText().strip(), "before": self.time(self.before.text())[1], "pulses": pulses, "first": ks.parse_width(self.first.text()),
                "last": ks.parse_width(self.last.text()), "n": self.n.value(), "spacing": self.spacing.currentText()}

    def load(self, name):
        wave = self.stored(self.settings).get(name)
        if not wave:
            return
        self.busy = True
        for r, key in enumerate(ks.PULSES):
            p = wave["pulses"][key]
            self.t.item(r, 0).setCheckState(Qt.Checked if p.get("saved") else Qt.Unchecked)
            self.t.item(r, 1).setText("" if p.get("V") is None else f"{p['V']:g}")
            for c, k in enumerate(ks.TIMES, 2):
                if (r, c) != (1, 3):
                    x = p.get(k)
                    self.t.item(r, c).setText("0" if x == 0 else ks.show_width(x))
        before = wave.get("before")
        self.before.setText("0" if before == 0 else ks.show_width(before))
        self.first.setText(ks.show_width(wave.get("first")))
        self.last.setText(ks.show_width(wave.get("last")))
        self.n.setValue(int(wave["n"]))
        self.spacing.setCurrentIndex(max(0, self.spacing.findText(wave.get("spacing", ""))))
        self.name.setEditText(name)
        self.busy = False
        self.say("")
        self.show_sweep()
        self.draw()

    def complete(self):
        """The waveform if everything needed is there, else None and a message."""
        w = self.values()
        write, missing = w["pulses"]["Write"], []
        if not w["name"]:
            missing.append("a name")
        if write["rise"] is None or write["fall"] is None:
            missing.append("the rise and fall time of the write pulse")
        if not w["first"] or not w["last"]:
            missing.append("the first and the last width")
        if not (w["pulses"]["Read 1"]["saved"] and w["pulses"]["Read 2"]["saved"]):
            missing.append("both read pulses ticked as saved, because the switched charge is Read 1 − Read 2")
        if self.spacing.currentIndex() and len(self.widths()) != w["n"] and w["first"] and w["last"]:
            missing.append("a number of files that fits the steps")
        if missing:
            self.say("Still needed: " + ", ".join(missing) + ".", REDTXT)
            return None
        return w

    def export_file(self):
        w = self.complete()
        if w is None:
            return
        name = re.sub(r'[<>:"/\\|?*]', "_", w["name"])
        p, _ = QFileDialog.getSaveFileName(self, "Export waveform", str(Path(self.settings.value("split_dir", "")) / f"{name}.waveform.json"),
                                           "FerroView waveform (*.json)")
        if p:
            try:
                Path(p).write_text(json.dumps({"FerroView waveforms": [w]}, indent=1, ensure_ascii=False), encoding="utf-8")
                self.say(f"Exported to {p}", GREEN)
            except OSError as e:
                self.say(f"Could not be saved: {e.strerror or e}", REDTXT)

    def import_file(self):
        p, _ = QFileDialog.getOpenFileName(self, "Import waveform", self.settings.value("split_dir", ""), "FerroView waveform (*.json)")
        if not p:
            return
        try:
            data = json.loads(Path(p).read_text(encoding="utf-8"))
            waves = [ks.clean_wave(w) for w in data["FerroView waveforms"]]
            if not waves:
                raise DataError("This file has no waveform.")
        except (OSError, ValueError, KeyError, TypeError, DataError) as e:
            QMessageBox.warning(self, APP, f"{Path(p).name}: {e if isinstance(e, DataError) else 'This is not a FerroView waveform file.'}")
            return
        everything = self.stored(self.settings)
        same = [w["name"] for w in waves if w["name"] in everything and everything[w["name"]] != w]
        if same and QMessageBox.question(self, APP, f"Replace the saved waveform “{same[0]}”"
                                         + (f" and {len(same) - 1} more" if len(same) > 1 else "") + "?") != QMessageBox.Yes:
            return
        everything |= {w["name"]: w for w in waves}
        self.settings.setValue("waveforms", json.dumps(everything))
        self.saved_name = waves[0]["name"]
        self.fill_names(self.saved_name)
        self.load(self.saved_name)
        self.say(f"Imported and saved: {', '.join(w['name'] for w in waves)}", GREEN)

    def save(self):
        w = self.complete()
        if w is None:
            return
        everything = self.stored(self.settings)
        if w["name"] in everything and self.saved_name != w["name"] and everything[w["name"]] != w and QMessageBox.question(
                self, APP, f"Replace the saved waveform “{w['name']}”?") != QMessageBox.Yes:
            return
        everything[w["name"]] = w
        self.settings.setValue("waveforms", json.dumps(everything))
        self.saved_name = w["name"]
        self.fill_names(w["name"])
        self.say(f"Saved. Choose “{w['name']}” under Kinetics → 2. Process text files.", GREEN)

    def delete(self):
        name, everything = self.name.currentText().strip(), self.stored(self.settings)
        if name in everything and QMessageBox.question(self, APP, f"Delete the waveform “{name}”?") == QMessageBox.Yes:
            del everything[name]
            self.settings.setValue("waveforms", json.dumps(everything))
            self.fill_names()

    def say(self, text, color=None):
        self.note.setText(text)
        self.note.setStyleSheet(f"color: {color.name()};" if color else "")

    def draw(self):
        """The four pulses side by side. Not to scale in time: a write can be a million times longer than a read."""
        fig = self.canvas.figure
        fig.clear()
        ax = fig.add_axes([0.01, 0.02, 0.98, 0.96])
        now = self.values()
        pulses, gap = now["pulses"], 1.15
        size = max([abs(p["V"]) for p in pulses.values() if p["V"]] or [1])
        def delay(x, seconds):
            if seconds:
                ax.text(x + gap / 2, 0.05, ks.show_width(seconds), ha="center", va="bottom", fontsize=8, color="#5B6470")
        delay(0, now["before"])
        x = gap
        ax.plot([0, 18.2], [0, 0], color="#C5CBD3", lw=1, zorder=0)
        for name, p in pulses.items():
            h = p["V"] / size if p["V"] else (0.8 if name == "Write" else -1)
            flat = 3.6 if name == "Write" else 2.0
            edge = 0.35
            if p["width"] == 0:                  # triangle
                edge, flat = 1.35, 0
            xs, ys = [x, x + edge, x + edge + flat, x + 2 * edge + flat], [0, h, h, 0]
            on = p["saved"]
            ax.plot(xs, ys, color="#1F5FA8" if on else "#8A94A0", lw=2.2 if on else 1.5, ls="-" if on else (0, (3, 2)))
            if on:
                ax.fill(xs, ys, color="#1F5FA8", alpha=0.14, lw=0)
            up = 1 if h > 0 else -1
            title = name if p["V"] is None else f"{name}, {p['V']:g} V"
            ax.text(x + edge + flat / 2, h + 0.12 * up, title + ("" if on else "\n(not saved)"), ha="center",
                    va="bottom" if up > 0 else "top", fontsize=9, color="#1F2933" if on else "#5B6470")
            ax.text(x + edge + flat / 2, h * 0.45, "sweep" if name == "Write" else "" if flat == 0 else ks.show_width(p["width"]), ha="center",
                    va="center", fontsize=9, color="#1E6B3C" if name == "Write" else "#1F2933")
            x += flat + 2 * edge
            delay(x, p["delay"])
            x += gap
        ax.set(xlim=(0, 18.2), ylim=(-1.75, 1.75))
        ax.axis("off")
        self.canvas.draw_idle()


class ProcessDialog(QDialog):
    """Finds or asks for the write pulse of every text file, saves it at the top of the file and shows the kinetics."""
    def __init__(self, win, paths):
        super().__init__(win)
        paths = [Path(p) for p in paths]
        self.setWindowTitle("Process text files")
        self.resize(720, 720)
        self.win, self.paths, self.busy = win, paths, True
        runs = {p: ks.read_sheet(p) for p in paths}
        by_run = len(set(runs.values())) == len(paths)                 # run numbers go on over several Excel files: one sweep
        self.sheets = [(p, p.stem) for p in sorted(paths, key=lambda p: ks._natural(runs[p] if by_run else p.stem))]
        v = QVBoxLayout(self)
        v.addWidget(QLabel(f"Folder: <b>{html.escape(str(paths[0].parent))}</b>", wordWrap=True, textFormat=Qt.RichText))
        self.kinds = self.detect()
        text, ok = self.found()
        found = QLabel(text, wordWrap=True)
        found.setStyleSheet(f"color: {(GREEN if ok else AMBER).name()}; font-weight: 600;")
        v.addWidget(found)
        line = QHBoxLayout()
        self.auto, self.manual = QRadioButton("Automatic: FerroView finds the write widths"), QRadioButton("Manual: I enter them")
        for w in (self.auto, self.manual):
            line.addWidget(w)
        line.addStretch(1)
        v.addLayout(line)

        # automatic, with the waveform
        self.wave = QComboBox()
        self.wave.setMinimumWidth(200)
        self.wave.currentIndexChanged.connect(self.wave_chosen)
        self.b_edit = QPushButton("Create or edit…")
        self.b_edit.clicked.connect(self.edit_wave)
        self.b_fill = QPushButton("Fill the table")
        self.b_fill.setToolTip("Voltage and widths of all files. The widths are checked against the time column.")
        self.b_fill.clicked.connect(self.fill_from_wave)
        self.fit = QLabel(wordWrap=True)
        self.box_wave = QWidget()
        g = QGridLayout(self.box_wave)
        g.setContentsMargins(0, 0, 0, 0)
        for c, w in enumerate((QLabel("Waveform"), self.wave, self.b_edit)):
            g.addWidget(w, 0, c)
        g.setColumnStretch(4, 1)
        g.addWidget(self.fit, 1, 0, 1, 5)
        # the sweep of these files: one waveform serves all write voltages
        self.s_volts, self.s_first, self.s_last = QLineEdit(placeholderText="type it"), QLineEdit(), QLineEdit()
        self.s_volts.setToolTip("The write voltage is not in the files, so it is asked for every time.")
        self.s_n = QSpinBox(minimum=1, maximum=5000)
        line = QHBoxLayout()
        for text, w, wide in (("Write voltage (V)", self.s_volts, 70), ("First width", self.s_first, 80), ("Last width", self.s_last, 80),
                              ("Files", self.s_n, 70)):
            w.setFixedWidth(wide)
            line.addWidget(QLabel(text))
            line.addWidget(w)
        line.addWidget(self.b_fill)
        line.addStretch(1)
        g.addLayout(line, 2, 0, 1, 5)
        v.addWidget(self.box_wave)

        # automatic, from the gap after a saved pre-pole
        self.ramp = QLineEdit(win.settings.value("split_ramp", ""), placeholderText="for example 100 ns")
        self.ramp.setMaximumWidth(140)
        self.find = QPushButton("Find widths in the file")
        self.find.setToolTip("Works when the pre-pole pulse is saved too: the time gap before Read 1 gives the write width.")
        self.find.clicked.connect(self.find_widths)
        self.box_find = QWidget()
        g = QGridLayout(self.box_find)
        g.setContentsMargins(0, 0, 0, 0)
        g.addWidget(QLabel("Or without a waveform: write rise time = fall time"), 0, 0)
        g.addWidget(self.ramp, 0, 1)
        g.addWidget(self.find, 0, 2)
        g.setColumnStretch(3, 1)
        v.addWidget(self.box_find)

        self.volts = QLineEdit(placeholderText="for example 3")
        self.volts.setMaximumWidth(140)
        b = QPushButton("Apply to all files")
        b.clicked.connect(self.apply_volts)
        self.volts.returnPressed.connect(self.apply_volts)
        self.box_volts = QWidget()
        g = QGridLayout(self.box_volts)
        g.setContentsMargins(0, 0, 0, 0)
        g.addWidget(QLabel("Write voltage (V)"), 0, 0)
        g.addWidget(self.volts, 0, 1)
        g.addWidget(b, 0, 2)
        g.setColumnStretch(3, 1)
        v.addWidget(self.box_volts)

        # manual
        self.unit = QComboBox()
        self.unit.addItems(list(ks.UNITS))
        self.unit.setCurrentText("µs")
        self.box_manual = QWidget()
        g = QGridLayout(self.box_manual)
        g.setContentsMargins(0, 0, 0, 0)
        g.addWidget(QLabel("Widths without a unit are in"), 0, 0)
        g.addWidget(self.unit, 0, 1)
        g.addWidget(QLabel("Type the widths in the table. Or copy the list in Excel, click the first width here and press Ctrl+V. "
                           "Use the flat-top width, without rise and fall time.", wordWrap=True), 1, 0, 1, 3)
        g.setColumnStretch(2, 1)
        v.addWidget(self.box_manual)
        self.t = PulseTable(len(self.sheets), 3, self)
        self.t.setHorizontalHeaderLabels(["File", "Write voltage (V)", "Write width"])
        self.t.verticalHeader().hide()
        self.t.setAlternatingRowColors(True)
        self.t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.values = []                      # [voltage, width] of every row
        for r, (path, name) in enumerate(self.sheets):
            item = QTableWidgetItem(name)
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            self.t.setItem(r, 0, item)
            self.values.append(list(ks.read_info(path)))      # from the last time
            for c in (1, 2):
                self.t.setItem(r, c, QTableWidgetItem(self.shown(r, c)))
        self.t.itemChanged.connect(self.changed)
        v.addWidget(self.t, 1)
        self.note = QLabel(wordWrap=True)
        self.note.setMinimumHeight(self.note.fontMetrics().lineSpacing() * 3)
        self.note.setAlignment(Qt.AlignTop)
        v.addWidget(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        self.go = bb.addButton("Process", QDialogButtonBox.ActionRole)
        self.go.setObjectName("primary")
        self.go.clicked.connect(self.process)
        bb.rejected.connect(self.reject)
        for b in (*bb.buttons(), b, self.find, self.b_edit, self.b_fill):
            b.setAutoDefault(False)           # Enter confirms a cell, it does not press a button
        v.addWidget(bb)
        self.busy = False
        self.fill_waves(self.best_wave(win.settings.value("split_wave", "")))
        manual = win.settings.value("split_manual", False, type=bool)
        (self.manual if manual else self.auto).setChecked(True)
        self.auto.toggled.connect(self.show_mode)
        self.show_mode()
        self.count()

    def detect(self):
        """Saved pulses of the first, the middle and the last file: {sheet: kind}. All files are checked when filling."""
        n, out = len(self.sheets), {}
        QApplication.setOverrideCursor(Qt.WaitCursor)
        for r in sorted({0, n // 2, n - 1}):
            path, name = self.sheets[r]
            try:
                out[name] = ks.look(*ks.read_table(path))[0]
            except Exception as e:
                out[name] = f"could not be read ({type(e).__name__})"
        QApplication.restoreOverrideCursor()
        return out

    def found(self):
        """(text, understood)"""
        n, kinds = len(self.sheets), set(self.kinds.values())
        start = f"{n} file{'s' if n != 1 else ''}. "
        if len(kinds) == 1 and (pulses := ks.FOUND.get(min(kinds))):
            return f"{start}{len(pulses)} saved pulses found: {', '.join(pulses)}.", True
        if kinds <= set(ks.FOUND):
            return start + "The saved pulses are not the same in all files: " + ", ".join(
                f"{len(ks.FOUND[k])} in {name}" for name, k in self.kinds.items()) + ".", kinds == {"write", "gap"}
        name, why = next((x for x in self.kinds.items() if x[1] not in ks.FOUND))
        return f"{start}The pulses were not recognised in {name}: {why}. You can still see the waveform with Open files…", False

    def pulse_count(self):
        """Number of saved pulses, None if it differs or is unknown."""
        kinds = set(self.kinds.values())
        return len(ks.FOUND[min(kinds)]) if len(kinds) == 1 and min(kinds) in ks.FOUND else None

    @staticmethod
    def ticks(wave):
        return sum(bool(p["saved"]) for p in wave["pulses"].values())

    def best_wave(self, last):
        """The waveform used last, unless other pulses were saved this time and exactly one waveform fits those."""
        waves, n = WaveformDialog.stored(self.win.settings), self.pulse_count()
        if n is None or last in waves and self.ticks(waves[last]) == n:
            return last
        fits = [k for k, w in waves.items() if self.ticks(w) == n]
        return fits[0] if len(fits) == 1 else ""

    def show_mode(self):
        auto = self.auto.isChecked()
        gap = bool({"gap", "write"} & set(self.kinds.values()))
        self.box_wave.setVisible(auto)
        self.box_find.setVisible(auto and gap)
        self.box_volts.setVisible(not auto or gap)
        self.box_manual.setVisible(not auto)
        self.win.settings.setValue("split_manual", not auto)

    def shown(self, r, c):
        x = self.values[r][c - 1]
        return show_number(x) if c == 1 else ks.show_width(x)

    def read(self, text, c):
        """(understood, value)"""
        if not text.strip():
            return True, None
        x = to_float(text) if c == 1 else ks.parse_width(text, self.unit.currentText())
        return x is not None, x

    def ticked(self):
        return [r for r in range(self.t.rowCount()) if self.t.item(r, 0).checkState() == Qt.Checked]

    def put(self, r, c, x):
        self.values[r][c - 1] = x
        self.busy = True
        self.t.item(r, c).setText(self.shown(r, c))
        self.busy = False

    def changed(self, item):
        if self.busy:
            return
        r, c = item.row(), item.column()
        if c:
            ok, x = self.read(item.text(), c)
            bad = item.text()
            self.put(r, c, x if ok else self.values[r][c - 1])
            if not ok:
                self.say(f"“{bad}” was not understood. " + ("Type a number in volts." if c == 1 else
                                                            "Type for example 100 ns, 10 µs or 1 ms."), REDTXT)
                return
        self.count()

    def apply_volts(self):
        ok, x = self.read(self.volts.text(), 1)
        if not ok or x is None:
            self.say("Type the write voltage first, for example 3.", REDTXT)
            return
        for r in range(self.t.rowCount()):
            self.put(r, 1, x)
        self.count()

    def paste(self, text):
        lines = [x.split("\t") for x in text.replace("\r\n", "\n").rstrip("\n").split("\n")]
        cells = self.t.selectedIndexes()
        if not text.strip() or not cells:
            return
        top, left = min(i.row() for i in cells), max(1, min(i.column() for i in cells))
        room = self.t.rowCount() - top
        if len(lines) > room:
            self.say(f"Nothing was pasted: the list has {len(lines)} values, but only {room} files are left from "
                     f"{self.t.item(top, 0).text()} on.", REDTXT)
            return
        new = []
        for n, line in enumerate(lines):
            for c, part in enumerate(line[:3 - left], left):
                ok, x = self.read(part, c)
                if not ok:
                    self.say(f"Nothing was pasted: line {n + 1} of the list, “{part}”, is not a "
                             f"{'voltage' if c == 1 else 'width'}. Copy only the values, without a title.", REDTXT)
                    return
                new.append((top + n, c, x))
        for one in new:
            self.put(*one)
        self.count(f"Pasted {len(lines)} values into {self.t.item(top, 0).text()} to "
                   f"{self.t.item(top + len(lines) - 1, 0).text()}. ")

    def fill_waves(self, current=""):
        names = sorted(WaveformDialog.stored(self.win.settings), key=str.lower)
        self.wave.blockSignals(True)
        self.wave.clear()
        self.wave.addItems(["None", *names])
        self.wave.setCurrentIndex(names.index(current) + 1 if current in names else 0)
        self.wave.blockSignals(False)
        self.wave_chosen()

    def chosen(self):
        """The waveform to use, or None."""
        return WaveformDialog.stored(self.win.settings).get(self.wave.currentText()) if self.wave.currentIndex() > 0 else None

    def wave_chosen(self):
        w = self.chosen()
        self.b_fill.setEnabled(w is not None)
        self.win.settings.setValue("split_wave", w["name"] if w else "")
        self.filled = None                    # the waveform the table was filled from
        n, text = self.pulse_count(), ""
        if w is None:
            text = "Create the waveform you used in the Keithley, or choose a saved one."
        elif n is not None and self.ticks(w) != n:
            text = f"This waveform has {self.ticks(w)} saved pulses ticked, but the files have {n}."
        self.fit.setText(text)
        self.fit.setStyleSheet(f"color: {AMBER.name()};")
        self.fit.setVisible(bool(text))
        volts, widths = {v for v, _ in self.values}, [x for _, x in self.values]
        if None not in widths:                # processed before: the sweep of these files
            first, last, n = widths[0], widths[-1], len(widths)
        else:
            first, last, n = (w["first"], w["last"], w["n"]) if w else (None, None, len(self.sheets))
        self.s_first.setText(ks.show_width(first))
        self.s_last.setText(ks.show_width(last))
        self.s_n.setValue(n)
        if not self.s_volts.text().strip():
            names = {ks.name_voltage(ks.read_sheet(p, "Source file")) for p, _ in (self.sheets[0], self.sheets[-1])}
            known = volts if len(volts) == 1 and None not in volts else names if len(names) == 1 and None not in names else set()
            self.s_volts.setText(show_number(known.pop()) if known else "")

    def sweep_wave(self):
        """The waveform with the voltage and the sweep of these files, None if something is missing."""
        w = json.loads(json.dumps(self.chosen()))
        volts, first, last = to_float(self.s_volts.text()), ks.parse_width(self.s_first.text()), ks.parse_width(self.s_last.text())
        if volts is None:
            self.say("Type the write voltage of these files. It is not saved in the Keithley file.", REDTXT)
            self.s_volts.setFocus()
            return None
        if first is None or last is None:
            self.say("Type the first and the last write width, for example 200 ns and 10 ms.", REDTXT)
            return None
        self.s_first.setText(ks.show_width(first))
        self.s_last.setText(ks.show_width(last))
        w["pulses"]["Write"]["V"] = volts
        return w | {"first": first, "last": last, "n": self.s_n.value()}

    def edit_wave(self):
        kind = min(set(self.kinds.values()) & set(ks.FOUND), default="reads")
        d = WaveformDialog(self, self.win.settings, self.wave.currentText() if self.wave.currentIndex() > 0 else "", ks.FOUND[kind])
        if not self.chosen():
            d.n.setValue(len(self.ticked()) or 1)
        d.exec()
        self.fill_waves(d.saved_name or self.wave.currentText())

    def read_sheets(self, rows, fn):
        """fn(column names, data) of every file, with a progress window. None if the user stops it."""
        wait = QProgressDialog("Looking for the pulses…", "Cancel", 0, len(rows), self)
        wait.setWindowTitle(APP)
        wait.setWindowModality(Qt.WindowModal)
        wait.setMinimumDuration(300)
        out = []
        for k, r in enumerate(rows):
            wait.setValue(k)
            QApplication.processEvents()
            if wait.wasCanceled():
                break
            try:
                out.append(fn(*ks.read_table(self.sheets[r][0])))
            except Exception as e:
                out.append(e)
        stopped = wait.wasCanceled()
        wait.close()
        wait.deleteLater()
        return None if stopped else out

    def mismatch(self, w, n, rows):
        d = len(rows) - n
        ticked = "" if len(rows) == len(self.sheets) else f" ticked (of {len(self.sheets)})"
        self.say("Nothing was filled, because the number of files does not match.", REDTXT)
        QMessageBox.warning(self, APP, f"The number of files does not match.\n\n"
                            f"Number of files you entered: {n}\n"
                            f"Selected: {len(rows)} files{ticked}, {abs(d)} {'more' if d > 0 else 'fewer'}\n\n"
                            "Nothing was filled. Correct the number of files, untick files that do not belong to "
                            "this sweep, or select all text files of the sweep together.")

    def fill_from_wave(self):
        w = self.sweep_wave()
        if w is None:
            return
        free = w["spacing"] == ks.SPACINGS[0]
        widths = None if free else ks.sweep(w["first"], w["last"], w["n"], w["spacing"])
        n = w["n"] if free else len(widths)
        rows, everything = self.ticked(), list(range(self.t.rowCount()))
        if n == len(everything):
            rows = everything
        elif n != len(rows):
            self.mismatch(w, n, rows)
            return
        seen = self.read_sheets(rows, ks.look)
        if seen is None:
            self.say("Stopped. Nothing was changed.")
            return
        names = [self.sheets[r][1] for r in rows]
        seen = [("could not be read", None, None, None) if isinstance(s, Exception) else s for s in seen]
        saved = {"write": 4, "gap": 3, "reads": 2}
        kinds = {s[0] for s in seen}
        odd = next(((n, s[0]) for n, s in zip(names, seen) if s[0] not in saved), None)
        clock = ks.clock_widths(seen, w["first"])
        write, text = w["pulses"]["Write"], f"Filled {len(rows)} files. "
        if free:
            why = None
            if odd:
                why = f"{odd[0]} does not look like this waveform ({odd[1]})."
            elif len(kinds) > 1 and kinds != {"write", "gap"}:
                why = "The files do not all have the same saved pulses."
            elif clock is None:
                why = ("The clock of these files does not count the write pulse, so the widths are not in the files. "
                       "Paste your list of widths.")
            elif not ks.near(clock[-1], w["last"]):
                why = (f"The last width does not match.\n\nYou entered: {ks.show_width(w['last'])}\n"
                       f"{names[-1]}: {ks.show_width(clock[-1])}\n\nCheck the first width, the last width and the ticked files.")
            if len(kinds) > 1 and not why:
                text += f"The write pulse was saved in {sum(s[0] == 'write' for s in seen)} of them. "
            if why:
                self.say("Nothing was filled.", REDTXT)
                QMessageBox.warning(self, APP, why)
                return
            widths = clock
        self.filled = w
        for r, x in zip(rows, widths):
            self.put(r, 1, write["V"])
            self.put(r, 2, x)
        if free:
            d = ks.start_differs(seen, w["first"], w)
            twice = [names[i] for i in range(1, len(widths)) if ks.near(widths[i], widths[i - 1]) and abs(widths[i] - widths[i - 1]) < 5e-9]
            text += f"Widths read from the files: {ks.show_width(widths[0])} to {ks.show_width(widths[-1])}, as you entered. "
            if twice:
                text += f"Same width as the run before: {', '.join(twice[:4])}{' …' if len(twice) > 4 else ''}. "
            other = [names[i] for i in ks.moved(seen)]
            if other:
                text += (f"In {len(other)} files from {other[0]} on, something before the write pulse was changed too, for example a "
                         "delay or the pre-pole. The widths come from the gap after the pre-pole, so they are right. ")
            if d:
                text += (f"The start differs from the times of the waveform by {ks.show_width(d)}: check the delays and the "
                         "first width. ")
            state, why = ("shifted" if d or other else "good"), ""
        elif odd:
            state, why = "unknown", f"{odd[0]} does not look like this waveform ({odd[1]}), so the widths could not be checked."
        else:
            state, why, wrong = ks.compare(seen, widths, w)
            if state == "wrong":
                why = (f"But {len(wrong)} widths do not agree with the files. {names[wrong[0]]}: {why}. Check the first and last "
                       "width, or use the steps “From the files”.")
        ticks = sum(p["saved"] for p in w["pulses"].values())
        if not odd and len(kinds) == 1 and saved[min(kinds)] != ticks:
            text += f"The files have {saved[min(kinds)]} saved pulses, the waveform has {ticks} ticked. "
            state = "unknown" if state == "good" else state
        self.say((text + why).strip(), {"good": GREEN, "wrong": REDTXT}.get(state, AMBER))

    def find_widths(self):
        ramp = ks.parse_width(self.ramp.text(), self.unit.currentText())
        if ramp is None:
            self.say("Type the rise time of the write pulse first, for example 100 ns. It is in the segment table of your test.",
                     REDTXT)
            return
        self.ramp.setText(ks.show_width(ramp))
        self.win.settings.setValue("split_ramp", ks.show_width(ramp))
        rows = self.ticked()
        found = self.read_sheets(rows, lambda head, data: ks.find_write(head, data, ramp))
        if found is None:
            self.say("Stopped. Nothing was changed.")
            return
        found = [(None, None, "could not be read") if isinstance(x, Exception) else x for x in found]
        widths, wrapped = ks.unwrap([x[1] for x in found])
        for r, (volts, _, _), width in zip(rows, found, widths):
            if volts is not None:
                self.put(r, 1, volts)
            if width is not None:
                self.put(r, 2, width)
        n = sum(w is not None for w in widths)
        text = f"Found {n} of {len(rows)} widths. " + ("Check a few against your test settings. " if n else "")
        why = [x[2] for x in found if x[1] is None]
        if "only two read pulses" in why:
            text += f"{why.count('only two read pulses')} files have only the two read pulses: use a waveform. "
        if "ramp too long" in why:
            text += f"In {why.count('ramp too long')} files the gap is shorter than the rise and fall time: check the rise time. "
        other = [(self.sheets[r][1], x[2]) for r, x in zip(rows, found) if x[2] not in ("", "only two read pulses", "ramp too long")]
        if other:
            text += f"Not found in {len(other)} other files, for example {other[0][0]} ({other[0][1]}). "
        if wrapped:
            text += (f"From {self.sheets[rows[wrapped[0]]][1]} on, 21.47 s was added in {len(wrapped)} files, "
                     "because the Keithley clock started again. ")
        self.say(text.strip(), AMBER if why or wrapped else None)

    def say(self, text, color=None):
        self.note.setText(text)
        self.note.setStyleSheet(f"color: {color.name()};" if color else "")

    def count(self, before=""):
        rows = self.ticked()
        n = sum(self.values[r][1] is not None for r in rows)
        short = [self.t.item(r, 0).text() for r in rows if (self.values[r][1] or 1) < 1e-8]
        self.go.setEnabled(bool(rows))
        text = f"{before}{len(rows)} of {self.t.rowCount()} files ticked, {n} with a write width."
        if short:
            self.say(f"{text} {short[0]} is shorter than 10 ns. Check the unit.", AMBER)
        else:
            self.say(text, AMBER if 0 < n < len(rows) else None)

    def process(self):
        rows = self.ticked()
        empty = [self.sheets[r][1] for r in rows if self.values[r][1] is None]
        if len(empty) == len(rows):
            self.say("No write widths yet. " + ("Click “Fill the table” first." if self.auto.isChecked() else "Type or paste them first."),
                     REDTXT)
            return
        if empty and QMessageBox.question(
                self, APP, f"{len(empty)} of {len(rows)} files have no write width, for example {empty[0]}. They will not be in the "
                "kinetics plot.\n\nContinue?") != QMessageBox.Yes:
            return
        more = ks.describe(self.filled) if self.filled else None
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for r in rows:
                path, name = self.sheets[r]
                keep = [x for x in ks.kept_info(path) if not x.startswith(("Write voltage", "Write width"))] if more is None else more
                ks.write_info(path, *self.values[r], keep)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            why = e.strerror if isinstance(e, OSError) and e.strerror else e
            QMessageBox.warning(self, APP, f"{name}: {why}\n\nThe write pulse could not be saved in this file. Check that it is not open in "
                                f"another program and that you may write in this folder:\n{path.parent}")
            return
        QApplication.restoreOverrideCursor()
        self.accept()
        self.win.show_pulses([self.sheets[r][0] for r in rows])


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
        if self.table.kind == "KIN":              # area only for µC/cm², thickness not needed
            try:
                self.result = fk.process(self.table, self.area, options.kin_window, options.kin_full)
            except DataError as e:
                self.error = str(e)
            except Exception as e:
                self.error = f"Could not process these files ({type(e).__name__}: {e})"
            return
        if self.table.kind == "IV":                # I-V needs neither area nor thickness
            self.result = iv.process(self.table, self.area, self.thick, options.iv_field)
            return
        if self.table.kind == "FIT":
            try:
                self.result = ff.prepare(self.table)
            except DataError as e:
                self.error = str(e)
            return
        if self.needs_input:
            self.error = "Enter " + " and ".join(n for n, v in (("electrode area", self.area), ("thickness", self.thick))
                                                 if v is None and (n != "thickness" or self.table.needs_thickness))
            return
        try:
            self.result = process(self.table, self.area, self.thick, options)
        except DataError as e:
            self.error = str(e)
        except Exception as e:  # keep the other files working
            self.error = f"Could not process this file ({type(e).__name__}: {e})"

    @property
    def needs_input(self):
        return self.table.kind not in ("KIN", "FIT") and (self.area is None or self.thick is None and self.table.needs_thickness)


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
        self.runs, self.sweeps, self.kin = win.active_kind("FM"), win.active_kind("CV"), win.kin_ready()
        self.fits, self.dc = win.active_kind("FIT"), win.active_kind("IV")
        self.wave = win.kin_entry()           # its waveform is saved
        s = win.settings
        root = QHBoxLayout(self)
        left = QVBoxLayout()
        root.addLayout(left)

        parts = [f"{len(group)} {name}" for name, group in
                 (("loops", entries), ("endurance", self.runs), ("C–V", self.sweeps), ("DC IV", self.dc), ("kinetics", win.active_kind("KIN")), ("processed curves", self.fits)) if group]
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
                              ("iv", "DC IV figures: I–V and J–E, linear and log", True),
                              ("kin", "Kinetics figures, the reads of each sweep, and the waveform chosen in the tab", True),
                              ("fit", "Fitting: normalized curves, fits and parameters (.xlsx), and figures", True),
                              ("grid", "All measurements in one figure, 3 per row (P–E, J–E)", many),
                              ("overlay", "Comparison figures: P–E, J–E, and both together", many),
                              ("xlsx", "Full record per measurement with file header (.xlsx)", False),
                              ("csv", "Loop only, one file per measurement (.csv)", False)):
            c = QCheckBox(text)
            c.setChecked(on)
            self.checks[key] = c
            if key in ("each", "time", "grid", "overlay", "xlsx", "csv") and not entries \
                    or key == "fm" and not self.runs or key == "cv" and not self.sweeps or key == "kin" and not self.wave or key == "fit" and not self.fits or key == "iv" and not self.dc \
                    or key in ("origin_xlsx", "origin_txt") and not (entries or self.runs or self.sweeps or self.dc or self.wave) \
                    or key == "summary" and not entries and not self.sweeps and not self.dc:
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
        first = (entries or self.runs or self.sweeps or self.dc or ([self.wave] if self.wave else self.fits))[0].table
        # the fits belong next to the processed file they were made from
        self.folder = QLineEdit(str(first.path.parent if first.kind == "FIT" else first.path.parent / "Results"))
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
                          ("C–V", "cv"), ("DC IV", "iv"), ("Kinetics", "kin"), ("Fitting", "fit")):
            if {"fm": self.runs, "cv": self.sweeps, "iv": self.dc, "kin": self.wave, "fit": self.fits}.get(key, entries):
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
        elif win.tabs.currentIndex() == 6:
            self.which.setCurrentIndex(max(0, self.which.findData("iv")))
        elif win.tabs.currentIndex() == 7:
            self.which.setCurrentIndex(max(0, self.which.findData("kin")))
        elif win.tabs.currentIndex() == 8:
            self.which.setCurrentIndex(max(0, self.which.findData("fit")))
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
        elif key == "kin":
            figs = [self.kin_figure(v, self.win.kin_entry(), st) for v in (self.win.kin_show.currentData() if self.kin else "wave_V|wave_I").split("|")]
        elif key == "iv":
            figs = [self.iv_figure(q, st) for q in self.iv_parts(self.win.iv_show.currentData().split("|"))[:2]]
        elif key == "fit":
            figs = [self.fit_figure(q, st) for q in (self.win.fit_parts() or ["fit"])[:2]]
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

    def kin_figure(self, view, e, st):
        """view: "kin" (all sweeps, the quantity chosen in the tab) or a view of the reads of sweep e"""
        if view == "kin":
            q = self.win.kin_y.currentData()
            if not any(q in x.result.series for x in self.kin):
                q = "dQ"
            return pp.kinetics_figure(self.win.legend_items(self.kin), st, q, self.win.looks(self.kin))
        if view.startswith("wave"):
            runs, options = self.win.wave_runs(e)
            return pp.waveform_figure(runs, st, view[-1], **options)
        return pp.reads_figure(e.result, st, view, self.win.read_looks(e))

    def iv_parts(self, wanted=None):
        """The views these files have. Without area and thickness: only I–V"""
        parts = [q for q in wanted or [k for k, *_ in iv.VIEWS] if any(iv.series(e.result, q) for e in self.dc)]
        return parts or ["logI"]

    def iv_figure(self, view, st):
        return pp.iv_figure(self.win.legend_items(self.dc), st, view, self.win.looks(self.dc))

    def fit_figure(self, view, st):
        return pp.fit_figure(self.win.legend_items(self.fits), st, view, self.win.fit_name(), self.win.looks(self.fits))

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
        on["kin"] = on["kin"] and self.wave is not None
        formats = [k for k, c in self.fmt.items() if c.isChecked()]
        if not any(on.values()):
            QMessageBox.information(self, APP, "Tick at least one thing to save.")
            return
        if any(on[k] for k in ("each", "time", "grid", "overlay", "fm", "cv", "iv", "kin", "fit")) and not formats:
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
            if self.dc:
                tables.append(("I-V", iv.table(self.win.legend_items(self.dc))))
            if self.kin:
                tables += fk.tables(self.win.legend_items(self.kin))
            if self.wave and (p := self.win.wave_run(self.wave)):
                tables.append(fk.waveform_table(self.wave.label, p))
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
        if on["iv"]:
            for q in self.iv_parts():
                name = {"logJ": "J-E_log", "J": "J-E", "logI": "I-V_log", "I": "I-V"}[q]
                figure(f"DC_{name}", "DC IV", lambda q=q: self.iv_figure(q, st))
        if on["kin"]:
            for q, menu, *_ in fk.QUANTITIES:
                if any(q in e.result.series for e in self.kin):
                    name = {"dQ": "charge", "dP": "polarization", "P": "half_polarization", "f": "fraction"}[q]
                    figure(f"Kinetics_{name}", "Kinetics", lambda q=q: pp.kinetics_figure(
                        self.win.legend_items(self.kin), st, q, self.win.looks(self.kin)))
            for n, e in enumerate(self.kin, 1):
                base = re.sub(r'[<>:"/\\|?*]', "_", e.label) + (f"_{n}" if [x.label for x in self.kin].count(e.label) > 1 else "")
                for view, name in (("reads", "read1_and_read2"), ("diff", "switching_current"),
                                   ("diffV", "switching_current_vs_V"), ("charge", "charge_during_read")):
                    figure(f"{base}_{name}", e.label, lambda v=view, e=e: self.kin_figure(v, e, st))
            p = self.win.wave_run(self.wave)
            base = re.sub(r'[<>:"/\\|?*]', "_", f"{self.wave.label}_{p.sheet if p else 'all_runs'}")
            for q, name in (("V", "voltage"), ("I", "current")):
                figure(f"{base}_waveform_{name}", f"{self.wave.label}, {p.sheet if p else 'all runs'}",
                       lambda q=q: self.kin_figure(f"wave_{q}", self.wave, st))
        if on["fit"]:
            model = self.win.fit_name()
            name = "Fitting" + ("_" + model.replace(":", "_m") if model else "")
            data(f"{name}.xlsx", lambda p: fx.save_origin_xlsx(ff.tables(self.win.legend_items(self.fits), model), p))
            for q in self.win.fit_parts("all") + ["w2"] * (model == "NLS"):
                what_ = {"fit": "normalized", "F": "distribution_function", "N": "nucleation_rate", "rate": "rate_of_change", "fwhm": "FWHM", "w2": "FWHM_2w"}[q]
                figure(f"{name}_{what_}", "Fitting" + (f", {ff.name_of(model)}" if model else ""), lambda q=q: self.fit_figure(q, st))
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
            if self.dc:
                data("DC_IV_results.csv", lambda p: iv.save_csv([(e.table, e.area, e.thick, e.result) for e in self.dc], p, self.win.iv_field.value()))
            if self.sweeps:
                data("CV_results.csv", lambda p: save_cv_csv(
                    [(e.table, e.area, e.thick, e.result) for e in self.sweeps], p))
        if slides and any(on[k] for k in ("each", "time", "grid", "overlay", "fm", "cv", "iv", "kin", "fit")):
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
        self.b_origin = QPushButton("Open in Origin")
        self.b_origin.setToolTip("Draw the visible plot in Origin, with its data in a workbook.\nNeeds Origin 2021 or later on this computer.")
        self.b_origin.clicked.connect(self.open_in_origin)
        self.b_origin.setEnabled(False)
        self.origin, self.origin_log = None, ""          # the helper while it works
        row.addWidget(self.b_origin)
        row.addWidget(self.b_export)
        lv.addLayout(row)

        self.files = QTableWidget(0, 6)
        self.files.setWordWrap(False)            # a name with hyphens is cut at its end, not at the first hyphen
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
        self.loop.setToolTip("aixACCT: the tester stores three loops per DHM measurement.\n"
                             "Keithley FM-DHM test: 1, 2 and 3 are its loops A, B and C.")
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
        self.kin_show = QComboBox()
        for key, menu in fk.VIEWS:
            self.kin_show.addItem(menu, key)
        self.kin_y = QComboBox()
        for key, menu, *_ in fk.QUANTITIES:
            self.kin_y.addItem(menu, key)
        self.wave_box = QComboBox()
        self.wave_box.setToolTip("Which run to show. You can also click a row in the table below.")
        self.wave_box.setMaxVisibleItems(25)
        self.wave_of = None                   # the runs in the list belong to this entry
        self.wave_ch = QComboBox()
        for name, key in (("Current Ch2", "2"), ("Current Ch1", "1"), ("Ch1 and Ch2", "both")):
            self.wave_ch.addItem(name, key)
        self.wave_ch.setToolTip("Usually channel 1 applies the voltage and channel 2, held at 0 V, measures the current.")
        self.wave_zero = QCheckBox("Start at 0")
        self.wave_zero.setToolTip("Off: time on the clock of the Keithley, which also counts the parts that were not saved.\n"
                                  "On: time from the first saved point of each run.")
        self.wave_zero.toggled.connect(self.refresh_plot)
        self.wave_label = QLabel("Run")
        self.kin_before = None                # view to return to after files that could only show their waveform
        self.kin_show.activated.connect(lambda *_: setattr(self, "kin_before", None))
        self.kin_auto = True                  # until the user chooses: Psw if the area is known, else the charge
        self.kin_y.activated.connect(lambda *_: setattr(self, "kin_auto", False))
        self.kin_window = QDoubleSpinBox(decimals=2, minimum=0, maximum=1e9, singleStep=1, suffix=" µs")
        self.kin_window.setSpecialValueText("Whole read")
        self.kin_window.setToolTip("Use only the first part of both reads for the charge, for example the first 3 µs, when leakage\n"
                                   "adds to the rest. The plot “Charge during the read” should end flat. 0 = the whole read.")
        self.kin_full = QDoubleSpinBox(decimals=2, minimum=0, maximum=1e5, singleStep=1, suffix=" µC/cm²")
        self.kin_full.setSpecialValueText("Longest write")
        self.kin_full.setToolTip("Switched fraction: Psw that counts as 100 %, normally 2Pr of the same capacitor.\n"
                                 "0 = the longest write of each sweep.")
        self.kin_labels = [QLabel("Use first"), QLabel("100 % is")]
        for w in (self.kin_window, self.kin_full):
            w.setKeyboardTracking(False)
            w.setFixedWidth(130)
            w.valueChanged.connect(self.recalculate)
        self.pair = QComboBox()
        self.pair.addItem("P vs U", "PU")
        self.pair.addItem("N vs D", "ND")
        self.pwidth = QDoubleSpinBox(decimals=2, minimum=0, maximum=1e9, singleStep=5, suffix=" µs")
        self.pwidth.setSpecialValueText("From file")
        self.pwidth.setToolTip("Length of one pulse on the time axis. “From file” uses the recorded time (set to 0).\n"
                               "Type a value, for example 70, to stretch every pulse to that length.")
        self.pdelay = QDoubleSpinBox(decimals=2, minimum=0, maximum=1e9, singleStep=5, suffix=" µs")
        self.pdelay.setSpecialValueText("Automatic")
        self.pdelay.setToolTip("Gap drawn between the pulses. Automatic: the real waiting time for Keithley files,\n"
                               "half a pulse for aixACCT files, where the wait is often much longer than the pulses.")
        for w in (self.pwidth, self.pdelay):
            w.setKeyboardTracking(False)
            w.setFixedWidth(112)
            w.valueChanged.connect(self.refresh_plot)
        for w in (self.show_box, self.quantity, self.pair, self.fm_show, self.cv_show, self.cv_x, self.kin_show, self.kin_y, self.wave_box, self.wave_ch):
            w.currentIndexChanged.connect(self.refresh_plot)
        self.iv_show = QComboBox()
        for key, menu in (*((k, m) for k, m, *_ in iv.VIEWS), ("J|logJ", "J–E, linear and log"), ("I|logI", "I–V, linear and log")):
            self.iv_show.addItem(menu, key)
        self.iv_show.currentIndexChanged.connect(self.refresh_plot)
        self.iv_field = QDoubleSpinBox(decimals=2, minimum=0.01, maximum=100, singleStep=0.5, suffix=" MV/cm")
        self.iv_field.setValue(1)
        self.iv_field.setKeyboardTracking(False)
        self.iv_field.setToolTip("The table lists |J| at this field, for both polarities, where the sweep passes it for the first time.")
        self.iv_field.valueChanged.connect(self.recalculate)
        self.fit_show = QComboBox()
        for key, menu in ff.VIEWS:
            self.fit_show.addItem(menu, key)
        self.fit_show.currentIndexChanged.connect(self.refresh_plot)
        self.tabs = QTabWidget()
        self.plots = {}
        for key, name in (("loop", "Loop"), ("compare", "Compare"), ("all", "All"), ("time", "Transient"), ("fm", "Endurance"),
                          ("cv", "C–V"), ("iv", "DC IV"), ("kin", "Kinetics"), ("fit", "Fitting")):
            self.plots[key] = Plot()
            self.tabs.addTab(self.plots[key], name)
        self.tabs.currentChanged.connect(self.tab_changed)
        self.fit = QTimer(self, singleShot=True, interval=150)
        self.fit.timeout.connect(lambda: self.tabs.currentIndex() in (1, 4, 5, 6, 7, 8) and self.refresh_plot())
        for key in ("compare", "fm", "cv", "iv", "kin", "fit"):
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
        for w in (self.fm_show, self.cv_show, self.cv_x, self.tan_log, self.iv_show, self.kin_show, self.kin_y, self.fit_show):
            ch.addWidget(w)
        self.time_labels = [QLabel("Pulse width"), QLabel("Gap")]
        ch.addWidget(self.pair)
        for w in (self.time_labels[0], self.pwidth, self.time_labels[1], self.pdelay,
                  self.wave_label, self.wave_box, self.wave_ch, self.wave_zero, self.kin_labels[0], self.kin_window, self.kin_labels[1], self.kin_full):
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
        steps = QWidget()                                   # the two steps, always at the top of the Kinetics tab
        sh = QHBoxLayout(steps)
        sh.setContentsMargins(6, 6, 6, 0)
        for text, tip, fn in (("1. Split Excel files…", "Keithley Excel files: every sheet becomes a text file in the same folder.", self.split_file),
                              ("2. Process text files…", "Find or enter the write pulse of every text file, then plot.", self.process_files)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda *_, f=fn: f())
            sh.addWidget(b)
        sh.addStretch(1)
        self.plots["kin"].layout().insertWidget(0, steps)
        steps = QWidget()                                   # and for the DC IV tab
        sh = QHBoxLayout(steps)
        sh.setContentsMargins(6, 6, 6, 0)
        b = QPushButton("Open DC IV files…")
        b.setToolTip("Excel, CSV or text files with columns for voltage and current, for example of a Keithley 2636 or 4200A.\nEverything else in the file is ignored.")
        b.clicked.connect(lambda *_: self.open_iv())
        for x in (b, QLabel("   List |J| at"), self.iv_field):
            sh.addWidget(x)
        sh.addStretch(1)
        self.plots["iv"].layout().insertWidget(0, steps)
        steps = QWidget()                                   # the same for the Fitting tab
        sh = QHBoxLayout(steps)
        sh.setContentsMargins(6, 6, 6, 0)
        b = QPushButton("Open processed files…")
        b.setToolTip("The Excel files that were saved with Export… after processing (Origin_data.xlsx). Several files can be opened together.")
        b.clicked.connect(lambda *_: self.open_processed())
        sh.addWidget(b)
        sh.addSpacing(14)
        sh.addWidget(QLabel("Fit with"))
        self.fit_model = QButtonGroup(self)
        self.fit_buttons = {}
        for key, text, tip in ff.MODELS:
            b = self.fit_buttons[key] = QPushButton(text)
            b.setObjectName("choice")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.clicked.connect(self.fit_chosen)
            self.fit_model.addButton(b)
            sh.addWidget(b)
        self.fit_m = QDoubleSpinBox(decimals=1, minimum=1, maximum=20, singleStep=1, prefix="m = ")
        self.fit_m.setSpecialValueText("m fitted")
        self.fit_m.setValue(5)
        self.fit_m.setKeyboardTracking(False)
        self.fit_m.setToolTip("SNNG: the order of the nucleation rate. Yazawa et al. set m = 5 for Al0.7Sc0.3N and m = 9 for Al0.94B0.06N.\nThe lowest value fits m too, which needs many points on the steep part of the curve.")
        self.fit_m.valueChanged.connect(self.fit_chosen)
        sh.addWidget(self.fit_m)
        sh.addStretch(1)
        self.plots["fit"].layout().insertWidget(0, steps)

        bottom = QWidget()
        bv = QVBoxLayout(bottom)
        bv.setContentsMargins(0, 4, 0, 0)
        self.note = QLabel(wordWrap=True, textInteractionFlags=Qt.TextSelectableByMouse)
        self.note.setObjectName("note")
        bv.addWidget(self.note)
        self.table = ResultsTable(0, 1 + len(PARAMETERS))
        self.table.cellClicked.connect(self.run_clicked)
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
        self.a_origin = add(m, "Open in &Origin", self.open_in_origin, "Ctrl+Shift+G", "The visible plot as a graph in Origin, with its data in a workbook")
        m.addSeparator()
        self.a_remove = add(m, "&Remove selected from list", self.remove, None, "The files themselves are not touched")
        self.a_clear = add(m, "Remove &all from list", self.remove_all, None, "The files themselves are not touched")
        m.addSeparator()
        add(m, "E&xit", self.close, QKeySequence.Quit)

        m = bar.addMenu("&Import")
        add(m, "&Files…", self.open_dialog, QKeySequence.Open, "PUND, DHM, endurance (FM) and C–V files")
        add(m, "&DC IV files…", self.open_iv, None, "Tables with voltage and current. Everything else in the file is ignored")
        add(m, "F&older…", self.open_folder, "Ctrl+Shift+O", "All measurement files in one folder")
        self.m_recent = m.addMenu("&Recent files")
        self.m_recent.aboutToShow.connect(self.fill_recent)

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

        m = bar.addMenu("&Kinetics")
        add(m, "&1. Split Excel files…", self.split_file, None, "Keithley 4200A: one text file for every sheet, in the same folder")
        add(m, "&2. Process text files…", self.process_files, None, "Find or enter the write pulses, then plot the kinetics")
        add(m, "&3. Fit processed files (KAI, NLS, SNNG)…", self.open_processed, None, "Open the Excel files saved with Export… and fit the switching curves")
        m.addSeparator()
        add(m, "&Waveform…", lambda: WaveformDialog(self, self.settings).exec(), None,
            "Describe the pulses of a Keithley test and the sweep of the write width")

        m = bar.addMenu("&Tools")
        add(m, "&Calculator…", self.open_calculator, "Ctrl+K", "Pad area, field, permittivity, pulse frequency")
        self.a_header = add(m, "File &header…", lambda: HeaderDialog(self, self.current()).exec(), "Ctrl+I",
                            "All settings and values the tester wrote in the selected file")
        add(m, "My &palettes…", self.edit_palettes)
        m.addSeparator()
        add(m, "&Reset all settings…", self.reset_settings)

        m = bar.addMenu("&Help")
        add(m, "User &manual (PDF)", self.open_manual, None, "Step by step, with pictures. For reading and printing")
        add(m, "&User guide", lambda: self.open_guide(), QKeySequence.HelpContents)
        add(m, "How the &values are calculated", lambda: self.open_guide("Calculations"))
        add(m, "&Keyboard shortcuts", self.show_shortcuts)
        m.addSeparator()
        self.a_update = add(m, "&Check for updates…", self.check_updates)
        add(m, "&Report a problem", lambda: QDesktopServices.openUrl(QUrl(f"{SOURCE}/issues")))
        self.a_origin_log = add(m, "Details of the last plot in &Origin…", self.show_origin_log, None, "What FerroView asked Origin to do. Useful when a plot looks wrong")
        self.a_origin_log.setEnabled(False)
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
        self.a_origin.setEnabled(self.b_origin.isEnabled())
        self.a_clear.setEnabled(bool(self.entries))
        self.a_copy.setEnabled(self.table.rowCount() > 0)

    def open_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Import a folder", self.settings.value("dir", ""))
        if d:
            files = sorted(p for p in Path(d).iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED)
            if not files:
                QMessageBox.information(self, APP, "This folder has no .dat, .csv, .txt or Excel files.")
            self.add_files(files, folder=True)

    def split_file(self):
        pats = " ".join("*" + s for s in ks.EXCEL)
        files, _ = QFileDialog.getOpenFileNames(self, "Choose the Keithley Excel files", self.settings.value("split_dir", ""),
                                                f"Excel files ({pats})")
        if files:
            self.split_books(files)

    def ask_split(self, files):
        names = ", ".join(Path(p).name for p in files)
        if QMessageBox.question(self, APP, f"{pp.shorten(names, 80)}: Keithley data with one run per sheet.\n\nSplit into one text file per "
                                "sheet, in the same folder?") == QMessageBox.Yes:
            self.split_books(files)

    def split_books(self, files):
        """Every sheet with data becomes a text file in the folder of its Excel file. Nothing else is needed for this."""
        self.settings.setValue("split_dir", str(Path(files[0]).parent))
        jobs, extra = [], {}
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for p in files:
                book = ks.KeithleyFile(p)
                if not book.sheets:
                    raise DataError("This file has no sheets with measurements.")
                jobs += [(book, name) for name in book.sheets]
                extra[book] = book.times(), book.ranges()
        except DataError as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP, f"{Path(p).name}: {e}")
            return
        QApplication.restoreOverrideCursor()
        old = [t for t in (book.target(name) for book, name in jobs) if t.exists()]
        if old and QMessageBox.question(
                self, APP, f"{len(old)} of these text files already exist, for example {old[0].name}.\n\nReplace them? Write voltages and "
                "widths you saved in them are kept.") != QMessageBox.Yes:
            return
        wait = QProgressDialog("Splitting…", "Cancel", 0, len(jobs), self)
        wait.setWindowTitle(APP)
        wait.setWindowModality(Qt.WindowModal)
        wait.setMinimumDuration(300)
        saved, no_data, error = [], [], None
        for k, (book, name) in enumerate(jobs):
            wait.setLabelText(f"{book.path.name}: {name}")
            wait.setValue(k)
            QApplication.processEvents()
            if wait.wasCanceled():
                break
            try:
                when, ranges = extra[book]
                target = book.target(name)
                lines = [f"Current range Ch{c} (A): {x:g}" for c, x in ranges.get(name, {}).items()]
                if book.save(name, measured=when.get(name), more=[*lines, *ks.kept_info(target)]):
                    saved.append(target)
                else:
                    no_data.append(name)
            except Exception as e:
                error = f"{name}: " + (e.strerror if isinstance(e, OSError) and e.strerror else f"{type(e).__name__}: {e}")
                break
        stopped = wait.wasCanceled()
        wait.close()
        wait.deleteLater()
        folder = Path(files[0]).parent
        if error:
            QMessageBox.warning(self, APP, f"Saved {len(saved)} of {len(jobs)} files, then stopped at {error}.\n\n"
                                f"Check that you may write in this folder and that the disk is not full:\n{folder}")
            return
        text = f"{'Stopped. ' if stopped else ''}Saved {len(saved)} text files in the same folder:\n{folder}"
        if no_data:
            text += f"\n\nWithout data, so not saved: {', '.join(no_data[:8])}{' …' if len(no_data) > 8 else ''}"
        box = QMessageBox(QMessageBox.Information, APP, text, parent=self)
        measured = saved and kd.is_measurement(saved[0])              # DHM, PUND or endurance: nothing to process
        go = box.addButton("Open them now" if measured else "Process them now", QMessageBox.AcceptRole) if saved and not stopped else None
        where = box.addButton("Open folder", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Close)
        box.exec()
        if go is not None and box.clickedButton() is go:
            (self.add_files if measured else self.process_files)(saved)
        elif box.clickedButton() is where:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def process_files(self, paths=None):
        if not paths:
            paths, _ = QFileDialog.getOpenFileNames(self, "Choose all text files of one sweep (Ctrl+A selects all)",
                                                    self.settings.value("split_dir", ""), "Text files (*.txt)")
            if not paths:
                return
            self.settings.setValue("split_dir", str(Path(paths[0]).parent))
        good = [Path(p).resolve() for p in paths if fk.is_pulse_file(p)]
        if len(good) < len(paths):
            other = [Path(p).name for p in paths if not fk.is_pulse_file(p)]
            QMessageBox.warning(self, APP, f"{len(other)} of {len(paths)} files were not made by “1. Split Excel files” and are left out, "
                                f"for example {other[0]}.")
        if good:
            ProcessDialog(self, good).exec()

    def show_pulses(self, paths):
        """Open processed files in the Kinetics tab, in place of older versions of the same files."""
        paths, area = set(paths), None
        for e in [e for e in self.entries if e.table.kind == "KIN" and any(p.path in paths for p in e.table.sets)]:
            area = area or e.area
            e.table.sets = [p for p in e.table.sets if p.path not in paths]
            if not e.table.sets:
                self.entries.remove(e)
        before = {id(e) for e in self.entries}
        self.wave_of = None
        self.add_files(sorted(paths))
        if area:
            for e in self.entries:
                if id(e) not in before:
                    e.area = area
            self.recalculate()
        self.tabs.setCurrentIndex(OWN_TAB["KIN"])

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

    def open_manual(self):
        """Opens a copy, because the files of the portable program are deleted when it closes."""
        copy = Path(tempfile.gettempdir()) / f"{APP}_{VERSION}_Manual.pdf"
        try:
            shutil.copyfile(HERE / MANUAL, copy)
        except OSError:                       # still open in the PDF reader from the last time
            pass
        if not copy.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(copy))):
            QMessageBox.information(self, APP, "The manual could not be opened. Is a PDF reader installed?\n\n"
                                    "The same topics are in Help → User guide.")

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
                "<p>Analysis and plotting of ferroelectric measurements: PUND, dynamic hysteresis (DHM), endurance (FM) and "
                "capacitance (C–V) from aixACCT testers; PUND, hysteresis, endurance and switching kinetics (with KAI, NLS and SNNG fits) from the Keithley 4200A; DC IV sweeps, for example from the Keithley 2636 and 4200A.</p>"
                "<p>Developed by <b>Shahbaz Afzal</b>, PhD student in Professor Changjian LI’s group, Department of Materials Science "
                "and Engineering, Southern University of Science and Technology (SUSTech), Shenzhen, China</p>"
                f"<p>{COPYRIGHT}</p>"
                f"<p>Free software under the GNU GPL, version 3. It comes with no warranty. "
                f"<a href='{SOURCE}'>Source code</a></p>"
                f"<p style='color:#5B6470'>Python {sys.version.split()[0]}, Qt for Python {PySide6.__version__}, "
                f"Matplotlib {matplotlib.__version__}<br>Independent software, not a product of aixACCT Systems or Keithley.</p>"
                f"<p>Website: <a href='{WEBSITE}'>{WEBSITE}</a><br>"
                f"Email: <a href='mailto:{EMAIL}?subject={APP}%20{VERSION}'>{EMAIL}</a></p>")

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
                                "and delete your own palettes?\n\nThe open measurements and your waveforms stay. "
                                "This cannot be undone.") != QMessageBox.Yes:
            return
        waves = self.settings.value("waveforms", "")      # typed by hand: not a setting to lose
        self.settings.clear()
        self.settings.setValue("waveforms", waves)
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
        cond = [e.table.conditions if e.table.kind not in ("KIN", "FIT", "IV") else "" for e in good]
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
            if len(set(cond)) == len(cond) and all(e.table.kind == "DHM" and fd.is_custom(e.table) for e in good):
                names = cond                      # a run of the FM-DHM test: "0 cycles", "10 cycles" says it all
            else:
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

    def open_processed(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Open processed kinetics files", self.settings.value("dir", ""),
                                                "Files saved with Export… (*.xlsx *Kinetics*.txt);;All files (*)")
        wrong = []
        for f in files:
            try:
                if ff.load(f) is None:
                    wrong.append(Path(f).name)
            except DataError:                                # add_files says why
                pass
        self.add_files([f for f in files if Path(f).name not in wrong])
        if wrong:
            QMessageBox.information(self, APP, "No processed switching curves in:\n" + "\n".join(wrong[:12])
                                    + "\n\nProcess the data in the Kinetics tab first, then save it with Export… and open Origin_data.xlsx here.")

    def fit_name(self):
        """The chosen model, or None"""
        name = next((k for k, b in self.fit_buttons.items() if b.isChecked()), None)
        return f"SNNG:{self.fit_m.value():g}" if name == "SNNG" and self.fit_m.value() > 1 else name

    def fit_chosen(self, *_):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.refresh_view()
        finally:
            QApplication.restoreOverrideCursor()

    def fit_parts(self, wanted=None):
        """The plots of the Fitting tab that the chosen model has"""
        name, wanted = self.fit_name(), wanted or self.fit_show.currentData()
        extra = {"NLS": ["F"], "SNNG": ["N"]}.get(ff.kind(name), [])
        have = ["fit"] if name is None else ["fit", *extra, "rate", "fwhm"]
        return have if wanted == "all" else [wanted] if wanted in have or wanted == "w2" and name == "NLS" or wanted == "rate" else []

    @staticmethod
    def load_iv(path, sure=True):
        """DC sweeps of the file, or None"""
        try:
            return iv.load(path, sure)
        except DataError:
            if not sure:
                raise
        return None

    def open_iv(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Open DC IV files", self.settings.value("dir", ""),
                                                f"Tables with voltage and current ({' '.join('*' + s for s in SUPPORTED)});;All files (*)")
        self.add_files(files, ivs=True)

    def add_files(self, paths, folder=False, remember=True, ivs=False):
        failed, before, pulses, keithley, processed = [], [id(e) for e in self.entries], [], [], []
        have = {e.table.path for e in self.entries if e.table.kind != "KIN"}
        have |= {p.path for e in self.entries if e.table.kind == "KIN" for p in e.table.sets}
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for p in map(Path, paths):
                p = p.resolve()
                if p.name.lower() == fd.LOG:              # written by the FM-DHM test beside its files
                    if len(paths) == 1:
                        failed.append(f"{p.name}: this is only the log of an FM-DHM test. The measurement is in the files dhm_….csv and summary.csv.")
                    continue
                try:
                    if fits := ff.load(p):                       # saved again after a change: the new curves replace the old ones
                        old = [e for e in self.entries if e.table.kind == "FIT" and e.table.path == p]
                        self.entries = [e for e in self.entries if e not in old]
                        processed += [Entry(t) for t in fits]
                        have.add(p)
                        if remember:
                            self.settings.setValue("dir", str(p.parent))
                        continue
                except DataError as e:
                    failed.append(f"{p.name}: {e}")
                    continue
                if p in have:
                    continue
                try:
                    pulse = fk.is_pulse_file(p)
                    if not pulse and (sweeps := self.load_iv(p, sure=not ivs)):
                        self.entries += [Entry(t) for t in sweeps]
                        have.add(p)
                        if remember:
                            self.settings.setValue("dir", str(p.parent))
                            self.settings.setValue("recent_files", json.dumps(([str(p)] + [x for x in self.recent_files() if x != str(p)])[:10]))
                        continue
                    if ivs:
                        raise DataError("No columns with voltage and current were found.")
                    # a processed write pulse needs no second look; all other files may be a DHM, PUND or endurance test
                    tables = None if pulse and ks.read_info(p)[1] is not None else kd.load(p, strict=False)
                    if pulse and not tables:
                        pulses.append(fk.load_pulse(p))
                        have.add(p)
                        if remember:
                            self.settings.setValue("dir", str(p.parent))
                        continue
                    if not tables and (why := ks.explain(p)):
                        if folder:
                            raise DataError(why)
                        keithley.append(p)
                        continue
                    new = [Entry(t) for t in tables or load_file(p)]
                except DataError as e:
                    failed.append(f"{p.name}: {e}")
                    continue
                except Exception as e:
                    failed.append(f"{p.name}: could not be read ({type(e).__name__}: {e})")
                    continue
                if tables and new[0].table.kind == "FM" and new[0].table.charge and not any(e.table.kind == "FM" for e in self.entries):
                    self.fm_show.blockSignals(True)      # the quantity this Keithley test is made for
                    self.fm_show.setCurrentIndex(self.fm_show.findData("dPsw"))
                    self.fm_show.blockSignals(False)
                self.entries += new
                have.add(p)
                if remember:
                    self.settings.setValue("dir", str(p.parent))
                    recent = [str(p)] + [x for x in self.recent_files() if x != str(p)]
                    self.settings.setValue("recent_files", json.dumps(recent[:10]))
            self.entries += [Entry(t) for t in fk.group(pulses)]
            new = [e for e in self.entries if id(e) not in before] + processed
            if processed:                     # by sample, then by voltage, for the legend and the colors
                fits = [e for e in self.entries if e.table.kind == "FIT"] + processed
                fits.sort(key=lambda e: (e.table.sample.lower(), e.table.sets[0].voltage or 0))
                self.entries = [e for e in self.entries if e.table.kind != "FIT"] + fits
            if pulses:                        # sweeps in the order of their voltage, for the legend and the colors
                kin = sorted((e for e in self.entries if e.table.kind == "KIN"), key=lambda e: (
                    re.sub(r" -?[\d.]+ V$", "", e.label).lower(), e.table.sets[0].voltage or 0))
                self.entries = [e for e in self.entries if e.table.kind not in ("KIN", "FIT")] + kin + [e for e in self.entries if e.table.kind == "FIT"]
        finally:
            QApplication.restoreOverrideCursor()
        self.rebuild(select=self.entries.index(new[0]) if new else None)
        if failed and folder:                 # other text files in a folder are normal
            n = len({e.table.path for e in new if e.table.kind != "KIN"}) + len(pulses)
            self.statusBar().showMessage(f"{n} measurement file(s) imported, {len(failed)} other file(s) skipped", 10000)
        elif failed:
            QMessageBox.warning(self, APP, f"{len(failed)} file(s) could not be opened:\n\n" + "\n\n".join(failed[:12]))
        if keithley:
            QTimer.singleShot(0, lambda: self.ask_split(keithley))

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
                       self.method.currentData(), dhm_loop=self.loop.currentData(),
                       kin_window=self.kin_window.value() * 1e-6 or None, kin_full=self.kin_full.value() or None, iv_field=self.iv_field.value())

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
            kind = QTableWidgetItem({"KIN": "Kinetics", "FIT": "Processed", "IV": "DC IV"}.get(e.table.kind, e.table.kind) + (f", {e.table.conditions}" if e.table.conditions else ""))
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
            warn = e.result and any(k in n for n in e.result.notes for k in ("mismatch", "cannot", "does not", "Clipped", "no write width", "Unit", "No switching", "not reliable", "not a small"))
            warn = warn or e.table.kind == "IV" and any(k in n for n in e.result.notes for k in ("compliance", "breakdown"))
            text, color = (("Needs values", AMBER) if e.table.kind == "IV" and e.needs_input else ("Check note", AMBER) if warn else ("OK", GREEN)) if e.result else \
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

    def kin_entry(self):
        """The sweep whose reads are shown: the selected one, or the first ticked one."""
        kin, cur = self.active_kind("KIN"), self.current()
        return cur if cur in kin else (kin or [None])[0]

    def kin_ready(self):
        """Ticked sweeps with calculated charges."""
        return [e for e in self.active_kind("KIN") if e.result.pulses]

    def fill_runs(self):
        """The list of runs for the waveform, longest write first chosen."""
        e = self.kin_entry()
        runs = [(p.sheet, p.width) for p in self.wave_order(e)] if e else []
        if self.wave_of == (id(e), runs):
            return
        self.wave_of = id(e), runs
        self.wave_box.blockSignals(True)
        self.wave_box.clear()
        for sheet, width in runs:
            self.wave_box.addItem(f"{sheet}, {ks.show_width(width)}" if width else sheet)
        if len(runs) > 1:
            self.wave_box.addItem("All runs")
        self.wave_box.setCurrentIndex(len(runs) - 1)
        self.wave_box.blockSignals(False)

    @staticmethod
    def wave_order(e):
        """Runs as in the results table, then the ones that could not be calculated."""
        return e.result.pulses + [p for p in e.table.sets if p not in e.result.pulses]

    def wave_run(self, e):
        """The chosen run of sweep e, None for all runs."""
        runs, k = self.wave_order(e), self.wave_box.currentIndex()
        return runs[k] if 0 <= k < len(runs) else None

    def wave_runs(self, e):
        """(runs, options) for pp.draw_waveform"""
        p = self.wave_run(e)
        runs = [p] if p else self.wave_order(e)
        name, colors = self.scale_palette()
        looks = fc.curve_colors(colors, len(runs), True, self.reverse.isChecked())
        return ([(ks.show_width(p.width) or p.sheet, fk.waveform(p)) for p in runs],
                dict(channel=self.wave_ch.currentData(), from_zero=self.wave_zero.isChecked(), looks=looks))

    def wave_channel(self, e):
        """All runs show the current of one channel: the chosen one, or the one held at 0 V."""
        w = fk.waveform(self.wave_order(e)[0])
        ch = self.wave_ch.currentData()
        return f", current Ch{ch if ch in w.I else next((c for c in '21' if c != w.drive and c in w.I), w.drive)}"

    def run_clicked(self, row, column):
        if self.tabs.currentIndex() == 8 and column == 1:
            e = self.active_kind("FIT")[row]
            old = e.result.voltage
            v, ok = QInputDialog.getText(self, APP, f"Voltage of {e.label} (V)", text="" if old is None else f"{old:g}")
            v = to_float(v) if ok else None
            if v is not None:
                e.table.sets[0].voltage = v
                e.table.tag = f"{e.table.sample} {v:g} V"
                e.label = e.table.label
                row = self.entries.index(self.current()) if self.current() else None
                self.rebuild(select=row)
        if self.tabs.currentIndex() == 7 and row < self.wave_box.count():
            self.wave_box.setCurrentIndex(row)

    def read_looks(self, e):
        """Colors of the reads, from short to long writes."""
        _, colors = self.scale_palette()
        return fc.curve_colors(colors, len(e.result.pulses), True, self.reverse.isChecked())

    def scale_palette(self):
        """A palette of single colors makes no scale: Viridis then."""
        name, colors = self.palette_now()
        return ("Viridis", fc.PALETTES["Viridis"]) if name in fc.PALETTES and name not in fc.GRADIENTS else (name, colors)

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
        good, fm, cv, cur, dc = self.active(), self.active_kind("FM"), self.active_kind("CV"), self.current(), self.active_kind("IV")
        kin, fits = self.active_kind("KIN"), self.active_kind("FIT")
        self.fill_runs()
        one, view = self.kin_entry(), self.kin_show.currentData()
        self.kin_show.blockSignals(True)
        if one is not None and not one.result.pulses and not view.startswith("wave"):
            self.kin_before = self.kin_show.currentIndex()         # not processed: only the waveform can be shown
            self.kin_show.setCurrentIndex(self.kin_show.findData("wave_V|wave_I"))
        elif one is not None and one.result.pulses and self.kin_before is not None:
            self.kin_show.setCurrentIndex(self.kin_before)
            self.kin_before = None
        self.kin_show.blockSignals(False)
        if self.kin_auto and kin:
            self.kin_y.blockSignals(True)
            self.kin_y.setCurrentIndex(self.kin_y.findData("dP" if any("dP" in e.result.series for e in kin) else "dQ"))
            self.kin_y.blockSignals(False)
        if self.tan_auto:
            def wide(t):
                t = t[t > 0]
                return t.size and t.max() > 50 * t.min()
            self.tan_log.setChecked(any(wide(e.result.series["tan"]) for e in cv if "tan" in e.result.series))
        self.b_export.setEnabled(bool(good or fm or cv or dc or kin or fits))
        self.b_remove.setEnabled(cur is not None)
        self.busy = True
        used = {id(e): c for group in (good, fm, cv, dc, kin, fits) for e, (c, _) in zip(group, self.looks(group))}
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
            runs = self.active_kind("FM")                  # one run only: no need to select it
            r = cur.result if cur and cur.table.kind == "FM" else runs[0].result if len(runs) == 1 else None
            cols = [(c, unit) for _, _, _, unit, curves, _ in ENDURANCE for c in curves if r and c in r.series]
            heads = ["Cycles"] + [c.replace("-", "−") + (f"\n({u})" if u else "") for c, u in cols]
            rows = [[f"{n:.6g}"] + [text(r.series[c][i]) for c, _ in cols] for i, n in enumerate(r.cycles)] if r else []
            bold, tips = None, {}
        elif self.tabs.currentIndex() == 5:
            heads = ["Measurement"] + [a + (f"\n({u})" if u else "") for _, a, u in CV_PARAMETERS]
            runs = self.active_kind("CV")
            rows = [[e.label] + [text(e.result.params[k]) for k, *_ in CV_PARAMETERS] for e in runs]
            bold, tips = runs.index(cur) if cur in runs else None, {}
        elif self.tabs.currentIndex() == 6:
            runs, at = self.active_kind("IV"), f"{self.iv_field.value():g}"
            cols = [("V max\n(V)", "V_max"), ("I at V max\n(A)", "I_max"), ("V min\n(V)", "V_min"), ("I at V min\n(A)", "I_min"),
                    ("E max\n(MV/cm)", "E_max"), ("J at E max\n(A/cm²)", "J_max"), ("E min\n(MV/cm)", "E_min"), ("J at E min\n(A/cm²)", "J_min"),
                    (f"|J| at +{at} MV/cm\n(A/cm²)", "J_at_pos"), (f"|J| at −{at} MV/cm\n(A/cm²)", "J_at_neg")]
            heads = ["Measurement", *(h for h, _ in cols)]
            rows = [[e.label, *(text(e.result.params[k]) for _, k in cols)] for e in runs]
            bold, tips = runs.index(cur) if cur in runs else None, {}
        elif self.tabs.currentIndex() == 7:
            e = self.kin_entry()
            r = e.result if e else None
            cols = [(lab, unit, r.series[q]) for q, _, lab, unit in fk.QUANTITIES if q in r.series] if r else []
            heads = ["Write width", "Write voltage\n(V)", "Q Read 1\n(nC)", "Q Read 2\n(nC)"]
            heads += [a + (f"\n({u})" if u else "") for a, u, _ in cols] + ["Sheet", "Note"]
            rows = [[ks.show_width(p.width), show_number(p.voltage) or "–", text(r.Q1[i]), text(r.Q2[i])]
                    + [text(y[i]) for _, _, y in cols] + [p.sheet, p.note] for i, p in enumerate(r.pulses)] if r else []
            bold, tips = None, {}
        elif self.tabs.currentIndex() == 8:
            runs, name = self.active_kind("FIT"), self.fit_name()
            nls, t0 = name == "NLS", "t₁" if name == "NLS" else "t₀"
            what = [("Voltage\n(V)", None), ("Model", None), ("n", lambda f: text(f.p["n"])), (f"{t0}\n(s)", lambda f: f"{f.t0:.3e}".replace("-", "−"))]
            what += [("w\n(decades)", lambda f: text(f.p["w"])), ("2w = FWHM of F\n(decades)", lambda f: text(2 * f.p["w"]))] * nls
            what += [("FWHM of\ndf/dlog t (dec.)", lambda f: text(f.fwhm)), ("R²", lambda f: f"{f.r2:.4f}".replace("-", "−")),
                     (f"± log {t0}\n(decades)", lambda f: text(f.err["z"]))]
            what += [("± w\n(decades)", lambda f: text(f.err["w"]))] * nls + [("± n", lambda f: text(f.err["n"]))] * (name == "KAIn")
            heads, rows = ["Measurement", *(h for h, _ in what), "Note"], []
            for e in runs:
                v, f = e.result.voltage, e.result.fit(name) if name else None
                rows.append([e.label, "enter" if v is None else f"{v:g}".replace("-", "−"), ff.name_of(name) if name else "–",
                             *(fn(f) if f and ff.kind(name) != "SNNG" else "–" for _, fn in what[2:]), f.note if f else e.result.raw.fits[name] if name else ""])
            if ff.kind(name) == "SNNG":
                p10 = lambda q: lambda f: f"{10 ** f.p[q]:.3e}".replace("-", "−") if f.err[q] < 3 else "–"
                what = [*what[:2], ("m", lambda f: text(f.p["m"])), ("τpeak\n(s)", p10("peak")), ("t̄imp\n(s)", p10("imp")),
                        ("Half switched\n(s)", lambda f: f"{f.t0:.3e}".replace("-", "−")),
                        ("FWHM of\ndf/dlog t (dec.)", lambda f: text(f.fwhm)), ("R²", lambda f: f"{f.r2:.4f}".replace("-", "−")),
                        ("± log τpeak\n(decades)", lambda f: text(f.err["peak"]) if f.err["peak"] < 3 else "–"),
                        ("± log t̄imp\n(decades)", lambda f: text(f.err["imp"]) if f.err["imp"] < 3 else "–")]
                what += [("± m", lambda f: text(f.err["m"]))] * (":" not in name)
                heads = ["Measurement", *(h for h, _ in what), "Note"]
                for row, e in zip(rows, runs):
                    f = e.result.fit(name)
                    row[3:] = [*(fn(f) if f else "–" for _, fn in what[2:]), f.note if f else e.result.raw.fits[name]]
            bold, tips = runs.index(cur) if cur in runs else None, {(i, 1): "Click to change the voltage" for i in range(len(rows))}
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
                if (c or self.tabs.currentIndex() == 4) and not (self.tabs.currentIndex() == 7 and c >= len(row) - 2 or self.tabs.currentIndex() == 8 and c in (2, len(row) - 1)):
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
        self.kin_show.setVisible(key == "kin")
        self.fit_show.setVisible(key == "fit")
        self.iv_show.setVisible(key == "iv")
        self.fit_m.setVisible(key == "fit" and self.fit_buttons["SNNG"].isChecked())
        self.kin_y.setVisible(key == "kin" and "kin" in self.kin_show.currentData())
        wave = key == "kin" and self.kin_show.currentData().startswith("wave")
        for w in (self.kin_window, self.kin_full, *self.kin_labels):
            w.setVisible(key == "kin" and not wave)
        for w in (self.wave_label, self.wave_box, self.wave_ch, self.wave_zero):
            w.setVisible(wave)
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
            w.setVisible(key in ("compare", "fm", "cv", "iv", "kin", "fit"))
        self.c_p.setVisible(key in ("loop", "all") or key == "time" and not pund_time)
        self.c_j.setVisible(key not in ("compare", "fm", "cv", "iv", "kin", "fit"))
        self.c_j.setText("I" if key == "time" else "J")
        self.c_a.setText(self.pair.currentData()[0])
        self.c_b.setText(self.pair.currentData()[1])
        plot, cur, good, show = self.plots[key], self.current(), self.active(), self.show_box.currentData()
        if not self.entries:
            plot.redraw(None, "Open PUND, DHM, endurance (FM), C–V or DC IV files, or drop them here.\n"
                        "Switching kinetics from a Keithley 4200A: menu Kinetics.\n\n.dat   .csv   .txt   .xlsx   .xls")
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
        elif key == "kin":
            kin, one = self.kin_ready(), self.kin_entry()
            q = self.kin_y.currentData()
            parts = self.kin_show.currentData().split("|")
            message = ""
            if one is not None and not wave and not one.result.pulses:
                message = "The charge could not be calculated for these files (see the note below).\n\nShow → Waveform as saved still works."
            elif one is None:
                message = "1. Split the Excel files of the Keithley.\n2. Process the text files."
            elif "kin" in parts and not any(q in e.result.series for e in kin):
                message = "Enter the electrode area to see µC/cm²."

            if wave and one is not None:
                QApplication.setOverrideCursor(Qt.WaitCursor)
                try:
                    runs, options = self.wave_runs(one)
                except DataError as e:
                    message = str(e)
                finally:
                    QApplication.restoreOverrideCursor()

            def kinetics(f):
                w, h = f.get_size_inches() * 72
                st = replace(pp.SCREEN, **self.colors())
                items = self.legend_items(kin)
                if wave:
                    p, first = self.wave_run(one), None
                    f.suptitle(f"{one.label}, " + (self.wave_box.currentText() if p else "all runs" + self.wave_channel(one)), fontsize=11, color=pp.INK)
                    for i, part in enumerate(parts, 1):               # one above the other, zoomed together
                        ax = f.add_subplot(len(parts), 1, i, sharex=first)
                        first = first or ax
                        pp.draw_waveform(ax, runs, st, part[-1], **options)
                        if i < len(parts):
                            ax.set_xlabel("")
                        elif pp.has_legend(ax):
                            pp.legend_inside([ax], w - 60, h / len(parts) - 50, st)
                    return
                if len(kin) == 1 or "kin" not in parts:
                    f.suptitle(one.legend, fontsize=11, color=pp.INK)
                for i, part in enumerate(parts, 1):
                    ax = f.add_subplot(1, len(parts), i)
                    if part == "kin":
                        pp.draw_kinetics(ax, items, st, q, self.looks(kin))
                    else:
                        pp.draw_reads(ax, one.result, st, part, self.read_looks(one))
                        if len(kin) > 1 and len(parts) > 1:
                            ax.set_title(pp.shorten(one.label, 40), fontsize=10, color=pp.INK)
                    if pp.has_legend(ax):
                        pp.legend_inside([ax], w / len(parts) - 60, h - 65, st)
            plot.redraw(kinetics, message)
        elif key == "iv":
            runs, wanted = self.active_kind("IV"), self.iv_show.currentData().split("|")
            if runs and not any(iv.series(e.result, p) for e in runs for p in wanted):          # no area or thickness yet: I–V instead
                wanted = [p.replace("J", "I") for p in wanted]
            parts = [p for p in wanted if any(iv.series(e.result, p) for e in runs)]

            def dc(f):
                w, h = f.get_size_inches() * 72
                st = replace(pp.SCREEN, **self.colors())
                if len(runs) == 1:
                    f.suptitle(runs[0].legend, fontsize=11, color=pp.INK)
                for i, part in enumerate(parts, 1):
                    ax = f.add_subplot(1, len(parts), i)
                    pp.draw_iv(ax, self.legend_items(runs), st, part, self.looks(runs))
                    if pp.has_legend(ax):
                        pp.legend_inside([ax], w / len(parts) - 60, h - 65, st)
            plot.redraw(dc, "" if runs else "Open files with voltage and current, for example from a Keithley 2636 or 4200A.\n\n.txt   .csv   .dat   .xlsx   .xls")
        elif key == "fit":
            fits, name, parts = self.active_kind("FIT"), self.fit_name(), self.fit_parts()

            def fitting(f):
                w, h = f.get_size_inches() * 72
                cols = min(2, len(parts))
                rows = -(-len(parts) // cols)
                st = replace(pp.SCREEN_MID if rows > 1 else pp.SCREEN, **self.colors())
                items, looks = self.legend_items(fits), self.looks(fits)
                f.suptitle((fits[0].label if len(fits) == 1 else f"{len(fits)} curves") + (f", {ff.name_of(name)}" if name else ", normalized"), fontsize=11, color=pp.INK)
                for i, part in enumerate(parts, 1):
                    ax = f.add_subplot(rows, cols, i)
                    pp.draw_fit(ax, items, st, part, name, looks)
                    if pp.has_legend(ax):
                        pp.legend_inside([ax], w / cols - 60, h / rows - 55, st)
            view = self.fit_show.currentData()
            plot.redraw(fitting, "Process the switching kinetics in the Kinetics tab and save them with Export….\nThen open the saved Origin_data.xlsx here."
                        if not fits else "" if parts else "Choose a model above." if name is None else f"This plot needs the {'SNNG' if view == 'N' else 'NLS'} model.")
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
            plot.redraw(None, f"This file is shown in the {self.tabs.tabText(OWN_TAB[cur.table.kind])} tab.")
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
        for ax in plot.fig.axes:
            ax.fv_home = ax.get_xlim(), ax.get_ylim()                 # to notice a zoom
        self.sync_origin()
        self.b_axes.setEnabled(any(getattr(a, "fv_axes", None) for a in plot.fig.axes))
        self.b_axes.setText("Axes (set)…" if self.axis else "Axes…")
        if self.axes_dialog is not None and self.axes_dialog.isVisible():
            self.axes_dialog.sync()

    # ---- export ---------------------------------------------------------
    def export(self):
        if any(e.use and e.result for e in self.entries):
            ExportDialog(self, self.active(), self.current()).exec()

    # ---- Origin ---------------------------------------------------------
    def sync_origin(self):
        self.b_origin.setEnabled(self.origin is None and any(ax.lines for ax in self.visible_plot().fig.axes))
        self.a_origin.setEnabled(self.b_origin.isEnabled())

    def saved_style(self):
        """Size, text and lines of the figures, as set in the Export window"""
        d, s = pp.Style(), self.settings
        return pp.Style(**{k: to_number(str(s.value(f"style/{k}", ""))) or getattr(d, k)
                           for k in ("width_mm", "height_mm", "label_pt", "tick_pt", "frame_lw", "line_lw")}, **self.colors())

    def origin_job(self):
        """The visible plot in plain numbers: the figures of the Export window, in the range that is visible now"""
        key, st, cur, show = list(self.plots)[self.tabs.currentIndex()], self.saved_style(), self.current(), self.show_box.currentData()
        on = [ax for ax in self.visible_plot().fig.axes if ax.axison]
        zoom = [None if (ax.get_xlim(), ax.get_ylim()) == getattr(ax, "fv_home", None) else (ax.get_xlim(), ax.get_ylim()) for ax in on]
        kind = {"P": "P-E", "J": "J-E", "both": "P-E and J-E"}
        pages, tables, good = [], [], self.active()

        def add(fig, name, sheet, *title):
            n = len(fig.axes)
            pages.append(fo.describe(fig, name, sheet, title or [name], zoom[:n]))
            del zoom[:n]

        def data(entries):
            opt = {k: v for k, v in self.time_options().items() if k != "pair"}
            both = fx.origin_tables([(e.legend, e.table, e.result) for e in entries], **opt)
            tables.extend(both[2:] if key == "time" else both[:2])       # the loops, or everything against time
        parts = "PJ" if show == "split" else [show]
        if key == "loop":
            name = cur.legend
            for q in parts:
                add(pp.loop_figure(cur.result, st, q), name, kind[q])
            data([cur])
        elif key == "time":
            name = cur.legend
            add(pp.transient_figure(cur.table, st, **self.time_options()), name, "Transient")
            if cur.result:
                data([cur])
        elif key == "compare":
            name, q = "Comparison", self.quantity.currentData()
            for q in "PJ" if q == "split" else [q]:
                add(pp.overlay_figure(self.legend_items(), st, q, self.looks()), name, kind[q])
            data(good)
        elif key == "all":
            name = "All measurements"
            zoom = []                                    # the panels are in another order here
            for q in parts:
                for i in range(0, len(good), 12):
                    page = [(pp.shorten(e.legend, 44), e.result) for e in good[i:i + 12]]
                    add(pp.grid_figure(page, st, q), name, f"{kind[q]} {i // 12 + 1}", *(t for t, _ in page for _ in range(2 if q == "both" else 1)))
            data(good)
        elif key == "fm":
            name, runs = "Endurance", self.active_kind("FM")
            items, q = self.legend_items(runs), self.fm_show.currentData()
            curves = {k: c for k, _, _, _, c, _ in ENDURANCE}
            for p in ("Pr", "Ec") if q == "split" else (q,):
                if any(c in r.series for _, r in items for c in curves[p]):
                    add(pp.endurance_figure(items, st, p, self.looks(runs)), name, p, runs[0].legend)
            tables.append(("Endurance", fx.endurance_table(items)))
        elif key == "cv":
            name, sweeps = "C-V", self.active_kind("CV")
            items, have = self.legend_items(sweeps), {q for e in sweeps for q in e.result.series}
            for q in self.cv_show.currentData().split("|"):
                if q in have or q == "eps+tan":
                    add(pp.cv_figure(items, st, q, self.looks(sweeps)), name, q)
            tables.append(("C-V", fx.cv_table(items)))
        elif key == "iv":
            name, runs = "DC IV", self.active_kind("IV")
            items = self.legend_items(runs)
            wanted = self.iv_show.currentData()
            if not any(iv.series(r, q) for _, r in items for q in wanted.split("|")):
                wanted = wanted.replace("J", "I")
            for q in wanted.split("|"):
                if any(iv.series(r, q) for _, r in items):
                    add(pp.iv_figure(items, st, q, self.looks(runs)), name, next(m for k, m, *_ in iv.VIEWS if k == q).replace("–", "-").replace("|", "").replace(", log scale", " log"), runs[0].legend)
            tables.append(("I-V", iv.table(items)))
        elif key == "fit":
            fits, model = self.active_kind("FIT"), self.fit_name()
            items, name = self.legend_items(fits), "Fitting"
            for q in self.fit_parts():
                add(pp.fit_figure(items, st, q, model, self.looks(fits)), name, {"fit": "Normalized", "F": "Distribution", "N": "Nucleation", "rate": "Rate"}.get(q, "FWHM"))
            tables += ff.tables(items, model)
        else:
            kin, one, view = self.kin_ready(), self.kin_entry(), self.kin_show.currentData()
            items, name = self.legend_items(kin), one.legend
            if view.startswith("wave"):
                runs, options = self.wave_runs(one)
                name = f"{one.label}, {self.wave_box.currentText()}"
            for q in view.split("|"):
                if q == "kin":
                    add(pp.kinetics_figure(items, st, self.kin_y.currentData(), self.looks(kin)), name if len(kin) == 1 else "Kinetics", "Kinetics")
                elif q.startswith("wave"):
                    add(pp.waveform_figure(runs, st, q[-1], **options), name, "Voltage" if q[-1] == "V" else "Current")
                else:
                    add(pp.reads_figure(one.result, st, q, self.read_looks(one)), name, {"reads": "Reads", "charge": "Charge"}.get(q, "Current"))
            if kin and not view.startswith("wave"):
                tables.append(fk.tables(items)[0])
        return {"name": f"{APP}: {name}", "pages": pages, "sheets": fo.sheets(tables)}

    def show_origin_log(self):
        box = QDialog(self)
        box.setWindowTitle("Last plot in Origin")
        v, t = QVBoxLayout(box), QTextBrowser()
        t.setPlainText(self.origin_log)
        v.addWidget(t)
        b = QPushButton("Copy")
        b.clicked.connect(lambda: QApplication.clipboard().setText(self.origin_log))
        v.addWidget(b, 0, Qt.AlignRight)
        box.resize(760, 460)
        box.exec()

    def open_in_origin(self):
        """Starts a helper that draws the visible plot in Origin. FerroView can be used in the meantime"""
        if self.origin is not None or not self.b_origin.isEnabled():
            return
        job = Path(tempfile.mkdtemp(prefix="FerroView_Origin_")) / "plot.json"
        QApplication.setOverrideCursor(Qt.WaitCursor)
        why = None
        try:
            job.write_text(json.dumps(self.origin_job()), encoding="utf-8")
        except (OSError, DataError) as err:
            why = err
        finally:
            QApplication.restoreOverrideCursor()
        if why:
            shutil.rmtree(job.parent, ignore_errors=True)
            QMessageBox.warning(self, APP, f"The plot could not be prepared for Origin:\n\n{why}")
            return
        p = self.origin = QProcess(self)
        p.setProgram(sys.executable)
        p.setArguments([*([] if getattr(sys, "frozen", False) else [str(HERE / "app.py")]), "--origin", str(job)])
        p.finished.connect(lambda *_: self.origin_done(job))
        p.errorOccurred.connect(lambda err: err == QProcess.FailedToStart and self.origin_done(job))
        self.sync_origin()
        self.b_origin.setText("Opening…")
        self.statusBar().showMessage("Opening the plot in Origin. If Origin was closed, this can take half a minute…")
        p.start()

    def origin_done(self, job):
        if self.origin is None:
            return
        self.origin.deleteLater()
        self.origin = None
        self.b_origin.setText("Open in Origin")
        self.sync_origin()
        self.statusBar().clearMessage()
        try:
            out = json.loads(job.with_suffix(".result").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            out = {"ok": False, "error": "The connection to Origin ended before the plot was finished.", "failed": [], "log": "", "graphs": []}
        shutil.rmtree(job.parent, ignore_errors=True)
        failed = "".join(f"\nnot taken: {f}" for f in out["failed"])
        self.origin_log = f"{APP} {VERSION}\n{out['log']}{failed}"
        self.a_origin_log.setEnabled(bool(out["log"]))
        if out["ok"] and not out["failed"]:
            self.statusBar().showMessage(f"Opened in Origin: {', '.join(out['graphs'])}", 15000)
            return
        if out["ok"]:
            text = f"The plot is open in Origin ({', '.join(out['graphs'])}), but Origin did not take {len(out['failed'])} of the settings. Something may look different."
        else:
            text = out["error"]
        box = QMessageBox(QMessageBox.Information if out["ok"] else QMessageBox.Warning, APP, text, parent=self)
        if out["log"]:
            box.setDetailedText(self.origin_log)
        box.exec()

    def exported(self, folder, n, text=None, parent=None):
        self.statusBar().showMessage(f"Saved {n} files in {folder}", 15000)
        box = QMessageBox(QMessageBox.Information, APP, text or f"Saved {n} files in:\n{folder}", parent=parent or self)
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
QPushButton#choice:checked { background: #1F5FA8; color: white; border-color: #1F5FA8; font-weight: 600; }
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


def self_test(folder=None):
    """FerroView --selftest [FOLDER]: checks the parts of the program, opens the files of tests/made_up.py in this folder
    and saves every kind of output. Exit code 0 = all fine."""
    import os
    import tempfile
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication(sys.argv[:1])
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "out"
        win = Main(QSettings(str(Path(d) / "test.ini"), QSettings.IniFormat))
        for name in ("GUIDE.md", MANUAL, "LICENSE", "THIRD_PARTY_NOTICES.txt", "ferroview.ico"):
            assert (HERE / name).exists(), f"{name} is missing"
        import fe_send
        if sys.platform == "win32":
            import originpro
            assert originpro.oext and fe_send.installed() in (True, False), "package for Origin"
        assert QSslSocket.supportsSsl(), "no secure connection for the update check"
        import fe_start
        screen = fe_start.StartScreen(app, APP, VERSION, HERE / "ferroview.ico")
        assert screen.isVisible() and not screen.pixmap().isNull(), "start screen"
        screen.clicked = True
        screen.open(win)
        assert win.isVisible() and not screen.isVisible(), "start screen stays"
        app.processEvents()
        if folder is None:
            if sys.stdout:
                print(f"{APP} {VERSION}: self test without files passed")
            return
        folder = Path(folder)
        win.add_files(sorted(p for p in folder.iterdir() if p.is_file()) + sorted((folder / "kinetics").glob("*.txt"))
                      + sorted((folder / "fatigue").glob("*")), remember=False)
        assert win.entries[0].table.path.name in win.windowTitle()
        kinds = {e.table.kind for e in win.entries if e.result}
        for e in win.active_kind("IV"):
            e.area, e.thick = 1256.64, 60
        win.recalculate()
        for b in win.fit_buttons.values():
            b.click()
        assert kinds == {"PUND", "DHM", "FM", "CV", "IV", "KIN", "FIT"}, f"kinds of files: {kinds}"
        for i in range(win.tabs.count()):
            win.tabs.setCurrentIndex(i)
            app.processEvents()
        sent = 0
        for row in range(len(win.entries)):
            win.files.selectRow(row)
            for i in range(win.tabs.count()):
                win.tabs.setCurrentIndex(i)
                app.processEvents()
                if win.b_origin.isEnabled():
                    job = win.origin_job()
                    json.dumps(job, allow_nan=False)
                    sent += len(job["pages"])
        assert sent > 50, f"only {sent} plots for Origin"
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
        from openpyxl import Workbook
        wb = Workbook()
        wb.active.title = "Run1"
        for row in (["VMeasCh1", "TimeOutput"], *([k / 10, k * 5e-9] for k in range(20))):
            wb.active.append(row)
        wb.save(Path(d) / "keithley.xlsx")
        assert ks.KeithleyFile(Path(d) / "keithley.xlsx").save("Run1", 3, 1e-5) == 20
        assert ks.read_info(Path(d) / "keithley_Run1.txt") == (3, 1e-5)
        if sys.stdout:                      # None in a windowed .exe
            print(f"{APP} {VERSION}: self test passed, {len(files)} files")


def main():
    if "--selftest" in sys.argv:
        try:
            self_test(*sys.argv[sys.argv.index("--selftest") + 1:][:1])
        except Exception:                   # a windowed .exe has no console, so keep the reason in a file
            import traceback
            Path("ferroview_selftest.log").write_text(traceback.format_exc(), encoding="utf-8")
            sys.exit(1)
        sys.exit(0)
    app = START.app if START else QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setStyle("Fusion")
    app.setPalette(light_palette())
    app.setStyleSheet(QSS)
    win = Main()
    if START:
        START.open(win)
    else:
        win.show()
    if len(sys.argv) > 1:
        win.add_files(sys.argv[1:])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
