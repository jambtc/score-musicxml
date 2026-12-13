"""Conservative damper pedal recovery for piano scores.

Vector pages: full-measure Ped. brackets read from PDF glyphs and paths.
Any page, scans included: pedal lines with start hooks, ^ change notches and
end hooks, read from the rendered image and anchored to the recognized rhythm.
Systems without lines: separate "Ped." and "*" signs drawn as shapes, matched
against the clearest signs found on the same page, and the words "con Ped." and
"simile" read below the bass: the pedal is then pressed again on each downbeat.
"""

from collections import Counter
from fractions import Fraction
from itertools import pairwise

import cv2
import numpy as np
import pypdfium2 as pdf
from lxml import etree as xml

from layout import render, runs, stems, systems, xml_systems
from words import read_words

# Filled, stemmed note types: their stems anchor image x to rhythmic time.
STEMMED = {"quarter", "eighth", "16th", "32nd", "64th", "128th", "256th"}


def pedal_rows(page):
    """Count complete Ped. brackets per system, in PDF reading order."""
    text = page.get_textpage()
    try:
        count = text.count_chars()
        if count > 50000:
            return []
        marks = [
            text.get_charbox(i)
            for i in range(count)
            if pdf.raw.FPDFText_GetUnicode(text.raw, i)
            == 0xE650  # SMuFL keyboardPedalPed
        ]
    finally:
        text.close()
    if not marks or len(marks) > 256:
        return []
    paths = []
    for obj in page.get_objects(filter=[pdf.raw.FPDF_PAGEOBJ_PATH]):
        if len(paths) >= 12000:
            return []
        paths.append(obj.get_bounds())
    rows = Counter()
    for left, base, right, top in marks:
        # Distances relative to glyph height, independent of page scaling.
        h = top - base
        if h <= 0 or right <= left:
            return []
        ends = [
            x2
            for x, y, x2, y2 in paths
            if abs(y - base) < 0.2 * h
            and 0 <= x - right < 0.6 * h
            and x2 - x > 2 * h
            and y2 - y < 0.3 * h
        ]
        if len(ends) != 1:
            return []
        end = ends[0]
        hook = any(
            abs(y - base) < 0.2 * h
            and abs(x2 - end) < 0.2 * h
            and x2 - x < 0.3 * h
            and 0.45 * h < y2 - y < 1.4 * h
            for x, y, x2, y2 in paths
        )
        bar = any(
            0 < x - end < 1.3 * h
            and 3 * h < y - base < 6 * h
            and x2 - x < 0.5 * h
            and y2 - y > 4 * h
            for x, y, x2, y2 in paths
        )
        if not hook or not bar:
            return []
        rows[round(base)] += 1
    return [rows[y] for y in sorted(rows, reverse=True)]


def direction(kind, sign=False, line=True):
    """Pedal mark below the lower staff: start, change or stop."""
    node = xml.Element("direction", placement="below")
    types = xml.SubElement(node, "direction-type")
    xml.SubElement(
        types,
        "pedal",
        type=kind,
        line="yes" if line else "no",
        sign="yes" if sign else "no",
    )
    xml.SubElement(node, "staff").text = "2"
    if kind != "change":
        xml.SubElement(
            node, "sound", {"damper-pedal": "yes" if kind == "start" else "no"}
        )
    return node


def page_systems(root):
    """Measures grouped by page and system, or None if pedals cannot be added."""
    parts = root.findall("part")
    if len(parts) != 1 or root.xpath(".//pedal | .//sound[@damper-pedal]"):
        return None
    return xml_systems(parts[0])


def add_pedals(root, pages):
    """Require one matched bracket per measure on every system of a page."""
    systems = page_systems(root)
    if systems is None or len(systems) != len(pages):
        return 0
    added = 0
    for rows, expected in zip(systems, pages):
        if [len(row) for row in rows] != expected:
            continue
        for row in rows:
            for bar in row:
                if len(bar.findall("backup")) != 1 or bar.find("forward") is not None:
                    continue
                notes = bar.findall("note")
                lower = bar.findall("note[staff='2']")
                if not lower or notes[-len(lower) :] != lower:
                    continue
                backup = bar.find("backup")
                if backup.getnext() != lower[0]:
                    continue
                length = int(backup.findtext("duration"))
                if not all(
                    sum(
                        int(n.findtext("duration", "0"))
                        for n in group
                        if n.find("chord") is None
                    )
                    == length
                    for group in (notes[: -len(lower)], lower)
                ):
                    continue
                lower[0].addprevious(direction("start", sign=True))
                lower[-1].addnext(direction("stop"))
                added += 1
    return added


