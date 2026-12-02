import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_pipeline" / "scripts"))
import cluster_persons  # noqa: E402

# name, initials, name_prefix, street, number
ENTRIES = [
    ("Clei", "Wed. F.", None, "Kerklaan", "107b"),   # street register: title in the initials
    ("Clei", "F.", "Wed.", "Kerklaan", "107b"),      # name register: title in the prefix
    ("Kramer", "Wed. J.", "Wed.", "Akerkstraat", "3"),
    ("Kramer", "J.", None, "Akerkstraat", "3"),      # not the widow: no title
    ("Bartels", "Mej. S.", None, "Schuitendiep", "86"),
    ("Bartels", "Mej. S.", None, "Schuitendiep", "86"),
]


def make_db(persons_per_entry: bool) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE entries (id INTEGER PRIMARY KEY, name, initials, name_prefix, name_prefix_expanded, "
               "entity_type, occupation_expanded, address_street_expanded, address_number, address_full, pand_id, "
               "person_id)")
    db.execute("CREATE TABLE persons (id INTEGER PRIMARY KEY AUTOINCREMENT, canonical_name, canonical_occupation, "
               "canonical_address, canonical_pand_id, entry_count)")
    for i, (name, ini, prefix, street, number) in enumerate(ENTRIES, 1):
        db.execute("INSERT INTO entries (id, name, initials, name_prefix, name_prefix_expanded, "
                   "address_street_expanded, address_number, address_full, person_id) VALUES (?,?,?,?,?,?,?,?,?)",
                   (i, name, ini, prefix, prefix, street, number, f"{street} {number}", i if persons_per_entry else None))
        if persons_per_entry:
            db.execute("INSERT INTO persons (id, entry_count) VALUES (?, 1)", (i,))
    return db


def persons(db: sqlite3.Connection) -> list[int]:
    return [p for (p,) in db.execute("SELECT person_id FROM entries ORDER BY id")]


class ClusterPersonsTest(unittest.TestCase):
    def test_split_title(self):
        self.assertEqual(cluster_persons.split_title("Wed. F."), ("f", frozenset({"wed"})))
        self.assertEqual(cluster_persons.split_title("F.", "Mevr. Wed."), ("f", frozenset({"mevr", "wed"})))
        self.assertEqual(cluster_persons.split_title("W. E. D."), ("wed", frozenset()))
        self.assertEqual(cluster_persons.split_title("Gez."), ("", frozenset({"gez"})))
        self.assertEqual(cluster_persons.split_title("Prof. Dr. J."), ("j", frozenset({"prof", "dr"})))
        self.assertEqual(cluster_persons.split_title("J.", "Prof. Dr."), ("j", frozenset({"prof", "dr"})))
        self.assertEqual(cluster_persons.split_title("M. R.", "Mevr."), ("mr", frozenset({"mevr"})))
        self.assertEqual(cluster_persons.split_title("Jhr. Mr. O. Q."), ("oq", frozenset({"jhr", "mr"})))
        self.assertEqual(cluster_persons.split_title("Drs. I. R.", "Ir."), ("ir", frozenset({"drs", "ir"})))

    def test_cluster_ignores_where_the_title_stands(self):
        db = make_db(persons_per_entry=False)
        cluster_persons.cluster(db)
        p = persons(db)
        self.assertEqual(p[0], p[1])        # Wed. F. Clei, either spelling
        self.assertNotEqual(p[2], p[3])     # Wed. J. Kramer and J. Kramer
        self.assertEqual(p[4], p[5])

    def test_merge_titled_on_a_live_db(self):
        db = make_db(persons_per_entry=True)
        self.assertEqual(cluster_persons.merge_titled(db), [[1, 2]])
        self.assertEqual(persons(db), [1, 1, 3, 4, 5, 6])  # same initials (5, 6): not this step's business
        self.assertEqual(db.execute("SELECT canonical_name, canonical_address, entry_count FROM persons WHERE id = 1")
                         .fetchone(), ("Wed. F. Clei", "Kerklaan 107b", 2))
        self.assertIsNone(db.execute("SELECT 1 FROM persons WHERE id = 2").fetchone())
        self.assertEqual(cluster_persons.merge_titled(db), [])


if __name__ == "__main__":
    unittest.main()
