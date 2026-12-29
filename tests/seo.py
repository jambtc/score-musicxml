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
    assert '<meta name="description" data-t content="' in home

    # Open Graph and SoftwareApplication data, in English by default.
    page = etree.HTML(home)
    for name in ("og:title", "og:description", "og:url", "og:image"):
        assert page.xpath(f'//meta[@property="{name}"]/@content'), name
    description = page.xpath('//meta[@name="description"]/@content')[0]
    data = json.loads(page.xpath('//script[@type="application/ld+json"]/text()')[0])
    assert data["@type"] == "SoftwareApplication" and data["url"] == SITE
    assert data["description"] == description

    # Italian page: description, Open Graph and structured data in Italian.
    italian_home = client.get("/", headers={"Accept-Language": "it-IT,it;q=0.9"}).text
    it_page = etree.HTML(italian_home)
    it_description = it_page.xpath('//meta[@name="description"]/@content')[0]
    assert it_description.startswith("Converti"), it_description
    assert it_page.xpath('//meta[@property="og:description"]/@content') == [
        it_description
    ]
    assert it_page.xpath('//meta[@property="og:locale"]/@content') == ["it_IT"]
    assert (
        it_page.xpath('//meta[@property="og:title"]/@content')[0]
        == it_page.xpath("//title/text()")[0]
    )
    it_data = json.loads(
        it_page.xpath('//script[@type="application/ld+json"]/text()')[0]
    )
    assert it_data["description"] == it_description

    # Every translatable string of the page has an Italian translation.
    sources = {node.text for node in page.xpath("//*[@data-t][not(self::meta)]")}
    sources |= set(page.xpath("//meta[@data-t]/@content"))
    italian = json.loads(Path("web/it.json").read_text())
    missing = sources - italian.keys()
    assert not missing, missing

    # Unknown paths stay 404 and the API guard is untouched.
    assert client.get("/sitemap").status_code == 404
    assert client.get("/api/limits").status_code == 403

print("seo ok")
