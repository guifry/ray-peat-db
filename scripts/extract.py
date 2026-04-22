import json
import re
from pathlib import Path

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

HTML_DIR = Path(__file__).parent.parent / "data" / "html"
OUT_DIR = Path(__file__).parent.parent / "data" / "extracted"

LOWERCASE_WORDS = {"for", "of", "the", "and", "a", "in", "to", "an", "at", "by", "or"}

BLOCK_TAGS = {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote"}
SKIP_TAGS = {"script", "style", "img", "nav", "noscript", "table", "thead", "tbody", "tr", "td", "th"}


def humanise_slug(slug: str) -> str:
    words = slug.replace("-", " ").split()
    result = []
    for i, w in enumerate(words):
        result.append(w if (i > 0 and w in LOWERCASE_WORDS) else w.capitalize())
    return " ".join(result)


def clean_text(text: str) -> str:
    text = re.sub(r"[\xa0  \t]+", " ", text)
    text = re.sub(r" {2,}", " ", text)
    return text.strip()


def should_skip_block(text: str) -> bool:
    t = text.strip()
    if not t or len(t) < 4:
        return True
    if bool(re.search(r"={4,}", t)) and len(re.sub(r"[\s=WBR<>/]+", "", t, flags=re.I)) == 0:
        return True
    if re.match(r"^A\s+R\s+T\s+I\s+C\s+L\s+E", t):
        return True
    if re.match(r"^©", t):
        return True
    if "www.RayPeat.com" in t and len(t) < 120:
        return True
    if re.match(r"^\^+\s*(Top)?\s*\^+", t, re.I):
        return True
    if re.match(r"^(Home|Products|Art Gallery|About Ray Peat|Articles|Loading)$", t):
        return True
    return False


def has_nonempty_block_descendants(tag: Tag) -> bool:
    for name in BLOCK_TAGS | {"div"}:
        for found in tag.find_all(name):
            t = found.get_text().strip()
            if t and not should_skip_block(t):
                return True
    return False


def extract_title_from_font_block(soup: BeautifulSoup) -> str | None:
    for font in soup.find_all("font", color=re.compile(r"#?728472", re.I)):
        text = font.get_text("\n")
        lines = [l.strip() for l in text.split("\n") if l.strip()]
        filtered = [l for l in lines if not re.match(r"^A\s+R\s+T\s+I\s+C\s+L\s+E$", l)]
        if filtered:
            t = clean_text(" ".join(filtered))
            if t and len(t) > 3:
                return t
    return None


def extract_title_from_span_title(soup: BeautifulSoup) -> str | None:
    span = soup.find("span", class_="title")
    if not span:
        return None
    text = span.get_text("\n")
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    filtered = [l for l in lines if not re.match(r"^A\s+R\s+T\s+I\s+C\s+L\s+E$", l)]
    return clean_text(filtered[0]) if filtered else None


def extract_title_from_cms(soup: BeautifulSoup) -> str | None:
    cms = soup.find("div", class_="cms-editable")
    if not cms:
        return None
    h1 = cms.find("h1")
    if h1:
        return clean_text(h1.get_text())
    first_p = cms.find("p")
    if first_p:
        strong = first_p.find("strong")
        if strong:
            t = clean_text(strong.get_text())
            if t and len(t) > 3:
                return t
    return None


def get_title(soup: BeautifulSoup, slug: str) -> str:
    title = (
        extract_title_from_cms(soup)
        or extract_title_from_span_title(soup)
        or extract_title_from_font_block(soup)
    )
    if title:
        return title
    tag = soup.find("title")
    if tag:
        t = clean_text(tag.get_text())
        if t:
            return t
    return humanise_slug(slug)


def get_content_root(soup: BeautifulSoup) -> Tag:
    entries = soup.find("div", class_="entries")
    if entries:
        gmail = entries.find("div", class_="a3s")
        if gmail:
            return gmail
        return entries
    line = soup.find("div", class_="line")
    if line:
        return line
    return soup.find("body") or soup


def is_reference_heading(text: str) -> bool:
    t = text.strip().upper()
    return bool(re.match(r"^REFERENCES?\.?\s*$", t) or re.match(r"^BIBLIOGRAPHY\.?\s*$", t))


def extract_text_from_font_br_layout(element: Tag) -> list[str]:
    """Handle old-style content with <font> and <br> paragraph delimiters."""
    raw = element.get_text("\n")
    raw = re.sub(r"[\xa0 ]+", " ", raw)
    parts = re.split(r"\n{2,}", raw)
    result = []
    for part in parts:
        t = re.sub(r"\s+", " ", part).strip()
        if t and len(t) > 10:
            result.append(t)
    return result


def get_paragraphs_and_refs(soup: BeautifulSoup) -> tuple[list[str], list[dict]]:
    for bad in soup.find_all("div", class_=["sidebar", "mug"]):
        bad.decompose()
    for bad in soup.find_all(["script", "style", "img", "nav", "noscript"]):
        bad.decompose()
    for c in soup.find_all(string=lambda t: isinstance(t, Comment)):
        c.extract()

    content = get_content_root(soup)

    paragraphs: list[str] = []
    refs: list[dict] = []
    in_refs = False
    ref_index = 0

    def emit(text: str):
        nonlocal in_refs, ref_index
        text = clean_text(text)
        if not text or len(text) < 4:
            return
        if should_skip_block(text):
            return
        if is_reference_heading(text):
            in_refs = True
            return
        if in_refs:
            ref_index += 1
            refs.append({"n": ref_index, "text": text})
        else:
            paragraphs.append(text)

    def walk(element: Tag | NavigableString):
        if isinstance(element, Comment):
            return
        if isinstance(element, NavigableString):
            return
        if not isinstance(element, Tag):
            return

        tag_name = (element.name or "").lower()
        if tag_name in SKIP_TAGS:
            return

        if tag_name in BLOCK_TAGS:
            if has_nonempty_block_descendants(element):
                for child in element.children:
                    walk(child)
            else:
                emit(element.get_text(" "))
            return

        if tag_name in ("div",):
            if has_nonempty_block_descendants(element):
                for child in element.children:
                    walk(child)
            else:
                emit(element.get_text(" "))
            return

        if tag_name in ("font", "span", "center"):
            if has_nonempty_block_descendants(element):
                for child in element.children:
                    walk(child)
            else:
                for frag in extract_text_from_font_br_layout(element):
                    emit(frag)
            return

        for child in element.children:
            walk(child)

    walk(content)

    seen: set[str] = set()
    deduped: list[str] = []
    for p in paragraphs:
        key = re.sub(r"\s+", " ", p)[:120]
        if key not in seen:
            seen.add(key)
            deduped.append(p)

    return deduped, refs


def reconstruct_url(slug: str) -> str:
    return f"https://raypeat.com/articles/articles/{slug}.shtml"


def extract_article(path: Path) -> dict:
    slug = path.stem
    raw = path.read_bytes()
    try:
        decoded = raw.decode("cp1252")
    except UnicodeDecodeError:
        decoded = raw.decode("utf-8", errors="replace")
    soup = BeautifulSoup(decoded, "lxml")

    title = get_title(soup, slug)
    url = reconstruct_url(slug)
    paragraphs, refs = get_paragraphs_and_refs(soup)

    body = "\n\n".join(paragraphs)

    return {
        "slug": slug,
        "title": title,
        "url": url,
        "body": body,
        "footnotes": refs,
    }


def word_count(text: str) -> int:
    return len(text.split())


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    files = sorted(HTML_DIR.glob("*.shtml"))
    results = []

    for path in files:
        article = extract_article(path)
        out_path = OUT_DIR / f"{article['slug']}.json"
        out_path.write_text(json.dumps(article, ensure_ascii=False, indent=2))
        wc = word_count(article["body"])
        results.append((article["slug"], wc))

    counts = [r[1] for r in results]
    counts_sorted = sorted(counts)
    n = len(counts_sorted)
    median = counts_sorted[n // 2]

    print(f"Processed {n} articles")
    print(f"Word count — min: {min(counts)}, median: {median}, max: {max(counts)}")

    low = [(s, c) for s, c in results if c < 300]
    high = [(s, c) for s, c in results if c > 20000]

    if low:
        print(f"\nLow word count (<300) — {len(low)} articles:")
        for slug, c in low:
            print(f"  {slug}: {c}")

    if high:
        print(f"\nHigh word count (>20000) — {len(high)} articles:")
        for slug, c in high:
            print(f"  {slug}: {c}")

    outlier_count = len(low) + len(high)
    outlier_pct = outlier_count / n * 100
    print(f"\nOutliers: {outlier_count}/{n} ({outlier_pct:.1f}%)")


if __name__ == "__main__":
    main()
