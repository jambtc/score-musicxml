"""Pedal lines and signs drawn on a synthetic scanned piano page, mapped onto known rhythm."""

from fractions import Fraction
from io import BytesIO

import pypdfium2 as pdf
from lxml import etree
from PIL import Image, ImageDraw

from pedals import add_pedal_lines, pedal_lines

SP = 10  # staff space in image pixels
TREBLE, BASS = 100, 200  # top line of each staff
BARS = [100, 600, 1100]
NOTES = [160, 270, 380, 490]  # head centres inside a measure, one per beat
LINE = BASS + 4 * SP + 3 * SP


def notehead(draw, x, y):
    draw.ellipse((x - 7, y - 5, x + 7, y + 5), fill=0)
    draw.rectangle((x + 6, y - 36, x + 7, y), fill=0)


def ped(draw, x):
    """Stand-in for a "Ped." sign: a wide outlined box, left edge at x."""
    draw.rectangle((x, LINE - 9, x + 31, LINE + 9), outline=0, width=2)


def star(draw, x):
    """Stand-in for a "*" release sign: a ring that looks the same turned."""
    draw.ellipse((x - 7, LINE - 7, x + 7, LINE + 7), fill=0)
    draw.ellipse((x - 3, LINE - 3, x + 3, LINE + 3), fill=255)


def page(gap=False, beam=False, end_hook=True, cover=False, signs=None):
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
    if beam:
        # A thick horizontal stroke below the staff is not a pedal line.
        draw.rectangle((190, LINE - 22, 340, LINE - 17), fill=0)
    if signs is not None:
        for kind, x in signs:
            (ped if kind == "start" else star)(draw, x)
        return pdf_page(im)
    marks = [NOTES[2], 500 + NOTES[0], 500 + NOTES[2]]
    xs = [NOTES[0] - 6, *[x for m in marks for x in (m - 5, m + 5)], 1090]
    for a, b in zip(xs[::2], xs[1::2]):
        if gap and a == 500 + NOTES[0] + 5:
            draw.line((a, LINE, a + 40, LINE), fill=0, width=2)
            a += 60
        draw.line((a, LINE, b, LINE), fill=0, width=2)
    for m in marks:
        draw.line((m - 5, LINE, m, LINE - 12), fill=0, width=2)
        draw.line((m, LINE - 12, m + 5, LINE), fill=0, width=2)
    draw.line((xs[0], LINE, xs[0], LINE - 12), fill=0, width=2)
    if end_hook:
        draw.line((1090, LINE, 1090, LINE - 12), fill=0, width=2)
    if cover:
        # A printed code with a white margin hides the end of the line.
        draw.rectangle((1030, LINE - 30, 1120, LINE + 40), fill=255)
        for i, x in enumerate(range(1045, 1115, 7)):
            for j, y in enumerate(range(LINE - 25, LINE + 35, 7)):
                if (i + j) % 2:
                    draw.rectangle((x, y, x + 6, y + 6), fill=0)
    return pdf_page(im)


def pdf_page(im):
    data = BytesIO()
    im.save(data, "PDF", resolution=150)
    return pdf.PdfDocument(data.getvalue())[0]


def score(measures=2, breaks=()):
    note = "<note><pitch><step>{}</step><octave>{}</octave></pitch><duration>1</duration><voice>{}</voice><type>quarter</type><staff>{}</staff></note>"
    xml = '<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Piano</part-name></score-part></part-list><part id="P1">'
    for i in range(measures):
        xml += f'<measure number="{i + 1}">'
        if i in breaks:
            xml += '<print new-page="yes"/>'
        if not i:
            xml += "<attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time><staves>2</staves></attributes>"
        xml += "".join(note.format("C", 5, 1, 1) for _ in range(4))
        xml += "<backup><duration>4</duration></backup>"
        xml += "".join(note.format("C", 3, 2, 2) for _ in range(4))
        xml += "</measure>"
    return etree.fromstring(xml + "</part></score-partwise>")


def marks(root):
    """(measure, beat, pedal type) for every pedal direction."""
    found = []
    for measure in root.iter("measure"):
        cursor = Fraction(0)
        for event in measure:
            if event.tag == "direction":
                kind = event.find("direction-type/pedal").get("type")
                found.append((int(measure.get("number")), cursor, kind))
            elif event.tag == "note" and event.find("chord") is None:
                cursor += Fraction(event.findtext("duration"))
            elif event.tag == "backup":
                cursor -= Fraction(event.findtext("duration"))
    return found


