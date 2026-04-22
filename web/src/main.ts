import uFuzzy from "@leeoniya/ufuzzy";

interface RawArticle {
  slug: string;
  title: string;
  url: string;
  body: string;
  footnotes: { n: number; text: string }[];
}

type ChunkKind = "title" | "body" | "footnote";

interface Chunk {
  articleIdx: number;
  kind: ChunkKind;
  fnN?: number;
  text: string;
  textLower: string;
  wordStarts: number[];
  wordEnds: number[];
}

interface Match {
  chunkIdx: number;
  ranges: [number, number][];
}

const MAX_RESULTS = 200;
const MIN_QUERY = 3;
const DEBOUNCE_MS = 100;
const WINDOW_WORDS = 15;

const input = document.getElementById("q") as HTMLInputElement;
const fuzzyToggle = document.getElementById("fuzzy") as HTMLInputElement;
const statusEl = document.getElementById("status") as HTMLParagraphElement;
const resultsEl = document.getElementById("results") as HTMLElement;

let articles: RawArticle[] = [];
let chunks: Chunk[] = [];
let haystack: string[] = [];
let uf: uFuzzy | null = null;

function buildChunks(): void {
  const wordRe = /\S+/g;
  for (let a = 0; a < articles.length; a++) {
    const art = articles[a]!;
    pushChunk({ articleIdx: a, kind: "title", text: art.title });
    pushChunk({ articleIdx: a, kind: "body", text: art.body });
    for (const fn of art.footnotes) {
      pushChunk({ articleIdx: a, kind: "footnote", fnN: fn.n, text: fn.text });
    }
  }

  function pushChunk(c: Omit<Chunk, "textLower" | "wordStarts" | "wordEnds">): void {
    if (!c.text || !c.text.trim()) return;
    const starts: number[] = [];
    const ends: number[] = [];
    wordRe.lastIndex = 0;
    let m: RegExpExecArray | null;
    while ((m = wordRe.exec(c.text)) !== null) {
      starts.push(m.index);
      ends.push(m.index + m[0].length);
    }
    chunks.push({
      ...c,
      textLower: c.text.toLowerCase(),
      wordStarts: starts,
      wordEnds: ends,
    });
  }
}

function buildHaystack(): void {
  haystack = chunks.map((c) => c.text);
}

async function load(): Promise<void> {
  statusEl.textContent = "Loading archive…";
  const r = await fetch("./articles.json");
  if (!r.ok) throw new Error(`failed to load articles.json: ${r.status}`);
  articles = (await r.json()) as RawArticle[];
  buildChunks();
  buildHaystack();
  uf = new uFuzzy({
    intraIns: 1,
    intraSub: 1,
    intraTrn: 1,
    intraDel: 1,
  });
  input.disabled = false;
  input.focus();
  statusEl.textContent = `${articles.length} articles loaded. Type to search.`;
}

function debounce<T extends (...args: never[]) => void>(fn: T, ms: number): T {
  let t: number | undefined;
  return ((...args: never[]) => {
    if (t !== undefined) window.clearTimeout(t);
    t = window.setTimeout(() => fn(...args), ms);
  }) as T;
}

function exactSearch(query: string): Match[] {
  const q = query.toLowerCase();
  const out: Match[] = [];
  for (let i = 0; i < chunks.length; i++) {
    const c = chunks[i]!;
    const hay = c.textLower;
    let pos = 0;
    let ranges: [number, number][] = [];
    while (true) {
      const idx = hay.indexOf(q, pos);
      if (idx === -1) break;
      ranges.push([idx, idx + q.length]);
      pos = idx + q.length;
    }
    if (ranges.length > 0) out.push({ chunkIdx: i, ranges });
  }
  return out;
}

