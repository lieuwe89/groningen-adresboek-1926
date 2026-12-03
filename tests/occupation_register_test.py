import gzip
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "_pipeline" / "scripts"), str(ROOT / "_pipeline" / "fixes")]
import occupation_register_page as page  # noqa: E402
import occupation_register_scan as scan  # noqa: E402

STEM = "1769_19525-1926_0899"


def word(i, text, x0, x1, y):
    return {"id": f"w_{i:04d}", "text": text, "bbox": [x0, y, x1, y + 15], "line_id": f"line_{y:04d}"}


class OccupationRegisterTest(unittest.TestCase):
    def test_reading(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "strip.txt"
            path.write_text("X|Dagelijksche dienst op\n"
                            "K|Café-Rest., Koffiehuizen en Logementen.|Café-Restaurants, Koffiehuizen en Logementen\n"
                            "E|Boer|Wed.|J. W.|de||P|Boer (Wed. J. W. de)\n"
                            "E|Maison Vos.||||||O|Maison Vos.\n"
                            "E|J. W.|de||P|Boer (Wed. J. W. de)\n"          # fields missing
                            "E|Bakker||E.|||P|Dekker (E.)\n"                # name is not on the line
                            "Z|(Zie Koffie en Thee.)\nA|D.\n", encoding="utf-8")
            rows = scan.reading(path)
        self.assertEqual([r["kind"] for r in rows], ["X", "H", "E", "E", "U", "U", "Z", "A"])
        self.assertEqual((rows[1]["printed"], rows[1]["expanded"]),
                         ("Café-Rest., Koffiehuizen en Logementen", "Café-Restaurants, Koffiehuizen en Logementen"))
        self.assertEqual((rows[2]["name"], rows[2]["initials"], rows[2]["prefix"], rows[2]["org"]),
                         ("Boer", "J. W. de", "Wed.", False))
        self.assertEqual((rows[3]["name"], rows[3]["org"]), ("Maison Vos", True))

    def test_one_line_gives_a_word_over_two_lines_the_line_of_its_row(self):
        # "Schuil" is boxed over its own line and the next; "w" of the next line strayed into the row.
        box = lambda i, x, y0, y1: ({"id": f"w{i}", "bbox": [x, y0, x + 50, y1]}, i)
        words = [box(0, 0, 0, 30), box(1, 0, 34, 94), box(2, 60, 68, 96), box(3, 0, 68, 98), box(4, 0, 102, 132)]
        got = [0, 1, 1, 2, 3]
        self.assertEqual(scan.one_line(words, got), {"w1": (34, 64)})
        self.assertEqual(got, [0, 1, None, 2, 3])

    def test_build_carries_the_heading_and_keeps_a_printed_address(self):
        words = [word(1, "Dagelijksche", 100, 300, 10), word(2, "Banken.", 150, 250, 100),
                 word(3, "Bank-Associatie", 100, 250, 130), word(4, "(Guldenstr.", 260, 340, 130), word(5, "24)", 345, 370, 130),
                 word(6, "Penon", 500, 560, 100), word(7, "(P.", 565, 590, 100), word(8, "H.)", 595, 620, 100)]
        words[7]["text"] = "B.)"  # misread; the W row sets it right, and adds a word the OCR missed
        tsv = ("!\tcolumns\t90-400,400-800\t0.0\t100\n"
               "W\t8\tH.)\t\nW\t9\tJr.\t625,100,650,115\n"
               "X\t1\trunning head\n"
               "@\t1\nH\t2\tBanken\tBanken\n"
               "E\t3-5\tBank-Associatie\t\t\torg\tGuldenstr. 24\n"
               "@\t2\nH\t\tBanken\tBanken\n"           # the list runs on in the next column: no new block
               "E\t6-9\tPenon\tP. H.\t\t\t\n")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            with gzip.open(tmp / "pagina-0899.words.json.gz", "wt", encoding="utf-8") as f:
                json.dump(words, f)
            (tmp / "pagina-0899.tsv").write_text(tsv, encoding="utf-8")
            db = sqlite3.connect(tmp / "db.sqlite")
            cols = ["entry_index", "name", "initials", "name_prefix", "occupation", "occupation_expanded", "fingerprint",
                    "edited_at", *page.ADDRESS, *page.LOC]
            db.execute("CREATE TABLE pages (id INTEGER PRIMARY KEY, stem TEXT)")
            db.execute(f"CREATE TABLE entries (page_id INTEGER, {', '.join(cols)})")
            db.execute("INSERT INTO pages VALUES (1, ?)", (STEM,))
            # The old reading: the running head as occupation, and the bank's address also on a name that prints none.
            for i, name in enumerate(["Bank-Associatie", "Penon"]):
                db.execute("INSERT INTO entries (page_id, entry_index, name, occupation, address_number, address_full, pand_id) "
                           "VALUES (1, ?, ?, 'Dagelijksche dienst op', '24', 'Guldenstraat 24', 'pand-1')", (i, name))
            db.commit()
            page.build(str(tmp / "db.sqlite"), str(tmp / "pagina-0899.tsv"))
            with gzip.open(tmp / "pagina-0899.payload.json.gz", "rt", encoding="utf-8") as f:
                payload = json.load(f)
        self.assertEqual([(b["occupation_name"], len(b["entries"])) for b in payload["occupations"]], [("Banken", 2)])
        bank, penon = payload["rows"]
        self.assertEqual((bank["occupation"], bank["entity_type"], bank["address_full"], bank["pand_id"]),
                         ("Banken", None, "Guldenstraat 24", "pand-1"))  # no organization: it keeps its person
        self.assertEqual((penon["initials"], penon["address_full"], penon["pand_id"]), ("P. H.", None, None))
        self.assertEqual([w["text"] for w in payload["words"][-2:]], ["H.)", "Jr."])
        self.assertEqual(payload["words"][-1]["bbox"], [625, 100, 650, 115])


if __name__ == "__main__":
    unittest.main()
