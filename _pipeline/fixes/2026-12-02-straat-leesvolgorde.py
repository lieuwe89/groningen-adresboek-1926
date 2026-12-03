#!/usr/bin/env python3
"""
Street register: give an unlinked entry the street it stands under, and with
that its BAG pand, on a live DB without a rebuild.

Why: in the street register an entry has only a house number; its street is the
heading above it, often on an earlier page. The extraction lost that for about
7,000 entries (filed under the advertisement line above the page, or under a
surname read as a heading), so they have no street and no pand.

How: every entry gets a place in reading order (page, column, height) from its
OCR words. An entry counts as placed when the name register lists the same
surname at the same house number in exactly one street AND an entry near it in
reading order is placed in that street the same way. Reading order alone is not
enough on these pages: the extraction repeated and renumbered entries, and of
the entries placed by their neighbours only (between two placed entries of one
street) about 7% stood in another street on the scan. Those are written to the
report as "flagged" and not changed.

Since 2026-12-03 most pages are replaced by a scan reading
(street_register_page.py); there the street is the scan's heading and stays, and
an entry can only gain a pand. The pages that script must skip because somebody
edited them have a reading too (street-register/blocked/pagina-NNNN.tsv). On
those an entry takes the street of the one heading under which the reading has
its surname at its house number; the name register is the fallback. A street an
admin edited stays.

  build:  2026-12-02-straat-leesvolgorde.py build <db.sqlite> <buildings.geojson> <json_dir> <payload.json> <report.tsv>
          run against a copy of the DB you will apply to
  apply:  2026-12-02-straat-leesvolgorde.py apply <target.sqlite> <payload.json>
          stdlib only; touches an entry only while its name, street, number,
          edited_at and pand are what build saw, so a page rewrite or an admin
          edit in between wins
  persons: 2026-12-02-straat-leesvolgorde.py persons <target.sqlite> <payload.json>
          after apply: a street-register entry that now has the address of its
          name-register entry joins that person (apply_admin_fixes.merge_same_persons;
          needs _pipeline/scripts and _pipeline/pipeline next to this folder)

A rebuild of the DB loses this (page JSON and overrides are not changed): run
build and apply again after one.
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOOK = "1769_19525-1926_"
TWIN = ("twin", "twin-multi", "twin+heading")  # classes of place() that are applied
READINGS = HERE / "street-register" / "blocked"  # scan readings of the pages street_register_page.py must skip
# (0.34.0 rewrote those pages and moved their readings to street-register/: this fix has nothing left to do there)
FIRST, LAST = 608, 801  # the register itself; 0606, 0607 and 0649 carry the section but are other pages
GUARD = ("name", "address_street", "address_number", "edited_at", "pand_id")
LOC = ("lat", "lng", "geocode_score", "geocode_type", "geocode_matched", "geocode_flags", "pand_id")
PARTICLES = {"v", "d", "van", "der", "den", "de", "ter", "ten", "te", "t", "vd", "het", "la", "le", "du"}
TITLES = r"\b(wed|mej|mevr|gez|dr|mr|ds|prof|jhr|ir|drs|v|d)\."
# A name-register street that BAG does not know must at least end like a street: the name
# register also has cut-off spellings ("O. Ebbingestra", "Westersing", "Bot.str").
ENDINGS = re.compile(r"(straat|steeg|gang|singel|weg|diep|kade|plein|laan|markt|haven|hof|drift|holm|baan|rijge|pad|dijk|plaats|gracht|kanaal|poortje)$")


def plain(s) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def surname(name) -> str:
    return "".join(t for t in re.findall(r"[a-z]+", plain(name)) if t not in PARTICLES)


def initials(s) -> str:
    return "".join(re.findall(r"\b([a-z])\.", re.sub(TITLES, "", plain(s))))


def number(s) -> tuple[int, str] | None:
    m = re.match(r"\s*(\d+)\s*([a-z])?", plain(s))
    return (int(m.group(1)), m.group(2) or "") if m else None


def family(a: str, b: str) -> bool:
    """Two street keys of one family ("lodewijkstraat" / "verlengde lodewijkstraat"): the name
    register is loose about which of the two a person lives in."""
    if set(t for t in re.split(r"[ -]", a) if len(t) >= 6) & set(t for t in re.split(r"[ -]", b) if len(t) >= 6):
        return True
    a, b = a.replace(" ", ""), b.replace(" ", "")
    return a[:6] == b[:6]


def columns(words: list[dict]) -> list[int]:
    """Right edge of the house-number stack of each column: the numbers that start an OCR line."""
    firsts: dict[str, dict] = {}
    for w in words:
        firsts.setdefault(w["line_id"], w)
    xs = Counter(w["bbox"][2] // 20 for w in firsts.values() if re.fullmatch(r"\d{1,3}[a-z]?", w["text"]))
    peaks: list[int] = []
    for b, _ in sorted(xs.items(), key=lambda t: -(t[1] + xs.get(t[0] - 1, 0) + xs.get(t[0] + 1, 0))):
        if len(peaks) < 3 and all(abs(b * 20 - p) > 300 for p in peaks):
            peaks.append(b * 20)
    return sorted(peaks)


def reading_order(rows: list[dict], page: dict, num: int, heading_key=None) -> list[dict]:
    """Entries of one page with pos = (page, column, top of the first word), and the page's street
    headings ({"heading": key}) when heading_key (printed name, expanded name -> key or None) is given."""
    words = {w["id"]: w for w in page["words"]}
    peaks = columns(page["words"])
    wid = lambda x: x if isinstance(x, str) else f"w_{x:04d}"
    # A word's right edge lies in its own column; the left edge is the OCR line's.
    pos = lambda box, lift=0: (num, max((i for i, p in enumerate(peaks) if box[2] >= p - 60), default=0), box[1] - lift)
    out = []
    for r in rows:
        ids = json.loads(r["address_word_ids"] or "[]") or json.loads(r["word_ids"] or "[]")
        boxes = [words[wid(i)]["bbox"] for i in ids if wid(i) in words]
        box = min(boxes, key=lambda b: (b[1], b[0])) if boxes else json.loads(r["entry_bbox"] or "null")
        if box:
            out.append({"pos": pos(box), "r": r})
    for s in page.get("streets", []) if heading_key else []:
        key = heading_key(s.get("street_name"), s.get("street_name_expanded"))
        ids = [wid(i) for i in s.get("street_heading_word_ids") or [] if wid(i) in words]
        box = words[ids[0]]["bbox"] if ids else s.get("heading_bbox")
        if key and box:
            out.append({"pos": pos(box, 1), "heading": key})
    return out


def reading_rows(text: str):
    """(surname, house number, (heading, heading expanded)) per entry of a pagina-NNNN.tsv; its format is in its head.
    Not street_register_page.read_tsv: that stops at a row nobody resolved yet (U), and those pages have them."""
    heading = None
    for row in csv.reader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE):
        row += [""] * 6
        if row[0] == "S":
            heading = (row[2], row[3] or row[2])
        elif row[0] == "E" and heading and number(row[3]) and surname(row[5]):
            yield surname(row[5]), number(row[3])[0], heading


def place(seq: list[dict], twins: dict) -> None:
    """Sets street (key) and cls on every entry of seq, which is in reading order and may hold headings."""
    under, heading = {}, None
    for it in seq:
        heading = it.get("heading", heading)
        under[id(it)] = heading
    seq = [it for it in seq if "r" in it]
    for it in seq:
        r = it["r"]
        it["n"] = n = number(r["address_number"])
        sn, ini = surname(r["name"]), initials(r["initials"])
        cands = twins.get((sn, n[0]), []) if n and sn else []
        strict = [c for c in cands if c["ini"] == ini]
        loose = [c for c in cands if not ini or not c["ini"] or c["ini"].startswith(ini) or ini.startswith(c["ini"])]
        it["twins"] = strict or loose
        it["T"] = {c["key"] for c in it["twins"]}
    anchors = [it for it in seq if len(it["T"]) == 1]
    for i, a in enumerate(anchors):
        s = next(iter(a["T"]))
        close = {next(iter(b["T"])) for b in anchors[max(0, i - 2):i] + anchors[i + 1:i + 3]}
        a["street"], a["cls"] = (s, "twin") if s in close else (None, "twin-alone")
    # Street of the nearest placed entry before and after each entry.
    before, after, last = [], [], None
    for it in seq:
        before.append(last)
        last = it.get("street") or last
    last = None
    for it in reversed(seq):
        after.append(last)
        last = it.get("street") or last
    for it, ps, qs in zip(seq, before, reversed(after)):
        if "cls" in it:
            continue
        if ps and ps in it["T"] and (qs not in it["T"] or qs == ps):
            it["street"], it["cls"] = ps, "twin-multi"
        elif qs and qs in it["T"] and ps not in it["T"]:
            it["street"], it["cls"] = qs, "twin-multi"
        elif ps and ps == qs:
            it["street"], it["cls"] = ps, "neighbours"  # reading order only: reported, not applied
        else:
            it["street"], it["cls"] = None, "open"
    # The name register often drops "Nieuwe" or "Verlengde"; the heading above the entry has it.
    for it in seq:
        h, s = under[id(it)], it["street"]
        if s and h and it["cls"] in ("twin", "twin-multi") and set(s.split()) < set(h.split()):
            it["street"], it["cls"] = h, "twin+heading"


def build(db_path: str, geojson_path: str, json_dir: str, payload_path: str, report_path: str) -> None:
    sys.path[:0] = [str(HERE.parent / "scripts"), str(HERE.parent)]
    from normalize_streets import normalized_street
    from match_addresses import build_vbo_index, expanded_streets, find_pand, normalise_street, parse_book_address
    from apply_admin_fixes import searchable_text

    def skey(street, expanded) -> str:
        return normalise_street(normalized_street(street, expanded) or expanded or street)

    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    twins = defaultdict(list)  # (surname, house number) -> name-register entries
    expanded = defaultdict(Counter)
    for r in map(dict, db.execute("SELECT e.* FROM entries e JOIN pages p ON p.id = e.page_id "
                                  "WHERE p.section = 'name_register'")):
        n, key, sn = number(r["address_number"]), skey(r["address_street"], r["address_street_expanded"]), surname(r["name"])
        if n and key and sn:
            twins[(sn, n[0])].append({"key": key, "ini": initials(r["initials"]), "letter": n[1], "r": r})
            expanded[key][normalized_street(r["address_street"], r["address_street_expanded"])
                          or r["address_street_expanded"] or r["address_street"]] += 1

    def heading_key(name, name_expanded):
        key = skey(name, name_expanded)
        return key if key in expanded else None  # a street of the name register; not the advertisement line

    seq, printed, scan_read = [], defaultdict(Counter), set()
    scan = defaultdict(set)  # (stem, surname, house number) -> headings (printed, expanded) of a page not replaced yet
    for num in range(FIRST, LAST + 1):
        stem = f"{BOOK}{num:04d}"
        path = Path(json_dir) / f"{stem}.json"
        rows = [dict(r) for r in db.execute(
            "SELECT e.*, p.stem FROM entries e JOIN pages p ON p.id = e.page_id "
            "WHERE p.stem = ? AND p.section = 'street_register' ORDER BY entry_index", (stem,))]
        if rows and path.exists():
            page = json.loads(path.read_text(encoding="utf-8"))
            if "_last_street_reading_order" in page:  # written by street_register_page.py: streets are the scan's headings
                scan_read.add(stem)
            seq += reading_order(rows, page, num, heading_key)
        tsv = READINGS / f"pagina-{num:04d}.tsv"
        if stem not in scan_read and tsv.exists():
            for sid, n, heading in reading_rows(tsv.read_text(encoding="utf-8")):
                scan[(stem, sid, n)].add(heading)
        for r in rows:
            if r["pand_id"] and r["address_street"]:
                printed[skey(r["address_street"], r["address_street_expanded"])][r["address_street"]] += 1
    seq.sort(key=lambda it: it["pos"])
    place(seq, twins)
    seq = [it for it in seq if "r" in it]

    bag = json.loads(Path(geojson_path).read_text(encoding="utf-8"))
    index = build_vbo_index(bag)
    features = {f["properties"]["pand_id"]: f for f in bag["features"]}
    bag_streets = {k[0] for k in index}

    def building(pid: str) -> dict:
        f = features[pid]
        g = f["geometry"]
        pts = [c for poly in ([g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]) for ring in poly for c in ring]
        xs, ys = [c[0] for c in pts], [c[1] for c in pts]
        return {"geometry": json.dumps(g, ensure_ascii=False), "bbox": [min(xs), min(ys), max(xs), max(ys)],
                "address_count": f["properties"].get("address_count", 0), "bouwjaar": f["properties"].get("bouwjaar")}

    # Pand of an entry with the same address (as apply_admin_fixes.twin_location): a link that exists stays.
    linked_at: dict[str, str] = {}
    for address, pid in db.execute("SELECT address_full_normalized, pand_id FROM entries WHERE pand_id IS NOT NULL "
                                   "AND address_full_normalized IS NOT NULL ORDER BY geocode_type = 'adres' DESC"):
        linked_at.setdefault(address.rstrip("."), pid)

    entries, buildings, stats, report = {}, {}, Counter(), []
    for it in seq:
        r, key, cls = it["r"], it["street"], it["cls"]
        own = skey(r["address_street"], r["address_street_expanded"]) if r["address_street"] else ""
        state = "linked" if r["pand_id"] else ("no number" if not it["n"] else "street" if own else "no street")
        new, source = None, ""
        heading = scan.get((r["stem"], surname(r["name"]), it["n"][0])) if state in ("street", "no street") else None
        if heading and len(heading) == 1:
            heading = next(iter(heading))
            cls = "scan" if cls not in TWIN else "scan+twin" if key == skey(*heading) else "scan, twin differs"
            key = skey(*heading)
        else:
            heading = None
        if state in ("street", "no street") and key and (heading or cls in TWIN):
            if own and own != key and r["stem"] in scan_read:
                cls = "street from the scan stays"  # e.g. heading Noorderbinnensingel, name register "Binnensingel"
            elif own and own != key and r["edited_at"]:
                cls = "edited street stays"
            elif not heading and own and own != key and family(own, key):
                cls = "own-street-family"  # e.g. own Verlengde X, twin X: the entry's own street stays
            elif not heading and not (expanded_streets(key) & bag_streets
                                      or ENDINGS.search(key) and sum(expanded[key].values()) >= 3):
                cls = "street name unclear"
            else:
                street = heading[1] if heading else expanded[key].most_common(1)[0][0]
                new = dict(r)
                if own != key:
                    new["address_street"] = heading[0] if heading else printed[key].most_common(1)[0][0] if printed[key] else street
                    new["address_street_expanded"] = street
                new["address_full"] = f"{new['address_street_expanded'] or street} {r['address_number'].strip()}"
                new["address_full_normalized"] = re.sub(r"\s+", " ", new["address_full"].lower()).strip()
                parsed = parse_book_address(new["address_full"])
                pid, source = linked_at.get(new["address_full_normalized"].rstrip(".")), "same address"
                if pid not in features:
                    pid, source = parsed and find_pand(index, parsed), "BAG"
                twin = next((c["r"] for c in sorted(it["twins"], key=lambda c: c["letter"] != it["n"][1])
                             if c["key"] == key and c["r"]["lat"] is not None), None)
                loc = None
                if not pid and twin and twin["pand_id"] in features and cls != "twin+heading":
                    pid, source = twin["pand_id"], "name register"  # e.g. "34—34a", which the BAG matcher cannot parse
                if pid:
                    # The pand's own centre: the point of an existing link is often the town's (PDOK found no street).
                    w, s, e, n = (buildings.get(pid) or building(pid))["bbox"]
                    loc = {"lat": (s + n) / 2, "lng": (w + e) / 2, "geocode_score": None, "geocode_type": "adres",
                           "geocode_matched": new["address_full"], "geocode_flags": "[]", "pand_id": pid}
                elif twin and own != key and cls != "twin+heading":
                    loc, source = {c: twin[c] for c in LOC}, "name register"
                if loc:
                    new.update(loc)
                    if loc["pand_id"]:
                        buildings.setdefault(loc["pand_id"], building(loc["pand_id"]))
                elif own == key:
                    new, cls = None, "street right, no pand"
                else:  # the point it had belongs to the street it had
                    new.update(dict.fromkeys(LOC[:5]))
                if new:
                    new["searchable_text"] = searchable_text(new)
                    cols = [c for c in new if c != "stem" and new[c] != r[c]]
                    person = None
                    if r["person_id"] is not None:
                        canon = db.execute("SELECT canonical_address FROM persons WHERE id = ?", (r["person_id"],)).fetchone()
                        if canon and canon[0] == r["address_full"]:
                            person = {"id": r["person_id"], "old": canon[0]}
                    entries[r["stable_id"]] = {"guard": {c: r[c] for c in GUARD}, "set": {c: new[c] for c in cols}, "person": person}
        stats[(state, cls if state != "linked" else "-", "pand" if new and new["pand_id"] else "street only" if new else "unchanged")] += 1
        if state != "linked" and (new or cls == "neighbours"):
            report.append([r["stable_id"], *it["pos"], "applied" if new else "flagged", cls, r["address_street"] or "", r["address_number"] or "",
                           " ".join(filter(None, (r["initials"], r["name"]))), new["address_full"] if new else key, (new or {}).get("pand_id") or "", source])

    Path(payload_path).write_text(json.dumps({"entries": entries, "buildings": buildings}, ensure_ascii=False), encoding="utf-8")
    with open(report_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["stable_id", "scan", "column", "y", "result", "class", "old_street", "number", "name", "new_address_or_street", "pand_id", "location_from"])
        w.writerows(report)
    for k, v in sorted(stats.items()):
        print(f"{v:6}  {' | '.join(k)}")
    total = db.execute("SELECT count(*), sum(e.pand_id IS NOT NULL) FROM entries e JOIN pages p ON p.id = e.page_id "
                       "WHERE p.section = 'street_register'").fetchone()
    gain = sum(1 for e in entries.values() if e["set"].get("pand_id"))
    print(f"payload: {len(entries)} entries, {sum(1 for e in entries.values() if 'address_street' in e['set'])} get a street, "
          f"{gain} get a pand ({len(buildings)} panden); street register {total[1]} -> {total[1] + gain} of {total[0]} linked")


def apply(db_path: str, payload_path: str) -> None:
    payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
    conn = sqlite3.connect(db_path)
    with conn:
        done, linked, skipped, touched, persons = 0, 0, 0, set(), set()
        for sid, e in payload["entries"].items():
            s = e["set"]
            cur = conn.execute(
                f"UPDATE entries SET {', '.join(f'{c} = ?' for c in s)} WHERE stable_id = ? AND "
                + " AND ".join(f"{c} IS ?" for c in GUARD), [*s.values(), sid, *e["guard"].values()])
            if not cur.rowcount:
                skipped += 1
                continue
            done += 1
            if s.get("pand_id"):
                linked += 1
                touched.add(s["pand_id"])
            if e["person"]:
                address, pand = conn.execute("SELECT address_full, pand_id FROM entries WHERE stable_id = ?", (sid,)).fetchone()
                persons.add(e["person"]["id"])
                conn.execute("UPDATE persons SET canonical_address = ?, canonical_pand_id = ? WHERE id = ? AND canonical_address IS ?",
                             (address, pand, e["person"]["id"], e["person"]["old"]))
        for pid in touched:
            b = payload["buildings"][pid]
            w, so, ea, n = b["bbox"]
            conn.execute(
                """INSERT OR IGNORE INTO buildings
                   (pand_id, geometry, bbox_west, bbox_south, bbox_east, bbox_north,
                    centroid_lat, centroid_lng, address_count, entry_count, bouwjaar)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
                (pid, b["geometry"], w, so, ea, n, (so + n) / 2, (w + ea) / 2, b["address_count"], b["bouwjaar"]))
            conn.execute("UPDATE buildings SET entry_count = (SELECT COUNT(*) FROM entries WHERE pand_id = ?) WHERE pand_id = ?", (pid, pid))
        conn.execute("INSERT INTO entries_fts(entries_fts) VALUES ('rebuild')")
        total = conn.execute("SELECT count(*), sum(e.pand_id IS NOT NULL) FROM entries e JOIN pages p ON p.id = e.page_id "
                             "WHERE p.section = 'street_register'").fetchone()
    print(f"updated {done} entries ({linked} linked to a pand), {len(touched)} buildings recounted, {len(persons)} persons' "
          f"addresses checked; skipped {skipped} (changed since build); street register now {total[1]} of {total[0]} linked")


