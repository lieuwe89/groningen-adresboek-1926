#!/usr/bin/env python3
"""One-off data fix (2026-12-04), book 1926. See NEXT_STEPS.md §22.

The city-centre Molenstraat (Rademarkt-Radebinnensingel, vanished 1970) was mapped to
Helper Molenstraat by normalize_streets.py. This moves those entries back to "Molenstraat",
takes them off the Helpman buildings and repairs two name-register entries where the word
"Helper" of "Helper Molenstraat" had landed in the occupation.

  python3 2026-12-04-molenstraat-centrum.py <adresboek.sqlite> <overrides-dir> [--dry-run]

Stdlib only, idempotent, safe to run on the VPS. Make a backup of the DB first.
"""
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

# Read from the scans (p. 373 and p. 552): both print "Helper Molenstraat".
HELPER = {
    "1769_19525-1926_0377:29": "Machinist",  # "Marringa (Y.), Machinist, Helper Molenstraat 1."
    "1769_19525-1926_0556:86": None,         # "Vries (Wed. J. de), Helper Molenstraat 3."
}
# Same columns as normalize_streets.SEARCHABLE_COLUMNS.
SEARCHABLE = ("name", "initials", "name_prefix", "name_prefix_expanded", "occupation", "occupation_expanded",
              "address_street", "address_street_expanded", "address_number", "address_full",
              "address_full_normalized")


def refresh(conn, entry_id):
    row = conn.execute(f"SELECT {', '.join(SEARCHABLE)} FROM entries WHERE id = ?", (entry_id,)).fetchone()
    text = " ".join(v.strip() for v in row if isinstance(v, str) and v.strip())
    conn.execute("UPDATE entries SET searchable_text = ? WHERE id = ?", (text, entry_id))  # FTS follows via triggers


def refresh_person(conn, person_id):
    """Address, occupation and building as lib/adminDbSync.ts refreshPersonCanonical picks them."""
    rows = conn.execute("SELECT occupation_expanded, occupation, address_full, pand_id FROM entries "
                        "WHERE person_id = ? ORDER BY id", (person_id,)).fetchall()
    longest = lambda values: max((v for v in values if v), key=len, default=None)
    conn.execute("UPDATE persons SET canonical_occupation = ?, canonical_address = ?, canonical_pand_id = ? WHERE id = ?",
                 (longest(r[0] or r[1] for r in rows), longest(r[2] for r in rows),
                  next((r[3] for r in rows if r[3]), None), person_id))


def main(db_path, overrides_dir, dry_run):
    conn = sqlite3.connect(db_path)
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    wrong = ("SELECT id, stable_id, address_number, pand_id, person_id, lat FROM entries "
             "WHERE address_street IN ('Molenstraat', 'Molenstr.') AND address_street_expanded = 'Helper Molenstraat'")
    persons, pands, overrides = set(), set(), {}

    # 1. "Helper" stranded in the occupation: the street really is Helper Molenstraat.
    for sid, occupation in HELPER.items():
        row = conn.execute("SELECT id, person_id, fingerprint FROM entries WHERE stable_id = ? "
                           "AND address_street = 'Molenstraat'", (sid,)).fetchone()
        if not row:
            continue
        conn.execute("UPDATE entries SET address_street = 'Helper Molenstraat', occupation = ?, "
                     "occupation_expanded = ?, edited_at = ? WHERE id = ?", (occupation, occupation, now, row[0]))
        refresh(conn, row[0])
        persons.add(row[1])
        overrides[sid] = {"fields": {"address_street": "Helper Molenstraat", "address_street_expanded": "Helper Molenstraat",
                                     "occupation": occupation, "occupation_expanded": occupation},
                          "flags": {}, "fingerprint": row[2], "edited_at": now}

    # 2. Everything else printed as Molenstraat is the vanished city-centre street: no building,
    #    placed like the other vanished streets (municipality fallback) until it is drawn by hand.
    fallback = conn.execute("SELECT lat, lng, geocode_score, geocode_type, geocode_matched, geocode_flags FROM entries "
                            "WHERE geocode_type = 'gemeente' AND geocode_matched = 'Gemeente Groningen' LIMIT 1").fetchone()
    moved = conn.execute(wrong).fetchall()
    for entry_id, sid, number, pand_id, person_id, lat in moved:
        full = " ".join(p for p in ("Molenstraat", (number or "").strip()) if p)
        conn.execute("UPDATE entries SET address_street_expanded = 'Molenstraat', address_full = ?, "
                     "address_full_normalized = ?, pand_id = NULL WHERE id = ?", (full, full.lower(), entry_id))
        if lat is not None:
            conn.execute("UPDATE entries SET lat = ?, lng = ?, geocode_score = ?, geocode_type = ?, "
                         "geocode_matched = ?, geocode_flags = ? WHERE id = ?", (*fallback, entry_id))
        refresh(conn, entry_id)
        persons.add(person_id)
        pands.add(pand_id)

    # 3. Derived data: building counts (as apply_bag_matches.unlink) and person summaries.
    deleted = 0
    for pand_id in pands - {None}:
        conn.execute("UPDATE buildings SET entry_count = (SELECT COUNT(*) FROM entries WHERE pand_id = ?) "
                     "WHERE pand_id = ?", (pand_id, pand_id))
        deleted += conn.execute("DELETE FROM buildings WHERE entry_count = 0 AND pand_id = ?", (pand_id,)).rowcount
    for person_id in persons - {None}:
        refresh_person(conn, person_id)

    assert not conn.execute(wrong).fetchall(), "entries still mapped to Helper Molenstraat"
    print(f"{'DRY RUN: ' if dry_run else ''}{len(moved)} entries -> Molenstraat, {len(overrides)} -> Helper Molenstraat, "
          f"{len(pands - {None})} buildings recounted ({deleted} deleted), {len(persons - {None})} persons refreshed")
    if dry_run:
        conn.rollback()
        return
    conn.commit()
    for sid, override in overrides.items():
        path = Path(overrides_dir) / f"{sid.split(':')[0]}.json"
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        data[sid] = {**data.get(sid, {}), **override, "fields": {**data.get(sid, {}).get("fields", {}), **override["fields"]}}
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if len(args) != 2:
        sys.exit(__doc__)
    main(args[0], args[1], "--dry-run" in sys.argv)
