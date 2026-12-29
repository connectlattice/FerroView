# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""Export: plotted data for Origin (Excel or text), image files and PowerPoint."""
from __future__ import annotations

from io import BytesIO

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from PIL import Image

import fe_plots as pp
from fe_core import CV_QUANTITIES, ENDURANCE, curve_name, pulse_train, pulse_vs_time


# --------------------------------------------------------------------------
# Plotted data for Origin
# --------------------------------------------------------------------------
def origin_tables(items, order="PUND", width_s=None, delay_s=None, against="E"):
    """[(sheet name, [(long name, unit, comment, values), ...]), ...]

    items: [(legend text, Measurement, Result), ...]. The numbers and units are those of
    the plots. An empty row separates the branches of a PUND loop and the pulses of a
    train, so Origin does not join them with a line. against: the loops against "E" or "V".
    """
    pe, je = [], []
    trains = {"Voltage_Train": [], "Current_Train": [], "P_vs_U": [], "N_vs_D": [], "DHM_vs_Time": []}
    for name, m, r in items:
        def branches(a, b):
            return np.concatenate([a, [np.nan], b]) if len(b) else a
        E = branches(r.E_pos, r.E_neg)
        first = ("E", "MV/cm", name, E) if against == "E" else ("V", "V", name, E * r.thickness_nm / 10)
        pe += [first, ("P", "µC/cm²", name, branches(r.P_pos, r.P_neg))]
        je += [first, ("J", "A/cm²", name, branches(r.J_pos, r.J_neg))]
        if m.kind == "PUND":
            for sheet, field, n in (("Voltage_Train", "V", 5), ("Current_Train", "I", 4)):
                t, y, _ = pulse_train(m, field, n, width_s, delay_s)
                ft, ut = pp._time_unit(t[-1])
                fy, uy = (1, "V") if field == "V" else pp._current_unit(y)
                keep = np.isfinite(y) | np.r_[True, np.isfinite(y[:-1])]      # one empty row per gap
                trains[sheet] += [("Time", ut, name, np.where(np.isfinite(y), t * ft, np.nan)[keep]),
                                  (field, uy, name, (y * fy)[keep])]
            for sheet, pair in (("P_vs_U", "PU"), ("N_vs_D", "ND")):
                curves = [pulse_vs_time(m.sets[order.index(x)], "I", width_s) for x in pair]
                ft, ut = pp._time_unit(max(t[-1] for t, _ in curves))
                fy, uy = pp._current_unit(np.concatenate([y for _, y in curves]))
                for x, (t, y) in zip(pair, curves):
                    trains[sheet] += [("Time", ut, f"{name} {x}", t * ft), ("I", uy, f"{name} {x}", y * fy)]
        else:
            t, v = pulse_vs_time(r, "V")
            _, i = pulse_vs_time(r, "I")
            _, p = pulse_vs_time(r, "P")
            ft, ut = pp._time_unit(t[-1])
            fy, uy = pp._current_unit(i)
            trains["DHM_vs_Time"] += [("Time", ut, name, t * ft), ("V", "V", name, v), ("I", uy, name, i * fy), ("P", "µC/cm²", name, p)]
    return [(f"P-{against}", pe), (f"J-{against}", je)] + [(k, v) for k, v in trains.items() if v]


def endurance_table(items):
    """Columns for the sheet "FM-Endurance": cycles (0 cycles as 0.1, as in the plot) and every quantity. items: [(legend text, Endurance), ...]"""
    out = []
    for name, r in items:
        out.append(("Cycles", "", name, r.shown_cycles))
        for q, _, _, unit, curves, _ in ENDURANCE:
            text = name + (r.labels[q].partition(" (")[2].join((", ", "")).rstrip(")") if q in r.labels else "")
            out += [(curve_name(c).replace("−", "-") if c.startswith(("PrS", "2Pr C")) else c, unit, text, r.series[c]) for c in curves if c in r.series]
    return out


