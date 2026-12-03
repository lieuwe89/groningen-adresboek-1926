#!/usr/bin/env python3
"""
Occupation register: replace every entry of a page with the scan reading in its
occupation-register/pagina-NNNN.tsv (made by _pipeline/scripts/occupation_register_scan.py), on a live DB
without a rebuild. The street register's version is street_register_page.py; apply is its apply, with its
rules for hand edits (a page with an override, edit or flag is a STOP unless the .tsv says where each goes).

Why: the extraction read the running head ("Dagelijksche dienst op Sneek, ...") and surnames as occupation
headings and repeated entries (NEXT_STEPS.md, section 21).

  build:  occupation_register_page.py build <db.sqlite> <page.tsv> [...]
          writes <page>.payload.json.gz next to each .tsv; prints what changed and what to look at
  apply:  occupation_register_page.py apply <target.sqlite> <json_dir> <overrides_dir> <tag> <payload.json.gz> [...]
          stdlib, street_register_page.py and cluster_persons.py (copy them next to this script on another host)
  headers: occupation_register_page.py headers <target.sqlite>
          the name and occupation of every person of the section from its entries again; apply does this per
          page, this is for a target applied before apply did (prod, 2026-12-03)
"""
from __future__ import annotations

import csv
import gzip
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "scripts"), str(HERE.parent / "pipeline"), str(HERE)]
from street_register_page import BOOK, LOC, TITLES, apply, norm, person_header, word_ids  # noqa: E402

ADDRESS = ("address_street", "address_street_expanded", "address_number", "address_full", "address_full_normalized")