def persons(db_path: str, payload_path: str) -> None:
    sys.path[:0] = [str(HERE.parent / "scripts"), str(HERE.parent)]
    from apply_admin_fixes import merge_same_persons

    payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
    conn = sqlite3.connect(db_path)
    with conn:
        # Only entries that apply changed: their address is the one the payload set.
        ids = {sid for sid, e in payload["entries"].items() if "address_full" in e["set"] and conn.execute(
            "SELECT 1 FROM entries WHERE stable_id = ? AND address_full = ?", (sid, e["set"]["address_full"])).fetchone()}
        before = conn.execute("SELECT count(*) FROM persons").fetchone()[0]
        merged = merge_same_persons(conn, ids)
        after = conn.execute("SELECT count(*) FROM persons").fetchone()[0]
    print(f"{len(ids)} entries checked, {len(merged)} groups merged, persons {before} -> {after}")


if __name__ == "__main__":
    if len(sys.argv) == 7 and sys.argv[1] == "build":
        build(*sys.argv[2:])
    elif len(sys.argv) == 4 and sys.argv[1] == "persons":
        persons(*sys.argv[2:])
    elif len(sys.argv) == 4 and sys.argv[1] == "apply":
        apply(*sys.argv[2:])
    else:
        sys.exit(__doc__)
