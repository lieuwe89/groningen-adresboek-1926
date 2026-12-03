import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_pipeline" / "scripts"))
import street_register_scan as scan  # noqa: E402


def word(i, text, x0, x1, y, line):
    return {"id": f"w_{i:04d}", "text": text, "bbox": [x0, y, x1, y + 15], "line_id": line}


class StreetRegisterScanTest(unittest.TestCase):
    def reading(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "strip.txt"
            path.write_text(text, encoding="utf-8")
            return scan.reading(path)

    def test_unbreak(self):
        self.assertEqual(scan.unbreak("Mineraal- waterfabr. en Bierhandel."), "Mineraalwaterfabr. en Bierhandel.")
        self.assertEqual(scan.unbreak("Import- Maatschappij"), "Import-Maatschappij")
        self.assertEqual(scan.unbreak("Heeren- en Kinderkleeding"), "Heeren- en Kinderkleeding")

    def test_reading_parses_from_the_right(self):
        rows = self.reading("E|8a|Wed.|H.||Groenewold||P|8a Wed. H. Groenewold.\n"
                            "E||Th. A.||Vos|Theol. Stud.|P|Th. A. Vos, Theol. Stud.\n"       # a field short
                            "E||||J. G.|v. d.|Sutherland|Lt. Inf.|P|J. G. v. d. Sutherland, Lt. Inf.\n"  # one too many
                            "E|3|J.|Bos\n")
        self.assertEqual([(r.get("number"), r.get("prefix"), r.get("initials"), r.get("name")) for r in rows[:3]],
                         [("8a", "Wed.", "H.", "Groenewold"), ("", "", "Th. A.", "Vos"),
                          ("", "", "J. G. v. d.", "Sutherland")])
        self.assertEqual(rows[3]["kind"], "U")

    def test_tie_gives_every_word_its_row_and_finds_the_number(self):
        # The OCR reads "1a" as "la", runs a line across the gutter, and misses the number 2.
        page = {"words": [word(1, "Kerklaan.", 100, 200, 10, "l1"),
                          word(2, "la", 20, 40, 40, "l2"), word(3, "C.", 20, 70, 40, "l2"),
                          word(4, "de", 20, 100, 40, "l2"), word(5, "Vos,", 20, 150, 40, "l2"),
                          word(6, "Concierge.", 20, 260, 40, "l2"), word(7, "99", 20, 340, 40, "l2"),
                          word(8, "W.", 60, 90, 70, "l3"), word(9, "Themmen,", 60, 180, 70, "l3"),
                          word(10, "Schilder.", 60, 270, 70, "l3")]}
        words = scan.column_words(page, [(0, 300), (300, 600)], set())
        self.assertEqual([w["id"] for w, _ in words[1]], ["w_0007"])
        rows = self.reading("S|Kerklaan.\nE|1a||C.|de|Vos|Concierge.|P|1a C. de Vos, Concierge.\n"
                            "E|2||W.||Themmen|Schilder.|P|2 W. Themmen, Schilder.\n")
        got, is_number = scan.tie(words[0], rows)
        self.assertEqual(got, [0, 1, 1, 1, 1, 1, 2, 2, 2])
        self.assertEqual([w["text"] for (w, _), n in zip(words[0], is_number) if n], ["la"])


if __name__ == "__main__":
    unittest.main()
