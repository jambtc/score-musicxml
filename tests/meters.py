"""Meter changes that contradict every following measure are dropped."""

from lxml import etree

from worker import drop_unfit_meters

TIME = (
    "<attributes>{}<time><beats>{}</beats><beat-type>{}</beat-type></time></attributes>"
)


def score(changes, lengths):
    """One part; changes maps measure index to (beats, type); lengths in quarters."""
    xml = '<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>P</part-name></score-part></part-list><part id="P1">'
    for i, length in enumerate(lengths):
        xml += f'<measure number="{i + 1}">'
        if i in changes:
            divisions = "<divisions>2</divisions>" if not i else ""
            xml += TIME.format(divisions, *changes[i])
        xml += f"<note><rest/><duration>{2 * length}</duration><voice>1</voice></note></measure>"
    return etree.fromstring(xml + "</part></score-partwise>")


def meters(root):
    return [
        (int(t.getparent().getparent().get("number")), t.findtext("beats"))
        for t in root.iter("time")
    ]


def main():
    # 12/8 read over notes that still fill 4/4: the change goes.
    root = score({0: (4, 4), 2: (12, 8)}, [4, 4, 4, 4, 4])
    assert drop_unfit_meters(root) == 1
    assert meters(root) == [(1, "4")]
    assert root.find("part/measure[3]/attributes") is None

    # A real change, filled by the notes, stays.
    root = score({0: (4, 4), 2: (3, 4)}, [4, 4, 3, 3, 3])
    assert drop_unfit_meters(root) == 0
    assert meters(root) == [(1, "4"), (3, "3")]

    # Mixed evidence: one measure fits the new meter, nothing is removed.
    root = score({0: (4, 4), 2: (3, 4)}, [4, 4, 4, 3, 4])
    assert drop_unfit_meters(root) == 0

    # Staff-specific meters are left to the score.
    root = score({0: (4, 4), 2: (12, 8)}, [4, 4, 4, 4])
    root.find("part/measure[3]/attributes/time").set("number", "1")
    assert drop_unfit_meters(root) == 0
    print("Meter changes checked against measure lengths")


if __name__ == "__main__":
    main()
