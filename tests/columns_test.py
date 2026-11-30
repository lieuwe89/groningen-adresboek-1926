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


if __name__ == "__main__":
    unittest.main()
