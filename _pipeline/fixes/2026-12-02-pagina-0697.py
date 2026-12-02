#!/usr/bin/env python3
"""
Street register p. 693 (1769_19525-1926_0697): replace every entry of the page
with the scan reading in 2026-12-02-pagina-0697.tsv, on a live DB without a rebuild.
Same script as the one for page 0698 (p. 694); only the page constants differ.

Why: the extraction kept 39 entries where the page has 147. It dropped Kerklaan
2-40 and 66-118 and Kerkstraat (Helpman) 1-17 and 12-46a, left Kerklaan 107b-127
without a street, filed Kerklaan 42-64 under Kerkstraat (Helpman) and
Kerkstraat (Helpman) 2-10 under Klaverpad, and missed Klaverpad 1 and 3.

stable_id is positional, so the entries get a new meaning. That is only safe
while nobody edited the page: apply stops if the target has an override, an
edit or a flag on it.

  build:  python3 2026-12-02-pagina-0697.py build <local.sqlite> <buildings.geojson> <page.json> <payload.json>
  apply:  python3 2026-12-02-pagina-0697.py apply <target.sqlite> <json_dir> <overrides_dir> <payload.json>   (stdlib and cluster_persons.py)
"""
from __future__ import annotations

import csv
import json
import shutil
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The person comparison of the whole book. On another host: copy cluster_persons.py next to this script.
sys.path[:0] = [str(HERE.parent / "scripts"), str(HERE)]
from cluster_persons import same_person, split_title  # noqa: E402
STEM = "1769_19525-1926_0697"
TSV = HERE / "2026-12-02-pagina-0697.tsv"
COLUMN_X = {1: (70, 612), 2: (616, 1146), 3: (1150, 1680)}  # px on the scan, between the gutters
LOC = ("lat", "lng", "geocode_score", "geocode_type", "geocode_matched", "geocode_flags", "pand_id")
# Body lines that belong to no entry: "Loopt van ... tot ..." under a heading.
SUBTITLE_WORDS = "492-495,501-502,638-640,672-674,689-690"
# Words the OCR read twice (34 Driesens, Fa. B. van Dijk, Wed. G. Roggen, O. Velzing),
# and the number 72, which the book prints without a resident.
NO_ENTRY_WORDS = "417-424,691-693,704-705,77"


def word_ids(spec: str) -> list[str]:
    out = []
    for part in filter(None, spec.split(",")):
        a, _, b = part.partition("-")
        out += [f"w_{i:04d}" for i in range(int(a), int(b or a) + 1)]
    return out


def bbox(words: dict, ids: list[str], col: int) -> list[int] | None:
    """Union of the word boxes, cut to the column: OCR lines run across the gutter."""
    if not ids:
        return None
    boxes = [words[i]["bbox"] for i in ids]
    lo, hi = COLUMN_X[col]
    return [max(lo, min(b[0] for b in boxes)), min(b[1] for b in boxes),
            min(hi, max(b[2] for b in boxes)), max(b[3] for b in boxes)]