def rise(dark, x, y, sp):
    """Height of the dark column rising from the line at row y."""
    height = 0
    while height < 3 * sp and y - height - 1 >= 0 and dark[y - height - 1, x]:
        height += 1
    return height


def hooked(dark, columns, y, sp):
    return 0.5 * sp <= max(rise(dark, x, y, sp) for x in columns) <= 2.5 * sp


def notch(dark, a, b, y0, y1, sp):
    """Apex x of a ^ change mark spanning the gap [a, b), or None."""
    if not 0.3 * sp <= b - a <= 2 * sp or b >= dark.shape[1]:
        return None
    below = dark[y1 + 1 : y1 + 1 + max(1, round(0.5 * sp)), a:b]
    if below.any():
        return None
    heights = []
    for x in range(a, b):
        above = np.flatnonzero(dark[max(0, int(y0 - 2 * sp)) : y0, x][::-1])
        if not above.size:
            return None
        heights.append(int(above[0]) + 1)
    peak = max(heights)
    apex = a + heights.index(peak)
    if (
        0.4 * sp <= peak <= 1.8 * sp
        and abs(apex - (a + b - 1) / 2) <= (b - a) / 4 + 1
        and max(heights[0], heights[-1]) <= 0.6 * peak
    ):
        return apex
    return None


def thin(dark, y0, y1, xa, xb, sp):
    """Most columns of the row group belong to a stroke no thicker than a line."""
    if y1 - y0 + 1 > max(2, 0.4 * sp):
        return False
    inside = dark[y0 : y1 + 1, xa:xb].any(0)
    thickness = np.full(xb - xa, y1 - y0 + 1)
    for step in (-1, 1):
        reach = inside.copy()
        for k in range(1, round(sp) + 1):
            y = y0 - k if step < 0 else y1 + k
            if not 0 <= y < dark.shape[0]:
                break
            reach &= dark[y, xa:xb]
            thickness += reach
    return np.median(thickness[inside]) <= max(3, 0.35 * sp)


def covered(dark, a, b, y1, sp):
    """Dense ink just below the line: a logo or code covers it, no pedal mark does."""
    box = dark[y1 + 2 : y1 + 2 + round(2 * sp), a:b]
    return box.size and box.mean() >= 0.2


def line_events(dark, y0, y1, xa, xb, sp):
    """Events of one pedal line row, or None when a gap cannot be explained."""
    pieces = [
        (int(a) + xa, int(b) + xa)
        for a, b in runs(dark[y0 : y1 + 1, xa:xb].any(0))
        if b - a >= 0.5 * sp
    ]
    events = []
    apexes = [
        notch(dark, left[1], right[0], y0, y1, sp) for left, right in pairwise(pieces)
    ]
    for i, (a, b) in enumerate(pieces):
        if i and apexes[i - 1] is not None:
            events.append(["change", apexes[i - 1]])
        elif i and events[-1][0] != "stop":
            return None
        else:
            hook = hooked(dark, range(a, a + 3), y0, sp)
            events.append(["start" if hook else "in", a])
        if i + 1 == len(pieces) or apexes[i] is None:
            hook = hooked(dark, range(b - 3, b), y0, sp)
            rest = pieces[i + 1 :]
            if (
                not hook
                and rest
                and covered(dark, b, b + round(4 * sp), y1, sp)
                and covered(dark, rest[0][0], rest[-1][1], y1, sp)
            ):
                # The line runs under something printed over it: its end is unknown.
                events.append(["hidden", b - 1])
                break
            events.append(["stop" if hook else "out", b - 1])
    # Only a system edge may leave a line open without a hook.
    if any(kind == "in" for kind, _ in events[1:]):
        return None
    if any(kind == "out" for kind, _ in events[:-1]):
        return None
    return events


