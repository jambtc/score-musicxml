"""First paint language and page headers. Run from the repository root: python -m tests.language"""

from fastapi.testclient import TestClient

from app import app, prefers_italian

assert prefers_italian("it-IT,it;q=0.9,en;q=0.8")
assert prefers_italian("en;q=0.5, it")
assert not prefers_italian("en-US,en;q=0.9,it;q=0.8")
assert not prefers_italian("it;q=0.1, en")
assert not prefers_italian("")
assert not prefers_italian("it;q=abc")
assert not prefers_italian("x" * 10000)

with TestClient(app, base_url="http://localhost") as client:
    italian = client.get("/", headers={"accept-language": "it-IT,it;q=0.9,en;q=0.8"})
    assert italian.status_code == 200
    page = italian.text
    assert '<html lang="it">' in page
    assert "<title data-t>Score MusicXML · da spartito PDF a MusicXML</title>" in page
    assert ">Da PDF a MusicXML</h1>" in page
    assert ">Scegli un PDF qui sopra per attivare Converti</small>" in page
    assert "From PDF to MusicXML" not in page
    assert italian.headers["vary"] == "Accept-Language"

    english = client.get("/", headers={"accept-language": "en-US,en;q=0.9"}).text
    assert '<html lang="en">' in english
    assert ">From PDF to MusicXML</h1>" in english
    assert client.get("/").text == english

    headers = italian.headers
    assert headers["x-frame-options"] == "DENY"
    assert headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["cache-control"] == "no-store"

print("language ok")
