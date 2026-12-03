import re
import sqlite3
import logging
import sys
from collections import defaultdict

log = logging.getLogger("cluster_persons")

# "Wed. F." in the initials and "F." with name_prefix "Wed." are one person:
# the extraction puts the title in either field.
_TITLE = r"\b(?:wed|mej|mevr|gez|dr|mr|ds|prof|jhr|ir|drs)\b\.?"
# A space after the title, or none after its period ("Mej.J.A.M.").
_LEADING_TITLE = re.compile(rf"\s*({_TITLE})(?:\s+|(?<=\.))", re.I)


def norm(s):
    """Lowercase letters and digits only."""
    return "".join(c.lower() for c in str(s or "") if c.isalnum())


def _strip_title(initials):
    """("F.", {"wed"}) for "Wed. F."."""
    rest, titles = (initials or "") + " ", set()
    while m := _LEADING_TITLE.match(rest):
        titles.add(norm(m.group(1)))
        rest = rest[m.end():]
    return rest.strip(), titles


def split_title(initials, name_prefix=None):
    """(initials without a leading title, the titles of initials and name_prefix), both normalised."""
    rest, titles = _strip_title(initials)
    titles.update(norm(t) for t in re.findall(_TITLE, name_prefix or "", re.I))
    return norm(rest), frozenset(titles)


def same_person(m1, m2):
    """Two rows (id, name, initials, occupation_expanded, street, number, pand_id, name_prefix)
    with the same name and the same initials apart from a title: one person when they share
    an occupation, an address or a pand. Rows whose initials differ only by a title must carry
    the same title ("Wed. J. Kramer" is not the "J. Kramer" next to her)."""
    if norm(m1[2]) != norm(m2[2]) and split_title(m1[2], m1[7])[1] != split_title(m2[2], m2[7])[1]:
        return False
    if norm(m1[3]) and norm(m1[3]) == norm(m2[3]):
        return True
    if norm(m1[4]) and norm(m1[5]) and (norm(m1[4]), norm(m1[5])) == (norm(m2[4]), norm(m2[5])):
        return True
    return bool(m1[6] and m1[6] == m2[6])


_ROWS = """
    SELECT id, name, initials, occupation_expanded, address_street_expanded, address_number, pand_id,
           name_prefix{extra}
    FROM entries
    WHERE name IS NOT NULL AND name != ''
      AND (entity_type IS NULL OR entity_type = '' OR entity_type = 'person'){where}
"""


def merge_titled(conn: sqlite3.Connection) -> list[list[int]]:
    """On a live DB (prod has admin edits, so no rebuild): merge the persons that only a title
    in the initials kept apart. Lowest id wins. Returns the merged groups; the caller commits."""
    groups = defaultdict(list)
    for row in conn.execute(_ROWS.format(extra=", person_id", where=" AND person_id IS NOT NULL")):
        groups[(norm(row[1]), split_title(row[2])[0])].append(row)
    parent: dict[int, int] = {}

    def find(p):
        while parent.setdefault(p, p) != p:
            p = parent[p]
        return p

    for members in groups.values():
        for i, m1 in enumerate(members):
            for m2 in members[i + 1:]:
                # Rows with the same initials were compared when their persons were made.
                if m1[8] != m2[8] and norm(m1[2]) != norm(m2[2]) and same_person(m1, m2):
                    a, b = find(m1[8]), find(m2[8])
                    parent[max(a, b)] = min(a, b)
    by_root = defaultdict(list)
    for p in parent:
        by_root[find(p)].append(p)
    merged = [sorted(g) for g in by_root.values() if len(g) > 1]
    for keep, *drop in merged:
        marks = ",".join("?" * len(drop))
        conn.execute(f"UPDATE entries SET person_id = ? WHERE person_id IN ({marks})", [keep, *drop])
        conn.execute(f"DELETE FROM persons WHERE id IN ({marks})", drop)
        name = occ = addr = pand = None
        rows = conn.execute("SELECT initials, name_prefix_expanded, name, occupation_expanded, address_full, pand_id "
                            "FROM entries WHERE person_id = ? ORDER BY id", (keep,)).fetchall()
        for ini, prefix, nm, o, a, pd in rows:  # as cluster() below: the longest value wins
            # "Wed. P." with prefix "Weduwe": say the title once.
            full = " ".join(filter(None, [_strip_title(ini)[0] if prefix else ini, prefix, nm]))
            name = full if not name or len(full) > len(name) else name
            occ = o if o and (not occ or len(o) > len(occ)) else occ
            addr = a if a and (not addr or len(a) > len(addr)) else addr
            pand = pand or pd
        conn.execute("UPDATE persons SET canonical_name = ?, canonical_occupation = ?, canonical_address = ?, "
                     "canonical_pand_id = ?, entry_count = ? WHERE id = ?", (name, occ, addr, pand, len(rows), keep))
    return merged

