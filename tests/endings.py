"""Volta brackets homr reports are kept only where the page prints them."""

from io import BytesIO

import pypdfium2 as pdf
from lxml import etree
from PIL import Image, ImageDraw

from endings import fix_endings, volta_lines

SP = 10
TREBLE, BASS = 100, 200
BARS = [100, 600, 1100]


def page(bracket=False, repeat=True):
    im = Image.new("L", (1240, 360), 255)
    draw = ImageDraw.Draw(im)
    for top in (TREBLE, BASS):
        for i in range(5):
            draw.line((BARS[0], top + i * SP, BARS[-1], top + i * SP), fill=0)
    for x in BARS:
        draw.rectangle((x, TREBLE, x + 1, BASS + 4 * SP), fill=0)
    if repeat:
        # Forward repeat at the start of measure 2: heavy, light, two dots.
        draw.rectangle((600, TREBLE, 605, BASS + 4 * SP), fill=0)
        draw.rectangle((609, TREBLE, 610, BASS + 4 * SP), fill=0)
        for top in (TREBLE, BASS):
            for space in (1.5, 2.5):
                y = top + space * SP
                draw.ellipse((614, y - 2, 618, y + 2), fill=0)
    for offset in (0, 500):
        for x in (160, 270, 380, 490):
            for y in (TREBLE + 3 * SP, BASS + 2 * SP):
                draw.ellipse((x + offset - 7, y - 5, x + offset + 7, y + 5), fill=0)
                draw.rectangle((x + offset + 6, y - 36, x + offset + 7, y), fill=0)
    if bracket:
        draw.line((620, TREBLE - 30, 1095, TREBLE - 30), fill=0, width=2)
        draw.line((620, TREBLE - 30, 620, TREBLE - 18), fill=0, width=2)
    data = BytesIO()
    im.save(data, "PDF", resolution=150)
    return pdf.PdfDocument(data.getvalue())[0]


def score():
    bar = '<measure number="{}">{}<note><rest/><duration>4</duration><voice>1</voice><type>whole</type></note>{}</measure>'
    first = "<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>"
    start = '<barline location="left"><ending type="start" number="1"/></barline>'
    stop = '<barline location="right"><ending type="stop" number="1"/><repeat direction="backward"/></barline>'
    return etree.fromstring(
        '<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list><part id="P1">'
        + bar.format(1, first, "")
        + bar.format(2, start, stop)
        + "</part></score-partwise>"
    )


def main():
    plain = volta_lines(page())
    assert [len(s["bars"]) - 1 for s in plain] == [2], plain
    assert plain[0]["brackets"] == [False, False]
    assert plain[0]["repeats"] == [False, True, False], plain[0]["repeats"]

    # A forward repeat read as a first ending: restored as a repeat.
    root = score()
    assert fix_endings(root, [plain]) == 1
    assert not root.xpath("//ending")
    left = root.find("part/measure[2]/barline[@location='left']")
    assert left.findtext("bar-style") == "heavy-light"
    assert left.find("repeat").get("direction") == "forward"
    right = root.find("part/measure[2]/barline[@location='right']")
    assert [e.tag for e in right] == ["repeat"]

    # Without repeat dots the empty left barline disappears.
    root = score()
    assert fix_endings(root, [volta_lines(page(repeat=False))]) == 1
    assert root.find("part/measure[2]/barline[@location='left']") is None

    # A printed bracket keeps the ending untouched.
    root = score()
    shown = volta_lines(page(bracket=True))
    assert shown[0]["brackets"] == [False, True]
    assert fix_endings(root, [shown]) == 0
    assert len(root.xpath("//ending")) == 2

    # Unknown page layout keeps the ending too.
    root = score()
    assert fix_endings(root, [None]) == 0
    assert len(root.xpath("//ending")) == 2
    print("Volta brackets checked against the page, repeats restored")


if __name__ == "__main__":
    main()
