"""Use homr's per-page API to retain page boundaries before relieur merges the score."""

import xml.etree.ElementTree as ET
from pathlib import Path

import cv2
import numpy as np
import pypdfium2 as pdfium
from homr.autocrop import autocrop
from homr.main import NoStaffDetectedError, ProcessingConfig, process_image
from homr.music_xml_generator import XmlGeneratorArguments, last_time_signatures
from homr.relieur import process_concat


def mark_page(root):
    for measure in root.findall("./part/measure[1]"):
        layout = measure.find("print")
        if layout is None:
            layout = ET.Element("print")
            measure.insert(0, layout)
        layout.set("new-page", "yes")


# homr reads pages at 300 dpi; larger pages keep the pixels of an A3 page.
DPI, LONG_SIDE = 300, 5000


def render_pages(path):
    """Render each page as homr does, with the long side capped; return image paths."""
    prefix = Path(path).with_suffix("")
    paths = []
    with pdfium.PdfDocument(path) as pdf:
        for i, page in enumerate(pdf):
            # The first image names the output, as in homr's own renderer.
            output = f"{prefix}.png" if i == 0 else f"{prefix}_{i}.png"
            scale = min(DPI / 72, LONG_SIDE / max(page.get_size()))
            rgb = np.array(page.render(scale=scale).to_pil().convert("RGB"))
            cv2.imwrite(output, autocrop(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)))
            paths.append(output)
            page.close()
    return paths


def main():
    config = ProcessingConfig(
        enable_debug=False,
        enable_cache=False,
        write_staff_positions=False,
        read_staff_positions=False,
        selected_staff=-1,
        transformer_use_gpu=False,
        segnet_use_gpu=False,
        coreml_encoder=False,
        title_detection=False,
    )
    paths = []
    meter = None
    for index, image in enumerate(render_pages("score.pdf"), 1):
        print(f"PAGE {index}", flush=True)
        try:
            path = process_image(image, config, XmlGeneratorArguments(), meter)
        except NoStaffDetectedError:
            continue
        tree = ET.parse(path)
        meter = last_time_signatures(tree.getroot())
        if paths:
            mark_page(tree.getroot())
            tree.write(path, encoding="utf-8", xml_declaration=True)
        paths.append(path)
        print(f"INCLUDED {index}", flush=True)
    if not paths:
        raise SystemExit(2)
    if len(paths) > 1:
        root, _, _ = process_concat(paths)
        ET.ElementTree(root).write(
            "score.musicxml", encoding="utf-8", xml_declaration=True
        )
    elif paths[0] != "score.musicxml":
        Path(paths[0]).replace("score.musicxml")


if __name__ == "__main__":
    main()
