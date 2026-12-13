"""Quindicesima lines (15ma above, 15mb below), which homr does not read.

A dotted or dashed line over the upper staff, or under the lower one, whose
label reads 15: the notes under it sound two octaves from where they are written.
Only the label at the start of each line is read, with the OCR homr installs.
"""

import re
from fractions import Fraction

import numpy as np
from lxml import etree as xml

from layout import render, runs, stems, systems, xml_systems
from pedals import estimates
from words import read_words

FIFTEEN = re.compile(r"(?<!\d)15(?!\d)")


def dotted(dark, y0, y1, xa, xb, sp):
    """Dotted or dashed horizontal lines as (row, first x, last x)."""
    found = []
    for y in range(max(0, int(y0)), min(dark.shape[0], int(y1))):
        dashes = [
            (a + xa, b + xa)
            for a, b in runs(dark[y, xa:xb])
            if 0.15 * sp <= b - a <= 1.2 * sp
        ]
        run = []
        for dash in [*dashes, None]:
            if run and (dash is None or dash[0] - run[-1][1] > 1.5 * sp):
                starts = np.array([a for a, _ in run])
                gaps = np.diff(starts)
                ink = sum(b - a for a, b in run)
                # Even spacing and more paper than ink: not a staff line or text.
                if (
                    len(run) >= 8
                    and ink <= 0.6 * (run[-1][1] - run[0][0])
                    and gaps.std() <= 0.5 * gaps.mean()
                ):
                    found.append((y, run[0][0], run[-1][1], len(run)))
                run = []
            if dash is not None:
                run.append(dash)
    lines = []
    for line in sorted(found, key=lambda f: -f[3]):
        if all(
            abs(line[0] - o[0]) > sp or line[2] < o[1] or line[1] > o[2] for o in lines
        ):
            lines.append(line)
    return sorted((y, a, b) for y, a, b, _ in lines)


def fifteen_lines(page, read=read_words):
    """Per system: barlines, stems, 15 lines and lines opening the system."""
    dark = render(page)
    found = systems(dark)
    if found is None:
        return None
    staff_rows = [(top, bottom, sp) for s in found for top, bottom, sp in s["staves"]]
    result = []
    for system in found:
        sp, bars = system["sp"], system["bars"]
        xa = int(bars[0][1])
        xb = min(dark.shape[1], int(bars[-1][1] + 2 * sp))
        top, bottom = system["staves"][0][0], system["staves"][-1][1]
        entry = {
            "sp": sp,
            "bars": bars,
            "stems": stems(dark, system["top"], system["bottom"], sp, bars),
            "lines": [],
            "opening": [],
        }
        sides = (
            (1, top - 6 * sp, top - 0.3 * sp),
            (-1, bottom + 0.3 * sp, bottom + 6 * sp),
        )
        for side, y0, y1 in sides:
            for y, a, b in dotted(dark, y0, y1, xa, xb, sp):
                if any(t - 0.5 * q <= y <= u + 0.5 * q for t, u, q in staff_rows):
                    continue
                if a <= bars[0][1] + 4 * sp:
                    # A line carried over from the previous system.
                    entry["opening"].append((side, b))
                crop = dark[
                    max(0, int(y - 2.5 * sp)) : int(y + 2 * sp),
                    max(0, int(a - 5 * sp)) : int(a + 3 * sp),
                ]
                text = (
                    "".join(w[0] for w in read(crop)).replace(" ", "")
                    if crop.size
                    else ""
                )
                if FIFTEEN.search(text):
                    entry["lines"].append({"side": side, "from": a, "to": b})
        result.append(entry)
    return result


def onsets(measure, staff):
    """Pitched and unpitched notes of a staff with their onsets."""
    cursor = start = Fraction(0)
    for event in measure:
        if event.tag not in ("note", "backup", "forward"):
            continue
        duration = Fraction(event.findtext("duration", "0"))
        if event.tag == "backup":
            cursor -= duration
            continue
        if event.tag == "note" and event.find("grace") is not None:
            onset = cursor
        elif event.tag == "note" and event.find("chord") is not None:
            onset = start
        else:
            onset = start = cursor
            cursor += duration
        if event.tag == "note" and int(event.findtext("staff") or 1) == staff:
            yield onset, event


