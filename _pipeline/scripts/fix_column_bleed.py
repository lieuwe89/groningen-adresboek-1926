#!/usr/bin/env python3
"""
1926: drop words that do not belong to an entry (a line from a neighbouring
column, a stray word elsewhere on the page) out of its id lists and boxes, in
the page JSONs and in SQLite, without re-running the LLM or re-aligning
(re-aligning from llm_raw would undo later JSON fixes). Then moves an entry whose
words do not spell its name to the one place on the page that does (reanchor.py).
Idempotent: run until a run changes nothing (a fixed entry can free a place).

shortcut: drop_far_lines runs here on the exported JSON, not in pipeline/align.py;
hook it in there (next to drop_other_column_words) when the alignment stage is re-run.

Only word id lists and bboxes of changed entries are touched, one transaction
per page. A page is skipped when a row's word_ids no longer match the JSON
(another script is rewriting it); entry_bbox is left alone when an override pins it. Stdlib only, so it runs on the VPS:

  python3 fix_column_bleed.py --json-dir /srv/data/groningen-1926/json \
      --db /srv/data/groningen-1926/adresboek.sqlite \
      --overrides-dir /srv/data/groningen-1926/overrides [--sections name_register ...] [--write]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
from columns import AD_TYPE, BLOWN_UP, BODY_TYPE, NAME_COLUMN_WINDOW, _name_in_capitals, drop_far_lines, drop_lines_of_others  # noqa: E402
from reanchor import candidates, names_match, norm, pick, rows_of, split_ids  # noqa: E402

ID_TO_BBOX = {"word_ids": "entry_bbox", "name_word_ids": "name_bbox", "address_word_ids": "address_bbox"}


def jdumps(value) -> str | None:
    """As build_db.jdumps: NULL stays NULL."""
    return None if value is None else json.dumps(value, ensure_ascii=False)


def bbox(ids: list[str], words: dict, line_y: dict | None) -> list[int] | None:
    """Same as align.resolve_bbox_for_word_ids: x from the words, y snapped to their lines.
    line_y None: y from the words too (an OCR line may hold two printed rows)."""
    ws = [words[w] for w in ids if w in words]
    if not ws:
        return None
    lines = [line_y[w["line_id"]] if line_y else w["bbox"][1::2] for w in ws]
    return [min(w["bbox"][0] for w in ws), min(y[0] for y in lines),
            max(w["bbox"][2] for w in ws), max(y[1] for y in lines)]


def too_big(b: list[int] | None, section: str, width: int, height: int) -> bool:
    """The size check: higher than 5% of the page, or wider than a column."""
    return bool(b) and (b[3] - b[1] > 0.05 * height or b[2] - b[0] > (0.4 if section == "street_register" else 0.55) * width)


def is_ad(entry: dict, words: dict, word_height: float) -> bool:
    """An advertisement: name in capitals or type well over body size. Its box is rightly big."""
    # half the words, not one: a timetable or a name row under a big heading has one big word too (pages 0033, 0040, 0224)
    sizes = [words[w]["bbox"][3] - words[w]["bbox"][1] > AD_TYPE * word_height for w in entry.get("word_ids") or [] if w in words]
    return _name_in_capitals(entry) or (bool(sizes) and 2 * sum(sizes) >= len(sizes))


def page_entries(page: dict) -> list[dict]:
    """Same order as json_export._collect_entries_for_index -> stable_id."""
    section = page.get("section")
    if section == "name_register":
        return page.get("entries") or []
    if section == "street_register":
        return [e for s in page.get("streets") or [] for e in s.get("entries") or []]
    if section == "occupation_register":
        return [e for o in page.get("occupations") or [] for e in o.get("entries") or []]
    if section == "institutional":
        return page.get("entities") or []
    return []


def fix_page(page: dict, fields: list[dict] | None = None) -> list[tuple[int, dict, dict]]:
    """Fix entries in place. fields: per entry, the fields an override sets (the text the site shows).
    Returns (index, entry, old id lists) per changed entry."""
    words = {w["id"]: w for w in page.get("words", [])}
    if not words:
        return []
    section = page.get("section")
    word_height = min(statistics.median(w["bbox"][3] - w["bbox"][1] for w in words.values()),
                      BODY_TYPE * page["dimensions"]["height"])
    line_y: dict[str, list[int]] = {}
    for w in words.values():
        y = line_y.setdefault(w["line_id"], [w["bbox"][1], w["bbox"][3]])
        y[0], y[1] = min(y[0], w["bbox"][1]), max(y[1], w["bbox"][3])
    width = page["dimensions"]["width"]
    entries = page_entries(page)
    olds = [{f: list(e.get(f) or []) for f in ID_TO_BBOX} for e in entries]
    if section != "institutional":  # OCR words are whole table cells there; the rule then drops an entity's own name
        drop_lines_of_others(entries, words)
    changed = []
    for idx, (entry, old) in enumerate(zip(entries, olds)):
        # Not drop_other_column_words: it ran on 2026-11-28, and on pages read again since
        # it drops continuation lines (an OCR line across two columns starts in the wrong one).
        drop_far_lines(entry, words, width, word_height, NAME_COLUMN_WINDOW if section == "name_register" else None)
    height = page["dimensions"]["height"]
    fields = fields or [{}] * len(entries)
    big = [too_big(bbox(e.get("word_ids") or [], words, line_y), section, width, height)
           and not is_ad(e, words, word_height) for e in entries]
    # street register: OCR lines run over two columns; institutional: ids shifted by a few words.
    # Old words there would drag the neighbour in.
    moved = reanchor_page(entries, words, word_height, fields,
                          section not in ("street_register", "institutional"), section == "institutional", big)
    for idx in list(moved):  # a found place must not give a box the size check flags
        if too_big(bbox(entries[idx]["word_ids"], words, None), section, width, height):
            entries[idx].update({f: list(olds[idx][f]) for f in ID_TO_BBOX})
            moved.discard(idx)
    for idx, entry in enumerate(entries):  # oversized, on someone else's text, nowhere to go: no box beats a wrong one
        if (idx not in moved and too_big(bbox(entry.get("word_ids") or [], words, line_y), section, width, height)
                and not is_ad(entry, words, word_height) and names_match({**entry, **fields[idx]}, words) is False):
            entry.update({f: [] for f in ID_TO_BBOX})
    for idx in moved:  # words a moved entry took leave an oversized box (its own name kept) that also held them
        took = set(entries[idx]["word_ids"])
        for j, other in enumerate(entries):
            if j != idx and big[j] and took & set(other.get("word_ids") or []):
                for f in ID_TO_BBOX:
                    other[f] = [w for w in other.get(f) or [] if w not in took]
    for idx, (entry, old) in enumerate(zip(entries, olds)):
        changed_fields = [f for f in ID_TO_BBOX if (entry.get(f) or []) != old[f]]
        for f in changed_fields:
            entry[ID_TO_BBOX[f]] = bbox(entry[f], words, None if idx in moved else line_y)
        if changed_fields:
            changed.append((idx, entry, old))
    return changed


def reanchor_page(entries: list[dict], words: dict, word_height: float, fields: list[dict], merge_old: bool,
                  institutional: bool = False, big: list[bool] | None = None) -> set[int]:
    """Move entries whose words do not spell their name to the one place on the page that does.
    Returns the indexes moved."""
    shown = [{**e, **f} for e, f in zip(entries, fields)]
    ok = [names_match(e, words) for e in shown]
    # A box over five lines or more ran over its neighbours: it is wrong even when it holds the name,
    # and must not keep their words from them.
    def blown_up(e: dict) -> bool:
        ws = [words[w] for w in e.get("word_ids") or [] if w in words]
        # all words, not half: an advert mixes type sizes, and half would shrink BURMANN's to one word
        return (len({w["line_id"] for w in ws}) >= BLOWN_UP and not _name_in_capitals(e)
                and all(w["bbox"][3] - w["bbox"][1] <= AD_TYPE * word_height for w in ws))  # an advertisement is big
    # institutional: a paragraph (a board, a charity's purpose) is rightly five lines or more
    blown = [blown_up(e) and not institutional for e in shown]
    ok = [False if b and good else good for good, b in zip(ok, blown)]
    big = big or [False] * len(entries)  # an oversized box holds no words: it ran over its neighbours
    rows = rows_of(words, word_height)
    moved = set()
    # A second reading of an entry printed once (Hofman (J.), Werkman, Dolhuisgang 166 four times on
    # page 0289) shares the box of the reading that holds its line.
    key = lambda e: tuple(norm(e.get(f)) for f in ("name", "initials", "occupation", "address_street", "address_number"))
    for i, e in enumerate(shown):  # not institutional: one person sits on several boards
        if ok[i] is False and not institutional:
            twin = next((j for j, o in enumerate(shown) if ok[j] and not big[j] and key(o) == key(e)), None)
            if twin is not None:
                entries[i].update({f: list(entries[twin].get(f) or []) for f in ID_TO_BBOX})
                moved.add(i)
    # A right box holds only the place its own name points to: a line it took too is free.
    def core(i: int) -> set[str]:
        own = set(entries[i].get("word_ids") or [])
        if institutional:  # a board's names carry no own place to point to
            return own
        best = sorted(candidates(shown[i], rows, word_height), key=lambda c: -c[0])
        return set(best[0][1]) if best and set(best[0][1]) <= own and best[0][0] >= 2 else own
    taken = set().union(*[core(i) for i, (good, b) in enumerate(zip(ok, big)) if good is not False and not b])
    picks = {i: pick(e, rows, word_height, taken, merge_old and not blown[i] and not big[i])
             for i, (e, good) in enumerate(zip(shown, ok)) if good is False and i not in moved}
    claims: dict[str, int] = {}
    for got in picks.values():
        for w in got or []:
            claims[w] = claims.get(w, 0) + 1
    for i, got in picks.items():
        if not got or any(claims[w] > 1 for w in got):  # two entries want the same words: neither gets them
            continue
        if not names_match({**shown[i], "word_ids": got}, words):  # a firm name found by one of its words only
            continue
        # a right box that held these words gives them up, and must still spell its own name
        holders = [j for j, good in enumerate(ok) if j != i and good is not False and not big[j]
                   and set(got) & set(entries[j].get("word_ids") or [])]
        if any(names_match({**shown[j], "word_ids": [w for w in entries[j]["word_ids"] if w not in got]}, words) is False
               for j in holders):
            continue
        for j in holders:
            for f in ID_TO_BBOX:
                entries[j][f] = [w for w in entries[j].get(f) or [] if w not in got]
            moved.add(j)  # its box shrinks: y from its words
        entries[i]["word_ids"] = got
        entries[i]["name_word_ids"], entries[i]["address_word_ids"] = split_ids(shown[i], got, words)
        moved.add(i)
    return moved


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json-dir", type=Path, required=True)
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--overrides-dir", type=Path, required=True)
    ap.add_argument("--sections", nargs="+", help="only these sections (default: every register)")
    ap.add_argument("--write", action="store_true", help="without it: dry run")
    args = ap.parse_args()

    con = sqlite3.connect(args.db) if args.write else sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    n_pages = n_entries = n_drift = n_pinned = 0
    for path in sorted(args.json_dir.glob("*.json")):
        page = json.loads(path.read_text(encoding="utf-8"))
        if args.sections and page.get("section") not in args.sections:
            continue
        stem = path.stem
        ov_path = args.overrides_dir / f"{stem}.json"
        overrides = json.loads(ov_path.read_text(encoding="utf-8")) if ov_path.exists() else {}
        fields = [(overrides.get(f"{stem}:{i}") or {}).get("fields") or {} for i in range(len(page_entries(page)))]
        changed = fix_page(page, fields)
        if not changed:
            continue
        rows = []
        for idx, entry, old in changed:
            sid = f"{stem}:{idx}"
            row = con.execute("SELECT word_ids FROM entries WHERE stable_id = ?", (sid,)).fetchone()
            if not row or json.loads(row[0] or "[]") != old["word_ids"]:
                rows = None
                break
            cols = list(ID_TO_BBOX) + [b for b in ID_TO_BBOX.values()]
            if (overrides.get(sid) or {}).get("bbox"):
                cols.remove("entry_bbox")
                n_pinned += 1
            rows.append((f"UPDATE entries SET {', '.join(f'{c} = ?' for c in cols)} WHERE stable_id = ?",
                         [jdumps(entry.get(c)) for c in cols] + [sid]))
        if rows is None:  # JSON and DB disagree: someone else is rewriting this page, leave both alone
            n_drift += 1
            print(f"  skip page {stem}: word_ids in the DB differ from the JSON")
            continue
        n_pages += 1
        n_entries += len(changed)
        if args.write:
            with con:
                for sql, params in rows:
                    con.execute(sql, params)
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(page, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
    print(f"{'WROTE' if args.write else 'DRY RUN'}: {n_entries} entries on {n_pages} pages "
          f"(entry_bbox pinned by override: {n_pinned}); pages skipped for drift: {n_drift}")


if __name__ == "__main__":
    main()
