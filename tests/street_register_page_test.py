import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_pipeline" / "fixes"))
import street_register_page as page  # noqa: E402

ROW = {"address_street": "Kattendiep (Ged.)", "address_street_expanded": "Gedempte Kattendiep", "address_number": "12¹",
       "name": "Vos", "initials": "D.", "entity_type": None, "occupation": "Boek- en Steendr.", "notes": None}


class CarryFieldsTest(unittest.TestCase):
    def test_reading_keeps_its_spelling_where_it_agrees(self):
        kept, agrees = page.carry_fields({"address_street": "Gedempte Kattendiep", "address_number": "12",
                                          "initials": "D", "entity_type": "person", "address_full": "x"}, dict(ROW))
        self.assertTrue(agrees)
        self.assertEqual(kept, {"address_street": "Kattendiep (Ged.)", "address_number": "12¹", "initials": "D.",
                                "entity_type": None})

    def test_another_number_or_name_is_left_to_the_reading(self):
        for fields in ({"address_number": "1"}, {"address_number": "38"}, {"name": "Voss"},
                       {"entity_type": "organization"}):
            self.assertEqual(page.carry_fields(fields, dict(ROW)), ({}, False), fields)

    def test_a_note_is_carried_as_typed(self):
        row = dict(ROW)
        self.assertEqual(page.carry_fields({"notes": "zie p. 12"}, row), ({"notes": "zie p. 12"}, True))
        self.assertEqual(row["notes"], "zie p. 12")


if __name__ == "__main__":
    unittest.main()
