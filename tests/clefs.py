"""Octave 8 on treble clefs at system starts, read from a synthetic page."""

from io import BytesIO

import cv2
import numpy as np
import pypdfium2 as pdf
from lxml import etree
from PIL import Image, ImageDraw

from clefs import fix_clef_octaves, octave_clefs

SP = 10
TREBLE, BASS = 100, 200
BARS = [100, 600, 1100]


def page(eight=None, clef=True, number=None):
    """Piano system; the treble clef is a loop over the staff, the 8 two rings."""
    im = Image.new("L", (1240, 420), 255)
    draw = ImageDraw.Draw(im)
    for top in (TREBLE, BASS):
        for i in range(5):
            draw.line((BARS[0], top + i * SP, BARS[-1], top + i * SP), fill=0)
    for x in BARS:
        draw.rectangle((x, TREBLE, x + 1, BASS + 4 * SP), fill=0)
    for x in (160, 270, 380, 490, 660, 770, 880, 990):
        draw.ellipse((x - 7, TREBLE + 25, x + 7, TREBLE + 35), fill=0)
        draw.rectangle((x + 6, TREBLE - 6, x + 7, TREBLE + 30), fill=0)
    if clef:
        draw.rectangle(
            (112, TREBLE - 15, 124, TREBLE + 4 * SP + 16), outline=0, width=2
        )
    if eight == "above":
        draw.ellipse((114, TREBLE - 29, 121, TREBLE - 23), outline=0, width=2)
        draw.ellipse((113, TREBLE - 24, 122, TREBLE - 17), outline=0, width=2)
    if eight == "below":
        draw.ellipse((114, BASS - 44, 121, BASS - 38), outline=0, width=2)
        draw.ellipse((113, BASS - 39, 122, BASS - 32), outline=0, width=2)
    if number:
        pixels = np.array(im)
        cv2.putText(
            pixels, number, (113, TREBLE - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, 0, 1
        )
        im = Image.fromarray(pixels)
    data = BytesIO()
    im.save(data, "PDF", resolution=150)
    return pdf.PdfDocument(data.getvalue())[0]


def score(clefs):
    """One measure per system; clefs maps a measure index to homr's treble octave."""
    note = "<note><pitch><step>C</step><octave>{}</octave></pitch><duration>4</duration><voice>{}</voice><type>whole</type><staff>{}</staff></note>"
    xml = '<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list><part id="P1">'
    for i in range(4):
        xml += f'<measure number="{i + 1}">'
        if i:
            xml += '<print new-system="yes"/>'
        xml += "<attributes>"
        if not i:
            xml += "<divisions>1</divisions><staves>2</staves>"
        if i in clefs:
            change = (
                f"<clef-octave-change>{clefs[i]}</clef-octave-change>"
                if clefs[i]
                else ""
            )
            xml += f'<clef number="1"><sign>G</sign><line>2</line>{change}</clef>'
        if not i:
            xml += '<clef number="2"><sign>F</sign><line>4</line></clef>'
        xml += "</attributes>"
        xml += note.format(5, 1, 1) + "<backup><duration>4</duration></backup>"
        xml += note.format(3, 2, 2) + "</measure>"
    return etree.fromstring(xml + "</part></score-partwise>")


def state(root):
    """Per measure: treble clef octave written there, and the upper note octave."""
    found = []
    for measure in root.iter("measure"):
        clef = measure.find("attributes/clef[@number='1']")
        octave = None if clef is None else int(clef.findtext("clef-octave-change") or 0)
        upper = next(n for n in measure.iter("note") if n.findtext("staff") == "1")
        found.append((octave, int(upper.findtext("pitch/octave"))))
    return found


def main():
    assert octave_clefs(page()) == [[0, None]], octave_clefs(page())
    assert octave_clefs(page("above")) == [[1, None]], octave_clefs(page("above"))
    assert octave_clefs(page("below")) == [[-1, None]], octave_clefs(page("below"))
    # A two-digit bar number can put its first digit directly over the curl.
    for number in ("25", "40", "71"):
        assert octave_clefs(page(number=number)) == [[0, None]], number
    # No treble clef at the start: nothing is claimed.
    assert octave_clefs(page(clef=False)) == [[None, None]]

    # The 8 printed on system 2 was missed: its clef and notes go up an octave,
    # and system 3 gets back the plain clef homr read for it.
    root = score({0: 0})
    pages = [[[0, None], [1, None], [0, None], [0, None]]]
    assert fix_clef_octaves(root, pages) == 1
    assert state(root) == [(0, 5), (1, 6), (0, 5), (None, 5)], state(root)
    # Lower staff untouched.
    assert [n.findtext("pitch/octave") for n in root.iter("note")][1::2] == ["3"] * 4

    # homr kept the 8 from system 1 on system 2, where the page shows none.
    root = score({0: 1})
    pages = [[[1, None], [0, None], [1, None], [1, None]]]
    assert fix_clef_octaves(root, pages) == 1
    assert state(root) == [(1, 5), (0, 4), (1, 5), (None, 5)], state(root)

    # Matching clefs, unreadable clefs and mismatched layouts change nothing.
    root = score({0: 0, 1: 1})
    assert (
        fix_clef_octaves(root, [[[0, None], [1, None], [None, None], [1, None]]]) == 0
    )
    assert fix_clef_octaves(root, [[[0, None], [0, None]]]) == 0
    assert fix_clef_octaves(root, [None]) == 0
    assert state(root) == [(0, 5), (1, 5), (None, 5), (None, 5)]
    print("Octave treble clefs at system starts OK")


if __name__ == "__main__":
    main()