def read_tsv() -> list[dict]:
    """Street blocks in reading order; every entry knows its column and word ids."""
    streets, col = [], 1
    for row in csv.reader(TSV.open(encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
        if not row or row[0].startswith("#"):
            continue
        row += [""] * 9  # editors drop trailing tabs
        if row[0] == "@":
            col = int(row[1])
        elif row[0] == "S":
            _, heading, name, expanded, near = row[:5]
            streets.append({"street_name": name, "street_name_expanded": expanded, "near": near,
                            "col": col, "heading": word_ids(heading), "entries": []})
        else:
            _, num, text, number, initials, name, occ, occ_exp, kind = row[:9]
            streets[-1]["entries"].append({
                "col": col, "address_word_ids": word_ids(num), "name_word_ids": word_ids(text),
                "address_number": number, "initials": initials or None, "name": name,
                "occupation": occ or None, "occupation_expanded": occ_exp or None,
                "entity_type": "organization" if kind == "org" else None})
    return streets


def build(db_path: str, geojson_path: str, page_json: str, payload_path: str) -> None:
    sys.path.insert(0, str(HERE.parent / "scripts"))
    sys.path.insert(0, str(HERE.parent))
    from match_addresses import normalise_street, parse_book_address
    from apply_admin_fixes import entry_fingerprint, searchable_text, twin_location
    from build_db import normalize_address

    streets = read_tsv()
    words = {w["id"]: w for w in json.loads(Path(page_json).read_text(encoding="utf-8"))["words"]}
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    old = {r["address_full_normalized"]: dict(r) for r in db.execute(
        "SELECT e.* FROM entries e JOIN pages p ON p.id = e.page_id WHERE p.stem = ? ORDER BY e.pand_id IS NOT NULL",
        (STEM,))}
    page_ids = {f"{STEM}:{i}" for i in range(400)}

    bag_streets = {normalise_street(s["street_name_expanded"]) for s in streets if not s["near"]}
    index, panden = {}, {}
    for f in json.loads(Path(geojson_path).read_text(encoding="utf-8"))["features"]:
        p, g = f["properties"], f["geometry"]
        for a in p["addresses"]:
            key = normalise_street(a["openbare_ruimte"])
            # Old gemeente Groningen only, as match_addresses.py: Haren has a Kerklaan too.
            if key in bag_streets and "9700" <= (a.get("postcode") or "9700")[:4] <= "9749":
                index.setdefault((key, a["huisnummer"], (a["huisletter"] or "").lower()), p["pand_id"])
        pts = [c for poly in ([g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"])
               for ring in poly for c in ring]
        xs, ys = [c[0] for c in pts], [c[1] for c in pts]
        panden[p["pand_id"]] = {"geometry": json.dumps(g, ensure_ascii=False),
                                "bbox": [min(xs), min(ys), max(xs), max(ys)],
                                "address_count": p.get("address_count", 0), "bouwjaar": p.get("bouwjaar")}

    def expansion(occ: str) -> str:
        """The expansion the book's other entries use most for this abbreviation."""
        row = db.execute(
            "SELECT occupation_expanded FROM entries WHERE rtrim(occupation, '.') = ? AND occupation_expanded <> '' "
            "GROUP BY 1 ORDER BY count(*) DESC LIMIT 1", (occ.rstrip("."),)).fetchone()
        return row[0] if row else occ.rstrip(".")

    def location(street: dict, address_full: str) -> dict:
        norm = normalize_address(address_full)
        if norm in old:  # the entry was on the page already: keep where it is
            return {c: old[norm][c] for c in LOC}
        if not street["near"]:
            parsed = parse_book_address(address_full)
            pid = parsed and (index.get(parsed) or index.get((*parsed[:2], "")))
            if pid:
                w, s, e, n = panden[pid]["bbox"]
                return {"lat": (s + n) / 2, "lng": (w + e) / 2, "geocode_score": None, "geocode_type": "adres",
                        "geocode_matched": address_full, "geocode_flags": "[]", "pand_id": pid}
            twin = twin_location(db, address_full, page_ids)
            if twin:
                return twin
        # shortcut: no pand known, so one point for the whole street, flagged uncertain.
        row = db.execute(
            "SELECT lat, lng, geocode_matched FROM entries WHERE address_street_expanded = ? AND geocode_type = 'weg' "
            "AND lat IS NOT NULL GROUP BY 1, 2 ORDER BY count(*) DESC LIMIT 1",
            (street["near"] or street["street_name_expanded"],)).fetchone()
        return {"lat": row and row[0], "lng": row and row[1], "geocode_score": None,
                "geocode_type": "weg" if row else None, "geocode_matched": row and row[2],
                "geocode_flags": '["uncertain"]', "pand_id": None}

    used, rows, blocks = [], [], []
    for s in streets:
        block = {"street_name": s["street_name"], "street_name_expanded": s["street_name_expanded"],
                 "street_heading_word_ids": s["heading"], "continued_from_previous": not s["heading"],
                 "col": s["col"], "entries": []}
        for e in s["entries"]:
            if e["occupation"] and not e["occupation_expanded"]:
                e["occupation_expanded"] = expansion(e["occupation"])
            e.update(address_street=s["street_name"], address_street_expanded=s["street_name_expanded"],
                     name_prefix=None, name_prefix_expanded=None, phone=None, notes=None,
                     word_ids=e["address_word_ids"] + e["name_word_ids"],
                     address_full=f"{s['street_name_expanded']} {e['address_number']}")
            e["address_full_normalized"] = normalize_address(e["address_full"])
            e["searchable_text"] = searchable_text(e)
            e["fingerprint"] = entry_fingerprint(e)
            e["uid"] = f"{STEM}:{len(rows):04d}"
            used += e["word_ids"]
            ocr = lambda ids: " ".join(words[i]["text"] for i in ids)
            loc = location(s, e["address_full"])
            print(f"{len(rows):3} {ocr(e['address_word_ids']):>6} | {ocr(e['name_word_ids']):44} || "
                  f"{e['address_full']:38} {e['initials'] or '':12} {e['name']:28} "
                  f"{e['occupation_expanded'] or '':32} {loc['pand_id'] or loc['geocode_type']}")
            rows.append({**e, **loc})
            block["entries"].append(e)
        blocks.append(block)

    # Self-check: every body word of the page sits in exactly one entry.
    assert len(used) == len(set(used)), sorted({w for w in used if used.count(w) > 1})
    skip = set(word_ids(SUBTITLE_WORDS + "," + NO_ENTRY_WORDS)) | {w for s in streets for w in s["heading"]}
    body = {w for w in words if 15 <= int(w[2:]) <= 720} - skip
    assert set(used) == body, (sorted(body - set(used)), sorted(set(used) - body))

    pids = {r["pand_id"] for r in rows if r["pand_id"]}
    Path(payload_path).write_text(json.dumps(
        {"stem": STEM, "streets": blocks, "rows": rows, "buildings": {p: panden[p] for p in pids if p in panden}},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"payload: {len(rows)} entries in {len(blocks)} street blocks, "
          f"{sum(1 for r in rows if r['pand_id'])} linked to {len(pids)} panden")


def norm(s) -> str:
    """As cluster_persons.py."""
    return "".join(c.lower() for c in str(s or "") if c.isalnum())


def person_for(conn: sqlite3.Connection, r: dict, page_id: int, before: dict) -> int | None:
    """cluster_persons.py for one entry: same name and initials, and the same
    occupation, address or pand. Organizations get no person (lib/adminDbSync.ts)."""
    if r["entity_type"] or not r["name"]:
        return None
    key = (norm(r["name"]), norm(r["initials"]))
    # same_person reads (id, name, initials, occupation, street, number, pand, name_prefix); the id is not used.
    me = (None, r["name"], r["initials"], r["occupation_expanded"], r["address_street_expanded"],
          r["address_number"], r["pand_id"], r.get("name_prefix"))
    for c in conn.execute(
            "SELECT person_id, name, initials, occupation_expanded, address_street_expanded, address_number, pand_id, "
            "name_prefix FROM entries WHERE name = ? AND person_id IS NOT NULL AND page_id <> ? ORDER BY person_id",
            (r["name"], page_id)):
        # A title is not part of the initials: "Wed. F." here is "F." with prefix "Wed." in the name register.
        if norm(c[1]) == key[0] and split_title(c[2])[0] == split_title(r["initials"])[0] and same_person(c, me):
            return c[0]
    if (*key, norm(r["address_number"])) in before:  # the person this entry had before the rewrite
        return before[(*key, norm(r["address_number"]))]
    return conn.execute(
        "INSERT INTO persons (canonical_name, canonical_occupation, canonical_address, canonical_pand_id, entry_count) "
        "VALUES (?, ?, ?, ?, 0)",
        (" ".join(x for x in (r["initials"], r["name"]) if x), r["occupation_expanded"], r["address_full"],
         r["pand_id"])).lastrowid


def apply(db_path: str, json_dir: str, overrides_dir: str, payload_path: str) -> None:
    payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
    stem, rows = payload["stem"], payload["rows"]
    page_path = Path(json_dir) / f"{stem}.json"
    page = json.loads(page_path.read_text(encoding="utf-8"))
    words = {w["id"]: w for w in page["words"]}
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    page_id = conn.execute("SELECT id FROM pages WHERE stem = ?", (stem,)).fetchone()[0]
    current = [dict(r) for r in conn.execute("SELECT * FROM entries WHERE page_id = ? ORDER BY entry_index", (page_id,))]

    same = lambda rs: [(r["fingerprint"], r["pand_id"]) for r in rs]  # a corrected payload applies again
    if same(current) == same(rows):
        sys.exit("already applied: the page has these entries")
    ov = Path(overrides_dir) / f"{stem}.json"
    touched = [r["stable_id"] for r in current
               if r["edited_at"] or r["flag_verified"] or r["flag_needs_review"] or r["flag_bbox_unreliable"]]
    if touched or (ov.exists() and json.loads(ov.read_text(encoding="utf-8"))):
        sys.exit(f"STOP: someone edited this page; a rewrite would move their work to other entries.\n"
                 f"  edited or flagged in the DB: {touched}\n  overrides file: {ov if ov.exists() else 'none'}")

    # Boxes from the target's own words: prod repaired word boxes after the archive copy.
    for block in payload["streets"]:
        col = block.pop("col")
        block["heading_bbox"] = bbox(words, block["street_heading_word_ids"], col)
        for e in block["entries"]:
            col = e.pop("col")
            e.update(entry_bbox=bbox(words, e["word_ids"], col), name_bbox=bbox(words, e["name_word_ids"], col),
                     address_bbox=bbox(words, e["address_word_ids"], col))
    boxes = [e for block in payload["streets"] for e in block["entries"]]

    backup = Path(f"{db_path}.bak-pre-pagina-0697")
    if not backup.exists():
        with sqlite3.connect(backup) as b:
            conn.backup(b)
        shutil.copy2(page_path, backup.with_name(f"{stem}.json.bak-pre-pagina-0697"))

    cols = [c[1] for c in conn.execute("PRAGMA table_info(entries)")]  # prod may lack a newer column
    before = {(norm(r["name"]), norm(r["initials"]), norm(r["address_number"])): r["person_id"]
              for r in current if r["person_id"]}
    persons = {r["person_id"] for r in current if r["person_id"]}
    pands = {r["pand_id"] for r in current if r["pand_id"]} | {r["pand_id"] for r in rows if r["pand_id"]}
    with conn:
        conn.execute("DELETE FROM cross_references WHERE source_entry_id IN (SELECT id FROM entries WHERE page_id = ?)",
                     (page_id,))
        conn.execute("DELETE FROM entries WHERE page_id = ?", (page_id,))
        for i, (r, e) in enumerate(zip(rows, boxes)):
            r = {**r, "page_id": page_id, "entry_index": i, "stable_id": f"{stem}:{i}",
                 "flag_verified": 0, "flag_needs_review": 0, "flag_bbox_unreliable": 0, "edited_at": None}
            for k in ("entry_bbox", "name_bbox", "address_bbox", "word_ids", "name_word_ids", "address_word_ids"):
                r[k] = None if e[k] is None else json.dumps(e[k], ensure_ascii=False)
            r["person_id"] = person_for(conn, r, page_id, before)
            persons.add(r["person_id"])
            keep = [c for c in cols if c in r]
            conn.execute(f"INSERT INTO entries ({', '.join(keep)}) VALUES ({', '.join('?' * len(keep))})",
                         [r[c] for c in keep])
        for pid in persons - {None}:
            conn.execute("UPDATE persons SET entry_count = (SELECT count(*) FROM entries WHERE person_id = ?) "
                         "WHERE id = ?", (pid, pid))
            addrs = conn.execute("SELECT DISTINCT address_full, pand_id FROM entries WHERE person_id = ?",
                                 (pid,)).fetchall()
            if len(addrs) == 1:  # header follows the entries when they agree, as apply_admin_fixes.py
                conn.execute("UPDATE persons SET canonical_address = ?, canonical_pand_id = ? WHERE id = ?",
                             (*addrs[0], pid))
        marks = ",".join("?" * len(persons))  # only persons this page touched
        gone = conn.execute(f"DELETE FROM persons WHERE entry_count = 0 AND id IN ({marks})", [*persons]).rowcount
        for pid in pands:
            b = payload["buildings"].get(pid)
            if b:
                w, s, e, n = b["bbox"]
                conn.execute(
                    """INSERT OR IGNORE INTO buildings
                       (pand_id, geometry, bbox_west, bbox_south, bbox_east, bbox_north,
                        centroid_lat, centroid_lng, address_count, entry_count, bouwjaar)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
                    (pid, b["geometry"], w, s, e, n, (s + n) / 2, (w + e) / 2, b["address_count"], b["bouwjaar"]))
            conn.execute("UPDATE buildings SET entry_count = (SELECT count(*) FROM entries WHERE pand_id = ?) "
                         "WHERE pand_id = ?", (pid, pid))
        # The first payload (f7d2ea7) added panden of the Kerklaan in Haren (gemeente code 0017); drop them again.
        conn.execute(f"DELETE FROM buildings WHERE entry_count = 0 AND pand_id LIKE '0017%' "
                     f"AND pand_id IN ({','.join('?' * len(pands))})", [*pands])
        conn.execute("INSERT INTO entries_fts(entries_fts) VALUES ('rebuild')")

    page["streets"] = payload["streets"]
    last = payload["streets"][-1]
    page["_last_street_reading_order"] = {k: last[k] for k in ("street_name", "street_name_expanded")}
    for k in ("_street_register_reassigned", "_street_register_orphans"):  # counts of the old extraction
        page.pop(k, None)
    tmp = page_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(page, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(page_path)
    print(f"page {stem}: {len(current)} -> {len(rows)} entries, {len(persons - {None})} persons touched, "
          f"{gone} empty persons removed, {len(pands)} buildings recounted; backup {backup}")


if __name__ == "__main__":
    if len(sys.argv) == 6 and sys.argv[1] == "build":
        build(*sys.argv[2:])
    elif len(sys.argv) == 6 and sys.argv[1] == "apply":
        apply(*sys.argv[2:])
    else:
        sys.exit(__doc__)
