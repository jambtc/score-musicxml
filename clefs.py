"""Octave treble clefs at system starts, checked against the page image.

homr may miss the small 8 printed above or below a treble clef at the start of
a system. The notes of that system then come out an octave off, because MusicXML
pitches are sounding pitches.
"""

import cv2
import numpy as np
from lxml import etree as xml

from layout import render, systems, xml_systems


def pieces(image):
    """Bounding boxes of the ink components of a binary image."""
    _, _, stats, _ = cv2.connectedComponentsWithStats(
        image.astype(np.uint8), connectivity=8
    )
    return [(x, y, x + w, y + h) for x, y, w, h, _ in stats[1:].tolist()]


def has_adjacent_digit(box, boxes, sp):
    """A measure number has a neighbour on the same baseline, sometimes a narrow 1."""
    left, top, right, bottom = box
    for x0, y0, x1, y1 in boxes:
        gap = max(x0 - right, left - x1)
        if (
            0 <= gap <= 0.5 * sp
            and 0.15 * sp <= x1 - x0 <= 1.3 * sp
            and abs(y0 - top) <= 0.25 * sp
            and abs(y1 - bottom) <= 0.25 * sp
        ):
            return True
    return False


def clef_end(dark, staff, start, side):
    """Size of a 8 at one end of a treble clef: 1 found, 0 none, None no clef end."""
    top, bottom, sp = staff
    x0, x1 = int(start), int(start + 4 * sp)
    if side > 0:
        y0, y1 = max(0, int(top - 5 * sp)), int(top) - 1
    else:
        y0, y1 = int(bottom) + 2, min(dark.shape[0], int(bottom + 5 * sp))
    image = dark[y0:y1, x0:x1]
    if not image.size:
        return None
    boxes = pieces(image)
    # The curl above the top line, or the tail below the bottom line.
    edge = [
        b
        for b in boxes
        if (b[3] >= image.shape[0] - 1 if side > 0 else b[1] == 0) and b[0] < 2.5 * sp
    ]
    if not edge:
        return None
    clef = min(edge, key=lambda b: b[0])
    width, height = (clef[2] - clef[0]) / sp, (clef[3] - clef[1]) / sp
    if not 0.8 <= width <= 1.8 or height < 1.1:
        return None
    if height >= 2.1:
        return 1  # the 8 touches the clef
    if height > 1.8:
        return None
    middle = (clef[0] + clef[2]) / 2
    for box in boxes:
        if box is clef:
            continue
        w, h = (box[2] - box[0]) / sp, (box[3] - box[1]) / sp
        gap = (clef[1] - box[3]) if side > 0 else (box[1] - clef[3])
        if (
            0.4 <= w <= 1.3
            and 0.8 <= h <= 1.6
            and abs((box[0] + box[2]) / 2 - middle) <= 0.6 * sp
            and -0.2 * sp <= gap <= sp
        ):
            if side > 0 and has_adjacent_digit(box, boxes, sp):
                continue
            return 1
    return 0


def octave_clefs(page):
    """Per system, per staff: octave of the treble clef at its start, or None."""
    dark = render(page)
    found = systems(dark)
    if found is None:
        return None
    result = []
    for system in found:
        start = system["bars"][0][1]
        row = []
        for staff in system["staves"]:
            above, below = (clef_end(dark, staff, start, side) for side in (1, -1))
            if above is None or below is None or (above and below):
                row.append(None)
            else:
                row.append(above - below)
        result.append(row)
    return result


def staff_of(node):
    return int(node.findtext("staff") or 1)


def clef_octave(clef):
    """Octave of a treble clef, or None for any other clef."""
    if clef.findtext("sign") != "G" or clef.findtext("line", "2") != "2":
        return None
    return int(clef.findtext("clef-octave-change") or 0)


def opening(measure, staff):
    """Clef of a staff before the first note of a measure, or None."""
    for event in measure:
        if event.tag in ("note", "backup", "forward"):
            return None
        if event.tag == "attributes":
            for clef in event.findall("clef"):
                if int(clef.get("number", "1")) == staff:
                    return clef
    return None


def treble(octave, staff):
    node = xml.Element("attributes")
    clef = xml.SubElement(node, "clef", number=str(staff))
    xml.SubElement(clef, "sign").text = "G"
    xml.SubElement(clef, "line").text = "2"
    if octave:
        xml.SubElement(clef, "clef-octave-change").text = str(octave)
    return node


def set_clef(measure, staff, octave):
    """Treble clef with this octave at the start of a measure."""
    clef = opening(measure, staff)
    if clef is not None:
        change = clef.find("clef-octave-change")
        if octave and change is None:
            change = xml.SubElement(clef, "clef-octave-change")
        if octave:
            change.text = str(octave)
        elif change is not None:
            clef.remove(change)
        return
    first = next(
        (e for e in measure if e.tag not in ("print", "attributes", "barline")), None
    )
    node = treble(octave, staff)
    if first is None:
        measure.append(node)
    else:
        first.addprevious(node)


def fix_clef_octaves(root, pages):
    """Match system-start treble clefs to the 8 printed on the page.

    Returns the number of systems whose clef and notes moved by an octave.
    """
    parts = root.findall("part")
    if len(parts) != 1:
        return 0
    grouped = xml_systems(parts[0])
    if len(grouped) != len(pages):
        return 0
    staves = int(root.findtext(".//attributes/staves") or 1)
    # Clefs as homr read them, before any change: its pitches follow them.
    current, read = {}, {}
    for measure in parts[0].findall("measure"):
        for clef in measure.iter("clef"):
            # Changes inside a measure count from the next system on only.
            if opening(measure, int(clef.get("number", "1"))) is clef:
                current[int(clef.get("number", "1"))] = clef_octave(clef)
        read[measure] = dict(current)
        for clef in measure.iter("clef"):
            current[int(clef.get("number", "1"))] = clef_octave(clef)
    fixed = 0
    for rows, page in zip(grouped, pages):
        if page is None or len(page) != len(rows):
            continue
        for row, found in zip(rows, page):
            if len(found) != staves:
                continue
            for staff, octave in enumerate(found, 1):
                was = read[row[0]].get(staff)
                if octave is None or was is None or octave == was:
                    continue
                shift(row, staff, octave - was)
                set_clef(row[0], staff, octave)
                after = row[-1].getnext()
                if (
                    after is not None
                    and after.tag == "measure"
                    and opening(after, staff) is None
                    and not changed(row, staff)
                    and read[after].get(staff) is not None
                ):
                    # The next system keeps the clef homr read for it.
                    set_clef(after, staff, read[after][staff])
                fixed += 1
    return fixed


def changed(row, staff):
    """True if a system changes the clef of a staff after its start."""
    return any(
        int(clef.get("number", "1")) == staff and clef is not opening(row[0], staff)
        for measure in row
        for clef in measure.iter("clef")
    )


def shift(row, staff, octaves):
    """Move the pitched notes of a staff by octaves, up to the next clef change."""
    for measure in row:
        for event in measure:
            if event.tag == "attributes" and any(
                int(c.get("number", "1")) == staff and c is not opening(row[0], staff)
                for c in event.findall("clef")
            ):
                return
            if event.tag == "note" and staff_of(event) == staff:
                octave = event.find("pitch/octave")
                if octave is not None:
                    octave.text = str(int(octave.text) + octaves)
