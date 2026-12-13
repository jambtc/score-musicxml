"""Generate independent printable references from a 30-note Ode to Joy excerpt."""

import subprocess
from pathlib import Path

import pypdfium2 as pdf
import verovio
from PIL import ImageFilter

out = Path("samples")
out.mkdir(exist_ok=True)
bars = ["EEFG", "GGFE", "DDEF", "EDD", "EEFG", "GGFE", "DEDC", "DCC"]


def note(step, duration, staff=1):
    kind = {1: "quarter", 2: "half", 4: "whole"}[duration]
    return f"<note><pitch><step>{step}</step><octave>{5 - staff}</octave></pitch><duration>{duration}</duration><voice>{staff}</voice><type>{kind}</type><staff>{staff}</staff></note>"


for name, staves in [("ode", 1), ("piano", 2), ("chords", 2)]:
    xml = '<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Music</part-name></score-part></part-list><part id="P1">'
    for i, bar in enumerate(bars):
        xml += f'<measure number="{i + 1}">'
        if i == 4:
            xml += '<print new-system="yes"/>'
        if i == 0:
            xml += f'<attributes><divisions>1</divisions><key><fifths>0</fifths></key><time><beats>4</beats><beat-type>4</beat-type></time><staves>{staves}</staves><clef number="1"><sign>G</sign><line>2</line></clef>'
            if staves == 2:
                xml += '<clef number="2"><sign>F</sign><line>4</line></clef>'
            xml += "</attributes>"
        xml += "".join(
            note(s, 2 if j == 2 and len(bar) == 3 else 1) for j, s in enumerate(bar)
        )
        if staves == 2:
            xml += "<backup><duration>4</duration></backup>" + note("C", 4, 2)
            if name == "chords":
                for pitch in ("E", "G"):
                    xml += note(pitch, 4, 2).replace("<note>", "<note><chord/>")
        xml += "</measure>"
    xml += "</part></score-partwise>"
    (out / f"{name}.musicxml").write_text(xml)
    tk = verovio.toolkit()
    tk.setOptions(
        {
            "breaks": "encoded",
            "pageWidth": 1700,
            "adjustPageHeight": True,
            "scale": 60,
            "footer": "none",
            "header": "none",
        }
    )
    assert tk.loadData(xml)
    svg = out / f"{name}.svg"
    svg.write_text(tk.renderToSVG(1))
    subprocess.run(
        ["inkscape", svg, "--export-filename=" + str(svg.with_suffix(".pdf"))],
        check=True,
    )
doc = pdf.PdfDocument(out / "ode.pdf")
multi = pdf.PdfDocument.new()
for _ in range(2):
    multi.import_pages(doc)
multi.save(out / "multi.pdf")
im = (
    doc[0]
    .render(scale=1.15)
    .to_pil()
    .convert("L")
    .rotate(1, fillcolor=255)
    .filter(ImageFilter.GaussianBlur(0.65))
)
im.save(out / "scan.pdf", resolution=83, quality=45)
im.resize((450, 132)).filter(ImageFilter.GaussianBlur(0.8)).save(
    out / "poor.pdf", resolution=42, quality=20
)
im = im.point(lambda _: 255)
im.save(out / "blank.pdf")
