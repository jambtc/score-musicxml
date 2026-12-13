"""Align pitched events in document order. Durations are in quarter notes."""

import json
import sys
from fractions import Fraction
from pathlib import Path

from lxml import etree


def notes(path):
    doc = etree.parse(
        str(path), etree.XMLParser(resolve_entities=False, no_network=True)
    )
    result = []
    for part in doc.findall("part"):
        unit = 1
        chord = []
        for event in part.xpath("./measure/attributes/divisions|./measure/note[pitch]"):
            if event.tag == "divisions":
                unit = Fraction(event.text)
                continue
            p = event.find("pitch")
            pitch = (
                12 * int(p.findtext("octave"))
                + "C D EF G A B".index(p.findtext("step"))
                + Fraction(p.findtext("alter", "0"))
            )
            if event.find("chord") is None:
                result.extend(sorted(chord))
                chord = []
            chord.append((pitch, Fraction(event.findtext("duration", "0")) / unit))
        result.extend(sorted(chord))
    return result


def compare(a, b):
    # Levenshtein, breaking ties in favor of exact matches then partial matches.
    if len(a) * len(b) > 16_000_000:
        raise ValueError("Use shorter excerpts")
    previous = [(j, 0, 0, 0, j, 0) for j in range(len(b) + 1)]
    for i, x in enumerate(a, 1):
        row = [(i, 0, 0, i, 0, 0)]
        for j, y in enumerate(b, 1):
            c, k, p, m, e, d = previous[j - 1]
            diagonal = (
                c + (x != y),
                k - (x == y),
                p + (x[0] != y[0]),
                m,
                e,
                d + (x[1] != y[1]),
            )
            c, k, p, m, e, d = previous[j]
            remove = (c + 1, k, p, m + 1, e, d)
            c, k, p, m, e, d = row[-1]
            insert = (c + 1, k, p, m, e + 1, d)
            row.append(
                min((diagonal, remove, insert), key=lambda r: (r[0], r[1], r[2] + r[5]))
            )
        previous = row
    cost, neg, p, m, e, d = previous[-1]
    return {
        "correct": -neg,
        "wrong": cost - m - e,
        "missing": m,
        "extra": e,
        "pitch_errors": p,
        "duration_errors": d,
        "accuracy": round(100 * (-neg) / (len(a) + e), 2) if a or b else 100,
    }


if __name__ == "__main__":
    expected, actual = map(Path, sys.argv[1:])
    print(json.dumps(compare(notes(expected), notes(actual))))
