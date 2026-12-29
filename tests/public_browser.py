"""Exercise a real browser, Uvicorn, the proof and isolated conversion on loopback."""

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

url = "http://127.0.0.1:18097"
server = subprocess.Popen(
    [
        sys.executable,
        "-m",
        "uvicorn",
        "app:app",
        "--port",
        "18097",
        "--no-proxy-headers",
        "--no-access-log",
    ],
    env=dict(os.environ, PUBLIC_BETA="1", MAX_PAGES="5"),
)
try:
    for _ in range(50):
        assert server.poll() is None
        try:
            if httpx.get(url).status_code == 200:
                break
        except httpx.ConnectError:
            time.sleep(0.1)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.getenv("BROWSER_CHANNEL", "chrome"))
        page = browser.new_page(
            locale="it-IT", extra_http_headers={"X-Real-IP": "192.0.2.1"}
        )
        page.goto(url)
        page.locator("#privacy").wait_for()
        assert "5 pagine" in page.locator("#limits").inner_text()
        page.set_input_files("#file", Path("samples/ode.pdf"))
        page.click("#run")
        page.locator("#stop").wait_for(state="hidden", timeout=180000)
        print(page.locator("#status").inner_text(), flush=True)
        assert page.locator("#score svg").count()
        assert page.locator("nav a").last.get_attribute("download") == "ode.mxl"
        browser.close()
finally:
    server.terminate()
    server.wait(timeout=15)