def system_events(dark, top, bottom, sp, bars, limit):
    """Pedal events and stem anchors of one system, or None when unclear."""
    xa = max(0, int(bars[0][0] - 3 * sp))
    xb = min(dark.shape[1], int(bars[-1][1] + 2 * sp))
    rows = [
        y
        for y in range(int(bottom + 0.5 * sp), int(min(limit, bottom + 8 * sp)))
        if any(b - a >= 3 * sp for a, b in runs(dark[y, xa:xb]))
    ]
    events = []
    for group in np.split(np.array(rows, int), np.flatnonzero(np.diff(rows) > 1) + 1):
        # Thin rows only: beams and wedges are thicker or slanted.
        if group.size and thin(dark, group[0], group[-1], xa, xb, sp):
            found = line_events(dark, group[0], group[-1], xa, xb, sp)
            if found is None:
                return None
            events += found
    if not events:
        return [], []
    events.sort(key=lambda e: e[1])
    heads = stems(dark, top, bottom, sp, bars)
    # An open start continues the previous system only before the first note.
    first = heads[0][0] if heads[0] else (bars[0][1] + bars[1][0]) / 2
    if events[0][0] == "in" and events[0][1] > first + 0.5 * sp:
        return None
    if events[-1][0] == "out" and events[-1][1] < bars[-1][0] - 2 * sp:
        return None
    if any(kind == "hidden" for kind, _ in events[:-1]):
        return None
    return events, heads


def sign_band(dark, found, k):
    """Left edge and image of the area below the lower staff of system k."""
    system = found[k]
    sp, bars = system["sp"], system["bars"]
    end = found[k + 1]["top"] - 0.5 * sp if k + 1 < len(found) else dark.shape[0]
    y0, y1 = int(system["bottom"] + 0.5 * sp), int(min(end, system["bottom"] + 10 * sp))
    x0 = max(0, int(bars[0][0] - 3 * sp))
    x1 = min(dark.shape[1], int(bars[-1][1] + 2 * sp))
    return x0, dark[max(0, y0) : max(y0, y1), x0:x1]


def glyphs(band, sp):
    """Boxes of ink, with nearby pieces on the same line joined, as in "Ped."."""
    _, _, stats, _ = cv2.connectedComponentsWithStats(
        band.astype(np.uint8), connectivity=8
    )
    boxes = []
    for x, y, w, h, _ in sorted(stats[1:].tolist()):
        for box in boxes:
            if x - box[2] < 0.5 * sp and min(y + h, box[3]) > max(y, box[1]):
                box[:] = [
                    min(box[0], x),
                    min(box[1], y),
                    max(box[2], x + w),
                    max(box[3], y + h),
                ]
                break
        else:
            boxes.append([x, y, x + w, y + h])
    return boxes


def sign_kind(band, box, sp):
    """start for a free-standing "Ped.", stop for a "*" flower, else None."""
    x0, y0, x1, y1 = box
    if not x0 or not y0 or x1 >= band.shape[1] or y1 >= band.shape[0]:
        return None
    w, h = (x1 - x0) / sp, (y1 - y0) / sp
    ink = band[y0:y1, x0:x1]
    fill = ink.mean()
    if 2.6 <= w <= 3.8 and 1.4 <= h <= 2.3 and 0.25 <= fill <= 0.58:
        return "start"
    if (
        1.1 <= min(w, h)
        and max(w, h) <= 1.9
        and abs(w - h) <= 0.2
        and 0.42 <= fill <= 0.68
    ):
        # The star looks the same turned a quarter; note heads and letters do not.
        side = min(ink.shape)
        square = ink[:side, :side]
        turned = np.rot90(square)
        if (square & turned).sum() >= 0.6 * (square | turned).sum():
            return "stop"
    return None


def matches(image, template):
    """Top-left corners where a template fits a band."""
    h, w = template.shape
    if image.shape[0] < h or image.shape[1] < w:
        return []
    score = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
    found = []
    while True:
        _, best, _, (x, y) = cv2.minMaxLoc(score)
        if best < 0.55:
            return found
        found.append((x, y))
        score[max(0, y - h) : y + h, max(0, x - w) : x + w] = -1


