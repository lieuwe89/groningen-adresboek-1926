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


def lines_page(rows, entries):
    ws = []
    for li, (y, texts) in enumerate(rows):
        x = 100
        for t in texts:
            ws.append(word(len(ws), x, y, t, f"l_{li}"))
            x += 10 * len(t) + 10
    ws += [word(500 + i, 100, 1600 + 20 * i, "Dijk", f"l_f{i}") for i in range(10)]  # body type
    return {"section": "name_register", "dimensions": {"width": 2000, "height": 2800}, "words": ws, "entries": entries}


def person(name, initials, occupation, street, number, ids):
    return {"name": name, "initials": initials, "occupation": occupation, "address_street": street,
            "address_number": number, "word_ids": [f"w_{i:04d}" for i in ids], "name_word_ids": [], "address_word_ids": []}


class ReanchorPageTest(unittest.TestCase):
    def test_second_reading_shares_the_box(self):
        # page 0289: one printed line read twice; the second reading sits on another line
        p = lines_page([(100, ["Hofman", "(J.),", "Werkman,", "Dolhuisgang", "166."]),
                        (120, ["Hofman", "(K.),", "Smid,", "Kerkstraat", "5."])],
                       [person("Hofman", "J.", "Werkman", "Dolhuisgang", "166", range(5)),
                        person("Hofman", "K.", "Smid", "Kerkstraat", "5", range(5, 10)),
                        person("Hofman", "J.", "Werkman", "Dolhuisgang", "166", range(5, 10))])
        fcb.fix_page(p)
        self.assertEqual(p["entries"][2]["word_ids"], p["entries"][0]["word_ids"])
        self.assertEqual(p["entries"][1]["word_ids"], [f"w_{i:04d}" for i in range(5, 10)])

    def test_right_box_gives_up_a_line_it_took_too(self):
        # page 0224: Dijk (W.)'s box ran on over the next printed entry, whose own box is elsewhere
        p = lines_page([(100, ["Dijk", "(W.),", "Muziekleeraar,", "Jatstraat", "28a."]),
                        (120, ["Dijk", "(Wed.", "W.", "F.),", "Korreweg", "66a."]),
                        (140, ["Dijk", "(B.),", "Smid,", "Tuinbouwstr.", "140a."])],
                       [person("Dijk", "W.", "Muziekleeraar", "Jatstraat", "28a", range(11)),
                        person("Dijk", "Wed. W. F.", None, "Korreweg", "66a", range(11, 16)),
                        person("Dijk", "B.", "Smid", "Tuinbouwstr.", "140a", range(11, 16))])
        fcb.fix_page(p)
        w, wed, b = p["entries"]
        self.assertEqual(w["word_ids"], [f"w_{i:04d}" for i in range(5)])
        self.assertEqual(wed["word_ids"], [f"w_{i:04d}" for i in range(5, 11)])
        self.assertEqual(b["word_ids"], [f"w_{i:04d}" for i in range(11, 16)])
        self.assertEqual(fcb.fix_page(p), [])


if __name__ == "__main__":
    unittest.main()
