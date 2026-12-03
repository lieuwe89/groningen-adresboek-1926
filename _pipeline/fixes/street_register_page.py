#!/usr/bin/env python3
"""
Street register: replace every entry of a page with the scan reading in its
street-register/pagina-NNNN.tsv, on a live DB without a rebuild. One script for
all pages; the page's own .tsv carries what differs per page (columns, word ids).
It grew out of the scripts for pages 0696-0698 (2026-12-02).

Why: the extraction dropped columns, repeated blocks and filed entries under the
wrong street or under the advertisement line above the page
(_pipeline/scripts/rank_street_register.py measures it).

stable_id is positional, so the entries of a page get a new meaning. apply skips
a page that has an override, an edit or a flag on the target and prints STOP for
it, unless the page's .tsv says where every such hand edit goes: the row that
takes it over (E row, last column: the old entry numbers) or a D row for an edit
that no row takes over. The edit record, its date and its verified flag move to
that row. The row keeps the reading: an edited value the reading does not agree
with is left out of the record and "verified" is not carried. An edit made after
the build, or a second apply after the entries moved, is a STOP again. Never
force that.

  build:  street_register_page.py build <db.sqlite> <buildings.geojson> <json_dir> <page.tsv> [...]
          writes <page>.payload.json.gz next to each .tsv; prints the spread of each street's locations
  apply:  street_register_page.py apply <target.sqlite> <json_dir> <overrides_dir> <tag> <payload.json.gz> [...]
          stdlib and cluster_persons.py (copy it next to this script on another host);
          backs up the DB to <target>.bak-pre-<tag> and each page JSON to <json_dir>.bak-pre-<tag>/
"""
from __future__ import annotations

import csv
import gzip
import json
import re
import shutil
import sqlite3
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The person comparison of the whole book.
sys.path[:0] = [str(HERE.parent / "scripts"), str(HERE)]
from cluster_persons import _strip_title, same_person, split_title  # noqa: E402

BOOK = "1769_19525-1926_"
LOC = ("lat", "lng", "geocode_score", "geocode_type", "geocode_matched", "geocode_flags", "pand_id")
GLOSSARY = HERE / "street-register" / "occupations.tsv"  # abbreviation \t expansion, for the whole register
# Written out by hand, as _pipeline/scripts/move_titles.py: the extraction expands "Mr." as Meneer.
TITLES = {"wed": "Weduwe", "mej": "Mejuffrouw", "mevr": "Mevrouw", "gez": "Gezusters", "dr": "Doctor",
          "mr": "Meester", "ds": "Dominee", "prof": "Professor", "jhr": "Jonkheer", "ir": "Ingenieur",
          "drs": "Doctorandus", "fa": "Firma", "firma": "Firma", "gebr": "Gebroeders", "dames": "Dames",
          "erven": "Erven", "past": "Pastoor", "kap": "Kapelaan"}


def word_ids(spec: str) -> list[str]:
    out = []
    for part in filter(None, spec.split(",")):
        a, _, b = part.partition("-")
        out += [f"w_{i:04d}" for i in range(int(a), int(b or a) + 1)]
    return out


def bbox(words: dict, ids: list[str], column: list[int]) -> list[int] | None:
    """Union of the word boxes, cut to the column: OCR lines run across the gutter."""
    if not ids:
        return None
    boxes = [words[i]["bbox"] for i in ids]
    lo, hi = column
    x0, x1 = max(lo, min(b[0] for b in boxes)), min(hi, max(b[2] for b in boxes))
    if x0 >= x1:  # the OCR spread the words of a line it could not read over the page: the column at that height
        x0, x1 = lo, hi
    return [x0, min(b[1] for b in boxes), x1, max(b[3] for b in boxes)]


