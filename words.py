"""Printed words of a page, read with the OCR that homr already installs.

RapidOCR runs on CPU with the models shipped in its package: no download.
"""

import numpy as np

_reader = None


def read_words(dark):
    """Words of a rendered page as (text, x0, y0, x1, y1), confident reads only."""
    global _reader
    if _reader is None:
        from rapidocr import RapidOCR

        # Small words: enlarge each image to at least 240 pixels on its short side.
        _reader = RapidOCR(
            params={"Global.log_level": "critical", "Det.limit_side_len": 240}
        )
    result = _reader(np.where(dark, 0, 255).astype(np.uint8))
    if result.txts is None:
        return []
    words = []
    for text, score, box in zip(result.txts, result.scores, result.boxes):
        if score >= 0.8:
            xs, ys = box[:, 0], box[:, 1]
            words.append(
                (
                    text,
                    float(xs.min()),
                    float(ys.min()),
                    float(xs.max()),
                    float(ys.max()),
                )
            )
    return words