function fuzzyTermSearch(term: string): Map<number, [number, number][]> {
  const out = new Map<number, [number, number][]>();
  if (!uf) return out;
  const res = uf.search(haystack, term, 0, 1e7);
  const info = res[1];
  if (!info) return out;
  for (let k = 0; k < info.idx.length; k++) {
    const chunkIdx = info.idx[k]!;
    const flat = info.ranges[k]!;
    const pairs: [number, number][] = [];
    for (let j = 0; j < flat.length; j += 2) {
      pairs.push([flat[j]!, flat[j + 1]!]);
    }
    out.set(chunkIdx, pairs);
  }
  return out;
}

function fuzzySearch(query: string): Match[] {
  if (!uf) return [];
  const terms = query.trim().split(/\s+/).filter((t) => t.length > 0);
  if (terms.length === 0) return [];

  if (terms.length === 1) {
    const byIdx = fuzzyTermSearch(terms[0]!);
    const out: Match[] = [];
    for (const [chunkIdx, ranges] of byIdx) {
      if (ranges.length > 0) out.push({ chunkIdx, ranges });
    }
    return out;
  }

  const perTerm = terms.map((t) => fuzzyTermSearch(t));
  const smallest = perTerm.reduce(
    (acc, m) => (m.size < acc.size ? m : acc),
    perTerm[0]!,
  );
  const out: Match[] = [];
  for (const chunkIdx of smallest.keys()) {
    const merged: [number, number][] = [];
    let ok = true;
    for (const m of perTerm) {
      const r = m.get(chunkIdx);
      if (!r) {
        ok = false;
        break;
      }
      merged.push(...r);
    }
    if (ok && merged.length > 0) out.push({ chunkIdx, ranges: merged });
  }
  return out;
}