def read_tsv(path: Path) -> dict:
    """Street blocks in reading order; every entry knows its column and word ids. The file's format is in its head."""
    page = {"stem": BOOK + re.search(r"(\d{4})\.tsv$", path.name).group(1), "streets": [], "skip": [], "columns": {}, "dropped": []}
    col = 1
    for row in csv.reader(path.open(encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
        if not row or row[0].startswith("#"):
            continue
        row += [""] * 11  # editors drop trailing tabs
        if row[0] == "!":
            page["columns"] = {i: [int(x) for x in c.split("-")] for i, c in enumerate(row[2].split(","), 1)}
        elif row[0] == "@":
            col = int(row[1])
        elif row[0] == "S":
            _, heading, name, expanded, near = row[:5]
            page["streets"].append({"street_name": name, "street_name_expanded": expanded, "near": near,
                                    "col": col, "heading": word_ids(heading), "entries": []})
        elif row[0] in ("L", "N", "X"):  # words of no entry: subtitle, number without a resident, page furniture
            page["skip"] += word_ids(row[1])
        elif row[0] == "D":  # hand edits on old entries that no row takes over: the entry was no line of the page
            page["dropped"] += [int(n) for n in row[1].split(",")]
        elif row[0] == "E":
            _, num, text, number, initials, name, occ, occ_exp, kind, prefix, was = row[:11]
            page["streets"][-1]["entries"].append({
                "col": col, "address_word_ids": word_ids(num), "name_word_ids": word_ids(text),
                "address_number": number, "initials": initials or None, "name": name,
                "occupation": occ or None, "occupation_expanded": occ_exp or None,
                "entity_type": "organization" if kind == "org" else None, "name_prefix": prefix or None,
                "was": [int(n) for n in was.split(",") if n]})
        else:  # U: OCR words the reading has no row for. Someone must look at the scan first.
            raise SystemExit(f"{path.name}: unresolved row {row[:3]}")
    return page


def norm(s) -> str:
    """As cluster_persons.py."""
    return "".join(c.lower() for c in str(s or "") if c.isalnum())


def build(db_path: str, geojson_path: str, json_dir: str, *tsvs: str) -> None:
    sys.path.insert(0, str(HERE.parent))
    from match_addresses import HISTORICAL_RENAMES, normalise_street, parse_book_address
    from apply_admin_fixes import entry_fingerprint, searchable_text, twin_location
    from build_db import normalize_address

    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    have = {r[0]: r[1:] for r in db.execute("SELECT pand_id, centroid_lat, centroid_lng FROM buildings")}
    index, panden = {}, {}
    for f in json.loads(Path(geojson_path).read_text(encoding="utf-8"))["features"]:
        p, g = f["properties"], f["geometry"]
        for a in p["addresses"]:
            # Old gemeente Groningen only, as match_addresses.py: Haren has a Kerklaan too.
            if "9700" <= (a.get("postcode") or "9700")[:4] <= "9749":
                index.setdefault((normalise_street(a["openbare_ruimte"]), a["huisnummer"],
                                  (a["huisletter"] or "").lower()), p["pand_id"])
        panden[p["pand_id"]] = f
    glossary = dict(line.split("\t")[:2] for line in GLOSSARY.read_text(encoding="utf-8").splitlines()
                    if "\t" in line and not line.startswith("#")) if GLOSSARY.exists() else {}

    def building(pid: str) -> dict:
        p, g = panden[pid]["properties"], panden[pid]["geometry"]
        pts = [c for poly in ([g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"])
               for ring in poly for c in ring]
        xs, ys = [c[0] for c in pts], [c[1] for c in pts]
        return {"geometry": json.dumps(g, ensure_ascii=False), "bbox": [min(xs), min(ys), max(xs), max(ys)],
                "address_count": p.get("address_count", 0), "bouwjaar": p.get("bouwjaar")}

    def expansion(occ: str) -> str:
        """What the book's other entries write for this abbreviation when they agree (5 or more, 4 in 5 the same);
        else the glossary; else what most of them write. A rare abbreviation's majority is often wrong
        ("Leer. M.T.S." as Leerling)."""
        occ = occ.rstrip(".")
        uses = db.execute(
            "SELECT occupation_expanded, count(*) FROM entries WHERE rtrim(occupation, '.') = ? "
            "AND occupation_expanded <> '' GROUP BY 1 ORDER BY 2 DESC", (occ,)).fetchall()
        total = sum(n for _, n in uses)
        if total >= 5 and uses[0][1] >= 0.8 * total:
            return uses[0][0]
        return glossary.get(occ) or (uses[0][0] if uses else occ)

    for tsv in map(Path, tsvs):
        page = read_tsv(tsv)
        stem, streets = page["stem"], page["streets"]
        words = {w["id"]: w for w in json.loads((Path(json_dir) / f"{stem}.json").read_text(encoding="utf-8"))["words"]}
        old = {r["address_full_normalized"]: dict(r) for r in db.execute(
            "SELECT e.* FROM entries e JOIN pages p ON p.id = e.page_id WHERE p.stem = ? "
            "ORDER BY e.pand_id IS NOT NULL", (stem,))}
        page_ids = {f"{stem}:{i}" for i in range(400)}
        # An old entry a row takes its hand edit from, as it is now: apply stops when it changed since.
        seen = {r[0]: {"index": r[0], "fingerprint": r[1], "edited_at": r[2]} for r in db.execute(
            "SELECT e.entry_index, e.fingerprint, e.edited_at FROM entries e JOIN pages p ON p.id = e.page_id "
            "WHERE p.stem = ?", (stem,))}

        def in_street(street: dict, matched: str | None, lat: float, lng: float) -> bool:
            """A point without a pand counts only when the geocoder named this street, in town: its fuzzy match
            put the Nieuweweg in the Nieuwe Blekerstraat, the Sluisstraat in Zuidbroek, and 180 entries on the
            town's centre ("Gemeente Groningen")."""
            if not (53.17 < lat < 53.27 and 6.48 < lng < 6.65):
                return False
            want = normalise_street(street["near"] or street["street_name_expanded"])
            got = normalise_street(re.sub(r"\s+\d\S*$", "", (matched or "").split(",")[0]))
            return bool(got) and (got.startswith(want) or want.startswith(got) or got == HISTORICAL_RENAMES.get(want))

        def location(street: dict, address_full: str) -> dict:
            n = normalize_address(address_full)
            if n in old and old[n]["pand_id"]:  # the address was on the page already, on a pand: keep it there
                return {c: old[n][c] for c in LOC}
            if not street["near"]:
                parsed = parse_book_address(address_full)
                pid = parsed and (index.get(parsed) or index.get((*parsed[:2], "")))
                if pid:
                    w, s, e, nn = building(pid)["bbox"]
                    return {"lat": (s + nn) / 2, "lng": (w + e) / 2, "geocode_score": None, "geocode_type": "adres",
                            "geocode_matched": address_full, "geocode_flags": "[]", "pand_id": pid}
                twin = twin_location(db, address_full, page_ids)
                if twin:
                    return twin
            if n in old and old[n]["lat"] and in_street(street, old[n]["geocode_matched"], old[n]["lat"], old[n]["lng"]):
                return {c: old[n][c] for c in LOC}  # no pand to be had: the point it had
            # shortcut: no pand known, so one point for the whole street, flagged uncertain.
            row = next((r for r in db.execute(
                "SELECT lat, lng, geocode_matched FROM entries WHERE address_street_expanded = ? "
                "AND geocode_type = 'weg' AND lat IS NOT NULL GROUP BY 1, 2 ORDER BY count(*) DESC",
                (street["near"] or street["street_name_expanded"],)) if in_street(street, r[2], r[0], r[1])), None)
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
                prefix = e["name_prefix"]
                e.update(address_street=s["street_name"], address_street_expanded=s["street_name_expanded"],
                         name_prefix_expanded=prefix and " ".join(TITLES.get(norm(t), t) for t in prefix.split()),
                         phone=None, notes=None, word_ids=e["address_word_ids"] + e["name_word_ids"],
                         address_full=f"{s['street_name_expanded']} {e['address_number']}".strip())
                e["address_full_normalized"] = normalize_address(e["address_full"])
                e["searchable_text"] = searchable_text(e)
                e["fingerprint"] = entry_fingerprint(e)
                e["uid"] = f"{stem}:{len(rows):04d}"
                e["was"] = [seen[n] for n in e["was"]]
                used += e["word_ids"]
                loc = location(s, e["address_full"])
                if loc["pand_id"] in have:
                    # The pand came from another entry at this address, whose own point may be a street or
                    # town centre, or an address elsewhere ("Friesestraatweg 62" lay in Hoogezand): the
                    # middle of the pand is where the entry is.
                    lat, lng = have[loc["pand_id"]]
                    if loc["geocode_type"] != "adres" or not loc["lat"] or abs(loc["lat"] - lat) > 0.001 or abs(loc["lng"] - lng) > 0.0015:
                        loc["lat"], loc["lng"] = lat, lng
                rows.append({**e, **loc})
                block["entries"].append(e)
            blocks.append(block)

        # Self-check: every OCR word of the page sits in exactly one entry, heading or skipped row.
        used += page["skip"] + [w for s in streets for w in s["heading"]]
        twice = sorted(w for w, n in Counter(used).items() if n > 1)
        missing, unknown = sorted(set(words) - set(used)), sorted(set(used) - set(words))
        if twice or missing or unknown:
            raise SystemExit(f"{tsv.name}: words in two rows {twice}, in no row {missing}, not on the page {unknown}")

        pids = {r["pand_id"] for r in rows if r["pand_id"]}
        payload = {"stem": stem, "columns": page["columns"], "streets": blocks, "rows": rows,
                   "dropped": [seen[n] for n in page["dropped"]],
                   "buildings": {p: building(p) for p in pids if p not in have}}  # the DB has the other panden
        out = tsv.with_name(tsv.name.replace(".tsv", ".payload.json.gz"))
        with gzip.GzipFile(out, "wb", mtime=0) as f:  # mtime 0: the same payload gives the same file
            f.write(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        print(f"{stem}: {len(rows)} entries in {len(blocks)} street blocks, "
              f"{sum(1 for r in rows if r['pand_id'])} linked to {len(pids)} panden, {len(old)} addresses were there")
        # Before prod: a street whose entries lie far apart has a link to another street of that name.
        spread: dict[str, list] = {}
        for r in rows:
            if r["lat"]:
                spread.setdefault(r["address_street_expanded"], []).append((r["lat"], r["lng"], r["address_number"]))
        for name, pts in spread.items():
            lats, lngs = sorted(p[0] for p in pts), sorted(p[1] for p in pts)
            mid = (lats[len(lats) // 2], lngs[len(lngs) // 2])
            far = [p[2] for p in pts if abs(p[0] - mid[0]) > 0.006 or abs(p[1] - mid[1]) > 0.010]  # about 650 m
            if far or not (53.17 < lats[0] and lats[-1] < 53.27 and 6.48 < lngs[0] and lngs[-1] < 6.65):
                print(f"  CHECK {name}: lat {lats[0]:.4f}-{lats[-1]:.4f}, lng {lngs[0]:.4f}-{lngs[-1]:.4f}, "
                      f"far from the street's middle: {far}")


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
        (" ".join(x for x in (r["initials"], r.get("name_prefix_expanded"), r["name"]) if x), r["occupation_expanded"],
         r["address_full"], r["pand_id"])).lastrowid


def person_header(conn: sqlite3.Connection, pid: int) -> None:
    """A person's name and occupation from its entries, the longest value as cluster_persons.py and
    lib/adminDbSync.ts: a person the occupation register made had the old reading's heading for an occupation."""
    name = occ = None
    for ini, prefix, nm, o in conn.execute("SELECT initials, name_prefix_expanded, name, occupation_expanded "
                                           "FROM entries WHERE person_id = ? ORDER BY id", (pid,)):
        full = " ".join(filter(None, [_strip_title(ini)[0] if prefix else ini, prefix, nm]))
        name = full if not name or len(full) > len(name) else name
        occ = o if o and (not occ or len(o) > len(occ)) else occ
    if name:
        conn.execute("UPDATE persons SET canonical_name = ?, canonical_occupation = ? WHERE id = ?", (name, occ, pid))


def carry_fields(fields: dict, row: dict) -> tuple[dict, bool]:
    """A hand edit on its new row: the edited fields the reading agrees with (in the reading's spelling), and
    whether it agrees with all of them. A house number agrees when the reading only adds to it ("12" and "12¹"):
    the old extraction dropped the inner numbers."""
    flat = lambda v: "".join(c.lower() for c in str(v or "") if c.isalnum())
    kept, agrees = {}, True
    for k, v in fields.items():
        if k == "address_full":  # follows street and number
            continue
        if k in ("notes", "phone"):  # the reading has no such column: the edit is the value
            row[k] = kept[k] = v
            continue
        mine = row.get(k)
        if k == "entity_type":
            ok = (v or "person") == (mine or "person")
        elif k == "address_number":
            lead = re.match(r"\d*", str(v or "")).group()
            ok = flat(mine).startswith(flat(v)) and re.match(r"\d*", str(mine or "")).group() == lead
        elif k == "address_street":  # the admin often wrote the full name here; the reading keeps the heading as printed
            ok = flat(v) in (flat(mine), flat(row.get("address_street_expanded")))
        else:
            ok = flat(v) == flat(mine)
        if ok and k in row:
            kept[k] = mine
        agrees &= ok
    return kept, agrees


def apply_page(conn: sqlite3.Connection, json_dir: Path, overrides_dir: Path, payload: dict, json_backup: Path) -> str:
    """Replace one page in one transaction. Returns the line to print; starts with STOP when the page is left alone."""
    stem, rows = payload["stem"], payload["rows"]
    page_path = json_dir / f"{stem}.json"
    page = json.loads(page_path.read_text(encoding="utf-8"))
    if "words" in payload:  # occupation register: the page was read again by the OCR too, column by column
        page["words"] = payload["words"]
    words = {w["id"]: w for w in page["words"]}
    page_id = conn.execute("SELECT id FROM pages WHERE stem = ?", (stem,)).fetchone()[0]
    current = [dict(r) for r in conn.execute("SELECT * FROM entries WHERE page_id = ? ORDER BY entry_index", (page_id,))]

    same = lambda rs: [(r["fingerprint"], r["pand_id"]) for r in rs]  # a corrected payload applies again
    if same(current) == same(rows):
        return f"page {stem}: already applied"
    ov = overrides_dir / f"{stem}.json"
    old_ov = json.loads(ov.read_text(encoding="utf-8")) if ov.exists() else {}
    by_index = {r["entry_index"]: r for r in current}
    edited = {int(k.rsplit(":", 1)[1]) for k in old_ov} | {
        r["entry_index"] for r in current
        if r["edited_at"] or r["flag_verified"] or r["flag_needs_review"] or r["flag_bbox_unreliable"]}
    # Where the page's .tsv sends each hand edit: old entry number -> new row, None for a D row.
    moves = {w["index"]: None for w in payload.get("dropped") or []}
    moves.update({w["index"]: i for i, r in enumerate(rows) for w in r.get("was") or []})
    seen = [w for r in rows for w in r.get("was") or []] + (payload.get("dropped") or [])
    stale = sorted(w["index"] for w in seen if w["index"] not in by_index or (
        by_index[w["index"]]["fingerprint"], by_index[w["index"]]["edited_at"]) != (w["fingerprint"], w["edited_at"]))
    left = sorted(edited - set(moves))
    if left or stale:
        return (f"STOP page {stem}: someone edited this page; a rewrite would move their work to other entries. "
                f"Edited entries the .tsv gives no row: {left}; changed since the .tsv was built: {stale}; "
                f"overrides file: {ov if ov.exists() else 'none'}")
    carried, unread = {}, 0  # new row -> its override record; edited fields the reading does not agree with
    for n in sorted((n for n in moves if moves[n] is not None), key=lambda n: by_index[n]["edited_at"] or ""):
        o, new = old_ov.get(f"{stem}:{n}", {}), rows[moves[n]]
        kept, agrees = carry_fields(o.get("fields") or {}, new)
        unread += len([k for k in o.get("fields") or {} if k != "address_full"]) - len(kept)
        rec = carried.setdefault(moves[n], {"fields": {}, "flags": {}, "fingerprint": new["fingerprint"],
                                            "carried_from": []})
        rec["fields"].update(kept)
        rec["carried_from"].append(f"{stem}:{n}")
        rec["edited_at"] = by_index[n]["edited_at"] or o.get("edited_at")  # the latest edit of the row
        if by_index[n]["flag_verified"] and agrees:
            rec["flags"]["verified"] = True
        if by_index[n]["flag_needs_review"]:
            rec["flags"]["needs_review"] = True
        if o.get("edit_history"):
            rec.setdefault("edit_history", []).extend(o["edit_history"])
    known = {r[0] for r in conn.execute("SELECT pand_id FROM buildings")}
    lost = {r["pand_id"] for r in rows if r["pand_id"]} - known - set(payload["buildings"])
    if lost:
        return f"STOP page {stem}: panden neither in the target nor in the payload: {sorted(lost)}"

    # Boxes from the target's own words: prod repaired word boxes after the archive copy.
    # An occupation-register payload (occupation_register_page.py) has "occupations" for "streets", and gives
    # each row its own x range: its pages lean, so a column has no single one.
    key = "streets" if "streets" in payload else "occupations"
    columns = {int(k): v for k, v in payload["columns"].items()}
    column = lambda c: columns[c] if isinstance(c, int) else c  # None: a block without a heading has no box
    for block in payload[key]:
        block["heading_bbox"] = bbox(words, block.get("street_heading_word_ids", block.get("heading_word_ids")),
                                     column(block.pop("col")))
        for e in block["entries"]:
            col = column(e.pop("col"))
            e.update(entry_bbox=bbox(words, e["word_ids"], col), name_bbox=bbox(words, e["name_word_ids"], col),
                     address_bbox=bbox(words, e["address_word_ids"], col))
    boxes = [e for block in payload[key] for e in block["entries"]]

    if not (json_backup / page_path.name).exists():
        shutil.copy2(page_path, json_backup / page_path.name)
    if ov.exists() and not (json_backup / f"{stem}.overrides.json").exists():
        shutil.copy2(ov, json_backup / f"{stem}.overrides.json")
    cols = [c[1] for c in conn.execute("PRAGMA table_info(entries)")]  # prod may lack a newer column
    before = {(norm(r["name"]), norm(r["initials"]), norm(r["address_number"])): r["person_id"]
              for r in current if r["person_id"]}
    persons = {r["person_id"] for r in current if r["person_id"]}
    pands = {r["pand_id"] for r in current if r["pand_id"]} | {r["pand_id"] for r in rows if r["pand_id"]}
    # Scans 0802-0803 are the last two pages of the street register; the first run filed them under the
    # occupation register (config.SECTION_MAP had the boundary two pages early).
    moved = key == "streets" and page.get("section") != "street_register"
    with conn:
        if moved:
            conn.execute("UPDATE pages SET section = 'street_register' WHERE id = ?", (page_id,))
        conn.execute("DELETE FROM cross_references WHERE source_entry_id IN (SELECT id FROM entries WHERE page_id = ?)",
                     (page_id,))
        conn.execute("DELETE FROM entries WHERE page_id = ?", (page_id,))
        for i, (r, e) in enumerate(zip(rows, boxes)):
            rec = carried.get(i, {"flags": {}})
            r = {**r, "page_id": page_id, "entry_index": i, "stable_id": f"{stem}:{i}",
                 "flag_verified": int("verified" in rec["flags"]), "flag_needs_review": int("needs_review" in rec["flags"]),
                 "flag_bbox_unreliable": 0, "edited_at": rec.get("edited_at")}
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
            if key == "occupations":
                person_header(conn, pid)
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
        # A pand that only the old, wrong entries stood on: the map draws every building in the table.
        marks = ",".join("?" * len(pands))
        conn.execute(f"DELETE FROM buildings WHERE entry_count = 0 AND pand_id IN ({marks})", [*pands])

    page[key] = payload[key]
    if moved:
        page["section"] = "street_register"
        page.pop("occupations", None)
    if key == "streets":
        last = payload["streets"][-1]
        page["_last_street_reading_order"] = {k: last[k] for k in ("street_name", "street_name_expanded")}
    else:
        page["_read_from_scan"] = True  # as _last_street_reading_order: this page is the scan reading
    for k in ("_street_register_reassigned", "_street_register_orphans"):  # counts of the old extraction
        page.pop(k, None)
    tmp = page_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(page, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(page_path)
    note = ""
    if moves:  # the site lays the overrides file over the page by entry number
        tmp = ov.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({f"{stem}:{i}": carried[i] for i in sorted(carried)}, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(ov)
        note = (f"; {len(moves)} hand edits: {sum(len(c['carried_from']) for c in carried.values())} moved to "
                f"{len(carried)} entries ({sum('verified' in c['flags'] for c in carried.values())} verified), "
                f"{unread} edited fields left to the reading, {sum(v is None for v in moves.values())} dropped")
    return (f"page {stem}: {len(current)} -> {len(rows)} entries, {sum(1 for r in rows if r['pand_id'])} linked, "
            f"{len(persons - {None})} persons touched, {gone} empty persons removed, {len(pands)} buildings recounted"
            + note)


def apply(db_path: str, json_dir: str, overrides_dir: str, tag: str, *payloads: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    backup = Path(f"{db_path}.bak-pre-{tag}")
    if not backup.exists():
        with sqlite3.connect(backup) as b:
            conn.backup(b)
    json_backup = Path(f"{json_dir.rstrip('/')}.bak-pre-{tag}")
    json_backup.mkdir(exist_ok=True)
    stopped = 0
    for path in payloads:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            line = apply_page(conn, Path(json_dir), Path(overrides_dir), json.load(f), json_backup)
        stopped += line.startswith("STOP")
        print(line, flush=True)
    with conn:
        conn.execute("INSERT INTO entries_fts(entries_fts) VALUES ('rebuild')")
    print(f"{len(payloads) - stopped} pages done, {stopped} stopped; backup {backup} and {json_backup}/")


if __name__ == "__main__":
    if len(sys.argv) >= 6 and sys.argv[1] == "build":
        build(*sys.argv[2:])
    elif len(sys.argv) >= 7 and sys.argv[1] == "apply":
        apply(*sys.argv[2:])
    else:
        sys.exit(__doc__)
