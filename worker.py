"""One private working directory per subprocess. Never return engine diagnostics."""

import json
import resource
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import pypdfium2 as pdf
from lxml import etree as xml

from clefs import fix_clef_octaves, octave_clefs
from endings import fix_endings, volta_lines
from ottava import add_fifteens, fifteen_lines
from pedals import add_pedal_lines, add_pedals, pedal_lines, pedal_rows

ROOT = Path(__file__).parent
MIME = "application/vnd.recordare.musicxml"
MANIFEST = b"""<?xml version="1.0" encoding="UTF-8"?>
<container><rootfiles><rootfile full-path="score.musicxml"
media-type="application/vnd.recordare.musicxml+xml"/></rootfiles></container>"""


def staff_centers(im):
    """Locate regular groups of five long lines in the untrimmed PDF preview."""
    gray = np.asarray(im.convert("L"))
    ink = np.count_nonzero(gray < 215, axis=1)
    rows = np.flatnonzero(ink > im.width * 0.55)
    lines = [
        float(g.mean())
        for g in np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1)
        if g.size
    ]
    result = []
    i = 0
    while i + 4 < len(lines):
        span = lines[i + 4] - lines[i]
        if span >= 9 and all(
            abs(lines[i + j] - lines[i] - span * j / 4) <= max(1.6, span * 0.04)
            for j in (1, 2, 3)
        ):
            result.append(round((lines[i] + span / 2) / im.height, 5))
            i += 5
        else:
            i += 1
    return result


def inspect_pdf(limit):
    with pdf.PdfDocument("score.pdf") as doc:
        if not len(doc):
            raise ValueError
        if len(doc) > limit:
            return {"error": "Too many pages"}
        kinds = []
        centers = []
        pedals = []
        lines = []
        voltas = []
        clefs = []
        fifteens = []
        for i, page in enumerate(doc):
            w, h = page.get_size()
            # Every renderer scales large pages down, so only the PDF limits apply.
            if not (10 <= min(w, h) and max(w, h) <= 14400):
                return {"error": "Unsupported page size"}
            types = {obj.type for obj in page.get_objects()}
            vector = bool(
                types & {pdf.raw.FPDF_PAGEOBJ_TEXT, pdf.raw.FPDF_PAGEOBJ_PATH}
            )
            image = pdf.raw.FPDF_PAGEOBJ_IMAGE in types
            kinds.append(
                ("Mixed" if vector else "Scan")
                if image
                else ("Vector" if vector else "Unknown")
            )
            im = page.render(scale=min(2, 1500 / max(w, h))).to_pil().convert("RGB")
            centers.append(staff_centers(im))
            try:
                pedals.append(pedal_rows(page) if vector else [])
            except (pdf.PdfiumError, ValueError, RuntimeError):
                pedals.append([])
            try:
                lines.append(None if pedals[-1] else pedal_lines(page))
            except (pdf.PdfiumError, ValueError, RuntimeError, MemoryError):
                lines.append(None)
            try:
                voltas.append(volta_lines(page))
            except (pdf.PdfiumError, ValueError, RuntimeError, MemoryError):
                voltas.append(None)
            try:
                clefs.append(octave_clefs(page))
            except (pdf.PdfiumError, ValueError, RuntimeError, MemoryError):
                clefs.append(None)
            try:
                fifteens.append(fifteen_lines(page))
            except (pdf.PdfiumError, ValueError, RuntimeError, MemoryError):
                fifteens.append(None)
            im.save(f"{i}.jpg", quality=90)
            page.close()
        return {
            "pages": len(doc),
            "types": kinds,
            "staffCenters": centers,
            "pedalRows": pedals,
            "pedalLines": lines,
            "voltaLines": voltas,
            "clefOctaves": clefs,
            "fifteenLines": fifteens,
        }


def merge_octave_restarts(root):
    """Join homr's repeated ottava labels at system and page breaks only."""
    merged = 0
    for part in root.findall("part"):
        active = {}
        for measure in part.findall("measure"):
            at_break = any(
                layout.get("new-system") == "yes" or layout.get("new-page") == "yes"
                for layout in measure.findall("print")
            )
            stopped = {}
            for event in list(measure):
                if event.tag in ("note", "backup", "forward"):
                    at_break = False
                if event.tag != "direction":
                    continue
                shifts = event.findall("direction-type/octave-shift")
                for shift in shifts:
                    key = (event.findtext("staff", "1"), shift.get("number", "1"))
                    # Never drop a direction containing offsets, sound or other marks.
                    simple = (
                        len(shifts) == 1
                        and len(event.find("direction-type")) == 1
                        and len(event) == 1 + int(event.find("staff") is not None)
                        and set(event.attrib) <= {"placement"}
                        and set(shift.attrib) <= {"type", "size", "number"}
                    )
                    kind = shift.get("type")
                    size = shift.get("size", "8")
                    if kind == "stop":
                        previous = active.pop(key, None)
                        if at_break and simple and previous and previous[1] == size:
                            stopped[key] = (previous, event)
                        else:
                            stopped.pop(key, None)
                    elif kind in ("up", "down"):
                        mark = (kind, size, event.get("placement"))
                        previous, stop = stopped.pop(key, (active.get(key), None))
                        if at_break and simple and previous == mark:
                            if stop is not None:
                                measure.remove(stop)
                            measure.remove(event)
                            merged += 1
                        active[key] = mark if simple else None
    return merged


