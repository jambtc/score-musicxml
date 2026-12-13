"""Page layout read from the rendered image: staves, systems, barlines, noteheads.

Shared by the checks that compare homr's MusicXML with the printed page.
"""

from itertools import pairwise

import numpy as np
from PIL import Image


def render(page):
    """Dark pixels of the page, deskewed so staff lines run horizontally."""
    w, h = page.get_size()
    image = page.render(scale=min(2.5, 2000 / max(w, h))).to_pil().convert("L")
    # A low-resolution scan enlarged to this size blurs its staff lines lighter
    # than 170: a second, lighter level applies only when the first finds no staff.
    for level in (170, 205):
        angle = skew(image, level)
        turned = (
            image.rotate(angle, resample=Image.BILINEAR, fillcolor=255)
            if angle
            else image
        )
        dark = np.asarray(turned) < level
        if staves(dark):
            break
    return dark


def skew(image, level=170):
    """Rotation in degrees that makes row ink most peaked, within ±1.5°."""
    small = image.resize((image.width // 2, image.height // 2)).point(
        lambda v: 255 if v < level else 0
    )

    def sharpness(angle):
        rows = np.asarray(small.rotate(angle, fillcolor=0), float).sum(1)
        return float(np.square(rows).sum())

    best = max(np.arange(-1.5, 1.51, 0.1), key=sharpness)
    best = max(np.arange(best - 0.1, best + 0.101, 0.02), key=sharpness)
    # Below a quarter degree lines stay within two pixel rows: leave them sharp.
    return 0 if abs(best) < 0.25 else float(best)


def runs(mask):
    """Start and end (exclusive) of each dark run in a 1-D mask."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    return edges.reshape(-1, 2)


def staves(dark):
    """Five-line staves as (top row, bottom row, line spacing)."""
    # A line split over two pixel rows by residual slant still counts once.
    paired = dark.copy()
    paired[:-1] |= dark[1:]
    ink = paired.sum(1)
    rows = np.flatnonzero(ink > dark.shape[1] * 0.45)
    lines = []
    for group in np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1):
        if group.size:
            # A beam lying on a staff line thickens the group: keep its core.
            core = group[ink[group] >= 0.85 * ink[group].max()]
            lines.append((int(core[0]), int(core[-1])))
    mids = [(a + b) / 2 for a, b in lines]
    found = []
    i = 0
    while i + 4 < len(lines):
        staff = None
        # Spurious rows (beams, text) may sit between two staff lines.
        for second in range(i + 1, min(i + 4, len(lines))):
            step = mids[second] - mids[i]
            if step < 4:
                continue
            chosen = [i, second]
            while len(chosen) < 5:
                last = chosen[-1]
                near = [
                    j
                    for j in range(last + 1, min(last + 4, len(lines)))
                    if abs(mids[j] - mids[last] - step) <= max(1.6, 0.2 * step)
                ]
                if not near:
                    break
                chosen.append(near[0])
            if len(chosen) < 5:
                continue
            span = mids[chosen[4]] - mids[i]
            if all(
                abs(mids[j] - mids[i] - span * k / 4) <= max(1.6, span * 0.04)
                for k, j in enumerate(chosen)
            ) and all(lines[j][1] - lines[j][0] < span / 10 for j in chosen):
                staff = chosen
                break
        if staff:
            found.append(
                (
                    lines[staff[0]][0],
                    lines[staff[4]][1],
                    (mids[staff[4]] - mids[staff[0]]) / 4,
                )
            )
            i = staff[4] + 1
        else:
            i += 1
    return found


def verticals(dark, top, bottom, sp):
    """Vertical strokes joining rows top..bottom, merged when closer than sp."""
    span = dark[top : bottom + 1]
    # Tolerate one pixel of residual slant or a broken scan line.
    joined = span[:, :-2] | span[:, 1:-1] | span[:, 2:]
    full = np.concatenate(([0], joined.mean(0), [0])) >= 0.9
    found = []
    for a, b in runs(full):
        a, b = int(a) - 1, int(b) - 1
        if found and a - found[-1][1] < sp:
            found[-1][1] = b
        else:
            found.append([a, b])
    return found


def staff_start(dark, top, sp):
    """First column of the staff lines, ignoring a brace or bracket before them."""
    rows = [round(top + j * sp) for j in range(5)]
    count = sum(dark[max(0, y - 1) : y + 2].any(0).astype(int) for y in rows)
    lined = runs(count >= 4)
    if not len(lined):
        return None
    a, _ = max(lined, key=lambda r: r[1] - r[0])
    return int(a)


def longest(column):
    found = runs(column)
    if not len(found):
        return 0, 0
    a, b = max(found, key=lambda r: r[1] - r[0])
    return int(a), int(b)


def head(dark, x, y, sp):
    """Centre x of a filled notehead touching the stem end at row y, or None."""
    h, w = max(1, round(0.3 * sp)), round(sp)
    rows = dark[max(0, y - h) : y + h + 1]
    for side, part in (
        (-1, rows[:, max(0, x - w) : x - 1]),
        (1, rows[:, x + 2 : x + w + 1]),
    ):
        if part.size and part.mean() >= 0.8:
            return x + side * (0.6 * sp + 1)
    return None


def stems(dark, top, bottom, sp, bars):
    """First and last notehead x of each measure, from filled stemmed notes."""
    y0 = max(0, int(top - 4 * sp))
    y1 = min(dark.shape[0], int(bottom + 4 * sp))
    result = []
    for (_, a), (b, _) in pairwise(bars):
        found = []
        for x in range(a + 1 + round(0.5 * sp), b - round(0.8 * sp)):
            start, end = longest(dark[y0:y1, x])
            # Clefs, flats and meter digits are shorter or lack a filled head.
            if 3.2 * sp <= end - start < max(0.85 * (bottom - top), 8 * sp):
                centre = head(dark, x, y0 + start, sp)
                if centre is None:
                    centre = head(dark, x, y0 + end - 1, sp)
                if centre is not None:
                    found.append(centre)
        result.append([min(found), max(found)] if found else None)
    return result


def systems(dark):
    """Systems as dicts: staves, top, bottom, sp and measure barlines.

    Staves joined by a vertical stroke form one system. The first barline is
    the system start; a repeat sign after clef and key replaces it.
    """
    found = staves(dark)
    groups = []
    for staff in found:
        if groups and verticals(dark, groups[-1][0][0], staff[1], staff[2]):
            groups[-1].append(staff)
        else:
            groups.append([staff])
    result = []
    for group in groups:
        top, bottom = group[0][0], group[-1][1]
        sp = sum(s[2] for s in group) / len(group)
        bars = verticals(dark, top, bottom, sp)
        start = staff_start(dark, top, sp)
        if start is None:
            return None
        if not bars or bars[0][0] > start + 3 * sp:
            # Unprinted system line: the staff lines start the system.
            bars.insert(0, [start, start])
        if (
            len(bars) > 2
            and (
                bars[1][1] - bars[1][0] + 1 >= 0.35 * sp
                or bars[1][0] - bars[0][1] < 12 * sp
            )
            # The clef right after the system start may look like a stemmed head.
            and stems(
                dark, top, bottom, sp, [[0, bars[0][1] + round(3.5 * sp)], bars[1]]
            )
            == [None]
        ):
            # Clef, key and meter before a repeat or double bar: no measure there.
            del bars[0]
        if len(bars) < 2:
            return None
        result.append(
            {"staves": group, "top": top, "bottom": bottom, "sp": sp, "bars": bars}
        )
    return result


def xml_systems(part):
    """Measures of a part grouped by page and system, as homr marked them."""
    pages = []
    for bar in part.findall("measure"):
        if not pages or bar.find("print[@new-page='yes']") is not None:
            pages.append([])
        if not pages[-1] or bar.find("print[@new-system='yes']") is not None:
            pages[-1].append([])
        pages[-1][-1].append(bar)
    return pages