def cluster(conn: sqlite3.Connection):
    """
    Groups entries into 'persons' based on shared attributes:
    1. Exact Name + Initials match AND (Exact Address OR Exact Occupation)
    """
    cur = conn.cursor()

    log.info("Clustering entries by person...")

    # 1. Create persons table and alter entries
    cur.execute("DROP TABLE IF EXISTS persons;")
    cur.execute("""
        CREATE TABLE persons (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            canonical_name TEXT,
            canonical_occupation TEXT,
            canonical_address TEXT,
            canonical_pand_id TEXT,
            entry_count INTEGER DEFAULT 0
        );
    """)

    # Add person_id to entries if not exists
    try:
        cur.execute("ALTER TABLE entries ADD COLUMN person_id INTEGER REFERENCES persons(id);")
    except sqlite3.OperationalError:
        # Column already exists (if running multiple times)
        pass

    cur.execute("CREATE INDEX IF NOT EXISTS idx_entries_person_id ON entries(person_id);")

    # 2. Fetch all entries with name and initials
    cur.execute(_ROWS.format(extra="", where=""))
    rows = cur.fetchall()

    # We will build clusters iteratively.
    # A cluster is a set of entry IDs.
    # Group by normalized (name, initials) first to reduce complexity.

    groups = defaultdict(list)
    for row in rows:
        eid, name, inits, occ, street, num, pand, prefix = row
        n_name = norm(name)
        n_inits = split_title(inits)[0]
        if not n_name: continue
        groups[(n_name, n_inits)].append(row)

    clusters = [] # list of lists of entry IDs

    for (n_name, n_inits), members in groups.items():
        if len(members) == 1:
            clusters.append([members[0][0]])
            continue

        # Within this group (same name + initials), we need to link members.
        # Two members link if they share an occupation, or share an address.
        # This is a graph connected-components problem.

        # Build adjacency list
        adj = {m[0]: set() for m in members}

        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                m1 = members[i]
                m2 = members[j]

                linked = same_person(m1, m2)

                if linked:
                    adj[m1[0]].add(m2[0])
                    adj[m2[0]].add(m1[0])

        # Find connected components
        visited = set()
        for m in members:
            eid = m[0]
            if eid not in visited:
                comp = []
                stack = [eid]
                while stack:
                    curr = stack.pop()
                    if curr not in visited:
                        visited.add(curr)
                        comp.append(curr)
                        stack.extend(adj[curr] - visited)
                clusters.append(comp)

    log.info(f"  Created {len(clusters)} person clusters from {len(rows)} named entries")

    # 3. Insert into persons table and update entries
    # To avoid many small transactions, we batch
    person_inserts = []
    entry_updates = []

    # We need a quick lookup to determine canonicals.
    # Just query again for the full data of these IDs.

    for comp in clusters:
        # For canonical values, we pick the most complete ones from the component.
        person_inserts.append((len(comp),)) # Just a placeholder, we'll get the ID via returning or auto-increment.

    # SQLite doesn't easily support RETURNING in executemany with full batching cleanly for this logic.
    # So we'll insert one by one or in chunks, fetching the IDs.

    person_id_map = {} # eid -> pid
    for comp in clusters:
        # Find best canonicals
        c_name, c_occ, c_addr, c_pand = None, None, None, None

        # We need the actual data to determine canonical. We can pull it from `rows` by making a dict.
        # But let's just query it.
        placeholders = ",".join("?" for _ in comp)
        cur.execute(f"""
            SELECT name, initials, name_prefix_expanded, occupation_expanded, address_full, pand_id
            FROM entries WHERE id IN ({placeholders})
        """, comp)

        comp_data = cur.fetchall()

        for d in comp_data:
            name, inits, prefix, occ, addr, pand = d

            # Best name
            full_name = " ".join(filter(None, [inits, prefix, name]))
            if not c_name or len(full_name) > len(c_name):
                c_name = full_name

            # Best occupation
            if occ and (not c_occ or len(occ) > len(c_occ)):
                c_occ = occ

            # Best address
            if addr and (not c_addr or len(addr) > len(c_addr)):
                c_addr = addr

            if pand and not c_pand:
                c_pand = pand

        cur.execute("""
            INSERT INTO persons (canonical_name, canonical_occupation, canonical_address, canonical_pand_id, entry_count)
            VALUES (?, ?, ?, ?, ?)
        """, (c_name, c_occ, c_addr, c_pand, len(comp)))

        pid = cur.lastrowid

        for eid in comp:
            entry_updates.append((pid, eid))

    # Update entries
    cur.executemany("UPDATE entries SET person_id = ? WHERE id = ?", entry_updates)

    conn.commit()
    log.info("Finished clustering.")


if __name__ == "__main__":
    # python3 cluster_persons.py merge <db> [--write]   (stdlib only; back up the DB first)
    if len(sys.argv) < 3 or sys.argv[1] != "merge":
        sys.exit(__doc__ or "usage: cluster_persons.py merge <db> [--write]")
    db = sqlite3.connect(sys.argv[2])
    groups = merge_titled(db)
    print(f"{len(groups)} persons take in {sum(len(g) - 1 for g in groups)} others")
    if "--write" in sys.argv:
        db.commit()
        print("WROTE")
    else:
        db.rollback()
        print("DRY RUN")
