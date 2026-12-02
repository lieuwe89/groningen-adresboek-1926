import importlib.util
import sqlite3
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_pipeline"))
sys.path.insert(0, str(ROOT / "_pipeline" / "scripts"))
spec = importlib.util.spec_from_file_location("apply_admin_fixes", ROOT / "_pipeline" / "scripts" / "apply_admin_fixes.py")
fixes = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(fixes)

GROENHOF = {"name": "Groenhof", "initials": "H. G.", "name_prefix": None,
            "address_street": "Hoendiepskade", "address_number": "18b", "occupation": "Hoofd e. sch."}


class ApplyAdminFixesTest(unittest.TestCase):
    def test_fingerprint_matches_lib_overrides(self):
        # Reference value from lib/overrides.ts entryFingerprint (computed with node).
        self.assertEqual(fixes.entry_fingerprint(GROENHOF), "sha1:c537629b1d1402f3fd89eb3add66c9d6a4fe2e97")

    def test_row_fields(self):
        row = {"stem": "s", "idx": "23", "address_street": "Dr. C. Hofstede de Grootkade",
               "address_number": "", "name_prefix": "NULL", "initials": "D.", "name": "", "occupation": "",
               "golden_seq": "98", "note": "x"}
        self.assertEqual(fixes.row_fields(row), {
            "address_street": "Dr. C. Hofstede de Grootkade",
            "address_street_expanded": "Dr. C. Hofstede de Grootkade",
            "name_prefix": None, "initials": "D.",
        })

    def test_twin_location_reuses_pand(self):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE entries (stable_id TEXT, address_full_normalized TEXT, lat REAL, lng REAL,"
                   " geocode_score REAL, geocode_type TEXT, geocode_matched TEXT, geocode_flags TEXT, pand_id TEXT)")
        db.execute("INSERT INTO entries VALUES ('a:1', 'dr. c. hofstede de grootkade 18b', 53.2, 6.5, 9, 'adres', 'm', NULL, 'P1')")
        db.execute("INSERT INTO entries VALUES ('b:2', 'dr. c. hofstede de grootkade 18b', NULL, NULL, NULL, NULL, NULL, NULL, NULL)")
        db.execute("INSERT INTO entries VALUES ('c:3', 'dr. c. hofstede de grootkade 15.', 53.2, 6.5, 9, 'adres', 'm', NULL, 'P15')")
        self.assertEqual(fixes.twin_location(db, "Dr. C. Hofstede de Grootkade 18b", exclude={"b:2"})["pand_id"], "P1")
        self.assertEqual(fixes.twin_location(db, "Dr. C. Hofstede de Grootkade 15", exclude=set())["pand_id"], "P15")
        self.assertIsNone(fixes.twin_location(db, "Dr. C. Hofstede de Grootkade 18b", exclude={"a:1", "b:2"}))

    def test_merge_same_persons(self):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE entries (stable_id TEXT, name TEXT, initials TEXT, address_full TEXT, person_id INT)")
        db.execute("CREATE TABLE persons (id INT, entry_count INT)")
        db.executemany("INSERT INTO persons VALUES (?, 1)", [(1,), (2,), (3,), (4,)])
        db.executemany("INSERT INTO entries VALUES (?, ?, ?, ?, ?)", [
            ("nr:1", "Groenhof", "H. G.", "Dr. C. Hofstede de Grootkade 18b.", 1),   # name register
            ("sr:29", "Groenhof", "H. G.", "Dr. C. Hofstede de Grootkade 18b", 2),   # street register
            ("sr:125", "Groenhof", "H. G.", "Dr. C. Hofstede de Grootkade 18b", 2),  # its duplicate
            ("nr:2", "Groenhof", "L.", "Dr. C. Hofstede de Grootkade 18b", 3),       # other initials
            ("nr:3", "Groenhof", "H. G.", "Petrus Hendrikszstraat 59", 4),           # other address
        ])
        self.assertEqual(fixes.merge_same_persons(db, {"sr:29", "sr:125"}), [[1, 2]])
        self.assertEqual(db.execute("SELECT person_id FROM entries ORDER BY rowid").fetchall(), [(1,), (1,), (1,), (3,), (4,)])
        self.assertEqual(db.execute("SELECT id, entry_count FROM persons ORDER BY id").fetchall(), [(1, 3), (3, 1), (4, 1)])

    def test_recount_buildings(self):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE entries (stable_id TEXT, pand_id TEXT)")
        db.execute("CREATE TABLE buildings (pand_id TEXT, entry_count INT)")
        db.executemany("INSERT INTO buildings VALUES (?, ?)", [("old", 2), ("new", 0), ("other", 9)])
        db.executemany("INSERT INTO entries VALUES (?, ?)", [("a:1", "old"), ("a:2", "new")])  # a:2 moved old -> new
        fixes.recount_buildings(db, {"old", "new", None})
        self.assertEqual(db.execute("SELECT pand_id, entry_count FROM buildings ORDER BY pand_id").fetchall(),
                         [("new", 1), ("old", 1), ("other", 9)])


if __name__ == "__main__":
    unittest.main()
