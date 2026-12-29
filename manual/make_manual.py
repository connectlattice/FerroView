# SPDX-License-Identifier: GPL-3.0-only
"""Makes ../FerroView_Manual.pdf from manual.tex, with fresh screenshots of the made-up data in tests/made_up.py.
Needs XeLaTeX (TeX Live) and the font Noto Sans CJK. Run it on Linux:  python manual/make_manual.py"""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR="2")
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.chdir(HERE)
os.makedirs("img", exist_ok=True)


def pictures():
    import app as A
    import fe_fit as ff
    import made_up
    from PySide6.QtCore import QPoint, QRect, QSettings

    qt = A.QApplication([])
    qt.setStyle("Fusion")
    qt.setPalette(A.light_palette())
    qt.setStyleSheet(A.QSS)
    D = Path(tempfile.gettempdir()) / "ferroview_manual"
    shutil.rmtree(D, ignore_errors=True)
    D = D / "Data"
    made_up.write_all(D)
    K, F = D / "kinetics", D / "fatigue"
    TF = [D / n for n in ("PUND_A.dat", "PUND_B.dat", "DHM.dat", "FM.dat", "CV.dat")]
    A.QMessageBox.question = lambda *a: A.QMessageBox.Yes
    for kind in ("warning", "information"):
        setattr(A.QMessageBox, kind, lambda *a: print("MESSAGE", a[-1]))

    def go():
        for _ in range(8):
            qt.processEvents()

    def window(files, area="", thick="", size=(1400, 820), language="en"):
        s = QSettings(tempfile.mktemp(".ini"), QSettings.IniFormat)
        s.setValue("language", language)
        w = A.Main(s)
        w.resize(*size)
        w.show()
        real = w.show_title

        def title():                                                # no folder of this computer in the pictures
            real()
            w.strip.set_text(w.windowTitle().replace(str(K), r"C:\Data\kinetics").replace(str(F), r"C:\Data\fatigue").replace(str(D), r"C:\Data"))
        w.show_title = title
        w.add_files(files)
        if area or thick:
            w.tabs.go("all")
            w.area.setText(area)
            w.thick.setText(thick)
            w.apply_geometry(True)
        go()
        return w

    def pick(w, name):
        w.files.selectRow(next(i for i, e in enumerate(w.entries) if name in e.label and not w.files.isRowHidden(i)))
        go()

    def shot(name, x, part=None):
        go()
        if isinstance(x, A.Main):
            x.show_title()
            go()
        (x.grab(part) if part else x.grab()).save(f"img/{name}.png")

    def place(w, x):
        return QRect(x.mapTo(w, QPoint(0, 0)), x.size())

    def right(name, w):                                             # tabs, plot, note and table
        shot(name, w.tabs.parentWidget())

    # ---- the main window, with the places of the numbers
    w = window(TF)
    w.tabs.go("PUND", "tf")
    pick(w, "PUND_A")
    shot("main", w)
    row, sub_ = place(w, w.files.viewport()), w.tabs.subs["PUND"]
    spots = [(row.x() + 11, row.y() + 72), (row.x() + 190, row.y() + 72), (place(w, w.geo).center().x(), place(w, w.geo).y() + 60),
             (place(w, w.pund_box).center().x(), place(w, w.pund_box).y() + 38), (place(w, w.tabs.main).x() + w.tabs.main.tabRect(w.tabs.main.count() - 1).right() + 24, place(w, w.tabs.main).center().y()),
             (place(w, sub_).x() + 480, place(w, sub_).center().y()), (place(w, w.visible_plot().bar).x() + 222, place(w, w.show_box).center().y()),
             (place(w, w.show_box).x() - 66, place(w, w.show_box).center().y()),
             (place(w, w.note).right() - 30, place(w, w.note).center().y()), (place(w, w.table).x() + 380, place(w, w.table).bottom() - 34),
             (place(w, w.b_export).center().x(), place(w, w.b_export).bottom() + 22)]
    marks = ",".join(f"{n}/{x / w.width():.4f}/{y / w.height():.4f}" for n, (x, y) in enumerate(spots, 1))
    Path("img/marks.tex").write_text(rf"\def\marks{{{marks}}}" + "\n")
    w.close()

    # ---- hysteresis and PUND
    w = window(TF)
    w.tabs.go("PUND", "time")
    pick(w, "PUND_A")
    shot("transient", w.tabs)
    w.tabs.go("DHM", "cmp")
    shot("compare", w.tabs)
    w.tabs.go("CV", "tf")
    shot("cv", w.tabs)
    w.tabs.go("PUND", "tf")
    w.open_axes()
    shot("axes", w.graph)
    w.graph.close()
    w.tabs.go("PUND", "cmp")
    d = A.ExportDialog(w)
    d.folder.setText(r"C:\Data\Results")
    d.show()
    shot("export", d)
    d.close()
    c = A.Calculator(w, w.current())
    c.show()
    shot("calc", c)
    c.close()
    w.new_version("v1.15", "")
    shot("update", w.update_message)
    w.update_message.close()
    w.close()
    w = window([D / "Keithley_PUND.xlsx", D / "Keithley_Endurance.txt"])
    w.tabs.go("PUND", "k4200")
    shot("keithley", w)
    w.tabs.go("FM", "k4200")
    right("keithley_fm", w)
    w.close()
    w = window(sorted(F.glob("*.csv")), thick="10")
    w.tabs.go("DHM", "k4200")
    pick(w, "100cyc")
    right("dhm", w)
    shot("tabs", w.tabs, QRect(0, 0, w.tabs.width(), 330))
    w.tabs.go("DHM", "cmp")
    for e in w.entries:
        e.use = e.table.kind != "DHM" or e.label.endswith(("_1cyc", "_100cyc", "_1000cyc"))
    w.rebuild()
    w.open_graph()
    w.graph.put(plot="both", symbol="s", each=True, size=5.5)
    shot("graph", w.graph)
    w.graph.choose_symbol()
    go()
    table = next(x for x in qt.topLevelWidgets() if isinstance(x, A.SymbolPopup))
    shot("symbols", table)
    table.close()
    shot("marks", w.tabs)
    w.graph.reset()
    w.graph.close()
    w.tabs.go("FM", "k4200")
    right("fmdhm", w)
    w.close()

    # ---- kinetics
    w = window(sorted(K.glob("*.txt")))
    w.kin_show.setCurrentIndex(w.kin_show.findData("wave_V|wave_I"))
    shot("wave", w.tabs)
    w.close()
    w = window(sorted(K.glob("*.txt")))
    w.entries[0].area = 1256.64
    w.recalculate()
    shot("kinetics", w)
    t = dict(rise=250e-6, fall=250e-6, delay=250e-6)
    wave = {"name": "HZO", "before": 250e-6, "first": 1e-7, "last": 1e-2, "n": 11, "spacing": "From the files", "pulses": {
        "Pre-pole": dict(t, saved=False, V=-4, width=250e-6), "Write": dict(saved=False, V=2.5, rise=1e-7, width=None, fall=1e-7, delay=250e-6),
        "Read 1": dict(t, saved=True, V=-4, width=0), "Read 2": dict(t, saved=True, V=-4, width=0)}}
    w.settings.setValue("waveforms", json.dumps({"HZO": wave}))
    g = A.WaveformDialog(w, w.settings, "HZO")
    g.show()
    shot("waveform", g)
    g.close()
    p = A.ProcessDialog(w, sorted(K.glob("*.txt")))
    p.wave.setCurrentIndex(p.wave.findText("HZO"))
    p.s_volts.setText("2.5")
    p.resize(720, 560)
    for x in p.findChildren(A.QLabel):
        if str(K) in x.text():
            x.setText(r"Folder: <b>C:\Data\kinetics</b>")
    p.show()
    go()
    p.b_fill.click()
    shot("process", p)
    w.close()
    saved = []
    for name, model, file in (("fitting", "NLS", "Processed_kinetics.xlsx"), ("snng", "SNNG", "Processed_abrupt.xlsx")):
        w = window([D / file], size=(1400, 900))
        w.fit_buttons[model].click()
        shot(name, w)
        for e in w.ticked("FIT"):
            saved.append(D / f"{e.label.replace(' ', '_')}_{model}.txt")
            ff.save_fitted(e.result, e.label, w.fit_name(), saved[-1])
        w.close()
    w = window(saved, size=(1400, 900))
    shot("kincmp", w)
    w.close()
    w = window([D / "IV_4200A.xlsx", D / "IV_2636.txt"], "1256.64", "60")
    w.tabs.go("IV", "cmp")
    w.iv_show.setCurrentIndex(w.iv_show.findData("J|logJ"))
    shot("iv", w)
    w.close()
    w = window([D / "IV_loops_1.5V_Delay-0.2.txt"], size=(1500, 860))
    shot("ivloops", w)
    w.close()
    w = window(sorted(D.glob("*_2V_*.txt")), size=(1500, 860))
    shot("rv", w)
    w.close()
    w = window(sorted(D.glob("R_cycles_*.txt")), size=(1500, 860))
    w.tabs.go("RV", "cmp")
    shot("rcycles", w)
    w.close()
    w = window([])
    w.diam.setText("40")
    w.from_diameter("40")
    w.thick.setText("10")
    shot("area", w, place(w, w.geo).adjusted(-2, -4, 2, 0))
    w.close()

    # ---- pictures of the README
    from PIL import Image

    for name, source, width in (("compare", "compare", 1400), ("transient", "transient", 1100), ("cv", "cv", 1100), ("endurance", "fmdhm", 1100), ("kinetics", "kincmp", 1400)):
        im = Image.open(f"img/{source}.png").convert("RGB")
        im.resize((width, round(im.height * width / im.width)), Image.LANCZOS).quantize(255, dither=Image.Dither.NONE).save(ROOT / "assets" / f"{name}.png")


def pdf():
    d = datetime.date.today()
    for _ in range(3):                                          # contents and references need several runs
        out = subprocess.run(["xelatex", "-interaction=nonstopmode", "-halt-on-error", "-jobname=FerroView_Manual",
                              rf"\def\ver{{{version}}}\def\when{{{d:%B %Y}}}\input{{manual.tex}}"], capture_output=True, text=True, errors="replace")
        if out.returncode:
            sys.exit(out.stdout[-3000:])
    print([x for x in out.stdout.splitlines() if "Overfull" in x or "undefined" in x or "Missing character" in x], out.stdout.split("Output written")[-1][:44])
    shutil.move("FerroView_Manual.pdf", ROOT / "FerroView_Manual.pdf")
    for x in ("aux", "log", "out", "toc"):
        Path(f"FerroView_Manual.{x}").unlink(missing_ok=True)


version = re.search(r'^VERSION = "(.+)"', (ROOT / "app.py").read_text(encoding="utf-8"), re.M)[1]
if "--text" not in sys.argv:                                    # --text: only the PDF, with the pictures that are there
    pictures()
pdf()
