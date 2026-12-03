import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("columns", ROOT / "_pipeline" / "pipeline" / "columns.py")
columns = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(columns)

# Page 0682 (width 1877): Groenhof sits in the right column; the LLM also took
# "H. A. Benes." (line_0076) from the left column because word ids run across columns.
WORDS = [
    ("w_0259", 1280, "line_0075"), ("w_0260", 1353, "line_0075"),
    ("w_0261", 1408, "line_0075"), ("w_0262", 1464, "line_0075"),
    ("w_0263", 282, "line_0076"), ("w_0264", 336, "line_0076"), ("w_0265", 391, "line_0076"),
    ("w_0269", 1553, "line_0078"), ("w_0270", 1659, "line_0078"), ("w_0271", 1712, "line_0078"),
]


def groenhof():
    return {
        "word_ids": ["w_0259", "w_0260", "w_0261", "w_0262", "w_0263", "w_0264", "w_0265",
                     "w_0269", "w_0270", "w_0271"],
        "name_word_ids": ["w_0260", "w_0261", "w_0262", "w_0263", "w_0264", "w_0265"],
        "address_word_ids": ["w_0259"],
    }


class ColumnsTest(unittest.TestCase):
    def setUp(self):
        self.line_x1 = columns.line_x1_by_word(WORDS)

    def test_drops_line_from_other_column(self):
        e = groenhof()
        self.assertEqual(columns.drop_other_column_words(e, self.line_x1, 1877), 3)
        self.assertNotIn("w_0263", e["word_ids"])
        self.assertIn("w_0271", e["word_ids"])  # indented continuation line stays
        self.assertEqual(e["name_word_ids"], ["w_0260", "w_0261", "w_0262"])
        self.assertEqual(e["address_word_ids"], ["w_0259"])

    def test_stray_first_word_does_not_win(self):
        # Even when the stray line comes first, the column with most name/address words wins.
        e = groenhof()
        e["word_ids"] = ["w_0263"] + [w for w in e["word_ids"] if w != "w_0263"]
        e["address_word_ids"] = ["w_0263", "w_0259"]
        e["name_word_ids"] = ["w_0260", "w_0261", "w_0262"]
        columns.drop_other_column_words(e, self.line_x1, 1877)
        self.assertEqual(e["address_word_ids"], ["w_0259"])

    def test_single_column_entry_untouched(self):
        e = {"word_ids": ["w_0259", "w_0262", "w_0271"], "name_word_ids": ["w_0262"],
             "address_word_ids": ["w_0259"]}
        self.assertEqual(columns.drop_other_column_words(e, self.line_x1, 1877), 0)
        self.assertEqual(e["word_ids"], ["w_0259", "w_0262", "w_0271"])

    def test_unknown_ids_are_kept(self):
        e = {"word_ids": ["w_9999", "w_0259"], "address_word_ids": ["w_0259"]}
        columns.drop_other_column_words(e, self.line_x1, 1877)
        self.assertEqual(e["word_ids"], ["w_9999", "w_0259"])

def word(x1, y1, x2, y2, line, text):
    return {"bbox": [x1, y1, x2, y2], "line_id": line, "text": text}


# Page 0671 (1916 wide, words ~15 high): "H. Bolt, Werkman." near the bottom of the page;
# the LLM also named "J. J. Beukema." at the top, so the box ran over the whole column.
FAR = {
    "w_0026": word(334, 361, 380, 375, "line_0008", "J."), "w_0028": word(430, 361, 582, 375, "line_0008", "Beukema."),
    "w_0449": word(194, 1799, 230, 1815, "line_0147", "H."), "w_0450": word(240, 1799, 330, 1815, "line_0147", "Bolt,"),
    "w_0451": word(340, 1799, 501, 1815, "line_0147", "Werkman."),
    "w_0452": word(230, 1833, 420, 1849, "line_0148", "Kerklaan"),   # continuation line, right below
    "w_0460": word(1000, 1799, 1200, 1815, "line_0149", "Hofman"),   # same row, other column
}


