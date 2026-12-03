"""Reading-order street placement for the street register (_pipeline/fixes/2026-12-02-straat-leesvolgorde.py)."""
import importlib.util
import sqlite3
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "leesvolgorde", Path(__file__).resolve().parents[1] / "_pipeline" / "fixes" / "2026-12-02-straat-leesvolgorde.py")
fix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fix)


def twin(key, ini="", letter=""):
    return {"key": key, "ini": ini, "letter": letter, "r": {}}


def entry(number, name, initials="J."):
    return {"r": {"address_number": number, "name": name, "initials": initials}}


class PlaceTest(unittest.TestCase):
    twins = {("bos", 1): [twin("astraat", "j")], ("smit", 3): [twin("astraat", "j")],
             ("vries", 5): [twin("astraat", "j"), twin("zweg", "j")],  # two streets: the neighbours decide
             ("mulder", 9): [twin("zweg", "j")],  # one street, but no neighbour agrees
             ("dijk", 11): [twin("astraat", "j")], ("boer", 13): [twin("astraat", "p")]}  # other initials

    def place(self, *entries):
        seq = list(entries)
        fix.place(seq, self.twins)
        return [(it["street"], it["cls"]) for it in seq]

    def test_twin_needs_a_neighbour_in_the_same_street(self):
        got = self.place(entry("1", "Bos"), entry("3", "Smit"), entry("9", "Mulder"), entry("11", "v. Dijk"))
        self.assertEqual(got, [("astraat", "twin"), ("astraat", "twin"), (None, "twin-alone"), ("astraat", "twin")])

    def test_neighbours_choose_between_two_twin_streets(self):
        got = self.place(entry("1", "Bos"), entry("5", "de Vries"), entry("3", "Smit"))
        self.assertEqual(got[1], ("astraat", "twin-multi"))

    def test_reading_order_alone_is_only_reported(self):
        got = self.place(entry("1", "Bos"), entry("7", "Onbekend"), entry("13", "Boer"), entry("3", "Smit"))
        self.assertEqual(got[1], ("astraat", "neighbours"))
        self.assertEqual(got[2], ("astraat", "neighbours"))  # J. Boer is not P. Boer

    def test_columns_and_reading_order(self):
        words = [{"id": f"w_{i:04d}", "text": t, "bbox": b, "line_id": f"l{i}"} for i, (t, b) in enumerate([
            ("12", [100, 500, 130, 515]), ("3", [700, 100, 715, 115]), ("7a", [1300, 300, 1335, 315]),
            ("14", [100, 600, 130, 615]), ("5", [695, 200, 715, 215]), ("9", [1310, 400, 1335, 415])])]
        rows = [{"address_word_ids": '["w_0002"]', "word_ids": "[]", "entry_bbox": None},
                {"address_word_ids": "[]", "word_ids": '["w_0001", "w_0000"]', "entry_bbox": None},
                {"address_word_ids": "[]", "word_ids": "[]", "entry_bbox": "[90, 700, 400, 715]"}]
        got = [it["pos"] for it in fix.reading_order(rows, {"words": words}, 650)]
        self.assertEqual(got, [(650, 2, 300), (650, 1, 100), (650, 0, 700)])


class ReadingTest(unittest.TestCase):
    def test_entry_takes_the_heading_above_it(self):
        text = ("# head\n!\tcolumns\t1-2\nS\t\tBleekerstraat (Nieuwe)\tNieuwe Blekerstraat\n@\t1\n"
                "E\t24\t25-27\t11a\tC.\tPostema\tSchilder.\nN\t159\t19\nU\t1-2\tBoersma, Med.\n"
                "S\t20\tBoumanstraat\nE\t\t3\t2\tJ. v. d.\tBerg\n")
        self.assertEqual(list(fix.reading_rows(text)),
                         [("postema", 11, ("Bleekerstraat (Nieuwe)", "Nieuwe Blekerstraat")),
                          ("berg", 2, ("Boumanstraat", "Boumanstraat"))])


class ApplyTest(unittest.TestCase):
    def test_guard_keeps_a_changed_entry(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db_path, payload_path = Path(tmp) / "t.sqlite", Path(tmp) / "p.json"
            db = sqlite3.connect(db_path)
            db.executescript("""
                CREATE TABLE pages (id INTEGER PRIMARY KEY, section TEXT);
                CREATE TABLE entries (id INTEGER PRIMARY KEY, page_id INT, stable_id TEXT, name TEXT, address_street TEXT,
                    address_number TEXT, address_full TEXT, edited_at TEXT, pand_id TEXT, person_id INT);
                CREATE VIRTUAL TABLE entries_fts USING fts5(name, content='entries', content_rowid='id');
                CREATE TABLE persons (id INTEGER PRIMARY KEY, canonical_address TEXT, canonical_pand_id TEXT);
                CREATE TABLE buildings (pand_id TEXT PRIMARY KEY, geometry TEXT, bbox_west, bbox_south, bbox_east, bbox_north,
                    centroid_lat, centroid_lng, address_count INT, entry_count INT, bouwjaar INT);
                INSERT INTO pages VALUES (1, 'street_register');
                INSERT INTO entries VALUES (1, 1, 'p:0', 'Bos', NULL, '1', '1', NULL, NULL, 7),
                                           (2, 1, 'p:1', 'Smit', NULL, '3', '3', '2026-12-02', NULL, NULL);
                INSERT INTO persons VALUES (7, '1', NULL);
            """)
            db.commit()
            guard = {"name": None, "address_street": None, "address_number": None, "edited_at": None, "pand_id": None}
            change = {"address_street": "A-straat", "address_full": "A-straat 1", "pand_id": "P1"}
            payload_path.write_text(json.dumps({
                "entries": {"p:0": {"guard": {**guard, "name": "Bos", "address_number": "1"}, "set": change, "person": {"id": 7, "old": "1"}},
                            "p:1": {"guard": {**guard, "name": "Smit", "address_number": "3"}, "set": change, "person": None}},
                "buildings": {"P1": {"geometry": "{}", "bbox": [6.5, 53.2, 6.6, 53.3], "address_count": 1, "bouwjaar": 1900}}}))
            fix.apply(str(db_path), str(payload_path))
            self.assertEqual(db.execute("SELECT address_street, pand_id FROM entries ORDER BY id").fetchall(),
                             [("A-straat", "P1"), (None, None)])  # p:1 was edited after build
            self.assertEqual(db.execute("SELECT * FROM persons").fetchall(), [(7, "A-straat 1", "P1")])
            self.assertEqual(db.execute("SELECT entry_count FROM buildings").fetchall(), [(1,)])


if __name__ == "__main__":
    unittest.main()