def cv_table(items):
    """Columns for the sheet "C-V": V, E and every quantity. items: [(legend text, CVResult), ...]"""
    out = []
    for name, r in items:
        out += [("V", "V", name, r.V), ("E", "MV/cm", name, r.E)]
        out += [({"eps": "er", "tan": "tan δ", "Cd": "C/A"}.get(q, q), unit, name, r.series[q])
                for q, _, _, unit in CV_QUANTITIES if q in r.series]
    return out


def _rows(columns):
    for k in range(3):
        yield [c[k] for c in columns]
    for i in range(max(len(c[3]) for c in columns)):
        yield [float(f"{c[3][i]:.{12 if c[0] == 'Time' else 8}g}") if i < len(c[3]) and np.isfinite(c[3][i]) else None for c in columns]


def save_origin_xlsx(tables, path):
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter
    wb = Workbook(write_only=True)
    for name, columns in tables:
        ws = wb.create_sheet(name)
        for i in range(len(columns)):
            ws.column_dimensions[get_column_letter(i + 1)].width = 16
        for row in _rows(columns):
            ws.append(row)
    wb.save(path)


def save_origin_txt(columns, path):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        for row in _rows(columns):
            f.write("\t".join("" if v is None else str(v) for v in row) + "\r\n")


# --------------------------------------------------------------------------
# Pictures and slides
# --------------------------------------------------------------------------
class Picture:
    """A figure drawn once at the final resolution and saved in any number of formats."""
    def __init__(self, fig, dpi):
        self.fig, self.dpi, self.size = fig, dpi, tuple(fig.get_size_inches())
        self._pixels = None

    def pixels(self):
        if self._pixels is None:
            old = self.fig.dpi
            self.fig.set_dpi(self.dpi)
            canvas = FigureCanvasAgg(self.fig)
            canvas.draw()
            self._pixels = Image.fromarray(np.array(np.asarray(canvas.buffer_rgba())[..., :3]))   # plain RGB
            self.fig.set_dpi(old)
        return self._pixels

    def save(self, target, fmt):
        if fmt in ("pdf", "svg"):
            self.fig.savefig(target, format=fmt, facecolor="white")
            return
        opt = {"tiff": {"compression": "tiff_lzw"}, "jpg": {"quality": 95, "subsampling": 0}}.get(fmt, {})
        self.pixels().save(target, {"jpg": "JPEG"}.get(fmt, fmt.upper()), dpi=(self.dpi, self.dpi), **opt)


class Slides:
    """One PowerPoint file. Figures with the same title in a row share a slide."""
    def __init__(self):
        self.pages = []

    def add(self, title, picture):
        pic = BytesIO()
        picture.save(pic, "png")
        if not self.pages or self.pages[-1][0] != title:
            self.pages.append((title, []))
        self.pages[-1][1].append((pic, *picture.size))

    def save(self, path):
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.text import MSO_ANCHOR
        from pptx.util import Inches, Pt
        prs = Presentation()
        prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
        layout = next(x for x in prs.slide_layouts if x.name == "Title Only")
        for title, pics in self.pages:
            slide = prs.slides.add_slide(layout)
            t = slide.shapes.title
            t.left, t.top, t.width, t.height = Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8)
            t.text_frame.text = title
            t.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
            run = t.text_frame.paragraphs[0].runs[0].font
            run.size, run.bold, run.name, run.color.rgb = Pt(26), True, "Arial", RGBColor(0x1E, 0x23, 0x29)
            gap, W, H = 0.3, 12.333, 5.9
            k = min((W - gap * (len(pics) - 1)) / sum(w for _, w, _ in pics), H / max(h for *_, h in pics))
            x = (13.333 - k * sum(w for _, w, _ in pics) - gap * (len(pics) - 1)) / 2
            for pic, w, h in pics:
                pic.seek(0)
                shape = slide.shapes.add_picture(pic, Inches(x), Inches(1.2 + (H - k * h) / 2), Inches(k * w), Inches(k * h))
                shape.name = title
                x += k * w + gap
        prs.save(path)
