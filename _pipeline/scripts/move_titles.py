#!/usr/bin/env python3
"""
A title belongs in name_prefix, not in the initials. The extraction writes
"Wed. J." in the initials of about 2,300 entries; this moves the title to
name_prefix (and its expansion to name_prefix_expanded), as most entries
already have it: initials "J.", prefix "Wed.", expanded "Weduwe".

build_db.py calls move_title for every entry, so a rebuild keeps it. On a live
DB (prod has admin edits, so no rebuild):

  python3 move_titles.py <db> [--write]     (stdlib and cluster_persons.py; back up the DB first)

The page JSON and the fingerprint stay as extracted: the site shows the DB
fields, and the fingerprint names the entry the overrides and page fixes mean.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cluster_persons import _LEADING_TITLE, norm  # noqa: E402

# Written out by hand: the extraction expands "Mr." as Meneer and "Gez." as Gezamenlijk.
EXPANDED = {"wed": "Weduwe", "mej": "Mejuffrouw", "mevr": "Mevrouw", "gez": "Gezusters", "dr": "Doctor",
            "mr": "Meester", "ds": "Dominee", "prof": "Professor", "jhr": "Jonkheer", "ir": "Ingenieur",
            "drs": "Doctorandus"}


def _lead(text: str | None) -> tuple[list[str], str]:
    """(["Wed.", "Mr."], "J. J.") for "Wed. Mr. J. J."."""
    rest, titles = (text or "") + " ", []
    while m := _LEADING_TITLE.match(rest):
        titles.append(m.group(1))
        rest = rest[m.end():]
    return titles, rest.strip()


def move_title(initials, prefix, expanded):
    """(initials, name_prefix, name_prefix_expanded) with the titles of the initials moved to
    the prefix, after the titles it has and before a tussenvoegsel. None when there is none to move."""
    moved, rest = _lead(initials)
    if not moved:
        return None
    have, tail = _lead(prefix)
    add = [t for t in moved if norm(t) not in {norm(h) for h in have}]
    words = (expanded or "").split()  # one word per title: "Weduwe Meester" for "Wed. Mr."
    if add:
        words[len(have):len(have)] = [EXPANDED[norm(t)] for t in add]
    return rest or None, " ".join(have + add + [tail]).strip(), " ".join(words) or None


def move_in_db(db: sqlite3.Connection) -> int:
    """Move the titles in every entry; refresh the names of the persons they belong to. The caller commits."""
    persons, n = set(), 0
    for eid, initials, prefix, expanded, pid in db.execute(
            "SELECT id, initials, name_prefix, name_prefix_expanded, person_id FROM entries "
            "WHERE initials IS NOT NULL").fetchall():
        new = move_title(initials, prefix, expanded)
        if new:
            # The FTS index follows through the entries_au trigger.
            db.execute("UPDATE entries SET initials = ?, name_prefix = ?, name_prefix_expanded = ? WHERE id = ?",
                       (*new, eid))
            persons.add(pid)
            n += 1
    for pid in persons - {None}:
        name = None
        for parts in db.execute("SELECT initials, name_prefix_expanded, name FROM entries WHERE person_id = ? "
                                "ORDER BY id", (pid,)):
            full = " ".join(filter(None, parts))  # as cluster_persons.py: the longest name wins
            name = full if not name or len(full) > len(name) else name
        db.execute("UPDATE persons SET canonical_name = ? WHERE id = ?", (name, pid))
    return n


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    conn = sqlite3.connect(sys.argv[1])
    print(f"{move_in_db(conn)} entries: title moved from the initials to the prefix")
    if "--write" in sys.argv:
        conn.commit()
        print("WROTE")
    else:
        conn.rollback()
        print("DRY RUN")
