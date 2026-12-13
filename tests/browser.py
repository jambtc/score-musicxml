import os
from pathlib import Path

import pypdfium2 as pdf
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel=os.getenv("BROWSER_CHANNEL", "chrome"))
    page = browser.new_page(locale="it-IT")
    page.on("pageerror", lambda error: print(error.stack, flush=True))
    page.goto("http://127.0.0.1:8097")
    page.get_by_text("Massimo", exact=False).wait_for()
    with pdf.PdfDocument("samples/multi.pdf") as doc:
        doc.new_page(595, 842, index=1)
        doc.save("samples/with-gap.pdf")
    page.set_input_files(
        "#file",
        {
            "name": "Amelie[Large].PDF",
            "mimeType": "application/pdf",
            "buffer": Path("samples/with-gap.pdf").read_bytes(),
        },
    )
    page.click("#run")
    page.wait_for_selector("#stop")
    page.click("#stop")
    page.get_by_text("Annullata").wait_for()
    page.click("#run")
    page.locator("#stop").wait_for(state="hidden", timeout=320000)
    print(page.locator("body").inner_text(), flush=True)
    assert page.locator("#score svg").count()
    assert page.locator("img[alt=PDF]").evaluate("img=>img.naturalWidth") > 0
    for index, expected in [
        (0, "Battute 1–8"),
        (1, None),
        (2, "Battute 9–16"),
        (0, "Battute 1–8"),
    ]:
        page.select_option("#pages", index=index)
        if expected is None:
            page.get_by_text(
                "Nessuno spartito riconosciuto su questa pagina"
            ).wait_for()
            assert not page.locator("#score").is_visible()
            continue
        page.get_by_text(expected, exact=True).wait_for()
        assert page.locator("#notice").inner_text() == ""
        assert page.locator("#score .osmd-staffline").evaluate_all(
            "groups=>groups.map(g=>g.querySelectorAll('.vf-stave').length)"
        ) == [4, 4]
    for link, extension in zip(
        page.locator("nav a").all(), ("musicxml", "mxl"), strict=True
    ):
        with page.expect_download() as download:
            link.click()
        assert download.value.suggested_filename == f"Amelie[Large].{extension}"
        assert download.value.path().stat().st_size > 100
    page.set_viewport_size({"width": 390, "height": 850})
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    for folder in ("ode", "multi", "piano", "scan", "chords", "poor"):
        for ext in ("musicxml", "mxl"):
            page.set_input_files("#file", f"samples/{folder}/score.{ext}")
            count = page.evaluate("""async () => {
                const blob=document.querySelector('#file').files[0];
                const node=document.querySelector('#score');
                node.replaceChildren();
                document.querySelector('#results').hidden=false;
                const display=new opensheetmusicdisplay.OpenSheetMusicDisplay(node,{autoResize:false});
                await display.load(blob);
                display.render();
                if(!node.querySelector('svg')) throw Error('Empty score');
                return display.Sheet.SourceMeasures.length;
            }""")
            print(folder, ext, count, flush=True)
            assert (
                count > 0
                if folder == "poor"
                else count == (16 if folder == "multi" else 8)
            )
    browser.close()
