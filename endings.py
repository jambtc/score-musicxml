"""Drop volta brackets that homr reports but the page does not print.

homr can read a forward repeat as the start of a first ending. A real volta
has a thin horizontal bracket above the top staff of every measure it spans.
"""

from lxml import etree as xml

from layout import render, runs, systems, xml_systems


def bracket(dark, system, index):
    """A thin line spans most of the measure above the top staff."""
    sp, top = system["sp"], system["top"]
    xa, xb = system["bars"][index][1] + 1, system["bars"][index + 1][0]
    if xb - xa < 2 * sp:
        return False
    rows = []
    for y in range(max(0, int(top - 7 * sp)), max(0, int(top - 0.8 * sp))):
        covered = sum(b - a for a, b in runs(dark[y, xa:xb]) if b - a >= 2 * sp)
        if covered >= 0.6 * (xb - xa):
            rows.append(y)
    groups = []
    for y in rows:
        if groups and y - groups[-1][1] <= 1:
            groups[-1][1] = y
        else:
            groups.append([y, y])
    return any(b - a + 1 <= max(3, 0.4 * sp) for a, b in groups)


def local_lines(dark, top, sp, x0, x1):
    """Centres of the five staff lines across columns x0..x1, or None."""
    y0 = max(0, int(top - sp))
    fill = dark[y0 : int(top + 5 * sp), x0:x1].mean(1)
    centres = [y0 + (a + b - 1) / 2 for a, b in runs(fill >= 0.6)]
    return centres if len(centres) == 5 else None


def dots(dark, system, index):
    """Repeat dots in the second and third spaces of every staff, after a barline."""
    sp, (a, b) = system["sp"], system["bars"][index]
    # A forward repeat is a heavy and a light line: thicker than one barline.
    if b - a + 1 < 0.35 * sp:
        return False
    x, x1 = b + 1, b + 1 + round(1.6 * sp)
    h = max(1, round(0.25 * sp))
    for top, _, _ in system["staves"]:
        # Measured here: scans may bend staff lines near the binding.
        lines = local_lines(dark, top, sp, x, x1)
        if lines is None:
            return False
        for upper, lower in ((lines[1], lines[2]), (lines[2], lines[3])):
            y = round((upper + lower) / 2)
            if dark[y - h : y + h + 1, x:x1].sum() < max(4, 0.04 * sp * sp):
                return False
    return True


def volta_lines(page):
    """Barlines, bracket presence per measure and repeat dots per barline."""
    dark = render(page)
    found = systems(dark)
    if found is None:
        return None
    return [
        {
            "bars": s["bars"],
            "brackets": [bracket(dark, s, i) for i in range(len(s["bars"]) - 1)],
            "repeats": [dots(dark, s, i) for i in range(len(s["bars"]))],
        }
        for s in found
    ]


def positions(part, pages):
    """Measure index to (system, index in system) where page and XML agree."""
    found = {}
    grouped = xml_systems(part)
    if len(grouped) != len(pages):
        return found
    k = 0
    for rows, page in zip(grouped, pages):
        usable = page is not None and len(page) == len(rows)
        for i, row in enumerate(rows):
            system = page[i] if usable else None
            if system is not None and len(system["bars"]) - 1 == len(row):
                for j in range(len(row)):
                    found[k + j] = (system, j)
            k += len(row)
    return found


def drop(barline, ending, repeat):
    barline.remove(ending)
    if repeat and barline.find("repeat") is None:
        if barline.find("bar-style") is None:
            barline.insert(0, xml.Element("bar-style"))
            barline[0].text = "heavy-light"
        xml.SubElement(barline, "repeat", direction="forward")
    if not len(barline):
        barline.getparent().remove(barline)


def fix_endings(root, pages):
    """Remove endings whose measures show no bracket on the page."""
    parts = root.findall("part")
    if not parts:
        return 0
    where = positions(parts[0], pages)
    measures = [part.findall("measure") for part in parts]
    removed = 0
    for k, measure in enumerate(measures[0]):
        for start in measure.xpath("barline/ending[@type='start']"):
            number = start.get("number")
            end = next(
                (
                    j
                    for j in range(k, len(measures[0]))
                    if measures[0][j].xpath(
                        "barline/ending[@type!='start'][@number=$n]", n=number
                    )
                ),
                k,
            )
            span = range(k, end + 1)
            if not all(j in where for j in span) or any(
                where[j][0]["brackets"][where[j][1]] for j in span
            ):
                continue
            system, index = where[k]
            repeat = system["repeats"][index]
            for bars in measures:
                if len(bars) <= end:
                    continue
                for ending in bars[k].xpath(
                    "barline[@location='left']/ending[@type='start'][@number=$n]",
                    n=number,
                ):
                    drop(ending.getparent(), ending, repeat)
                for ending in bars[end].xpath(
                    "barline/ending[@type!='start'][@number=$n]", n=number
                ):
                    drop(ending.getparent(), ending, False)
            removed += 1
    return removed
