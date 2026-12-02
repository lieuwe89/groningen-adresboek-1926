#!/usr/bin/env python3
"""
Apply entry corrections from a CSV the way the admin PATCH does
(app/api/admin/page/[stem]/entry/[idx]/route.ts), without the web login:
override file + DB fields + address_full + location + building counts +
searchable_text + FTS.

CSV columns: stem, idx, then any of address_street, address_number,
name_prefix, initials, name, occupation. Empty = unchanged, NULL = clear.
address_street also sets address_street_expanded.

Location: an entry elsewhere with the same address and a pand is reused
(BAG-matched beats nearest-building); otherwise PDOK + nearest building,
as the admin does. Dry run unless --write.

  python3 apply_admin_fixes.py fixes.csv --json-dir .../json \
      --overrides-dir .../overrides --db .../adresboek.sqlite [--write]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from pipeline.json_export import _collect_entries_for_index  # noqa: E402
from build_db import normalize_address  # noqa: E402
from geocode_addresses import compute_flags, pdok_geocode  # noqa: E402

FIELD_COLUMNS = ("address_street", "address_number", "name_prefix", "initials", "name", "occupation")
LOC_COLUMNS = ("lat", "lng", "geocode_score", "geocode_type", "geocode_matched", "geocode_flags", "pand_id")


def entry_fingerprint(e: dict) -> str:
    """Same as lib/overrides.ts entryFingerprint."""
    norm = lambda s: " ".join((s or "").lower().split())
    sig = "|".join([norm(e.get("name")), norm(e.get("initials")), norm(e.get("name_prefix")),
                    norm(e.get("address_street_expanded") or e.get("address_street")),
                    norm(e.get("address_number")), norm(e.get("occupation_expanded") or e.get("occupation"))])
    return "sha1:" + hashlib.sha1(sig.encode("utf-8")).hexdigest()


def row_fields(row: dict) -> dict:
    fields = {c: (None if row[c] == "NULL" else row[c]) for c in FIELD_COLUMNS if row.get(c)}
    if "address_street" in fields:
        fields["address_street_expanded"] = fields["address_street"]
    return fields


def twin_location(db: sqlite3.Connection, address_full: str, exclude: set[str]) -> dict | None:
    """Location of another entry with the same address that already has a pand."""
    marks = ",".join("?" * len(exclude))
    row = db.execute(
        # The name register often ends the address with a period ("... 15.").
        f"SELECT {', '.join(LOC_COLUMNS)} FROM entries WHERE rtrim(address_full_normalized, '.') = ? "
        f"AND pand_id IS NOT NULL AND stable_id NOT IN ({marks}) "
        f"ORDER BY geocode_type = 'adres' DESC LIMIT 1",
        [normalize_address(address_full).rstrip("."), *exclude],
    ).fetchone()
    return dict(zip(LOC_COLUMNS, row)) if row else None


def pdok_location(db: sqlite3.Connection, address_full: str) -> dict:
    """PDOK + nearest building, like the admin PATCH + linkToNearestBuilding,
    except that a street-level hit gets no pand: its nearest building is arbitrary
    (14 house numbers of one street landed on the same pand)."""
    geo = pdok_geocode(address_full)
    if geo.get("status") != "ok":
        return {c: None for c in LOC_COLUMNS} | {"geocode_flags": json.dumps([geo.get("status", "error")])}
    lat, lng = geo["lat"], geo["lng"]
    near = None if geo.get("type") != "adres" else db.execute(
        "SELECT pand_id FROM buildings WHERE centroid_lat BETWEEN ? AND ? AND centroid_lng BETWEEN ? AND ? "
        "ORDER BY (centroid_lat-?)*(centroid_lat-?) + (centroid_lng-?)*(centroid_lng-?) LIMIT 1",
        (lat - 0.001, lat + 0.001, lng - 0.001, lng + 0.001, lat, lat, lng, lng),
    ).fetchone()
    flags = compute_flags(geo)
    return {"lat": lat, "lng": lng, "geocode_score": geo.get("score"), "geocode_type": geo.get("type"),
            "geocode_matched": geo.get("matched"), "geocode_flags": json.dumps(flags) if flags else None,
            "pand_id": near[0] if near else None}


def searchable_text(r: dict) -> str:
    """Same as lib/adminDbSync.ts searchableTextForEntry."""
    keys = ("name", "initials", "name_prefix", "name_prefix_expanded", "entity_type", "occupation",
            "occupation_expanded", "address_street", "address_street_expanded", "address_number", "address_full")
    return " ".join(str(r[k]) for k in keys if r.get(k))


def _addr_key(s: str | None) -> str:
    return " ".join((s or "").lower().split()).rstrip(".").replace("doctor c.", "dr. c.")


def merge_same_persons(db: sqlite3.Connection, stable_ids: set[str]) -> list[list[int]]:
    """Merge persons with the same name and initials whose entries all share one address.

    Stricter than adminDbSync.findOrCreatePersonId (name OR initials), which would
    keep a duplicated street-register entry in its own person. Lowest id wins.
    Returns the merged groups."""
    parent: dict[int, int] = {}
    find = lambda p: p if parent.setdefault(p, p) == p else find(parent[p])
    marks = ",".join("?" * len(stable_ids))
    for name, ini, addr, pid in db.execute(
        f"SELECT name, initials, address_full, person_id FROM entries "
        f"WHERE stable_id IN ({marks}) AND person_id IS NOT NULL AND name IS NOT NULL", [*stable_ids]
    ).fetchall():
        for (cp,) in db.execute("SELECT DISTINCT person_id FROM entries WHERE person_id <> ? AND name = ? "
                                "AND coalesce(initials, '') = coalesce(?, '')", (pid, name, ini)).fetchall():
            others = [a for (a,) in db.execute("SELECT address_full FROM entries WHERE person_id = ?", (cp,))]
            if others and all(_addr_key(a) == _addr_key(addr) for a in others):
                a, b = find(pid), find(cp)
                parent[max(a, b)] = min(a, b)
    groups: dict[int, list[int]] = {}
    for p in parent:
        groups.setdefault(find(p), []).append(p)
    merged = [sorted(g) for g in groups.values() if len(g) > 1]
    for g in merged:
        keep, drop = g[0], g[1:]
        marks = ",".join("?" * len(drop))
        db.execute(f"UPDATE entries SET person_id = ? WHERE person_id IN ({marks})", [keep, *drop])
        db.execute(f"DELETE FROM persons WHERE id IN ({marks})", drop)
        db.execute("UPDATE persons SET entry_count = (SELECT count(*) FROM entries WHERE person_id = ?) "
                   "WHERE id = ?", (keep, keep))
    return merged


def recount_buildings(db: sqlite3.Connection, pand_ids: set) -> None:
    """buildings.entry_count for panden that lost or gained an entry."""
    for pid in pand_ids - {None}:
        db.execute("UPDATE buildings SET entry_count = (SELECT count(*) FROM entries WHERE pand_id = ?) "
                   "WHERE pand_id = ?", (pid, pid))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", type=Path)
    ap.add_argument("--json-dir", type=Path, required=True)
    ap.add_argument("--overrides-dir", type=Path, required=True)
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    rows = list(csv.DictReader(args.csv.open(encoding="utf-8")))
    ids = {f"{r['stem']}:{r['idx']}" for r in rows}
    db = sqlite3.connect(args.db)
    db.row_factory = sqlite3.Row
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    pages: dict[str, list] = {}
    overrides: dict[str, dict] = {}
    pands: set = set()

    for r in rows:
        stem, idx, sid = r["stem"], int(r["idx"]), f"{r['stem']}:{r['idx']}"
        if stem not in pages:
            pages[stem] = _collect_entries_for_index(json.loads((args.json_dir / f"{stem}.json").read_text("utf-8")))
            ov_path = args.overrides_dir / f"{stem}.json"
            overrides[stem] = json.loads(ov_path.read_text("utf-8")) if ov_path.exists() else {}
        base = pages[stem][idx]
        fields = row_fields(r)
        prev = overrides[stem].get(sid, {})
        overrides[stem][sid] = {**prev, "fields": {**prev.get("fields", {}), **fields},
                                "flags": prev.get("flags", {}), "fingerprint": entry_fingerprint(base),
                                "edited_at": now}

        old = dict(db.execute("SELECT * FROM entries WHERE stable_id = ?", (sid,)).fetchone())
        new = {**old, **fields}
        new["address_full"] = " ".join(p for p in (new["address_street_expanded"] or new["address_street"],
                                                   new["address_number"]) if p)
        new["address_full_normalized"] = normalize_address(new["address_full"])
        if new["address_full"] != old["address_full"]:
            loc = twin_location(db, new["address_full"], ids) or pdok_location(db, new["address_full"])
            new.update(loc)
        new["searchable_text"] = searchable_text(new)
        new["edited_at"] = now
        changed = [c for c in new if new[c] != old[c]]
        pands |= {old["pand_id"], new["pand_id"]}
        print(f"{sid:28} {old['address_full']!s:24} -> {new['address_full']:36} pand {old['pand_id']} -> {new['pand_id']}"
              f"  [{', '.join(c for c in changed if c not in ('edited_at', 'searchable_text'))}]")
        db.execute(f"UPDATE entries SET {', '.join(f'{c} = ?' for c in changed)} WHERE stable_id = ?",
                   [new[c] for c in changed] + [sid])
        # Person header: follow the entries when they all share one address now.
        if old["person_id"] is not None:
            addrs = db.execute("SELECT DISTINCT address_full, pand_id FROM entries WHERE person_id = ?",
                               (old["person_id"],)).fetchall()
            if len(addrs) == 1:
                db.execute("UPDATE persons SET canonical_address = ?, canonical_pand_id = ? WHERE id = ?",
                           (addrs[0][0], addrs[0][1], old["person_id"]))

    recount_buildings(db, pands)
    for g in merge_same_persons(db, ids):
        print(f"merge persons {g[1:]} -> {g[0]}")

    if not args.write:
        db.rollback()
        print(f"DRY RUN: {len(rows)} entries")
        return
    db.execute("INSERT INTO entries_fts(entries_fts) VALUES('rebuild')")
    db.commit()
    for stem, data in overrides.items():
        path = args.overrides_dir / f"{stem}.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    print(f"WROTE: {len(rows)} entries, overrides for {len(overrides)} page(s)")


if __name__ == "__main__":
    main()
