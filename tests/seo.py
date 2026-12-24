"""Search engine files and home page metadata. Run from the repository root: python -m tests.seo"""

import json
from pathlib import Path

from fastapi.testclient import TestClient
from lxml import etree

from app import SITE, app

with TestClient(app, base_url="http://localhost") as client:
    robots = client.get("/robots.txt")
    assert robots.status_code == 200, robots.status_code
    assert robots.headers["content-type"].startswith("text/plain")
    assert "Disallow: /api/" in robots.text
    assert f"Sitemap: {SITE}sitemap.xml" in robots.text

    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200, sitemap.status_code
    assert sitemap.headers["content-type"].startswith("application/xml")
    tree = etree.fromstring(sitemap.content)
    space = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    assert tree.xpath("//s:loc/text()", namespaces=space) == [SITE]

    home = client.get("/").text
    assert f'<link rel="canonical" href="{SITE}">' in home
    assert '<meta name="description" content="' in home

    # Every translatable string of the page has an Italian translation.
    page = etree.HTML(home)
    sources = {node.text for node in page.xpath("//*[@data-t]")}
    italian = json.loads(Path("web/it.json").read_text())
    missing = sources - italian.keys()
    assert not missing, missing

    # Unknown paths stay 404 and the API guard is untouched.
    assert client.get("/sitemap").status_code == 404
    assert client.get("/api/limits").status_code == 403

print("seo ok")