function findWordIndex(chunk: Chunk, charPos: number, lower: boolean): number {
  const ends = chunk.wordEnds;
  let lo = 0,
    hi = ends.length - 1;
  if (hi < 0) return 0;
  if (charPos <= ends[0]!) return 0;
  if (charPos > ends[hi]!) return hi;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (ends[mid]! < (lower ? charPos + 1 : charPos)) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function renderHighlighted(
  text: string,
  ranges: [number, number][],
  offset: number,
): string {
  const sorted = [...ranges].sort((a, b) => a[0] - b[0]);
  let out = "";
  let cursor = 0;
  for (const [s, e] of sorted) {
    const relS = Math.max(0, s - offset);
    const relE = Math.max(0, e - offset);
    if (relE <= cursor) continue;
    if (relS > cursor) out += escapeHtml(text.slice(cursor, relS));
    out += `<mark>${escapeHtml(text.slice(Math.max(cursor, relS), relE))}</mark>`;
    cursor = relE;
  }
  if (cursor < text.length) out += escapeHtml(text.slice(cursor));
  return out;
}

function buildSnippet(chunk: Chunk, ranges: [number, number][]): {
  html: string;
  leadingEllipsis: boolean;
  trailingEllipsis: boolean;
} {
  if (chunk.wordStarts.length === 0) {
    return {
      html: renderHighlighted(chunk.text, ranges, 0),
      leadingEllipsis: false,
      trailingEllipsis: false,
    };
  }

  const first = ranges[0]!;
  const last = ranges[ranges.length - 1]!;
  const startWord = findWordIndex(chunk, first[0], true);
  const endWord = findWordIndex(chunk, Math.max(first[0] + 1, last[1] - 1), false);

  const winStart = Math.max(0, startWord - WINDOW_WORDS);
  const winEnd = Math.min(chunk.wordStarts.length - 1, endWord + WINDOW_WORDS);

  const charStart = chunk.wordStarts[winStart]!;
  const charEnd = chunk.wordEnds[winEnd]!;

  const slice = chunk.text.slice(charStart, charEnd);
  const html = renderHighlighted(slice, ranges, charStart);

  return {
    html,
    leadingEllipsis: winStart > 0,
    trailingEllipsis: winEnd < chunk.wordStarts.length - 1,
  };
}

function renderCard(chunk: Chunk, ranges: [number, number][]): HTMLElement {
  const art = articles[chunk.articleIdx]!;
  const card = document.createElement("article");
  card.className = "card";

  const titleEl = document.createElement("h2");
  titleEl.className = "title";
  const a = document.createElement("a");
  a.href = art.url;
  a.target = "_blank";
  a.rel = "noopener";
  titleEl.appendChild(a);

  if (chunk.kind === "title") {
    a.innerHTML = renderHighlighted(chunk.text, ranges, 0);
  } else {
    a.textContent = art.title;
  }
  card.appendChild(titleEl);

  if (chunk.kind !== "title") {
    const meta = document.createElement("p");
    meta.className = "meta";
    meta.textContent =
      chunk.kind === "footnote" ? `Footnote ${chunk.fnN ?? "?"}` : "Body";
    card.appendChild(meta);

    const snippet = buildSnippet(chunk, ranges);
    const p = document.createElement("p");
    p.className = "snippet";
    const lead = snippet.leadingEllipsis ? "… " : "";
    const trail = snippet.trailingEllipsis ? " …" : "";
    p.innerHTML = lead + snippet.html + trail;
    card.appendChild(p);
  }

  return card;
}

function clusterMatches(m: Match): Match[] {
  if (m.ranges.length <= 1) return [m];
  const chunk = chunks[m.chunkIdx]!;
  const sorted = [...m.ranges].sort((a, b) => a[0] - b[0]);
  const clusters: [number, number][][] = [[sorted[0]!]];
  for (let i = 1; i < sorted.length; i++) {
    const prev = sorted[i - 1]!;
    const cur = sorted[i]!;
    const prevWord = findWordIndex(chunk, prev[1] - 1, false);
    const curWord = findWordIndex(chunk, cur[0], true);
    if (curWord - prevWord <= WINDOW_WORDS * 2) {
      clusters[clusters.length - 1]!.push(cur);
    } else {
      clusters.push([cur]);
    }
  }
  return clusters.map((ranges) => ({ chunkIdx: m.chunkIdx, ranges }));
}

function render(matches: Match[], query: string): void {
  resultsEl.replaceChildren();
  if (matches.length === 0) {
    if (query.length >= MIN_QUERY) {
      statusEl.textContent = "No matches.";
    }
    return;
  }

  const expanded: { chunk: Chunk; ranges: [number, number][] }[] = [];
  for (const m of matches) {
    const chunk = chunks[m.chunkIdx]!;
    for (const sub of clusterMatches(m)) {
      expanded.push({ chunk, ranges: sub.ranges });
      if (expanded.length >= MAX_RESULTS) break;
    }
    if (expanded.length >= MAX_RESULTS) break;
  }

  const total = matches.reduce((acc, m) => acc + clusterMatches(m).length, 0);
  const shown = expanded.length;
  if (total > shown) {
    statusEl.textContent = `Showing first ${shown} of ${total} matches.`;
  } else {
    statusEl.textContent = `${shown} match${shown === 1 ? "" : "es"}.`;
  }

  const frag = document.createDocumentFragment();
  for (const { chunk, ranges } of expanded) {
    frag.appendChild(renderCard(chunk, ranges));
  }
  resultsEl.appendChild(frag);
}

function runSearch(): void {
  const query = input.value.trim();
  if (query.length < MIN_QUERY) {
    resultsEl.replaceChildren();
    statusEl.textContent =
      query.length === 0
        ? `${articles.length} articles loaded. Type to search.`
        : `Type at least ${MIN_QUERY} characters.`;
    return;
  }
  const matches = fuzzyToggle.checked ? fuzzySearch(query) : exactSearch(query);
  render(matches, query);
}

const runSearchDebounced = debounce(runSearch, DEBOUNCE_MS);

input.addEventListener("input", runSearchDebounced);
fuzzyToggle.addEventListener("change", runSearch);

document.addEventListener("keydown", (e) => {
  if (e.key === "/" && document.activeElement !== input) {
    e.preventDefault();
    input.focus();
    input.select();
  } else if (e.key === "Escape" && document.activeElement === input) {
    input.value = "";
    runSearch();
  }
});

load().catch((err) => {
  console.error(err);
  statusEl.textContent = `Failed to load archive: ${err.message}`;
});