class FarLinesTest(unittest.TestCase):
    def bolt(self, ids):
        return {"name": "Bolt", "word_ids": list(ids), "name_word_ids": ["w_0026", "w_0450"], "address_word_ids": []}

    def test_drops_stray_line_keeps_continuation(self):
        e = self.bolt(["w_0026", "w_0028", "w_0449", "w_0450", "w_0451", "w_0452"])
        self.assertEqual(columns.drop_far_lines(e, FAR, 1916, 15), 2)
        self.assertEqual(e["word_ids"], ["w_0449", "w_0450", "w_0451", "w_0452"])
        self.assertEqual(e["name_word_ids"], ["w_0450"])

    def test_column_window_drops_same_row_other_column(self):
        ids = ["w_0449", "w_0450", "w_0451", "w_0460"]
        e = self.bolt(ids)
        self.assertEqual(columns.drop_far_lines(e, FAR, 1916, 15), 0)  # without a window the row hangs together
        self.assertEqual(columns.drop_far_lines(e, FAR, 1916, 15, columns.NAME_COLUMN_WINDOW), 1)
        self.assertNotIn("w_0460", e["word_ids"])

    def test_advertisement_type_left_alone(self):
        ad = dict(FAR, w_0450=word(240, 1780, 330, 1815, "line_0147", "Bolt,"))  # own line in large type
        e = self.bolt(["w_0026", "w_0449", "w_0450", "w_0451"])
        self.assertEqual(columns.drop_far_lines(e, ad, 1916, 15), 0)
        e = dict(self.bolt(["w_0026", "w_0449", "w_0450", "w_0451"]), name="BOLT")  # name in capitals
        self.assertEqual(columns.drop_far_lines(e, FAR, 1916, 15), 0)

    def test_shared_surname_above_namesakes_does_not_win(self):
        # "Klein" printed once; this namesake's own lines hold more words but not the surname.
        e = {"name": "Klein", "word_ids": ["w_0028", "w_0449", "w_0451", "w_0452"],
             "name_word_ids": ["w_0028"], "address_word_ids": ["w_0452"]}
        klein = dict(FAR, w_0028=word(430, 361, 582, 375, "line_0008", "Klein"))
        self.assertEqual(columns.drop_far_lines(e, klein, 1916, 15), 1)
        self.assertEqual(e["word_ids"], ["w_0449", "w_0451", "w_0452"])


class LinesOfOthersTest(unittest.TestCase):
    def test_blown_up_entry_loses_lines_of_smaller_entries(self):
        words = {f"w_{i}": word(100, 100 + 34 * i, 400, 116 + 34 * i, f"line_{i}", f"Bekkering{i}") for i in range(6)}
        big = {"name": "Bekkering", "word_ids": list(words), "name_word_ids": ["w_0"], "address_word_ids": ["w_5"]}
        others = [{"name": "Bekkering", "word_ids": [f"w_{i}"]} for i in range(1, 6)]
        self.assertEqual(columns.drop_lines_of_others([big] + others, words), 1)
        self.assertEqual(big["word_ids"], ["w_0"])
        self.assertEqual(big["address_word_ids"], [])
        self.assertEqual(others[0]["word_ids"], ["w_1"])

    def test_own_name_line_stays_when_a_duplicate_claims_it(self):
        words = {f"w_{i}": word(100, 100 + 34 * i, 400, 116 + 34 * i, f"line_{i}", "lid") for i in range(6)}
        words["w_2"]["text"] = "Middengasthuis"
        big = {"name": "Het Middengasthuis", "word_ids": list(words)}
        others = [{"name": "x", "word_ids": [f"w_{i}"]} for i in range(6)]  # w_2: the same body, extracted twice
        columns.drop_lines_of_others([big] + others, words)
        self.assertEqual(big["word_ids"], ["w_2"])

    def test_small_entries_and_sole_claims_untouched(self):
        words = {f"w_{i}": word(100, 100 + 34 * i, 400, 116 + 34 * i, f"line_{i}", "x") for i in range(6)}
        three = {"name": "Vries", "word_ids": ["w_0", "w_1", "w_2"]}       # under BLOWN_UP
        thief = {"name": "Vos", "word_ids": ["w_2"]}
        five = {"name": "Vereeniging", "word_ids": ["w_0", "w_1", "w_3", "w_4", "w_5"]}  # shares two lines with a claim of three: not half
        self.assertEqual(columns.drop_lines_of_others([three, thief, five], words), 0)
        self.assertEqual(three["word_ids"], ["w_0", "w_1", "w_2"])
        self.assertEqual(five["word_ids"], ["w_0", "w_1", "w_3", "w_4", "w_5"])


if __name__ == "__main__":
    unittest.main()
