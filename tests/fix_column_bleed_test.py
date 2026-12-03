import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_pipeline" / "pipeline"))
spec = importlib.util.spec_from_file_location("fix_column_bleed", ROOT / "_pipeline" / "scripts" / "fix_column_bleed.py")
fcb = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(fcb)


def word(i, x, y, text, line):
    return {"id": f"w_{i:04d}", "bbox": [x, y, x + 10 * len(text), y + 15], "line_id": line, "text": text}


def page():
    # Page 0130: one OCR line runs over both columns of the name register.
    left = ["Amsterdamsch", "Trustee's", "kantoor", "(N.", "V.),", "Acc."]
    right = ["Antoons", "(Mej.", "E.),", "Huisjuffr.,", "Westerhaven", "21."]
    def run(start, first, texts):  # words 10 px apart, as printed
        out, x = [], start
        for i, t in enumerate(texts):
            out.append(word(first + i, x, 500, t, "l_1"))
            x += 10 * len(t) + 10
        return out
    ws = run(100, 0, left) + run(1000, 10, right)
    # a heading word far below, and filler lines that set the body type
    ws += [word(30, 100, 1500, "Stoomboot", "l_2")]
    ws += [word(40 + i, 100, 1600 + 20 * i, "Dijk", f"l_f{i}") for i in range(10)]
    trustee = {"name": "Amsterdamsch Trustee's kantoor", "initials": None,
               "word_ids": [w["id"] for w in ws[:12]], "name_word_ids": [], "address_word_ids": []}
    antoons = {"name": "Antoons", "initials": "Mej. E.", "address_number": "21", "address_street": "Westerhaven",
               "occupation": "Huisjuffr.", "word_ids": ["w_0030"], "name_word_ids": [], "address_word_ids": []}
    # ten lines of other people's text, nowhere its own name: no place to move to
    lost = {"name": "Veldkamp", "initials": "J.", "word_ids": [f"w_{40 + i:04d}" for i in range(10)],
            "name_word_ids": [], "address_word_ids": []}
    return {"section": "name_register", "dimensions": {"width": 2000, "height": 2800},
            "words": ws, "entries": [trustee, antoons, lost]}


class FixPageTest(unittest.TestCase):
    def test_oversized_box_gives_up_words_and_unfixable_box_goes(self):
        p = page()
        fcb.fix_page(p)
        trustee, antoons, lost = p["entries"]
        self.assertEqual(antoons["word_ids"], [f"w_{i:04d}" for i in range(10, 16)])
        self.assertEqual(trustee["word_ids"], [f"w_{i:04d}" for i in range(6)])
        self.assertEqual(lost["word_ids"], [])
        self.assertIsNone(lost["entry_bbox"])
        self.assertEqual(fcb.fix_page(p), [])  # idempotent


if __name__ == "__main__":
    unittest.main()
