"""Run separately to exercise expiry and forced termination with small limits."""

from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep

from fastapi.testclient import TestClient
from lxml import etree

from app import TIMEOUT, TTL, app
from evaluate import compare
from worker import export, inspect_music

assert TIMEOUT == TTL == 1
with TestClient(app, base_url="http://localhost", headers={"x-score": "1"}) as client:
    job = client.post(
        "/api/jobs",
        content=Path("samples/multi.pdf").read_bytes(),
        headers={"Content-Type": "application/pdf"},
    )
    client.headers["x-job"] = job.json()["token"]
    sleep(1.5)
    assert client.get("/api/job").json()["error"] == "Conversion timed out"
    sleep(1)
    assert client.get("/api/job").status_code == 404

x = etree.parse("samples/ode.musicxml")
x.find(".//staff").text = "3"
x.find(".//duration").text = "6"
x.find(".//voice").text = " "
for bar, kind in zip(x.findall(".//measure"), ["down", "down", "stop", "down"]):
    bar.insert(
        0,
        etree.fromstring(
            f'<direction><direction-type><octave-shift type="{kind}"/></direction-type></direction>'
        ),
    )
issues = inspect_music(x.getroot())["warnings"]
assert [n for _, n, w in issues if w == "Overlapping octave shifts"] == [2]
messages = {w[2] for w in issues}
assert {"Check staff", "Check voice", "Check measure duration"} <= messages
with TemporaryDirectory() as tmp, chdir(tmp):
    for data in (
        "<bad>",
        "<score-partwise/>",
        "<!DOCTYPE score-partwise><score-partwise/>",
    ):
        Path("score.musicxml").write_text(data)
        try:
            export()
        except (ValueError, etree.LxmlError):
            continue
        raise AssertionError("Invalid XML accepted")
assert compare([(60, 1)], [(60, 2)])["duration_errors"] == 1
assert compare([(60, 1)], [(61, 1)])["pitch_errors"] == 1
assert compare([], [(60, 1)])["extra"] == 1
assert compare([(60, 1)], [])["missing"] == 1
print("Timeout, expiry, warnings, invalid XML and alignment OK")