def sign_events(dark, found, read=None):
    """Ped., * and simile marks of each system as (kind, x), sorted by x.

    The clear, free-standing signs that recur most on the page become the
    templates searched for everywhere, also where they touch other ink. Ped.
    and * vouch for each other; Ped. alone must appear at least three times.
    """
    bands = [sign_band(dark, found, k) for k in range(len(found))]
    # Measure numbers sit at the system start, before clef and key: no mark there.
    begins = [
        system["bars"][0][1] + 3 * system["sp"] - left
        for (left, _), system in zip(bands, found)
    ]
    # Words of the next system fall in the band too: words count only if nearer
    # their own bass. Rows counted from the band top.
    lows = [
        min(
            7.5 * s["sp"],
            (found[k + 1]["top"] - s["bottom"]) / 2 if k + 1 < len(found) else 1e9,
        )
        - 0.5 * s["sp"]
        for k, s in enumerate(found)
    ]
    images = [band.astype(np.float32) for _, band in bands]
    candidates = {"start": [], "stop": []}
    for (_, band), system, begin in zip(bands, found, begins):
        for box in glyphs(band, system["sp"]):
            kind = sign_kind(band, box, system["sp"]) if box[0] >= begin else None
            if kind:
                x0, y0, x1, y1 = box
                candidates[kind].append(band[y0:y1, x0:x1].astype(np.float32))

    def hits(template):
        return [
            [(x, y) for x, y in matches(image, template) if x >= begin]
            for image, begin in zip(images, begins)
        ]

    templates = {}
    for kind, crops in candidates.items():
        scored = [(hits(crop), crop) for crop in crops[:8]]
        if scored:
            templates[kind] = max(scored, key=lambda s: sum(map(len, s[0])))
    if "start" not in templates or (
        "stop" not in templates and sum(map(len, templates["start"][0])) < 3
    ):
        return [[] for _ in found]
    result = []
    for k, ((left, band), system) in enumerate(zip(bands, found)):
        events = []
        for kind, (places, template) in templates.items():
            w = template.shape[1]
            # Ped. by its left edge, * by its centre.
            events += [
                (kind, left + x + (w / 2 if kind == "stop" else 0))
                for x, _ in places[k]
            ]
        if read is not None:
            events += simile_marks(read, band, left, system, lows[k])
        result.append(sorted(events, key=lambda e: e[1]))
    return result


def simile_marks(read, band, left, system, low):
    """("simile", x) for "con Ped." and "simile" written close below the bass."""
    marks = []
    for text, x0, y0, x1, y1 in read(band):
        # Words nearer the next system belong to it, as "simile" over its treble.
        text = text.lower()
        if (y0 + y1) / 2 <= low and ("simile" in text or text.startswith("con")):
            marks.append(("simile", left + x0 + system["sp"]))
    return marks


def pedal_lines(page, read=read_words):
    """Piano systems of a page with their pedal events, or None if unclear.

    A system whose pedal marks are unclear keeps its barlines, with events None.
    A system without lines may carry Ped. and * signs instead; read gives the
    words of an image, for "con Ped." and "simile".
    """
    dark = render(page)
    found = systems(dark)
    if found is None:
        return None
    result = []
    signs = None
    for k, system in enumerate(found):
        if len(system["staves"]) != 2:
            return None
        top, bottom, sp, bars = (system[key] for key in ("top", "bottom", "sp", "bars"))
        limit = found[k + 1]["top"] - 4 * sp if k + 1 < len(found) else dark.shape[0]
        events, heads = system_events(dark, top, bottom, sp, bars, limit) or (None, [])
        entry = {"sp": sp, "bars": bars, "stems": heads, "events": events}
        if not events:  # no lines, or unclear strokes such as hairpins
            signs = sign_events(dark, found, read) if signs is None else signs
            if signs[k]:
                entry["events"] = signs[k]
                entry["stems"] = stems(dark, top, bottom, sp, bars)
                entry["signs"] = True
        result.append(entry)
    return result


