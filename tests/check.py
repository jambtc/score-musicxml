"""Run against the real worker via ASGI. No external service needed."""

from io import BytesIO
from pathlib import Path
from time import monotonic, sleep
from zipfile import ZipFile

import pypdfium2 as pdf
from fastapi.testclient import TestClient
from lxml import etree

from app import PAGES, SIZE, app
from evaluate import compare, notes

folder = Path("samples")


def send(data):
    return client.post(
        "/api/jobs", content=data, headers={"content-type": "application/pdf"}
    )


def wait(token, expected_pages=None):
    seen = []
    end = monotonic() + 360
    while monotonic() < end:
        info = client.get("/api/job", headers=token).json()
        if "current" in info and info["current"] not in seen:
            assert info["state"] == "running"
            assert 1 <= info["current"] <= info["pages"]
            seen.append(info["current"])
        if info["state"] in ("done", "error"):
            if expected_pages:
                assert seen == list(range(1, expected_pages + 1)), seen
            print(info, flush=True)
            return info
        sleep(0.3)
    raise TimeoutError


def submit(data):
    res = send(data)
    assert res.status_code == 202, res.text
    return {"x-job": res.json()["token"]}


with TestClient(app, base_url="http://localhost") as client:
    assert send(b"bad").status_code == 403
    # Installable on phones: the manifest and every icon it names are served.
    manifest = client.get("/web/manifest.webmanifest")
    assert manifest.headers["content-type"] == "application/manifest+json"
    for icon in manifest.json()["icons"]:
        assert client.get(icon["src"]).headers["content-type"] == icon["type"]
    assert client.get("/web/apple-touch-icon.png").status_code == 200
    client.headers["x-score"] = "1"
    assert client.get("/api/job").status_code == 404
    assert client.post("/api/jobs", content=b"%PDF-").status_code == 415
    for data, code in [(b"", 400), (b"abc", 400), (bytes(SIZE + 1), 413)]:
        assert send(data).status_code == code
    ode = (folder / "ode.pdf").read_bytes()
    h = submit(ode)
    sleep(0.4)
    q = submit(ode)
    assert client.get("/api/job", headers=q).json()["state"] == "queued"
    for token in [q, h]:
        assert client.delete("/api/job", headers=token).status_code == 204
        assert client.get("/api/job", headers=token).status_code == 404
    doc = pdf.PdfDocument.new()
    for _ in range(PAGES + 1):
        doc.new_page(200, 200)
    buf = BytesIO()
    doc.save(buf)
    for data, reason in [
        (buf.getvalue(), "Too many pages"),
        (b"%PDF-", "Invalid or encrypted PDF"),
        ((folder / "blank.pdf").read_bytes(), "No notes detected"),
    ]:
        assert wait(submit(data))["error"] == reason
    for name in ["ode", "multi", "piano", "scan", "chords", "poor"]:
        h = submit((folder / f"{name}.pdf").read_bytes())
        report = wait(h, 2 if name == "multi" else 1)
        assert report["state"] == "done"
        assert report["included"] == list(range(1, report["pages"] + 1))
        assert len(report["staffCenters"]) == report["pages"]
        assert report["processed"] == report["pages"] == (2 if name == "multi" else 1)
        assert (
            client.get("/api/files/score.mxl", headers={"x-job": "other"}).status_code
            == 404
        )
        assert client.get("/api/files/engine.log", headers=h).status_code == 404
        target = folder / name
        target.mkdir(exist_ok=True)
        for file in ("score.musicxml", "score.mxl", "0.jpg"):
            res = client.get("/api/files/" + file, headers=h)
            assert res.status_code == 200
            (target / file).write_bytes(res.content)
        with ZipFile(target / "score.mxl") as z:
            assert z.read("score.musicxml") == (target / "score.musicxml").read_bytes()
        if name == "multi":
            doc = etree.parse(str(target / "score.musicxml"))
            assert doc.xpath('//measure[print/@new-page="yes"]/@number') == ["9"]
        expected = notes(
            folder
            / (f"{name}.musicxml" if name in {"piano", "chords"} else "ode.musicxml")
        )
        result = compare(expected * report["pages"], notes(target / "score.musicxml"))
        print(name, result, flush=True)
        if name == "ode":
            assert len(expected) == 30 and result["accuracy"] >= 95
        client.delete("/api/job", headers=h)
