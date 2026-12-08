import unittest

from pllex.consistency import find_conflicts, find_exception_cycles
from pllex.parse_html import parse_html
from pllex.parse_pdf import lines_to_units, words_to_lines, Word
from pllex.pricing import usage_cost
from pllex.refs import CorpusIndex, extract_unit_refs
from pllex.select import in_pilot


HTML = """
<div class="unit unit_part" id="part_1"><h3>Treść ustawy</h3>
  <div class="unit unit_bran" id="b1"><h3>Dział pierwszy Przepisy ogólne</h3>
    <div class="unit unit_chpt" id="c1"><h3>Rozdział I Przepisy wstępne</h3>
      <div class="unit unit_arti" id="a1"><h3>Art. 1.</h3>
        <div class="unit-inner"><div data-template="xText">Kodeks określa prawa.</div></div>
      </div>
      <div class="unit unit_arti" id="a6"><h3>Art. 6.</h3>
        <div class="unit unit_para" id="p1"><h3>§ 1.</h3>
          <div data-template="xText">Stosunek pracy podlega przepisom kodeksu.</div>
        </div>
      </div>
    </div>
  </div>
</div>
"""


class LexifinaTests(unittest.TestCase):
    def test_superscripts_and_markdown_lists(self):
        from pllex.lexifina import markdown_to_lines
        from pllex.parse_pdf import lines_to_units

        text = """## Dział DRUGI Stosunek pracy

## Rozdział II Umowa o pracę

# Art. 18³ᵃ.

§ 1. Pracownicy powinni być równo traktowani.

§ 1¹. Zatrudnienie, o którym mowa w § 1.

- 1) rodzaj pracy;

  - a) czas jej trwania;
"""
        units = lines_to_units(markdown_to_lines(text), "ustawa/1974/141")
        arts = [unit for unit in units if unit["kind"] == "art"]
        self.assertEqual(arts[0]["n"], "18^3a")
        pars = [unit["n"] for unit in units if unit["kind"] == "par"]
        self.assertEqual(pars, ["1", "1^1"])
        self.assertEqual([unit["n"] for unit in units if unit["kind"] == "pkt"], ["1"])
        self.assertEqual([unit["n"] for unit in units if unit["kind"] == "lit"], ["a"])
        self.assertIn("Stosunek pracy", next(unit["title"] for unit in units if unit["kind"] == "dzial"))


class ParseTests(unittest.TestCase):
    def test_lines_split_paragraph_and_point(self):
        units = lines_to_units(
            [
                "DZIAŁ DRUGI",
                "Stosunek pracy",
                "Rozdział II",
                "Umowa o pracę",
                "Art. 22. § 1. Przez nawiązanie stosunku pracy pracownik zobowiązuje się do wykonywania pracy.",
                "§ 1[1]. Zatrudnienie w warunkach określonych w § 1 jest zatrudnieniem na podstawie stosunku pracy.",
                "Art. 29. § 1. Umowa o pracę określa:",
                "1) strony umowy,",
                "2) rodzaj umowy,",
                "– chyba że przepis szczególny stanowi inaczej.",
                "Art. 18[3a]. § 1. Pracownicy powinni być równo traktowani.",
            ],
            "DU/1974/141",
        )
        by_kind = {}
        for unit in units:
            by_kind.setdefault(unit["kind"], []).append(unit)
        self.assertEqual([unit["n"] for unit in by_kind["art"]], ["22", "29", "18^3a"])
        self.assertEqual(by_kind["art"][0]["parent"], "pl:DU/1974/141/dzial/DRUGI/rozdzial/II")
        self.assertIn("Umowa o pracę", by_kind["rozdzial"][0]["title"])
        paragraphs = [unit["n"] for unit in by_kind["par"]]
        self.assertEqual(paragraphs, ["1", "1^1", "1", "1"])
        self.assertEqual(by_kind["pkt"][0]["n"], "1")
        self.assertEqual(by_kind["tir"][0]["n"], "1")
        self.assertTrue(by_kind["par"][1]["id"].endswith("/art/22/par/1^1"))

    def test_bbox_drops_footnotes_and_keeps_superscripts(self):
        words = [
            Word(82, 100, 110, 113.3, "Art."),
            Word(114, 100, 130, 113.3, "18"),
            Word(131, 98.5, 155, 107.4, "[3a]"),
            Word(156, 100, 162, 113.3, "."),
            Word(166, 100, 200, 113.3, "Pracownicy"),
            Word(56, 400, 70, 407.2, "1)"),
            Word(74, 400, 180, 411.0, "Niniejsza"),
        ]
        lines = words_to_lines(words)
        self.assertEqual(lines, ["Art. 18[3a]. Pracownicy"])

    def test_html_units(self):
        units = parse_html(HTML, "DU/1974/141")
        arts = [unit for unit in units if unit["kind"] == "art"]
        self.assertEqual([unit["n"] for unit in arts], ["1", "6"])
        paragraphs = [unit for unit in units if unit["kind"] == "par"]
        self.assertEqual(paragraphs[0]["text"], "Stosunek pracy podlega przepisom kodeksu.")
        self.assertTrue(paragraphs[0]["id"].endswith("/art/6/par/1"))
        self.assertNotIn("Treść ustawy", " ".join(unit["heading"] for unit in units))

    def test_repealed_range_becomes_dangling_target(self):
        units = lines_to_units(
            ["Rozdział III", "(zawierający art. 19–21 – uchylony)"],
            "DU/1974/141",
        )
        numbers = [unit["n"] for unit in units if unit["kind"] == "art"]
        self.assertEqual(numbers, ["19", "20", "21"])
        self.assertTrue(all(unit["repealed"] for unit in units if unit["kind"] == "art"))