def timeline(measure):
    """Measure length, onsets of notes and rests, and onsets with stemmed notes."""
    cursor = end = Fraction(0)
    onsets, stemmed, notes = set(), set(), {}
    start = Fraction(0)
    for event in measure:
        if event.tag not in ("note", "backup", "forward"):
            continue
        duration = Fraction(event.findtext("duration", "0"))
        if event.tag == "backup":
            cursor -= duration
            continue
        if event.tag == "note" and event.find("grace") is not None:
            continue
        if event.tag == "note" and event.find("chord") is not None:
            onset = start
        else:
            onset = start = cursor
            cursor += duration
        end = max(end, cursor)
        if event.tag == "note":
            onsets.add(onset)
            if event.find("rest") is None:
                notes.setdefault(onset, event)
                if event.findtext("type") in STEMMED:
                    stemmed.add(onset)
    return end, sorted(onsets), stemmed, notes


def estimates(system, index, measure, kind):
    """Image x of each onset with notes, interpolated between the stems, or None."""
    length, onsets, stemmed, notes = timeline(measure)
    anchors = system["stems"][index]
    if not length or anchors is None or len(stemmed) < 2:
        return None
    first, last = min(stemmed), max(stemmed)
    # Engraved space grows slower than duration.
    weight, total = {}, 0.0
    for t, nxt in pairwise([*onsets, length]):
        weight[t] = total
        total += float(nxt - t) ** 0.6
    scale = (anchors[1] - anchors[0]) / (weight[last] - weight[first])
    found = [(anchors[0] + (weight[t] - weight[first]) * scale, t) for t in notes]
    if kind == "stop":
        found.append((system["bars"][index + 1][0], length))
    return sorted(found)


def place(x, system, index, measure, kind):
    """Onset under image x in a measure, interpolated between its stems."""
    length, _, _, notes = timeline(measure)
    if len(notes) == 1:
        # One chord or note per measure: nothing else to choose from.
        return length if kind == "stop" else next(iter(notes))
    found = estimates(system, index, measure, kind)
    if found is None:
        return None
    best = min(range(len(found)), key=lambda i: abs(found[i][0] - x))
    gap = (
        min(
            abs(found[j][0] - found[best][0])
            for j in (best - 1, best + 1)
            if 0 <= j < len(found)
        )
        if len(found) > 1
        else float("inf")
    )
    error = abs(found[best][0] - x)
    if error > 2 * system["sp"] or error > 0.4 * gap:
        return None
    return found[best][1]


def place_sign(x, system, index, measure):
    """Onset of the first note above a Ped. sign whose left edge is at image x."""
    _, _, _, notes = timeline(measure)
    if len(notes) == 1:
        return next(iter(notes))
    sp = system["sp"]
    found = estimates(system, index, measure, "start") or []
    return next((t for at, t in found if x - 0.5 * sp <= at <= x + 3.5 * sp), None)


def spot(measure, t):
    """Element a direction at time t goes before: None for the end, False if absent."""
    cursor = Fraction(0)
    for event in measure:
        if event.tag not in ("note", "backup", "forward"):
            continue
        chord = event.find("chord") is not None
        if cursor == t and not chord:
            return event
        duration = Fraction(event.findtext("duration", "0"))
        if event.tag == "backup":
            cursor -= duration
        elif not chord and event.find("grace") is None:
            cursor += duration
    return None if cursor == t else False


def put(measure, t, node):
    where = spot(measure, t)
    if where is None or where is False:
        measure.append(node)
    else:
        where.addprevious(node)


def plan(row, system, active):
    """Pedal directions for one system and the pedal state after it, or None."""
    events = system["events"]
    if events is None or (active and (not events or events[0][0] != "in")):
        return None
    marks = []
    for kind, x in events:
        if kind in ("in", "out", "hidden"):
            if kind == "in" and not active:
                marks.append((row[0], Fraction(0), "start"))
                active = True
            elif kind != "in" and not active:
                return None
            continue
        if (kind == "start") == active:
            return None
        bars = system["bars"]
        index = next((i for i in range(len(row)) if x < bars[i + 1][0]), None)
        if index is None:
            return None
        t = place(x, system, index, row[index], kind)
        if t is None or spot(row[index], t) is False:
            return None
        # A continued line restarted at the first note needs no extra change.
        if not (kind == "change" and marks and marks[-1][:2] == (row[index], t)):
            marks.append((row[index], t, kind))
        active = kind != "stop"
    # A hidden end continues only if the next system opens with a line.
    if active and events[-1][0] not in ("out", "hidden"):
        return None
    return marks, active


