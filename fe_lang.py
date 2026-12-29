# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shahbaz Afzal and the FerroView contributors
"""The language of the window.

The code holds every text in English and shows it with T("..."). FerroView is offered in English only: versions 1.12 and 1.13 also had
Chinese. To offer another language, put its table languages.csv beside this file and its code into OFFERED. The table has one row for
every text and one column for every language, with "code name" in its first row, for example "ur اردو". Languages that are written from
right to left turn the window around.

{0}, {1} ... in the table stand for parts that change: a number, the name of a file, or another text of the table. A text that is
not in the table is shown in English.

Only the window is translated. Axis labels, exported files and plots in Origin are the same in every language."""
from __future__ import annotations

import csv
import re
from functools import lru_cache
from pathlib import Path

OFFERED = ("en",)                        # codes of the languages
FILE = Path(__file__).resolve().parent / "languages.csv"
NO_SPACES = ("zh", "ja")                 # no space between two sentences
now = "en"
missing = set()                          # shown, but not in the table: for the tests
_table, _patterns = {}, []


def _rows():
    with open(FILE, encoding="utf-8-sig", newline="") as f:
        return [r for r in csv.reader(f) if any(r)]


def languages():
    """{code: name} of the languages that can be chosen, for example {"en": "English", "ur": "اردو"}"""
    try:
        names = dict(c.split(" ", 1) for c in _rows()[0] if " " in c)
    except (OSError, IndexError, ValueError):
        names = {}
    return {"en": "English"} | {code: name for code, name in names.items() if code in OFFERED}


def use(code):
    """Load a language. Texts that are on the screen already do not change"""
    global now
    now = code if code in languages() else "en"
    _table.clear()
    _patterns.clear()
    missing.clear()
    _find.cache_clear()
    if now == "en":
        return
    head, *rows = _rows()
    k = [c.split(" ")[0] for c in head].index(now)
    for r in rows:
        if len(r) <= k or not r[k].strip():
            continue
        _table[r[0]] = r[k]
        if re.search(r"\{\d\}", r[0]):
            parts = re.split(r"\{(\d)\}", r[0])
            pattern = "".join(re.escape(x) if i % 2 == 0 else "(.*?)" for i, x in enumerate(parts))
            _patterns.append((sum(map(len, parts[::2])), re.compile(pattern, re.DOTALL), [int(x) for x in parts[1::2]], r[k]))
    _patterns.sort(key=lambda p: -p[0])                     # the most exact one first


@lru_cache(maxsize=5000)
def _find(text):
    """The translation, or None"""
    if (hit := _table.get(text)) is not None:
        return hit
    bare = text.strip()
    if bare != text:                                        # keep the space only where words are separated by spaces
        a, b = text[:len(text) - len(text.lstrip())], text[len(text.rstrip()):]
        gap = [x if "\n" in x or now not in NO_SPACES else "" for x in (a, b)]
        return None if not bare or (hit := _find(bare)) is None else gap[0] + hit + gap[1]
    if m := re.fullmatch(r"(.*)&(\w)(.*)", text):           # the letter for the Alt key: "&File" -> "文件(&F)"
        if (hit := _find(m[1] + m[2] + m[3])) is not None:
            return hit.removesuffix("…") + f"(&{m[2].upper()})" + "…" * hit.endswith("…")
    for _, pattern, order, out in _patterns:
        if (m := pattern.fullmatch(text)) and not any(re.search(r"[.!?] [A-Z0-9“]", x) and x.strip()[-1] not in ".!?" for x in m.groups()):   # no half sentence
            parts = [""] * 10
            for i, x in zip(order, m.groups()):
                parts[i] = x if (hit := _find(x) if re.search("[A-Za-z]{2}", x) else None) is None else hit
            return out.format(*parts)
    for split, join in ((r"\n+", None), (r"(?<=[.!?]) (?=[A-Z0-9“<])", "" if now in NO_SPACES else " ")):
        if len(parts := re.split(split, text)) > 1:         # every line, every sentence by itself
            found = [_find(x) if x.strip() else x for x in parts]
            if any(f is not None for f in found):
                missing.update(x for x, f in zip(parts, found) if f is None and re.search("[A-Za-z]{3}", x))
                gaps = re.findall(split, text)
                return "".join((x if f is None else f) + ((gaps[i] if join is None else join) if i < len(gaps) else "") for i, (x, f) in enumerate(zip(parts, found)))
    return None


def T(text):
    """This text in the language of the window"""
    if now == "en" or not text:
        return text
    hit = _find(str(text))
    if hit is None:
        if re.search("[A-Za-z]{2}", text):
            missing.add(text)
        return text
    return hit