class RefTests(unittest.TestCase):
    def _index(self):
        units = lines_to_units(
            [
                "Art. 22. § 1. Przez nawiązanie stosunku pracy.",
                "Art. 29. § 1. Umowa określa strony, o których mowa w art. 22 § 1 i w art. 5 ustawy z dnia 23 kwietnia 1964 r. – Kodeks cywilny.",
                "Art. 99. Przepis odsyła do art. 500.",
            ],
            "DU/1974/141",
        )
        civil = lines_to_units(["Art. 5. Nie można czynić ze swego prawa użytku."], "DU/1964/93")
        catalog = [
            {"ELI": "DU/1974/141", "title": "Ustawa z dnia 26 czerwca 1974 r. Kodeks pracy.", "type": "Ustawa", "status": "akt posiada tekst jednolity", "announcementDate": "1974-06-26"},
            {"ELI": "DU/1964/93", "title": "Ustawa z dnia 23 kwietnia 1964 r. Kodeks cywilny.", "type": "Ustawa", "status": "akt posiada tekst jednolity", "announcementDate": "1964-04-23"},
        ]
        return CorpusIndex({"DU/1974/141": units, "DU/1964/93": civil}, catalog), units

    def test_internal_external_and_dangling(self):
        index, units = self._index()
        article = next(unit for unit in units if unit["kind"] == "par" and "Kodeks cywilny" in unit["text"])
        refs = extract_unit_refs(article, index)
        resolved = [ref for ref in refs if ref["status"] == "resolved" and ref["article"]]
        targets = {(ref["target_eli"], ref["article"], ref["par"]) for ref in resolved}
        self.assertIn(("DU/1974/141", "22", "1"), targets)
        self.assertIn(("DU/1964/93", "5", None), targets)
        missing = next(unit for unit in units if unit["n"] == "99")
        dangling = [ref for ref in extract_unit_refs(missing, index) if ref["status"] == "dangling"]
        self.assertTrue(any(ref["article"] == "500" and ref["reason"] == "missing_unit" for ref in dangling))

    def test_code_mention_without_article(self):
        index, units = self._index()
        units[0]["text"] = "Przepisy Kodeksu cywilnego stosuje się odpowiednio."
        refs = extract_unit_refs(units[0], index)
        mentions = [ref for ref in refs if ref["reason"] == "act"]
        self.assertTrue(any(ref["target_eli"] == "DU/1964/93" for ref in mentions))


class OtherTests(unittest.TestCase):
    def test_cost_splits_cache_and_output(self):
        cost = usage_cost(
            {
                "input_tokens": 1000,
                "output_tokens": 500,
                "cache_read_input_tokens": 2000,
                "cache_creation_input_tokens": 4000,
                "cache_creation": {"ephemeral_5m_input_tokens": 4000, "ephemeral_1h_input_tokens": 0},
            }
        )
        # 1000*2 + 4000*2.5 + 2000*0.10 + 500*10 = 2000+10000+200+5000 = 17200 per million
        self.assertAlmostEqual(cost["usd"], 17200 / 1_000_000)

    def test_conflict_and_cycle(self):
        rules = [
            {"id": "a", "article": "1", "deontic": "obligation", "actors": ["employer"], "action": "grant daily rest of eleven hours", "conditions": [{"key": "daily_rest"}], "exceptions": ["art. 2"]},
            {"id": "b", "article": "2", "deontic": "prohibition", "actors": ["employer"], "action": "grant daily rest of eleven hours", "conditions": [{"key": "daily_rest"}], "exceptions": ["art. 1"]},
        ]
        self.assertEqual(len(find_conflicts(rules)), 1)
        cycles = find_exception_cycles(rules)
        self.assertTrue(cycles)

    def test_dry_run_budget_math(self):
        from pllex.pricing import estimate_cached_run

        # One call: 1_000_000 fresh input tokens, no articles of output, system 0.
        priced = estimate_cached_run(0, [(1_000_000, 0)], output_per_article=0, budget=10)
        self.assertAlmostEqual(priced["estimated_usd"], 2.0)
        self.assertEqual(priced["articles_under_budget"], 0)
        # System prompt of 1_000_000 tokens is a cache write at $2.50, over $10.
        priced = estimate_cached_run(1_000_000, [(0, 1)], output_per_article=0, budget=10)
        self.assertAlmostEqual(priced["estimated_usd"], 2.5)
        self.assertTrue(priced["estimate_exceeds_budget"] is False)
        self.assertEqual(priced["articles_under_budget"], 1)
        # Second call reads the cache at $0.10 / MTok.
        priced = estimate_cached_run(1_000_000, [(0, 1), (0, 1)], output_per_article=0, budget=10)
        self.assertAlmostEqual(priced["estimated_usd"], 2.6)
        self.assertEqual(priced["cache_read_tokens"], 1_000_000)

    def test_pilot_selection(self):
        self.assertTrue(in_pilot({"division": "DZIAŁ DRUGI Stosunek pracy", "chapter": "Rozdział II Umowa o pracę", "unit": {"n": "25"}}))
        self.assertTrue(in_pilot({"division": "DZIAŁ SZÓSTY Czas pracy", "chapter": "Rozdział I Przepisy ogólne", "unit": {"n": "128"}}))
        self.assertFalse(in_pilot({"division": "DZIAŁ PIERWSZY Przepisy ogólne", "chapter": "Rozdział I Przepisy wstępne", "unit": {"n": "1"}}))
        self.assertTrue(in_pilot({"division": "DZIAŁ DRUGI Stosunek pracy", "chapter": "Rozdział I Przepisy ogólne", "unit": {"n": "22^1"}}))


if __name__ == "__main__":
    unittest.main()
