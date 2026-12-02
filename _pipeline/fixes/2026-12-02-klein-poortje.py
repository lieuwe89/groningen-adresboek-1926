#!/usr/bin/env python3
"""
Voor / Buiten 't voormalig Klein Poortje: normalise the street, link the BAG
panden, fix three bestelhuis addresses, on a live DB without a rebuild.

Why: the book prints the street as "Voor v/m. Kleinpoortje", "Kl. Poortje",
"V. v/m. Kl. Poortje", ...; the LLM expanded v/m as "Voorheen" or
"van/mevrouw". BAG still names it "Voor 't voormalig klein Poortje" (1-13),
so not one entry was linked. normalize_streets.py now maps every spelling;
this script applies that to a live DB (prod has admin edits, so no rebuild).

The beurtveer tables (institutional pages) have a "ligplaats" (berth) and a
"bestelhuis" (address) column; the extraction mixed them up in 3 entries and
put the street in address_number in 2. FIXES gets admin-style overrides in
data/overrides (read from the scan), written by build.

  build:  python3 2026-12-02-klein-poortje.py build <local.sqlite> <buildings.geojson> <payload.json>
  apply:  python3 2026-12-02-klein-poortje.py apply <target.sqlite> <payload.json>   (stdlib only)
  overrides: python3 2026-12-02-klein-poortje.py overrides <data/overrides> <prod overrides dir>

apply only touches an entry whose address_street/address_number/edited_at are
still what build saw, so a later admin edit on prod wins.
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VOOR = "Voor 't voormalig Klein Poortje"
BUITEN = "Buiten 't voormalig Klein Poortje"
# Scan: bestelhuis column. Remmers: ligplaats Bt. v/m. Kl. Poortje, bestelhuis
# Winschoterkade 9. Nieken: bestelhuis Kl. Poortje 4. Bolhuis: ligplaats
# Oosterhaven, bestelhuis Kl. Poortje 11.
FIXES = {
    "1769_19525-1926_0045:21": {"address_street": "Winschoter-kade", "address_street_expanded": "Winschoterkade", "address_number": "9"},
    "1769_19525-1926_0045:23": {"address_street": "Kl. Poortje", "address_street_expanded": VOOR, "address_number": "11"},
    "1769_19525-1926_0050:32": {"address_street": "Kl. Poortje", "address_street_expanded": VOOR, "address_number": "4"},
    # Street read into address_number: "Kl. Poortje 4".
    "1769_19525-1926_0040:25": {"address_street": "Kl. Poortje", "address_street_expanded": VOOR, "address_number": "4"},
    "1769_19525-1926_0040:26": {"address_street": "Kl. Poortje", "address_street_expanded": VOOR, "address_number": "4"},
}
# shortcut: Buiten has no building and no BAG street; one point on the north
# quay of the Winschoterdiep just SE of the Oosterhaven, as the owner describes.
BUITEN_POINT = (53.21630, 6.57590)
GUARD = ("address_street", "address_number", "edited_at")


def build(db_path: str, geojson_path: str, payload_path: str) -> None:
    sys.path.insert(0, str(HERE.parent / "scripts"))
    sys.path.insert(0, str(HERE.parent))
    from normalize_streets import normalized_street, normalize_street_text
    from match_addresses import normalise_street, parse_book_address
    from apply_admin_fixes import searchable_text

    streets = {normalise_street(VOOR): "Voor 't voormalig klein Poortje", "winschoterkade": "Winschoterkade"}
    panden, index = {}, {}
    for f in json.loads(Path(geojson_path).read_text(encoding="utf-8"))["features"]:
        p = f["properties"]
        for a in p["addresses"]:
            key = normalise_street(a["openbare_ruimte"])
            if key in streets:
                index.setdefault((key, a["huisnummer"], (a["huisletter"] or "").lower()), p["pand_id"])
                g = f["geometry"]
                pts = [c for poly in ([g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"])
                       for ring in poly for c in ring]
                xs, ys = [c[0] for c in pts], [c[1] for c in pts]
                panden[p["pand_id"]] = {"geometry": json.dumps(g, ensure_ascii=False),
                                        "bbox": [min(xs), min(ys), max(xs), max(ys)],
                                        "address_count": p.get("address_count", 0), "bouwjaar": p.get("bouwjaar")}
    centre = lambda b: ((b["bbox"][1] + b["bbox"][3]) / 2, (b["bbox"][0] + b["bbox"][2]) / 2)
    voor_pts = [centre(panden[pid]) for (s, *_), pid in index.items() if s == normalise_street(VOOR)]
    voor_point = (sum(p[0] for p in voor_pts) / len(voor_pts), sum(p[1] for p in voor_pts) / len(voor_pts))

    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    entries, used = {}, set()
    for r in map(dict, db.execute("SELECT * FROM entries")):
        new = {**r, **FIXES.get(r["stable_id"], {})}
        street = new["address_street_expanded"] if r["stable_id"] in FIXES else \
            normalized_street(r["address_street"], r["address_street_expanded"])
        if street not in (VOOR, BUITEN) and r["stable_id"] not in FIXES:
            continue
        new["address_street_expanded"] = street
        new["address_full"] = " ".join(x for x in (street, (new["address_number"] or "").strip()) if x)
        new["address_full_normalized"] = re.sub(r"\s+", " ", new["address_full"].lower()).strip()
        parsed = parse_book_address(new["address_full"])
        pid = parsed and (index.get(parsed) or index.get((*parsed[:2], "")))
        if pid:
            (lat, lng), gtype, flags = centre(panden[pid]), "adres", []
            used.add(pid)
        elif street == BUITEN:
            (lat, lng), gtype, flags = BUITEN_POINT, "weg", ["uncertain"]
        else:  # Voor without a number, or a number BAG no longer has (2-3)
            (lat, lng), gtype, flags = voor_point, "weg", ["uncertain"]
        new.update(pand_id=pid or None, lat=lat, lng=lng, geocode_type=gtype, geocode_score=None,
                   geocode_matched=f"{streets[parsed[0]]} {parsed[1]}{parsed[2]}" if pid else street,
                   geocode_flags=json.dumps(flags))
        new["searchable_text"] = searchable_text(new)
        cols = ["address_street", "address_street_expanded", "address_number", "address_full",
                "address_full_normalized", "searchable_text", "pand_id", "lat", "lng",
                "geocode_type", "geocode_score", "geocode_matched", "geocode_flags"]
        person = None
        if r["person_id"] is not None:
            canon = db.execute("SELECT canonical_address FROM persons WHERE id = ?", (r["person_id"],)).fetchone()[0]
            if canon and (canon == r["address_full"] or "oortje" in canon.lower()
                          or normalize_street_text(canon) in (VOOR, BUITEN)):
                person = {"id": r["person_id"], "old": canon}
        entries[r["stable_id"]] = {"guard": {c: r[c] for c in GUARD}, "set": {c: new[c] for c in cols},
                                   "person": person}
        print(f"{r['stable_id']:26} {r['address_full']!s:44} -> {new['address_full']:38} {pid or gtype}")

    Path(payload_path).write_text(json.dumps(
        {"entries": entries, "buildings": {p: panden[p] for p in used}}, ensure_ascii=False))
    # Overrides as the admin PATCH writes them: fingerprint of the base entry.
    from datetime import datetime, timezone
    from apply_admin_fixes import entry_fingerprint
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    for sid, fields in FIXES.items():
        path = HERE.parent.parent / "data" / "overrides" / f"{sid.split(':')[0]}.json"
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if data.get(sid, {}).get("fields", {}).items() >= fields.items():
            continue
        base = dict(db.execute("SELECT * FROM entries WHERE stable_id = ?", (sid,)).fetchone())
        data[sid] = {"fields": {**fields, "address_full": entries[sid]["set"]["address_full"]},
                     "flags": {}, "fingerprint": entry_fingerprint(base), "edited_at": now}
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"payload: {len(entries)} entries, {sum(1 for e in entries.values() if e['set']['pand_id'])} "
          f"linked to {len(used)} panden")


def apply(db_path: str, payload_path: str) -> None:
    payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
    conn = sqlite3.connect(db_path)
    with conn:
        done, skipped, touched = 0, [], set()
        for sid, e in payload["entries"].items():
            old_pid = conn.execute("SELECT pand_id FROM entries WHERE stable_id = ?", (sid,)).fetchone()
            s = e["set"]
            cur = conn.execute(
                f"UPDATE entries SET {', '.join(f'{c} = ?' for c in s)} WHERE stable_id = ? AND "
                + " AND ".join(f"{c} IS ?" for c in GUARD),
                [*s.values(), sid, *e["guard"].values()])
            if not cur.rowcount:
                skipped.append(sid)
                continue
            done += 1
            touched |= {p for p in (old_pid and old_pid[0], s["pand_id"]) if p}
            if e["person"]:
                conn.execute("UPDATE persons SET canonical_address = ?, canonical_pand_id = ? "
                             "WHERE id = ? AND canonical_address IS ?",
                             (s["address_full"], s["pand_id"], e["person"]["id"], e["person"]["old"]))
        for pid in touched:
            b = payload["buildings"].get(pid)
            if b:
                w, so, ea, n = b["bbox"]
                conn.execute(
                    """INSERT OR IGNORE INTO buildings
                       (pand_id, geometry, bbox_west, bbox_south, bbox_east, bbox_north,
                        centroid_lat, centroid_lng, address_count, entry_count, bouwjaar)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
                    (pid, b["geometry"], w, so, ea, n, (so + n) / 2, (w + ea) / 2, b["address_count"], b["bouwjaar"]))
            conn.execute("UPDATE buildings SET entry_count = (SELECT COUNT(*) FROM entries WHERE pand_id = ?) "
                         "WHERE pand_id = ?", (pid, pid))
        conn.execute("INSERT INTO entries_fts(entries_fts) VALUES ('rebuild')")
    print(f"updated {done} entries, {len(touched)} buildings recounted; skipped (changed since build): {skipped}")


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "build":
        build(*sys.argv[2:])
    elif len(sys.argv) == 4 and sys.argv[1] == "apply":
        apply(*sys.argv[2:])
    elif len(sys.argv) == 4 and sys.argv[1] == "overrides":
        # overrides <repo data/overrides> <prod overrides dir>: add FIXES entries,
        # keep every override prod already has (an admin edit there wins).
        for stem in {sid.split(":")[0] for sid in FIXES}:
            src = json.loads((Path(sys.argv[2]) / f"{stem}.json").read_text(encoding="utf-8"))
            dst_path = Path(sys.argv[3]) / f"{stem}.json"
            dst = json.loads(dst_path.read_text(encoding="utf-8")) if dst_path.exists() else {}
            added = [sid for sid in FIXES if sid.startswith(stem + ":") and sid not in dst]
            dst.update({sid: src[sid] for sid in added})
            dst_path.write_text(json.dumps(dst, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"{dst_path}: added {added}")
    else:
        sys.exit(__doc__)
