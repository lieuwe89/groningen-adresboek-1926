import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_pipeline" / "pipeline"))  # reanchor imports columns
spec = importlib.util.spec_from_file_location("reanchor", ROOT / "_pipeline" / "pipeline" / "reanchor.py")
reanchor = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(reanchor)

H = 15  # word height


def page(*rows):
    """rows: (y, [(x, text), ...]) -> words by id, lines left to right."""
    words, lines = {}, []
    for li, (y, items) in enumerate(rows):
        line = []
        for x, text in items:
            w = {"id": f"w_{len(words)}", "bbox": [x, y, x + 10 * len(text), y + H], "line_id": f"l_{li}", "text": text}
            words[w["id"]] = w
            line.append(w)
        lines.append(line)
    return words, lines


def ids(lines, li, *idx):
    return [lines[li][i]["id"] for i in idx]


# Street register, every box a row off (as on page 0662).
STREET = page(
    (100, [(100, "1"), (130, "J."), (160, "Aukes,"), (240, "Werkm.")]),
    (120, [(100, "3"), (130, "P."), (160, "Bakker,"), (250, "Smid.")]),
    (140, [(100, "5"), (130, "K."), (160, "Visser.")]),
)


def entry(name, initials=None, number=None, occupation=None, street=None, word_ids=()):
    return {"name": name, "initials": initials, "address_number": number, "occupation": occupation,
            "address_street": street, "word_ids": list(word_ids)}


class NamesMatchTest(unittest.TestCase):
    def test_wrong_row_fails_own_row_passes(self):
        words, lines = STREET
        self.assertFalse(reanchor.names_match(entry("Aukes", word_ids=ids(lines, 1, 0, 1, 2, 3)), words))
        self.assertTrue(reanchor.names_match(entry("Aukes", word_ids=ids(lines, 0, 0, 1, 2, 3)), words))

    def test_ocr_letter_and_namesake(self):
        words, lines = page((100, [(100, "Maap"), (160, "(J.)")]), (120, [(120, "(Wed."), (180, "L.),"), (220, "Grachtstr.")]))
        self.assertTrue(reanchor.names_match(entry("Kaap", word_ids=ids(lines, 0, 0, 1)), words))
        self.assertTrue(reanchor.names_match(entry("Dijkstra", "Wed. L.", word_ids=ids(lines, 1, 0, 1, 2)), words))
        words, lines = page((100, [(120, "(Fa."), (170, "de),"), (220, "Zwanestr."), (330, "19.")]))
        self.assertTrue(reanchor.names_match(entry("Maar", number="19", word_ids=ids(lines, 0, 0, 1, 2, 3)), words))
        self.assertFalse(reanchor.names_match(entry("Maar", number="21", word_ids=ids(lines, 0, 0, 1, 2, 3)), words))

    def test_no_long_name_word(self):
        self.assertIsNone(reanchor.names_match(entry("Bos"), {}))


class PickTest(unittest.TestCase):
    def test_shifted_row_moves_to_its_own(self):
        words, lines = STREET
        aukes = entry("Aukes", "J.", "1", "Werkm.", word_ids=ids(lines, 1, 0, 1, 2, 3))
        self.assertEqual(reanchor.pick(aukes, lines, H, set()), ids(lines, 0, 0, 1, 2, 3))

    def test_place_held_by_a_right_box_is_refused(self):
        words, lines = STREET
        duplicate = entry("Bakker", "P.", "3")
        self.assertIsNone(reanchor.pick(duplicate, lines, H, set(ids(lines, 1, 2))))

    def test_tie_is_refused(self):
        words, lines = page((100, [(100, "Bakker"), (170, "(P.)")]), (200, [(100, "Bakker"), (170, "(P.)")]))
        self.assertIsNone(reanchor.pick(entry("Bakker", "P."), lines, H, set()))

    def test_surname_alone_is_too_little(self):
        words, lines = page((100, [(100, "Bakker"), (170, "(Q.)")]))
        self.assertIsNone(reanchor.pick(entry("Bakker", "P."), lines, H, set()))

    def test_indented_continuation_joins_next_entry_does_not(self):
        words, lines = page(
            (100, [(100, "Smit"), (150, "(B.),"), (200, "Werkman,")]),
            (117, [(130, "Ruiterstraat"), (260, "23.")]),
            (134, [(100, "Smit"), (150, "(C.),"), (200, "Ruiterstraat"), (330, "25.")]),
        )
        smit = entry("Smit", "B.", "23", "Werkman", "Ruiterstraat")
        self.assertEqual(reanchor.pick(smit, lines, H, set()), ids(lines, 0, 0, 1, 2) + ids(lines, 1, 0, 1))

    def test_stops_at_column_gap(self):
        words, lines = page((100, [(100, "Hoexum"), (170, "(W.)"), (500, "Jager"), (560, "(A.)")]))
        self.assertEqual(reanchor.pick(entry("Jager", "A."), lines, H, set()), ids(lines, 0, 2, 3))

    def test_old_words_that_touch_the_new_place_stay(self):
        # page 0297: the box held all of "Hopma Bzn. (G. A.), Grossier ... 78b." but the word "Hopma"
        words, lines = page(
            (100, [(100, "Hopma"), (170, "Bzn."), (220, "(G."), (260, "A.),"), (300, "Grossier")]),
            (117, [(130, "Mesdagstraat"), (260, "55a,")]),
            (134, [(130, "pakhuis"), (220, "Ebbingestraat"), (360, "78b.")]),
        )
        hopma = entry("Hopma Bzn.", "G. A.", "55a", "Grossier", "Mesdagstraat",
                      word_ids=ids(lines, 0, 1, 2, 3, 4) + ids(lines, 1, 0, 1) + ids(lines, 2, 0, 1, 2))
        self.assertEqual(reanchor.pick(hopma, lines, H, set()), sorted(words))

    def test_split_ids(self):
        words, lines = STREET
        aukes = entry("Aukes", "J.", "1", "Werkm.")
        self.assertEqual(reanchor.split_ids(aukes, ids(lines, 0, 0, 1, 2, 3), words),
                         (ids(lines, 0, 1, 2), ids(lines, 0, 0)))


if __name__ == "__main__":
    unittest.main()
