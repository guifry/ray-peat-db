from __future__ import annotations

import concurrent.futures
import logging
import re
import sys
import time
from pathlib import Path
from threading import Lock
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
HTML_DIR = DATA / "html"
PDF_LOG = DATA / "pdf-urls.txt"
ERROR_LOG = DATA / "crawl-errors.log"

BASE = "https://raypeat.com"
INDEX_URL = f"{BASE}/articles/"
USER_AGENT = "raypeat-archive-bot/0.1"
REQ_INTERVAL = 0.5
WORKERS = 2

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("crawl")

_rate_lock = Lock()
_last_req = [0.0]


def _throttle() -> None:
    with _rate_lock:
        delta = time.monotonic() - _last_req[0]
        if delta < REQ_INTERVAL:
            time.sleep(REQ_INTERVAL - delta)
        _last_req[0] = time.monotonic()


def _client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=30.0,
        follow_redirects=True,
    )


def fetch_index(client: httpx.Client) -> tuple[list[str], list[str]]:
    _throttle()
    r = client.get(INDEX_URL)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    shtml: set[str] = set()
    pdfs: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "mailto:", "javascript:")):
            continue
        absu = urljoin(INDEX_URL, href)
        p = urlparse(absu)
        if p.netloc and p.netloc != "raypeat.com" and p.netloc != "www.raypeat.com":
            continue
        if not p.path.startswith("/articles/"):
            continue
        if p.path.lower().endswith(".pdf"):
            pdfs.add(absu)
        elif p.path.lower().endswith(".shtml"):
            if p.path.rstrip("/") in ("/articles", "/articles/index.shtml"):
                continue
            shtml.add(absu.split("#")[0])
    # Also capture PDFs linked outside /articles/ that are clearly article PDFs
    for a in soup.find_all("a", href=True):
        absu = urljoin(INDEX_URL, a["href"].strip())
        p = urlparse(absu)
        if p.netloc and p.netloc not in ("raypeat.com", "www.raypeat.com"):
            continue
        if p.path.lower().endswith(".pdf"):
            pdfs.add(absu)
    return sorted(shtml), sorted(pdfs)


_slug_sep = re.compile(r"[^a-z0-9]+")


def slug_for(url: str) -> str:
    p = urlparse(url).path
    name = p.rsplit("/", 1)[-1]
    name = re.sub(r"\.shtml$", "", name, flags=re.I)
    name = name.lower()
    name = _slug_sep.sub("-", name).strip("-")
    return name


def fetch_one(client: httpx.Client, url: str) -> tuple[str, str | None, str | None]:
    slug = slug_for(url)
    target = HTML_DIR / f"{slug}.shtml"
    if target.exists() and target.stat().st_size > 0:
        return url, slug, None
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            _throttle()
            r = client.get(url)
            r.raise_for_status()
            target.write_bytes(r.content)
            return url, slug, None
        except Exception as e:
            last_err = e
            wait = 1.5 * (2**attempt)
            log.warning("retry %s (%d/3) after %.1fs: %s", url, attempt + 1, wait, e)
            time.sleep(wait)
    return url, None, f"{type(last_err).__name__}: {last_err}"


def main() -> int:
    HTML_DIR.mkdir(parents=True, exist_ok=True)
    DATA.mkdir(parents=True, exist_ok=True)

    with _client() as c:
        log.info("fetching index %s", INDEX_URL)
        shtml, pdfs = fetch_index(c)
        log.info("found %d shtml, %d pdf", len(shtml), len(pdfs))

        PDF_LOG.write_text("\n".join(pdfs) + ("\n" if pdfs else ""))

        errors: list[tuple[str, str]] = []
        ok = 0
        skipped = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futs = [pool.submit(fetch_one, c, u) for u in shtml]
            for i, f in enumerate(concurrent.futures.as_completed(futs), 1):
                url, slug, err = f.result()
                if err:
                    errors.append((url, err))
                    log.error("FAIL %s %s", url, err)
                else:
                    ok += 1
                    if (HTML_DIR / f"{slug}.shtml").stat().st_size > 0:
                        log.info("[%d/%d] %s", i, len(shtml), slug)

        if errors:
            ERROR_LOG.write_text(
                "\n".join(f"{u}\t{e}" for u, e in errors) + "\n"
            )

    log.info("=" * 50)
    log.info("done: %d ok, %d errors, %d pdfs logged", ok, len(errors), len(pdfs))
    if errors:
        log.error("see %s", ERROR_LOG)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
