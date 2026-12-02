import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_pipeline" / "scripts"))
import move_titles  # noqa: E402


class MoveTitlesTest(unittest.TestCase):
    def test_move_title(self):
        m = move_titles.move_title
        self.assertEqual(m("Wed. J.", None, None), ("J.", "Wed.", "Weduwe"))
        self.assertEqual(m("Wed. J.", "Wed.", "Weduwe"), ("J.", "Wed.", "Weduwe"))  # already in the prefix
        self.assertEqual(m("Mr. J. J.", "Wed.", "Weduwe"), ("J. J.", "Wed. Mr.", "Weduwe Meester"))
        self.assertEqual(m("Mej. A.", "v. d.", "van der"), ("A.", "Mej. v. d.", "Mejuffrouw van der"))
        self.assertEqual(m("Prof. Dr. D.", None, None), ("D.", "Prof. Dr.", "Professor Doctor"))
        self.assertEqual(m("Gez.", None, None), (None, "Gez.", "Gezusters"))
        self.assertEqual(m("Mej.J.A.M.", "Mej.", "Mejuffrouw"), ("J.A.M.", "Mej.", "Mejuffrouw"))  # no space
        self.assertEqual(m("Mej.T.", None, None), ("T.", "Mej.", "Mejuffrouw"))
        self.assertIsNone(m("Wedekind", None, None))
        self.assertIsNone(m("M. R.", "Mevr.", "Mevrouw"))  # initials, not "Mr."
        self.assertIsNone(m(None, "Wed.", "Weduwe"))

    def test_move_in_db(self):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE entries (id INTEGER PRIMARY KEY, name, initials, name_prefix, name_prefix_expanded, "
                   "person_id)")
        db.execute("CREATE TABLE persons (id INTEGER PRIMARY KEY, canonical_name)")
        db.executemany("INSERT INTO entries VALUES (?,?,?,?,?,?)", [
            (1, "Clei", "Wed. F.", None, None, 7),
            (2, "Clei", "F.", "Wed.", "Weduwe", 7),
            (3, "Holt", "J.", None, None, 8)])
        db.executemany("INSERT INTO persons VALUES (?,?)", [(7, "Wed. F. Clei"), (8, "J. Holt")])
        self.assertEqual(move_titles.move_in_db(db), 1)
        self.assertEqual(db.execute("SELECT initials, name_prefix, name_prefix_expanded FROM entries WHERE id = 1")
                         .fetchone(), ("F.", "Wed.", "Weduwe"))
        self.assertEqual(db.execute("SELECT canonical_name FROM persons ORDER BY id").fetchall(),
                         [("F. Weduwe Clei",), ("J. Holt",)])
        self.assertEqual(move_titles.move_in_db(db), 0)


if __name__ == "__main__":
    unittest.main()