def meter(time):
    """Measure length in quarter notes for a time signature, or None."""
    try:
        return (
            sum(
                Fraction(4 * sum(map(int, b.text.split("+"))), int(t.text))
                for b, t in zip(time.findall("beats"), time.findall("beat-type"))
            )
            or None
        )
    except (ValueError, ZeroDivisionError, AttributeError):
        return None


def extents(part):
    """Filled length of each measure in quarter notes."""
    divisions = Fraction(1)
    result = []
    for measure in part.findall("measure"):
        cursor = extent = Fraction(0)
        for event in measure:
            if event.tag == "attributes":
                divisions = Fraction(event.findtext("divisions", str(divisions)))
            elif event.tag in ("note", "forward", "backup"):
                if event.find("grace") is not None or event.find("chord") is not None:
                    continue
                duration = Fraction(event.findtext("duration", "0")) / divisions
                cursor += -duration if event.tag == "backup" else duration
                extent = max(extent, cursor)
        result.append(extent)
    return result


def drop_unfit_meters(root):
    """Remove a meter change that no measure fits while the previous meter does.

    homr reads one meter per system; where staves print different meters, as
    12/8 over C, it may switch meter while the notes keep the previous one.
    """
    removed = 0
    for part in root.findall("part"):
        measures = part.findall("measure")
        lengths = extents(part)
        changes = [
            (k, time)
            for k, m in enumerate(measures)
            for time in m.findall("attributes/time")
        ]
        if any(time.get("number") for _, time in changes):
            continue
        current = None
        for i, (k, time) in enumerate(changes):
            new = meter(time)
            end = changes[i + 1][0] if i + 1 < len(changes) else len(measures)
            span = lengths[k:end]
            if (
                current
                and new
                and new != current
                and new not in span
                and span.count(current) >= max(1, 0.75 * len(span))
            ):
                attributes = time.getparent()
                attributes.remove(time)
                if not len(attributes):
                    attributes.getparent().remove(attributes)
                removed += 1
            else:
                current = new
    return removed


def inspect_music(root):
    warnings = []
    counts = []
    total = 0
    for part in root.findall("part"):
        divisions = capacity = None
        staves = 1
        active_octaves = set()
        measures = part.findall("measure")
        counts.append(len(measures))
        for index, m in enumerate(measures, 1):

            def warn(message, part=part, index=index):
                warnings.append([part.get("id"), index, message])

            # A merged page may restart an octave line without closing the previous one.
            for direction in m.findall("direction"):
                for shift in direction.findall("direction-type/octave-shift"):
                    key = (direction.findtext("staff", "1"), shift.get("number", "1"))
                    if shift.get("type") == "stop":
                        active_octaves.discard(key)
                    elif shift.get("type") in ("up", "down"):
                        if key in active_octaves:
                            warn("Overlapping octave shifts")
                        active_octaves.add(key)
            if any("direction" not in a.attrib for a in m.iter("arpeggiate")):
                warn("Check arpeggio display in MuseScore 3")
            if m.find("barline[bar-style='heavy-heavy']") is not None:
                warn("Check double heavy barline in MuseScore 3")
            cursor = extent = 0
            voices = {}
            last = None
            for event in m:
                if event.tag == "attributes":
                    divisions = Fraction(
                        event.findtext("divisions", str(divisions or 1))
                    )
                    staves = int(event.findtext("staves", str(staves)))
                    time = event.find("time")
                    if time is not None:
                        capacity = meter(time)
                        if not capacity:
                            warn("Unknown meter")
                    continue
                if event.tag not in ("note", "forward", "backup"):
                    continue
                if event.find("pitch") is not None:
                    total += 1
                if event.find("grace") is not None:
                    continue
                if not divisions:
                    warn("Missing divisions")
                duration = Fraction(event.findtext("duration", "0")) / (divisions or 1)
                if duration <= 0:
                    warn("Invalid duration")
                if event.tag == "backup":
                    cursor -= duration
                    last = None
                    if cursor < 0:
                        warn("Backup before start")
                    continue
                chord = event.find("chord") is not None
                if event.tag == "note":
                    staff = int(event.findtext("staff", "1"))
                    voice = event.findtext("voice", "1").strip()
                    key = (staff, voice)
                    if not voice or (staves > 1 and event.find("voice") is None):
                        warn("Check voice")
                    if not 1 <= staff <= staves or (
                        staves > 1 and event.find("staff") is None
                    ):
                        warn("Check staff")
                    if chord:
                        if last != key or duration > voices.get(key, (0, 0))[1]:
                            warn("Check chord")
                    else:
                        if voices.get(key, (0, 0))[0] > cursor:
                            warn("Voice overlap")
                        voices[key] = (cursor + duration, duration)
                    last = key
                else:
                    last = None
                if not chord:
                    cursor += duration
                extent = max(extent, cursor)
            if not extent or (capacity and extent != capacity):
                warn("Check measure duration")
            if not capacity:
                warn("Meter unavailable")
    if len(set(counts)) > 1:
        warnings.append(["–", 0, "Unequal part lengths"])
    return {"notes": total, "measures": max(counts, default=0), "warnings": warnings}


