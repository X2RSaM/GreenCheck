"""Offline unit tests for the GreenCheck query interface."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import MagicMock


spec = importlib.util.spec_from_file_location('query_greencheck', Path(__file__).parent / 'query_greencheck.py')
query = importlib.util.module_from_spec(spec)
spec.loader.exec_module(query)


class QueryGreenCheckTests(unittest.TestCase):
    def test_empty_input(self):
        with self.assertRaisesRegex(ValueError, 'enter a company'):
            query.clean_company('   ')

    def test_percent_changes(self):
        self.assertAlmostEqual(query.percent_change(120, 100), 20)
        self.assertIsNone(query.percent_change(120, 0))

    def test_screening_both(self):
        prev = dict(year=2022, emissions_co2e=100, emissions_per_million_usd=50,
                    provisional_complete=True, calendar_aligned=True, structural_change_review=False)
        curr = dict(year=2023, emissions_co2e=110, emissions_per_million_usd=60,
                    environmental_claims=2, claim_rate=.1, provisional_complete=True,
                    calendar_aligned=True, structural_change_review=False)
        result = query.enrich_record(curr, prev, 5)
        self.assertEqual(result['screening'], 'both_methods')
        self.assertAlmostEqual(result['claim_rate_pct'], 10)

    def test_structural_change_no_flag(self):
        prev = dict(year=2022, emissions_co2e=100, emissions_per_million_usd=50,
                    provisional_complete=True, calendar_aligned=True)
        curr = dict(year=2023, emissions_co2e=200, emissions_per_million_usd=100,
                    environmental_claims=2, provisional_complete=True, calendar_aligned=True,
                    structural_change_review=True)
        result = query.enrich_record(curr, prev)
        self.assertEqual(result['screening'], 'not_comparable')

    def test_search_escapes_regex(self):
        col = MagicMock()
        col.find.return_value.sort.return_value.limit.return_value = []
        query.search_records(col, 'snap', 'A+B', 2023)
        args, _ = col.find.call_args
        self.assertEqual(args[0]['$or'][0]['sec_name']['$regex'], r'A\+B')
        self.assertEqual(args[0]['year'], 2023)

    def test_cik_search(self):
        col = MagicMock()
        col.find.return_value.sort.return_value.limit.return_value = []
        query.search_records(col, 'snap', '4904')
        args, _ = col.find.call_args
        self.assertEqual(args[0]['cik'], '0000004904')


if __name__ == '__main__':
    unittest.main()
