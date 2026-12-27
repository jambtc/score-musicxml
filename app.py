import asyncio
import html
import json
import os
import re
import secrets
import signal
import stat
import sys
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

import guard
from sandbox import isolated

ROOT = Path(__file__).parent
SITE = "https://score-musicxml.jamprojects.it/"
# Elements marked data-t hold plain text only: translated on the server for the first paint.
TRANSLATABLE = re.compile(r"(<(\w+)\b[^>]*\bdata-t\b[^>]*>)([^<]*)(</\2>)")
# Meta tags carry their text in content="...": description, Open Graph.
TRANSLATABLE_META = re.compile(r'(<meta\b[^>]*\bdata-t\b[^>]*\bcontent=")([^"]*)(")')
STRUCTURED_DATA = re.compile(r'(<script type="application/ld\+json">)(.*?)(</script>)', re.DOTALL)


def prefers_italian(header):
    """True when Italian is the language with the highest weight in Accept-Language."""
    best, weight = "", 0.0
    for part in header[:512].split(",")[:20]:
        tag, _, params = part.strip().partition(";")
        quality = 1.0
        params = params.strip()
        if params.startswith("q="):
            try:
                quality = float(params[2:])
            except ValueError:
                quality = 0.0
        if quality > weight:
            best, weight = tag.strip().lower(), quality
    return best.split("-")[0] == "it"


def italian_page(page):
    words = json.loads((ROOT / "web/it.json").read_text())

    def swap(match):
        source = html.unescape(match[3])
        return match[1] + html.escape(words.get(source, source), quote=False) + match[4]

    def swap_meta(match):
        source = html.unescape(match[2])
        return match[1] + html.escape(words.get(source, source)) + match[3]

    def swap_data(match):
        data = json.loads(match[2])
        data["description"] = words.get(data["description"], data["description"])
        # Keep "</" out of the script element whatever the translation holds.
        text = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
        return match[1] + text + match[3]

    page = TRANSLATABLE.sub(swap, page)
    page = TRANSLATABLE_META.sub(swap_meta, page)
    page = STRUCTURED_DATA.sub(swap_data, page)
    return page.replace('<html lang="en">', '<html lang="it">', 1)


def setting(name, default, maximum):
    value = int(os.getenv(name, default))
    if not 1 <= value <= maximum:
        raise ValueError(name)
    return value


SIZE = setting("MAX_MB", 10, 50) * 1024**2
PAGES = setting("MAX_PAGES", 10, 15)
TIMEOUT = setting("TIMEOUT", 600, 900)
TTL = setting("TTL", 600, 1800)
PUBLIC = {"0": False, "1": True}[os.getenv("PUBLIC_BETA", "0")]
if PUBLIC and (PAGES > 5 or SIZE > 10 * 1024**2 or TTL > 600):
    raise ValueError("Unsafe public limits")
jobs = {}
slot = asyncio.Semaphore(1)
uploads = 0


@asynccontextmanager
async def lifespan(app):
    async def cleanup():
        while True:
            await asyncio.sleep(30)
            guard.prune()

    cleaner = asyncio.create_task(cleanup())
    yield
    cleaner.cancel()
    await asyncio.gather(cleaner, return_exceptions=True)
    pending = [job["task"] for job in jobs.values()]
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    jobs.clear()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
app.mount("/web", StaticFiles(directory=ROOT / "web"))


@app.middleware("http")
async def protect(request, call_next):
    if request.url.path.startswith("/api/") and request.headers.get("x-score") != "1":
        return Response(status_code=403)
    response = await call_next(request)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'",
        }
    )
    return response


@app.get("/")
async def home(request: Request):
    # Read on every request: static files under web/ are updated without a restart.
    page = (ROOT / "web/index.html").read_text()
    if prefers_italian(request.headers.get("accept-language", "")):
        page = italian_page(page)
    return Response(
        page, media_type="text/html; charset=utf-8", headers={"Vary": "Accept-Language"}
    )


@app.get("/robots.txt")
async def robots():
    return PlainTextResponse(
        f"User-agent: *\nDisallow: /api/\nSitemap: {SITE}sitemap.xml\n"
    )


@app.get("/sitemap.xml")
async def sitemap():
    return Response(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"<url><loc>{SITE}</loc></url></urlset>\n",
        media_type="application/xml",
    )


@app.get("/osmd.js")
async def osmd():
    return FileResponse(
        ROOT / "node_modules/opensheetmusicdisplay/build/opensheetmusicdisplay.min.js"
    )


