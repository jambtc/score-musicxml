"""15ma lines drawn on a synthetic piano page, applied to known notes."""

from PIL import Image, ImageDraw

from ottava import add_fifteens, fifteen_lines
from tests.pedals import BARS, BASS, NOTES, SP, TREBLE, notehead, pdf_page, score


def page(end):
    """Two measures; a dotted line over the treble from measure 2 to x = end."""
    im = Image.new("L", (1240, 420), 255)
    draw = ImageDraw.Draw(im)
    for top in (TREBLE, BASS):
        for i in range(5):
            draw.line((BARS[0], top + i * SP, BARS[-1], top + i * SP), fill=0)
    for x in BARS:
        draw.rectangle((x, TREBLE, x + 1, BASS + 4 * SP), fill=0)
    for offset in (0, 500):
        for x in NOTES:
            notehead(draw, x + offset, TREBLE + 3 * SP)
            notehead(draw, x + offset, BASS + 2 * SP)
    y = TREBLE - 5 * SP
    for x in range(500 + NOTES[0] - 5, end, 8):
        draw.rectangle((x, y, x + 3, y + 1), fill=0)
    return pdf_page(im)


def label(crop):
    """Stand-in for the OCR: every line here is labelled 15."""
    return [("15", 0, 0, 1, 1)]


def octaves(root, staff="1"):
    return [
        int(n.findtext("pitch/octave"))
        for n in root.iter("note")
        if n.findtext("staff") == staff
    ]


def shifts(root):
    return [
        (int(m.get("number")), s.get("type"), s.get("size"))
        for m in root.iter("measure")
        for s in m.iter("octave-shift")
    ]


def main():
    # A line over beats 1-3 of measure 2: those notes sound two octaves up.
    closed = fifteen_lines(page(500 + NOTES[2] + 10), label)
    assert [len(s["lines"]) for s in closed] == [1], closed
    root = score()
    assert add_fifteens(root, [closed]) == 1
    assert octaves(root) == [5] * 4 + [7, 7, 7, 5], octaves(root)
    assert octaves(root, "2") == [3] * 8
    assert shifts(root) == [(2, "down", "15"), (2, "stop", "15")], shifts(root)

    # Up to the system end with nothing after: the whole measure, closed there.
    open_end = fifteen_lines(page(BARS[-1] - 5), label)
    root = score()
    assert add_fifteens(root, [open_end]) == 1
    assert octaves(root) == [5] * 4 + [7] * 4, octaves(root)
    assert shifts(root) == [(2, "down", "15"), (2, "stop", "15")], shifts(root)

    # Another label, an ottava homr read already, or no line: nothing changes.
    assert (
        fifteen_lines(page(500 + NOTES[2] + 10), lambda crop: [("8va", 0, 0, 1, 1)])[0][
            "lines"
        ]
        == []
    )
    root = score()
    bar = root.find("part/measure[2]")
    bar.insert(0, root.makeelement("direction"))
    bar[0].append(root.makeelement("direction-type"))
    bar[0][0].append(root.makeelement("octave-shift", type="down", size="8"))
    bar[0].append(root.makeelement("staff"))
    bar[0][1].text = "1"
    assert add_fifteens(root, [closed]) == 0
    assert octaves(root) == [5] * 8
    print("15ma lines, open ends and existing ottavas OK")


if __name__ == "__main__":
    main()
