from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "extracted"
OUT = ROOT / "web" / "public" / "articles.json"


def main() -> int:
    articles = []
    for f in sorted(SRC.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        articles.append(
            {
                "slug": d["slug"],
                "title": d.get("title") or d["slug"],
                "url": d["url"],
                "body": d.get("body", ""),
                "footnotes": d.get("footnotes") or [],
            }
        )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(articles, ensure_ascii=False, separators=(",", ":")))
    size = OUT.stat().st_size
    print(f"wrote {OUT} ({len(articles)} articles, {size/1024:.1f} KiB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