def place_rough(x, system, index, measure):
    """Note onset nearest a Ped. by its share of the measure width, or None.

    For measures with too few stems to interpolate: time is taken as linear
    from the first stem, or just after the barline, to the closing barline.
    """
    length, _, _, notes = timeline(measure)
    if not length or not notes:
        return None
    bars, sp = system["bars"], system["sp"]
    anchors = system["stems"][index]
    start = anchors[0] if anchors else bars[index][1] + 2 * sp
    end = bars[index + 1][0]
    if end - start < sp:
        return None
    share = min(1.0, max(0.0, (x + 1.5 * sp - start) / (end - start)))
    return min(notes, key=lambda t: abs(float(t) - share * float(length)))


def plan_signs(row, system, active, simile=False):
    """Directions from Ped., * and simile marks, and the pedal and simile state after.

    The pedal may stay down across systems. Under simile, every measure without
    its own Ped. presses the pedal again on the downbeat, until a Ped. or *.
    """
    groups = [[] for _ in row]
    if system is not None and system.get("signs"):
        bars, sp = system["bars"], system["sp"]
        for kind, x in system["events"]:
            # The middle of Ped. picks the measure: its left edge may overhang the bar.
            probe = x + 1.5 * sp if kind == "start" else x
            index = next(
                (i for i in range(len(row)) if bars[i][1] <= probe < bars[i + 1][0]),
                None,
            )
            if index is not None:
                groups[index].append((kind, x))
    marks = []
    for index, (measure, group) in enumerate(zip(row, groups)):
        kinds = {kind for kind, _ in group}
        if "simile" in kinds:
            simile = True
        elif kinds & {"start", "stop"}:
            simile = False
        if simile and "start" not in kinds:
            marks.append((measure, Fraction(0), "change" if active else "start"))
            active = True
        for kind, x in group:
            if kind == "simile" or (kind == "stop" and not active):
                continue  # a star without a readable Ped. before it
            if kind == "start":
                t = place_sign(x, system, index, measure)
            else:
                t = place(x, system, index, measure, kind)
            if t is None or spot(measure, t) is False:
                if kind == "stop":
                    # Release by the end of the measure at least.
                    t = timeline(measure)[0]
                else:
                    t = place_rough(x, system, index, measure)
                    if t is None:
                        continue
            if kind == "start" and active:
                kind = "change"  # a new Ped. while held: release and press again
            marks.append((measure, t, kind))
            active = kind != "stop"
    return marks, active, simile


def add_pedal_lines(root, pages):
    """Add pedal marks system by system; a doubtful system closes an open pedal."""
    systems = page_systems(root)
    if systems is None or len(systems) != len(pages):
        return 0
    added = 0
    active = simile = signs = False
    previous = None
    for rows, page in zip(systems, pages):
        known = page is not None and len(page) == len(rows)
        for i, row in enumerate(rows):
            system = page[i] if known else None
            usable = system is not None and len(system["bars"]) - 1 == len(row)
            if simile or (usable and system.get("signs")):
                marks, active, simile = plan_signs(
                    row, system if usable else None, active, simile
                )
                result, signs = (marks, active), True
            else:
                result = plan(row, system, active) if usable else None
                if result is None and active:
                    # Release at the end of the previous system, then read this one afresh.
                    put(previous, timeline(previous)[0], mark("stop", signs))
                    active = False
                    result = plan(row, system, active) if usable else None
                if result is not None:
                    signs = False
            if result is not None:
                marks, active = result
                for measure, t, kind in marks:
                    put(measure, t, mark(kind, signs))
                    added += kind != "stop"
            previous = row[-1]
    if active:
        put(previous, timeline(previous)[0], mark("stop", signs))
    return added


def mark(kind, signs):
    """Printed Ped. and * signs, or a bracket line."""
    return direction(kind, sign=True, line=False) if signs else direction(kind)