def read_tsv(path: Path) -> dict:
    """Occupation blocks in reading order; every entry knows its word ids. The file's format is in its head."""
    page = {"stem": BOOK + re.search(r"(\d{4})\.tsv$", path.name).group(1), "blocks": [], "skip": [], "dropped": [],
            "by_hand": {}}
    col = 0
    for row in csv.reader(path.open(encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
        if not row or row[0].startswith("#"):
            continue
        row += [""] * 8  # editors drop trailing tabs
        if row[0] == "!":
            page.update(cols=[[int(x) for x in c.split("-")] for c in row[2].split(",")],
                        skew=float(row[3] or 0), ym=float(row[4] or 0))
        elif row[0] == "@":
            col = int(row[1]) - 1
        elif row[0] == "H":
            _, heading, printed, expanded = row[:4]
            last = page["blocks"][-1] if page["blocks"] else None
            if heading or not last or last.get("occupation_name") != printed:  # no ids, same heading: the list runs on
                page["blocks"].append({"occupation_name": printed, "occupation_name_expanded": expanded or printed,
                                       "heading_word_ids": word_ids(heading), "c": col, "entries": []})
        elif row[0] in ("A", "Z", "X"):  # words of no entry: letter, reference, page furniture
            page["skip"] += word_ids(row[1])
        elif row[0] == "W":  # a word the OCR garbled or missed, by hand: its text and its box on the page
            page["by_hand"][word_ids(row[1])[0]] = (row[2], [int(x) for x in row[3].split(",") if x])
        elif row[0] == "D":  # hand edits on old entries that no row takes over
            page["dropped"] += [int(n) for n in row[1].split(",")]
        elif row[0] == "E":
            _, ids, name, initials, prefix, kind, notes, was = row[:8]
            if not page["blocks"]:
                raise SystemExit(f"{path.name}: entry {name!r} stands under no heading")
            page["blocks"][-1]["entries"].append({
                "c": col, "word_ids": word_ids(ids), "name": name, "initials": initials or None, "name_prefix": prefix or None,
                "entity_type": "organization" if kind == "org" else None, "notes": notes or None,
                "was": [int(n) for n in was.split(",") if n]})
        elif row[0] == "P":  # an advertisement the old reading had as an entry: that entry as it is, on these words
            if not page["blocks"] or page["blocks"][-1].get("keeps") != row[2]:
                page["blocks"].append({"keeps": row[2], "heading_word_ids": [], "c": col, "entries": []})
            page["blocks"][-1]["entries"].append({"c": col, "word_ids": word_ids(row[1]), "keeps": int(row[2]), "was": []})
        else:  # U: someone must look at the scan first
            raise SystemExit(f"{path.name}: unresolved row {row[:3]}")
    return page


def build(db_path: str, *tsvs: str) -> None:
    from apply_admin_fixes import entry_fingerprint, searchable_text
    from reanchor import names_match

    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    totals = Counter()
    for tsv in map(Path, tsvs):
        page = read_tsv(tsv)
        stem = page["stem"]
        # The page's words anew (occupation_register_scan.py): apply puts them in the page JSON.
        with gzip.open(tsv.with_name(tsv.name.replace(".tsv", ".words.json.gz")), "rt", encoding="utf-8") as f:
            new_words = json.load(f)
        words = {w["id"]: w for w in new_words}
        for i, (text, box) in page["by_hand"].items():
            if i not in words:
                words[i] = {"id": i, "conf": 0, "line_id": "line_%04d" % (1 + max(int(w["line_id"][5:]) for w in new_words))}
                new_words.append(words[i])
            words[i].update(text=text, **({"bbox": box} if box else {}))  # no box: only the text was misread
        old = [dict(r) for r in db.execute(
            "SELECT e.* FROM entries e JOIN pages p ON p.id = e.page_id WHERE p.stem = ? ORDER BY e.entry_index",
            (stem,))]
        seen = {r["entry_index"]: {"index": r["entry_index"], "fingerprint": r["fingerprint"], "edited_at": r["edited_at"]}
                for r in old}
        # What the old reading said of a surname on this page (it often left the initials out), for the count
        # of what changes. "Aardappelen engros" was the same heading as "Aardappelen engros. (Kooplieden in)".
        same = lambda a, b: bool(a and b) and (a in b or b in a)
        was_under: dict[str, set[str]] = {}
        for r in old:
            was_under.setdefault(norm(r["name"]), set()).add(norm(r["occupation"]))

        def column(c: int, ids: list[str]) -> list[int] | None:
            """The x range of column c at the height of these words: the pages lean."""
            if not ids:
                return None
            shift = page["skew"] * (sum(words[i]["bbox"][1] for i in ids) / len(ids) - page["ym"])
            lo, hi = page["cols"][c]
            return [round(lo + shift) - 4, round(hi + shift) + 4]

        def printed_address(e: dict) -> dict:
            """A few lists print an address behind the name ("Bank-Associatie (Kant. Gron. Guldenstr. 24)"). The old
            reading linked those to a pand, and gave other entries an address that is not printed: an entry keeps
            the address and the pand of the old entry of that name when its own words hold that house number."""
            digits = set(re.findall(r"\d+", " ".join(words[i]["text"] for i in e["word_ids"])))
            name = norm(e["name"])
            for r in old:
                number, was = re.findall(r"\d+", r["address_number"] or ""), norm(r["name"])
                if r["pand_id"] and number and set(number) <= digits and len(was) > 3 and (was in name or name in was):
                    return {k: r[k] for k in (*ADDRESS, *LOC)}
            return {k: None for k in (*ADDRESS, "pand_id")}

        used, rows, blocks, stats = [], [], [], Counter()
        for b in page["blocks"]:
            if "keeps" in b:  # the block of an advertisement: its heading was the old entry's occupation
                kept = old[int(b["keeps"])]
                b.update(occupation_name=kept["occupation"], occupation_name_expanded=kept["occupation_expanded"])
            block = {"occupation_name": b["occupation_name"], "occupation_name_expanded": b["occupation_name_expanded"],
                     "heading_word_ids": b["heading_word_ids"], "continued_from_previous": not b["heading_word_ids"],
                     "col": column(b["c"], b["heading_word_ids"]), "entries": []}
            for e in b["entries"]:
                if "keeps" in e:
                    kept = old[e.pop("keeps")]
                    e.update({k: kept[k] for k in ("name", "initials", "name_prefix", "name_prefix_expanded", "entity_type",
                                                   "notes", "phone", *ADDRESS, *LOC)}, col=[0, 10 ** 6])  # runs over the columns
                    e.pop("c")
                else:
                    prefix = e["name_prefix"]
                    e.update(name_prefix_expanded=prefix and " ".join(TITLES.get(norm(t), t) for t in prefix.split()),
                             phone=None, col=column(e.pop("c"), e["word_ids"]), **printed_address(e))
                    stats["address kept"] += bool(e["pand_id"])
                    if e["pand_id"]:  # and its person: an organization gets none, and the pand ties it to its
                        e["entity_type"] = None  # entry in the name register
                e.update(occupation=b["occupation_name"], occupation_expanded=b["occupation_name_expanded"],
                         name_word_ids=e["word_ids"], address_word_ids=[])
                e["searchable_text"] = searchable_text(e)
                e["fingerprint"] = entry_fingerprint(e)
                e["uid"] = f"{stem}:{len(rows):04d}"
                e["was"] = [seen[n] for n in e["was"]]
                used += e["word_ids"]
                if names_match(e, words) is False:  # None: a name without a word of four letters
                    stats["name not under its box"] += 1
                    print(f"  check {e['uid']}: {e['name']} ({e['initials']})  <-  "
                          f"{' '.join(words[i]['text'] for i in e['word_ids']) or '(no words)'}")
                before = was_under.get(norm(e["name"]))
                stats["new"] += before is None
                stats["other occupation"] += before is not None and not any(same(o, norm(e["occupation"])) for o in before)
                rows.append(e)
                block["entries"].append(e)
            blocks.append(block)

        # Self-check: every OCR word of the page sits in exactly one entry, heading or skipped row.
        used += page["skip"] + [w for b in blocks for w in b["heading_word_ids"]]
        twice = sorted(w for w, n in Counter(used).items() if n > 1)
        missing, unknown = sorted(set(words) - set(used)), sorted(set(used) - set(words))
        if twice or missing or unknown:
            raise SystemExit(f"{tsv.name}: words in two rows {twice}, in no row {missing}, not on the page {unknown}")
        now_under: dict[str, set[str]] = {}
        for r in rows:
            now_under.setdefault(norm(r["name"]), set()).add(norm(r["occupation"]))
        stats["old wrong"] = sum(not any(same(norm(r["occupation"]), o) for o in now_under.get(norm(r["name"]), ()))
                                 for r in old)
        repeats = sum(n - 1 for n in Counter((r["name"], r["initials"], r["name_prefix"], r["occupation"])
                                             for r in rows).values() if n > 1)

        payload = {"stem": stem, "columns": {}, "occupations": blocks, "rows": rows, "buildings": {}, "words": new_words,
                   "dropped": [seen[n] for n in page["dropped"]]}
        out = tsv.with_name(tsv.name.replace(".tsv", ".payload.json.gz"))
        with gzip.GzipFile(out, "wb", mtime=0) as f:  # mtime 0: the same payload gives the same file
            f.write(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        print(f"{stem}: {len(old)} -> {len(rows)} entries under {len(blocks)} headings. Old: {stats['old wrong']} "
              f"under a heading the page does not give that surname. New: {stats['other occupation']} under another "
              f"heading than the surname had, {stats['new']} surnames not read before, {repeats} repeated under one "
              f"heading, {stats['name not under its box']} whose words do not spell the name, {stats['address kept']} "
              f"keep a printed address and its pand ({sum(1 for r in old if r['pand_id'])} had one)")
        totals.update(stats, entries=len(rows), old=len(old))
    print(dict(totals))


def headers(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    with conn:
        pids = [r[0] for r in conn.execute(
            "SELECT DISTINCT e.person_id FROM entries e JOIN pages p ON p.id = e.page_id "
            "WHERE p.section = 'occupation_register' AND e.person_id IS NOT NULL")]
        for pid in pids:
            person_header(conn, pid)
    print(f"{len(pids)} persons of the occupation register: name and occupation from their entries")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "headers":
        headers(sys.argv[2])
    elif len(sys.argv) >= 4 and sys.argv[1] == "build":
        build(*sys.argv[2:])
    elif len(sys.argv) >= 7 and sys.argv[1] == "apply":
        apply(*sys.argv[2:])
    else:
        sys.exit(__doc__)
