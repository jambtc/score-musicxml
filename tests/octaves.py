"""Regression cases for octave markings split at system/page boundaries."""

from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from lxml import etree

from worker import export, merge_octave_restarts


def direction(kind, staff=1, number=1, size=8):
    return etree.fromstring(
        f'<direction placement="above"><direction-type><octave-shift type="{kind}" '
        f'size="{size}" number="{number}"/></direction-type><staff>{staff}</staff></direction>'
    )


def main():
    tree = etree.parse("samples/ode/score.musicxml")
    bars = tree.findall("part/measure")
    bars[0].insert(1, direction("down"))
    bars[2].insert(0, etree.fromstring('<print new-page="yes"/>'))
    bars[2].insert(1, direction("down"))
    assert bars[4].find("print").get("new-system") == "yes"
    bars[4].insert(1, direction("stop"))
    bars[4].insert(2, direction("down"))
    bars[5].append(direction("stop"))
    original_notes = [etree.tostring(n) for n in tree.iter("note")]
    with TemporaryDirectory() as work, chdir(work):
        tree.write("score.musicxml")
        assert export()["octaveRestarts"] == 2
        updated = etree.parse("score.musicxml")
        assert updated.xpath("//octave-shift/@type") == ["down", "stop"]
        assert [etree.tostring(n) for n in updated.iter("note")] == original_notes
        with ZipFile("score.mxl") as archive:
            assert archive.read("score.musicxml") == Path("score.musicxml").read_bytes()
        assert export()["octaveRestarts"] == 0

    bars[4].remove(bars[4].find("print"))
    offset = direction("down")
    offset.insert(1, etree.fromstring("<offset>1</offset>"))
    for mark in [
        direction("up"),
        direction("down", staff=2),
        direction("down", number=2),
        direction("down", size=15),
        offset,
    ]:
        bars[2].replace(bars[2][1], mark)
        assert merge_octave_restarts(tree.getroot()) == 0
    bars[2].replace(bars[2][1], direction("down"))
    bars[2].remove(bars[2][0])
    assert merge_octave_restarts(tree.getroot()) == 0
    print("Octave restarts, scope, note preservation and MXL OK")


if __name__ == "__main__":
    main()
