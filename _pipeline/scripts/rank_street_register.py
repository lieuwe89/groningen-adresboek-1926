#!/usr/bin/env python3
"""
Rank the street-register pages by extraction damage, worst first. Reads only.

  python3 rank_street_register.py <adresboek.sqlite> <json_dir> <overrides_dir> [out.tsv]

Per page, from the DB entries (what the site shows) against the OCR words of the page JSON:
  uncov     body words in no entry and no heading (a dropped column shows here)
  dup       words that sit in more than one entry, plus entries that repeat (street, number, name, initials)
  nostreet  entries without a street or under a page-header text read as a street
  desc      house-number descents beyond the one odd -> even turn a street may have
  cN e/l    per column: DB entries / OCR lines (an entry takes one line, sometimes two)
  exp       entries the page should have: body words / 4.85 (the three pages rewritten by hand have 4.8-5.0)
  score     entries estimated wrong: the larger of uncov / 4.85 and exp - distinct entries, + dup + nostreet + desc
  blocked   the page has an override, an edit or a flag: a positional rewrite would move that work
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

BAD_STREET = re.compile(r"STOOMBOOT|Dagelijksche|MAATSCHAPPIJ|^\W*\d*\W*$")
WORDS_PER_ENTRY = 4.85


def wid(x) -> str:
    return x if isinstance(x, str) else f"w_{x:04d}"


def gutters(x1s: list[int], width: int) -> list[int]:
    """The two widest x ranges in the middle of the page where no word ends: the column gutters."""
    xs = sorted(x for x in x1s if 0.2 * width < x < 0.85 * width)
    gaps = sorted(((b - a, (a + b) // 2) for a, b in zip(xs, xs[1:])), reverse=True)[:2]
    return sorted(g[1] for g in gaps) if len(gaps) == 2 else [width // 3, 2 * width // 3]


def column(x: float, gut: list[int]) -> int:
    return sum(x > g for g in gut)


def measure(db: sqlite3.Connection, page_path: Path, overrides_dir: Path) -> dict:
    page = json.loads(page_path.read_text(encoding="utf-8"))
    stem = page_path.stem
    rows = [dict(r) for r in db.execute(
        "SELECT e.* FROM entries e JOIN pages p ON p.id = e.page_id WHERE p.stem = ? ORDER BY entry_index", (stem,))]
    words = page["words"]
    # Some pages carry a header or footer whose box or word list spans the whole page: ignore those.
    furn = {k: v for k in ("header", "footer") if (v := page.get(k)) and v.get("bbox")
            and v["bbox"][3] - v["bbox"][1] < 150 and len(v.get("word_ids") or []) <= 25}
    top = furn["header"]["bbox"] if "header" in furn else [0, 0, 0, 0]
    bottom = furn["footer"]["bbox"] if "footer" in furn else [0, 10 ** 6, 0, 10 ** 6]
    furniture = {wid(w) for v in furn.values() for w in v.get("word_ids") or []}
    body = [w for w in words if w["id"] not in furniture and top[3] <= w["bbox"][1] and w["bbox"][3] <= bottom[1]]
    headings = {wid(w) for s in page["streets"] for w in s.get("street_heading_word_ids") or []}

    used = Counter(w for r in rows for w in json.loads(r["word_ids"] or "[]"))
    uncov = [w for w in body if w["id"] not in used and w["id"] not in headings]
    dup_words = sum(1 for n in used.values() if n > 1)
    keys = Counter((r["address_street"], r["address_number"], r["name"], r["initials"]) for r in rows)
    dup_entries = sum(n - 1 for n in keys.values() if n > 1)
    nostreet = sum(1 for r in rows if BAD_STREET.search(r["address_street"] or ""))

    desc, prev_street, prev_num, turns = 0, None, None, 0
    for r in rows:
        m = re.match(r"\d+", r["address_number"] or "")
        if r["address_street"] != prev_street:
            prev_street, prev_num, turns = r["address_street"], None, 0
        if m:
            n = int(m.group())
            if prev_num is not None and n < prev_num:
                turns += 1
                desc += turns > 1
            prev_num = n

    # Words carry the box of their line with their own right edge: a line's columns are those of its word ends.
    gut = gutters([w["bbox"][2] for w in body], page["dimensions"]["width"])
    lines = Counter()
    for line_id, col in {(w["line_id"], column(w["bbox"][2] - 5, gut)) for w in body}:
        lines[col] += 1
    ents = Counter()
    for r in rows:
        b = json.loads(r["entry_bbox"] or "null")
        if b:
            ents[column((b[0] + min(b[2], b[0] + 500)) / 2, gut)] += 1

    ov = overrides_dir / f"{stem}.json"
    n_ov = len(json.loads(ov.read_text(encoding="utf-8"))) if ov.exists() else 0
    edited = sum(1 for r in rows if r["edited_at"] or r["flag_verified"] or r["flag_needs_review"]
                 or r["flag_bbox_unreliable"])
    exp = len(body) / WORDS_PER_ENTRY
    score = (max(len(uncov) / WORDS_PER_ENTRY, exp - (len(rows) - dup_entries), 0)
             + max(dup_entries, dup_words / WORDS_PER_ENTRY) + nostreet + desc)
    return {"stem": stem[-4:], "page": page.get("page_number"), "entries": len(rows),
            "linked": sum(1 for r in rows if r["pand_id"]), "body": len(body), "exp": round(exp), "uncov": len(uncov),
            "dup_words": dup_words, "dup_entries": dup_entries, "nostreet": nostreet, "desc": desc,
            **{f"c{c + 1}": f"{ents[c]}/{lines[c]}" for c in range(3)},
            "score": round(score), "blocked": f"ov{n_ov}+ed{edited}" if n_ov or edited else ""}


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    db = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    stems = [r[0] for r in db.execute("SELECT stem FROM pages WHERE section = 'street_register' ORDER BY stem")]
    out = sorted((measure(db, Path(sys.argv[2]) / f"{s}.json", Path(sys.argv[3])) for s in stems),
                 key=lambda m: -m["score"])
    text = "\n".join(["\t".join(out[0])] + ["\t".join(str(v) for v in m.values()) for m in out])
    if len(sys.argv) > 4:
        Path(sys.argv[4]).write_text(text + "\n", encoding="utf-8")
    print(text)
