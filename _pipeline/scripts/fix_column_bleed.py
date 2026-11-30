#!/usr/bin/env python3
"""
1926: drop words from a neighbouring column out of street-register entries,
in the page JSONs and in SQLite, without re-running the LLM or re-aligning
(re-aligning from llm_raw would undo later JSON fixes).

Only word id lists and bboxes of changed entries are touched. A DB row is
skipped when its word_ids no longer match the JSON (index drift); entry_bbox
is left alone when an override pins it. Stdlib only, so it runs on the VPS:

  python3 fix_column_bleed.py --json-dir /srv/data/groningen-1926/json \
      --db /srv/data/groningen-1926/adresboek.sqlite \
      --overrides-dir /srv/data/groningen-1926/overrides [--write]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
from columns import drop_other_column_words, line_x1_by_word  # noqa: E402

ID_TO_BBOX = {"word_ids": "entry_bbox", "name_word_ids": "name_bbox", "address_word_ids": "address_bbox"}


def jdumps(value) -> str | None:
    """As build_db.jdumps: NULL stays NULL."""
    return None if value is None else json.dumps(value, ensure_ascii=False)


def bbox(ids: list[str], words: dict, line_y: dict) -> list[int] | None:
    """Same as align.resolve_bbox_for_word_ids: x from the words, y snapped to their lines."""
    ws = [words[w] for w in ids if w in words]
    if not ws:
        return None
    lines = [line_y[w["line_id"]] for w in ws]
    return [min(w["bbox"][0] for w in ws), min(y[0] for y in lines),
            max(w["bbox"][2] for w in ws), max(y[1] for y in lines)]


def fix_page(page: dict) -> list[tuple[int, dict, dict]]:
    """Fix street-register entries in place. Returns (index, entry, old id lists) per changed entry."""
    words = {w["id"]: w for w in page.get("words", [])}
    line_x1 = line_x1_by_word((w["id"], w["bbox"][0], w["line_id"]) for w in words.values())
    line_y: dict[str, list[int]] = {}
    for w in words.values():
        y = line_y.setdefault(w["line_id"], [w["bbox"][1], w["bbox"][3]])
        y[0], y[1] = min(y[0], w["bbox"][1]), max(y[1], w["bbox"][3])
    width = page["dimensions"]["width"]
    changed = []
    idx = 0  # same order as json_export._collect_entries_for_index -> stable_id
    for street in page.get("streets", []):
        for entry in street.get("entries", []):
            old = {f: list(entry.get(f) or []) for f in ID_TO_BBOX}
            if drop_other_column_words(entry, line_x1, width):
                for f, b in ID_TO_BBOX.items():
                    if entry.get(f) != old[f]:
                        entry[b] = bbox(entry[f], words, line_y)
                changed.append((idx, entry, old))
            idx += 1
    return changed


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json-dir", type=Path, required=True)
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--overrides-dir", type=Path, required=True)
    ap.add_argument("--write", action="store_true", help="without it: dry run")
    args = ap.parse_args()

    con = sqlite3.connect(args.db)
    n_pages = n_entries = n_db = n_drift = n_pinned = 0
    for path in sorted(args.json_dir.glob("*.json")):
        page = json.loads(path.read_text(encoding="utf-8"))
        if page.get("section") != "street_register":
            continue
        changed = fix_page(page)
        if not changed:
            continue
        stem = path.stem
        ov_path = args.overrides_dir / f"{stem}.json"
        overrides = json.loads(ov_path.read_text(encoding="utf-8")) if ov_path.exists() else {}
        n_pages += 1
        n_entries += len(changed)
        for idx, entry, old in changed:
            sid = f"{stem}:{idx}"
            row = con.execute("SELECT word_ids FROM entries WHERE stable_id = ?", (sid,)).fetchone()
            if not row or json.loads(row[0] or "[]") != old["word_ids"]:
                n_drift += 1
                print(f"  skip DB {sid}: word_ids differ from JSON")
                continue
            cols = list(ID_TO_BBOX) + [b for b in ID_TO_BBOX.values()]
            if (overrides.get(sid) or {}).get("bbox"):
                cols.remove("entry_bbox")
                n_pinned += 1
            con.execute(
                f"UPDATE entries SET {', '.join(f'{c} = ?' for c in cols)} WHERE stable_id = ?",
                [jdumps(entry.get(c)) for c in cols] + [sid],
            )
            n_db += 1
        if args.write:
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(page, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
    if args.write:
        con.commit()
    print(f"{'WROTE' if args.write else 'DRY RUN'}: {n_entries} entries on {n_pages} pages; "
          f"DB rows {n_db} (entry_bbox pinned by override: {n_pinned}), skipped for drift: {n_drift}")


if __name__ == "__main__":
    main()