def bound(x, system, index, measure, first):
    """First (or last) onset at or after (or before) image x, None for the whole measure."""
    found = estimates(system, index, measure, "start")
    if not found:
        return None
    sp = system["sp"]
    if first:
        # The label stands over the first note, left of where the dots begin.
        inside = [t for at, t in found if at >= x - 2.5 * sp]
        return min(inside) if inside else Fraction(10**9)
    inside = [t for at, t in found if at <= x + sp]
    return max(inside) if inside else Fraction(-1)


def shift_node(kind, staff, side):
    node = xml.Element("direction", placement="above" if side > 0 else "below")
    types = xml.SubElement(node, "direction-type")
    # MusicXML names the shift by where notes are drawn against their sound.
    xml.SubElement(
        types,
        "octave-shift",
        type=kind if kind == "stop" else ("down" if side > 0 else "up"),
        size="15",
        number="3",
    )
    xml.SubElement(node, "staff").text = str(staff)
    return node


def after(note):
    """Last element of a note's chord, to insert behind it."""
    while (
        (nxt := note.getnext()) is not None
        and nxt.tag == "note"
        and nxt.find("chord") is not None
    ):
        note = nxt
    return note


def apply(row, system, line, staff, opened, closes):
    """Move a staff by two octaves under one line segment of a system."""
    bars = system["bars"]
    first = next((i for i in range(len(row)) if line["from"] < bars[i + 1][0]), None)
    last = next(
        (i for i in range(len(row)) if line["to"] <= bars[i + 1][0] + system["sp"]),
        len(row) - 1,
    )
    if first is None or last < first:
        return False
    chosen = []
    for i in range(first, last + 1):
        if any(
            int(d.findtext("staff") or 1) == staff
            and d.find("direction-type/octave-shift") is not None
            for d in row[i].findall("direction")
        ):
            return False  # homr read an ottava here: leave it
        low = (
            bound(line["from"], system, i, row[i], True)
            if i == first and not opened
            else None
        )
        high = (
            bound(line["to"], system, i, row[i], False)
            if i == last and closes
            else None
        )
        chosen += [
            note
            for t, note in onsets(row[i], staff)
            if (low is None or t >= low) and (high is None or t <= high)
        ]
    pitched = [n for n in chosen if n.find("pitch/octave") is not None]
    if not pitched:
        return False
    for note in pitched:
        octave = note.find("pitch/octave")
        octave.text = str(int(octave.text) + 2 * line["side"])
    if not opened:
        chosen[0].addprevious(shift_node("start", staff, line["side"]))
    if closes:
        after(chosen[-1]).addnext(shift_node("stop", staff, line["side"]))
    return True


def add_fifteens(root, pages):
    """Apply 15ma and 15mb lines; returns the number of lines."""
    parts = root.findall("part")
    if len(parts) != 1:
        return 0
    grouped = xml_systems(parts[0])
    if len(grouped) != len(pages):
        return 0
    staves = int(root.findtext(".//attributes/staves") or 1)
    added = 0
    carried = {}  # side -> the last measure a line reached at its system end
    for rows, page in zip(grouped, pages):
        known = page is not None and len(page) == len(rows)
        for i, row in enumerate(rows):
            system = page[i] if known else None
            if system is None or len(system["bars"]) - 1 != len(row):
                for side, measure in carried.items():
                    measure.append(shift_node("stop", 1 if side > 0 else staves, side))
                carried = {}
                continue
            segments = []
            for side, measure in carried.items():
                ends = [b for s, b in system["opening"] if s == side]
                line = {
                    "side": side,
                    "from": system["bars"][0][1],
                    "to": max(ends, default=0),
                }
                segments.append((line, measure))
            carried = {}
            segments += [(line, None) for line in system["lines"]]
            for line, before in segments:
                staff = 1 if line["side"] > 0 else staves
                open_end = line["to"] >= system["bars"][-1][0] - 2 * system["sp"]
                opened = before is not None
                if (
                    opened
                    and line["to"]
                    and apply(row, system, line, staff, True, not open_end)
                ):
                    pass
                elif opened:
                    # The line ended with the previous system.
                    before.append(shift_node("stop", staff, line["side"]))
                    continue
                elif apply(row, system, line, staff, False, not open_end):
                    added += 1
                else:
                    continue
                if open_end:
                    carried[line["side"]] = row[-1]
    for side, measure in carried.items():
        measure.append(shift_node("stop", 1 if side > 0 else staves, side))
    return added