@app.get("/api/limits")
async def limits():
    return {"bytes": SIZE, "pages": PAGES, "ttl": TTL, "beta": PUBLIC}


@app.get("/api/challenge")
async def challenge(request: Request):
    if not PUBLIC:
        raise HTTPException(404)
    return guard.issue(guard.identity(request))


def read_output(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 32 << 20:
            raise ValueError("Invalid output")
        return stream.read()


async def convert(job):
    async with slot:
        start = time.monotonic()
        job["status"] = {"state": "running"}
        report = {}
        try:
            with TemporaryDirectory(prefix="score-") as directory:
                folder = Path(directory)
                (folder / "score.pdf").write_bytes(job.pop("input"))
                command = (
                    isolated(directory)
                    if PUBLIC
                    else [sys.executable, str(ROOT / "worker.py")]
                )
                proc = await asyncio.create_subprocess_exec(
                    *command,
                    str(PAGES),
                    cwd=directory,
                    start_new_session=True,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    limit=8 << 20,
                    env={
                        "HOME": directory,
                        "PATH": os.defpath,
                        # Keep native thread arenas within the worker address-space limit.
                        "MALLOC_ARENA_MAX": "2",
                        "OPENCV_FOR_THREADS_NUM": "2",
                        "OMP_NUM_THREADS": "2",
                        "OPENBLAS_NUM_THREADS": "1",
                    },
                )
                try:
                    async with asyncio.timeout(TIMEOUT):
                        async for line in proc.stdout:
                            event = json.loads(line)
                            if "current" in event:
                                job["status"] = {"state": "running", **event}
                            else:
                                report = event
                        if await proc.wait() or not report:
                            raise ValueError("Worker failed")
                finally:
                    with suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
                    await proc.wait()
                if "error" not in report:
                    if not 1 <= report["pages"] <= PAGES:
                        raise ValueError("Invalid page count")
                    names = ["score.mxl", "score.musicxml"] + [
                        f"{i}.jpg" for i in range(report["pages"])
                    ]
                    job["files"] = {name: read_output(folder / name) for name in names}
        except TimeoutError:
            report = {
                "error": "Conversion timed out",
                "failed_page": job["status"].get("current"),
            }
        except (OSError, ValueError, KeyError, TypeError):
            report = {"error": "Conversion failed"}
        job["status"] = dict(
            report,
            state="error" if "error" in report else "done",
            seconds=round(time.monotonic() - start, 1),
        )


@app.post("/api/jobs", status_code=202)
async def upload(request: Request):
    global uploads
    if request.headers.get("content-type") != "application/pdf":
        raise HTTPException(415, "Select a PDF")
    if len(jobs) + uploads >= 8:
        raise HTTPException(429, "Queue full")
    if PUBLIC:
        key = guard.identity(request)
        guard.verify(key, request.headers.get("x-proof", ""))
    uploads += 1
    try:
        data = bytearray()
        async with asyncio.timeout(30):
            async for chunk in request.stream():
                if len(data) + len(chunk) > SIZE:
                    raise HTTPException(413, "File too large")
                data.extend(chunk)
        if not data.startswith(b"%PDF-"):
            raise HTTPException(400, "Invalid or empty PDF")
        if PUBLIC:
            guard.accept(key)
        token = secrets.token_urlsafe(32)
        job = jobs[token] = {"input": data, "status": {"state": "queued"}}
        job["task"] = asyncio.create_task(convert(job))
        job["task"].add_done_callback(
            lambda _: asyncio.get_running_loop().call_later(TTL, jobs.pop, token, None)
        )
        return {"token": token}
    except TimeoutError:
        raise HTTPException(408, "Upload timed out")
    finally:
        uploads -= 1


def current(request):
    token = request.headers.get("x-job", "")
    if token not in jobs:
        raise HTTPException(404, "Job expired")
    return token, jobs[token]


@app.get("/api/job")
async def status(request: Request):
    return current(request)[1]["status"]


@app.delete("/api/job")
async def cancel(request: Request):
    token, job = current(request)
    task = job["task"]
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    jobs.pop(token, None)
    return Response(status_code=204)


@app.get("/api/files/{name}")
async def download(name: str, request: Request):
    job = current(request)[1]
    if name not in job.get("files", {}):
        raise HTTPException(404, "File unavailable")
    kind = {
        "score.musicxml": "application/vnd.recordare.musicxml+xml",
        "score.mxl": "application/vnd.recordare.musicxml",
    }.get(name, "image/jpeg")
    return Response(
        job["files"][name],
        media_type=kind,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