def export(pages=(), lines=(), voltas=(), clefs=(), fifteens=()):
    path = Path("score.musicxml")
    if not path.exists() or path.stat().st_size > 8_000_000:
        raise ValueError
    parser = xml.XMLParser(resolve_entities=False, no_network=True)
    tree = xml.parse(str(path), parser)
    root = tree.getroot()
    if tree.docinfo.doctype or root.tag != "score-partwise":
        raise ValueError
    schema = ROOT / "schema/musicxml.xsd"
    source = schema.read_bytes().replace(b"http://www.musicxml.org/xsd/", b"")
    validator = xml.XMLSchema(xml.fromstring(source, parser, base_url=str(schema)))
    validator.assertValid(tree)
    for node in root.iter():
        if node.tag in ("image", "credit-image", "link", "opus") or any(
            xml.QName(a).localname in ("href", "src", "source") for a in node.attrib
        ):
            raise ValueError
    merged = merge_octave_restarts(root)
    octaves = fix_clef_octaves(root, clefs) if any(clefs) else 0
    shifted = (
        add_fifteens(root, fifteens)
        if any(s["lines"] for page in fifteens if page for s in page)
        else 0
    )
    meters = drop_unfit_meters(root)
    endings = fix_endings(root, voltas) if root.find(".//ending") is not None else 0
    added = add_pedals(root, pages) if any(pages) else 0
    marks = 0
    if not added and any(s["events"] for page in lines if page for s in page):
        marks = add_pedal_lines(root, lines)
    if merged or octaves or shifted or meters or added or marks or endings:
        validator.assertValid(tree)
        tree.write(str(path), encoding="UTF-8", xml_declaration=True)
    report = inspect_music(root)
    report["octaveRestarts"] = merged
    report["clefsFixed"] = octaves
    report["fifteenLines"] = shifted
    report["pedalsAdded"] = added
    report["pedalMarks"] = marks
    report["voltasRemoved"] = endings
    report["metersRemoved"] = meters
    if not report["notes"]:
        return {"error": "No notes detected"}
    with ZipFile("score.mxl", "w") as archive:
        archive.writestr("mimetype", MIME)
        archive.writestr("META-INF/container.xml", MANIFEST, ZIP_DEFLATED)
        archive.write(path, compress_type=ZIP_DEFLATED)
    return report


def run(limit):
    try:
        info = inspect_pdf(limit)
    except (ValueError, RuntimeError, OSError, pdf.PdfiumError):
        return {"error": "Invalid or encrypted PDF"}
    if "error" in info:
        return info
    # Consume diagnostics locally. Only numeric progress and safe errors leave the worker.
    pedals = info.pop("pedalRows")
    lines = info.pop("pedalLines")
    voltas = info.pop("voltaLines")
    clefs = info.pop("clefOctaves")
    fifteens = info.pop("fifteenLines")
    info["processed"] = 0
    info["included"] = []
    current = 0
    memory_error = False
    with subprocess.Popen(
        [sys.executable, ROOT / "recognize.py"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    ) as proc:
        for line in proc.stdout:
            if line.startswith(b"PAGE ") and line.split()[-1].isdigit():
                current = int(line.split()[-1])
                print(
                    json.dumps({"current": current, "pages": info["pages"]}), flush=True
                )
            elif line.strip() == f"INCLUDED {current}".encode():
                info["included"].append(current)
                info["processed"] += 1
            if any(
                marker in line
                for marker in (
                    b"Insufficient memory",
                    b"OutOfMemoryError",
                    b"MemoryError",
                    b"std::bad_alloc",
                )
            ):
                memory_error = True
    if proc.returncode:
        if memory_error:
            return info | {
                "error": "Not enough memory. Try fewer pages.",
                "failed_page": current,
            }
        if proc.returncode == 2:
            return info | {"error": "No notes detected"}
        return info | {"error": "Recognition failed", "failed_page": current}
    try:
        return info | export(
            [pedals[i - 1] for i in info["included"]],
            [lines[i - 1] for i in info["included"]],
            [voltas[i - 1] for i in info["included"]],
            [clefs[i - 1] for i in info["included"]],
            [fifteens[i - 1] for i in info["included"]],
        )
    except (ValueError, OSError, ArithmeticError, xml.LxmlError):
        return info | {"error": "Invalid MusicXML (schema or content)"}


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_FSIZE, (32 << 20, 32 << 20))
    resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    print(json.dumps(run(int(sys.argv[1]))))
