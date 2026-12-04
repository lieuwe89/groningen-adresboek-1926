import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_script(name: str):
    path = ROOT / "_pipeline" / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


match_addresses = load_script("match_addresses")
geocode_addresses = load_script("geocode_addresses")
normalize_streets = load_script("normalize_streets")


class StreetNormalizationTest(unittest.TestCase):
    def test_book_street_aliases_expand_to_modern_bag_names(self):
        examples = {
            "Musschengang": "mussengang",
            "Cortinglaan": "cortinghlaan",
            "H.L. Wicherstraat": "h l wichersstraat",
            "Driehovensteeg": "driehovenstraat",
            "J.W. Fristostraat": "johan willem frisostraat",
            "Frans Straatweg": "friesestraatweg",
            "Noorderstationstraat": "noorderstationsstraat",
            "L. Henriëttestraat": "louise henriettestraat",
            "Helperwestsingel": "helper westsingel",
            "Bleekerstraat": "blekerstraat",
            "Stationstraat": "stationsstraat",
            "Roodeweeshuisstraat": "rodeweeshuisstraat",
            "A-Kerkstraat": "akerkstraat",
            "Petrus Hendrikzstraat": "petrus hendrikszstraat",
            "Zaagmulderswegje": "zaagmuldersweg",
            "Loopendediep": "lopendediep",
            "Hoornsche dijk": "hoornsedijk",
            "Schuitemakerstraat": "schuitemakersstraat",
            "Sterreboschstraat": "sterrebosstraat",
            "Van Speijkstraat": "van speykstraat",
            "Van Julsingastraat": "van julsinghastraat",
            "Koninginelaan": "koninginnelaan",
            "J. Goeverneurstraat": "jan goeverneurstraat",
            "Tusschen beide Markten": "tussen beide markten",
            "U. Emmiussingel": "ubbo emmiussingel",
        }

        for historical, modern in examples.items():
            with self.subTest(historical=historical):
                self.assertIn(modern, match_addresses.expanded_streets(historical))

    def test_renamed_book_streets_parse_to_current_bag_name(self):
        examples = {
            "Zuiderbinnensingel 12": ("coehoornsingel", 12, ""),
            "Witlattensteeg 3a": ("witlattenstraat", 3, "a"),
            "Hoornsedijk 7": ("paterswoldseweg", 7, ""),
        }

        for address, expected in examples.items():
            with self.subTest(address=address):
                self.assertEqual(expected, match_addresses.parse_book_address(address))

    def test_directional_side_markers_do_not_affect_matching(self):
        examples = {
            "Noorderhaven z.z.": "noorderhaven",
            "Oosterhaven Z.z.": "oosterhaven",
            "Hoendiep N.Z.": "hoendiep",
            "Schuitendiep oz": "schuitendiep",
            "Eendrachtskade W.Z.": "eendrachtskade",
        }

        for historical, base in examples.items():
            with self.subTest(historical=historical):
                self.assertIn(base, match_addresses.expanded_streets(historical))

    def test_klein_poortje_spellings_normalise_to_bag_name(self):
        voor = "Voor 't voormalig Klein Poortje"
        examples = {
            "Voor v/m. Kleinpoortje.": voor,
            "V. v/m. Kl. Poortje": voor,
            "Voor v.m. Klein- poortje": voor,
            "Voor v/m. Kl.poort.e": voor,
            "Voor voorm. Kleinpoortje": voor,
            "Kl. Poortje": voor,
            "Kleinpoortje": voor,
            "Voorheen Kleinpoortje": voor,
            "Bt. v/m. Kl.\nPoortje": "Buiten 't voormalig Klein Poortje",
            "Engelenpoortje": None,
            "Kleine Poortstraat": None,
        }

        for book, expected in examples.items():
            with self.subTest(book=book):
                self.assertEqual(expected, normalize_streets.normalized_street(book, None))
        self.assertEqual(
            ("voor 't voormalig klein poortje", 9, "a"),
            match_addresses.parse_book_address(voor + " 9a"),
        )

    def test_molenstraat_is_not_helper_molenstraat(self):
        # Scan 0722 prints three headings: Molenstraat (city centre, vanished 1970), Helper and Kleine Molenstraat.
        self.assertEqual("Molenstraat", normalize_streets.normalized_street("Molenstr.", None))
        self.assertIsNone(normalize_streets.normalized_street("Molenstraat", None))
        self.assertEqual("Helper Molenstraat", normalize_streets.normalized_street("Helper Molenstr.", None))
        self.assertEqual("Kleine Molenstraat", normalize_streets.normalized_street("Molenstraat (Kleine)", None))

    def test_pdok_query_aliases_include_bulk_ocr_corrections(self):
        examples = {
            "Musschengang 1": "mussengang 1",
            "Cortinglaan 1": "cortinghlaan 1",
            "J.W. Fristostraat 13": "johan willem frisostraat 13",
            "Noorderhaven z.z. 10": "noorderhaven 10",
            "Oosterhaven Z.z. 11": "oosterhaven 11",
        }

        for historical, expected in examples.items():
            with self.subTest(historical=historical):
                self.assertEqual(
                    expected,
                    geocode_addresses.normalize_query(historical.lower()),
                )


if __name__ == "__main__":
    unittest.main()
