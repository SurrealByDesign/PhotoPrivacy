"""Release acceptance queries use the published GeoNames IDs in the pinned catalog."""
import unittest

from places import get_place, search_places


QUALIFIED = {
    "Athens GA": 4180386, "Athens Greece": 264371, "Lebanon MO": 4394794,
    "Portland ME": 4975802, "Portland OR": 5746545, "Springfield IL": 4250542,
    "Paris Texas": 4717560, "Paris France": 2988507, "London Ontario": 6058560,
    "London England": 2643743, "Jersey City NJ": 5099836, "Washington DC": 4140963,
}
AMBIGUOUS = {
    "Athens": (264371, 4180386, 4505542),
    "Lebanon": (272103, 4394794, 5197517, 4636045),
    "Portland": (5746545, 4975802),
    "New York": (5128581, 5128638),
    "Tokyo": (1850147, 1850144),
    "Mexico City": (3530597, 3527646),
    "Sao Paulo": (3448439, 3448433),
}


class GeographicSearchTests(unittest.TestCase):
    def test_explicit_qualifiers_take_precedence_over_global_prominence(self):
        for query, gid in QUALIFIED.items():
            with self.subTest(query=query):
                self.assertEqual(search_places(query)[0].id, gid)
        for query, gid in (("PARIS, TX, U.S.", 4717560), ("London ON Canada", 6058560),
                           ("Washington, D.C.", 4140963), ("Athens, Georgi", 4180386),
                           ("Athens ME", 4956946)):
            with self.subTest(query=query):
                self.assertEqual(search_places(query)[0].id, gid)

    def test_same_name_results_include_distinct_records_and_geographic_levels(self):
        for query, expected in AMBIGUOUS.items():
            with self.subTest(query=query):
                rows = search_places(query)
                ids = [row.id for row in rows]
                self.assertEqual(len(ids), len(set(ids)))
                self.assertTrue(set(expected) <= set(ids), ids)
        self.assertEqual(get_place(272103).label, "Lebanon, Country")
        self.assertIn("State", get_place(5128638).context)
        self.assertEqual(get_place(4394794).kind, "City")
        self.assertEqual(search_places("Blacksburg VA")[0].kind, "Town")
        self.assertEqual(get_place(4956946).kind, "Community")

    def test_partial_names_diacritics_and_documented_alternates(self):
        for q in ("Munich", "München", "Muenchen"):
            self.assertEqual(search_places(q)[0].id, 2867714)
        self.assertEqual(search_places("São Paulo"), search_places("Sao Paulo"))
        self.assertEqual(search_places("St Louis"), search_places("Saint Louis"))
        self.assertEqual(search_places("St. Louis")[0].id, 4407066)
        self.assertIn(4180386, [p.id for p in search_places("Athe")])
        self.assertIn(2867714, [p.id for p in search_places("ünchen")])
        self.assertEqual(search_places(""), search_places("  "))
        self.assertEqual(search_places("   --!!!"), [])
        self.assertEqual(search_places("a" * 512), [])

    def test_spelling_correction_preserves_qualifier_and_real_place_coordinates(self):
        misspelled = search_places("Lebannon")
        self.assertEqual(misspelled[0].id, 272103)
        self.assertIn(4394794, [p.id for p in misspelled])
        self.assertEqual(search_places("Lebannon MO")[0], get_place(4394794))
        self.assertEqual(search_places("Athnes GA")[0], get_place(4180386))
        self.assertEqual(search_places("Athens Grece")[0], get_place(264371))
        self.assertEqual(search_places("Lebanon Missourri")[0], get_place(4394794))
        self.assertEqual(search_places("qzxvbbqqmz"), [])


if __name__ == "__main__":
    unittest.main()
# SPDX-License-Identifier: MPL-2.0