def main():
    lines = pedal_lines(page())
    assert [len(s["bars"]) - 1 for s in lines] == [2], lines
    assert [k for k, _ in lines[0]["events"]] == [
        "start",
        "change",
        "change",
        "change",
        "stop",
    ]
    root = score()
    assert add_pedal_lines(root, [lines]) == 4
    assert marks(root) == [
        (1, 0, "start"),
        (1, 2, "change"),
        (2, 0, "change"),
        (2, 2, "change"),
        (2, 4, "stop"),
    ], marks(root)
    # Pedal lines add no sign and only start and stop carry playback.
    assert not root.xpath("//pedal[@sign='yes']")
    assert root.xpath("//sound/@damper-pedal") == ["yes", "no"]
    # Nothing is added twice.
    assert add_pedal_lines(root, [lines]) == 0

    assert pedal_lines(page(beam=True))[0]["events"] == lines[0]["events"]
    # An unexplained gap makes the whole system doubtful.
    assert pedal_lines(page(gap=True))[0]["events"] is None
    root = score()
    assert add_pedal_lines(root, [pedal_lines(page(gap=True))]) == 0
    assert marks(root) == []

    # A line left open at the system end continues on the next page.
    open_end = pedal_lines(page(end_hook=False))
    assert open_end[0]["events"][-1][0] == "out"
    root = score(4, breaks=(2,))
    bars = open_end[0]["bars"]
    follow = [dict(open_end[0], events=[["in", bars[0][1]], ["stop", bars[-1][0] - 5]])]
    assert add_pedal_lines(root, [open_end, follow]) == 4
    assert marks(root)[-2:] == [(2, 2, "change"), (4, 4, "stop")], marks(root)
    # An unreadable next page closes the pedal at the end of the last good one.
    root = score(4, breaks=(2,))
    assert add_pedal_lines(root, [open_end, None]) == 4
    assert marks(root)[-1] == (2, 4, "stop"), marks(root)
    # A line hidden under a code continues if the next page opens with a line.
    hidden = pedal_lines(page(cover=True))
    assert hidden[0]["events"][-1][0] == "hidden", hidden
    root = score(4, breaks=(2,))
    assert add_pedal_lines(root, [hidden, follow]) == 4
    assert marks(root)[-2:] == [(2, 2, "change"), (4, 4, "stop")], marks(root)
    # Otherwise the pedal is released at the end of the covered system.
    root = score(4, breaks=(2,))
    assert add_pedal_lines(root, [hidden, lines]) == 8
    assert marks(root)[3:6] == [(2, 2, "change"), (2, 4, "stop"), (3, 0, "start")]

    # A measure with a single chord takes the mark without image anchors.
    root = score()
    bar = root.find("part/measure[2]")
    for note in bar.findall("note")[1:4] + bar.findall("note")[5:]:
        bar.remove(note)
    for note in bar.findall("note"):
        note.find("duration").text = "4"
        note.find("type").text = "whole"
    bar.find("backup/duration").text = "4"
    assert add_pedal_lines(root, [lines]) == 3
    assert marks(root)[2:] == [(2, 0, "change"), (2, 4, "stop")], marks(root)

    # Separate Ped. and * signs: Ped. under the note at its left edge, * at the release.
    printed = [
        ("start", NOTES[0] - 12),
        ("stop", NOTES[2]),
        ("start", 500 + NOTES[0] - 12),
        ("start", 500 + NOTES[2] - 12),
    ]
    found = pedal_lines(page(signs=printed))
    assert found[0].get("signs") and [k for k, _ in found[0]["events"]] == [
        "start",
        "stop",
        "start",
        "start",
    ], found
    root = score(4, breaks=(2,))
    # No * before the page end: the pedal stays down into the next page.
    # Stars alone are not trusted: no Ped. on the page confirms what they are.
    later = pedal_lines(page(signs=[("stop", NOTES[1]), ("stop", 500 + NOTES[1])]))
    assert later[0]["events"] == [], later
    later = pedal_lines(
        page(
            signs=[
                ("stop", NOTES[1]),
                ("start", 500 + NOTES[0] - 12),
                ("stop", 500 + NOTES[2]),
            ]
        )
    )
    assert add_pedal_lines(root, [found, later]) == 4
    assert marks(root) == [
        (1, 0, "start"),
        (1, 2, "stop"),
        (2, 0, "start"),
        (2, 2, "change"),
        (3, 1, "stop"),
        (4, 0, "start"),
        (4, 2, "stop"),
    ], marks(root)
    assert len(root.xpath("//pedal[@sign='yes'][@line='no']")) == 7
    # A * without a Ped. before it is left out.
    root = score()
    assert add_pedal_lines(root, [later]) == 1
    assert marks(root) == [(2, 0, "start"), (2, 2, "stop")], marks(root)

    # Ped. alone, without any *: trusted when the same sign recurs three times.
    peds = [
        ("start", NOTES[0] - 12),
        ("start", 500 + NOTES[0] - 12),
        ("start", 500 + NOTES[2] - 12),
    ]
    alone = pedal_lines(page(signs=peds), read=None)
    assert [k for k, _ in alone[0]["events"]] == ["start"] * 3, alone
    assert not pedal_lines(page(signs=peds[:2]), read=None)[0].get("signs")

    # "simile" under measure 2: every later measure presses again on its downbeat.
    def simile(band):
        return [("simile", band.shape[1] * 0.75, 2, band.shape[1] * 0.8, 12)]

    marked = pedal_lines(page(signs=peds), read=simile)
    assert [k for k, _ in marked[0]["events"]][-1] == "simile", marked
    bare = pedal_lines(page(signs=[]), read=None)
    assert bare[0]["events"] == [] and not bare[0].get("signs")
    root = score(4, breaks=(2,))
    assert add_pedal_lines(root, [marked, bare]) == 5
    assert marks(root) == [
        (1, 0, "start"),
        (2, 0, "change"),
        (2, 2, "change"),
        (3, 0, "change"),
        (4, 0, "change"),
        (4, 4, "stop"),
    ], marks(root)
    # Without simile the pedal is released where the marks end.
    root = score(4, breaks=(2,))
    assert add_pedal_lines(root, [alone, bare]) == 3
    assert marks(root)[-1] == (2, 4, "stop"), marks(root)
    print(
        "Pedal lines, notches, hooks, signs, simile, doubtful systems and page joins OK"
    )


if __name__ == "__main__":
    main()
