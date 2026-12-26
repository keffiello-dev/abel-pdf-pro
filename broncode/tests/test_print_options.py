import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from print_options import parse_page_range, print_dpi, fit_to_page

class PrintOptionsTest(unittest.TestCase):
    def test_range_and_duplicates(self):
        self.assertEqual(parse_page_range('2-4, 4, 1', 5), [1, 2, 3, 0])
    def test_bad_range_rejected(self):
        for value in ('0', '6', '4-2', '1,,2', 'a', ''):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_page_range(value, 5)
    def test_quality(self):
        self.assertEqual(print_dpi('concept'), 120)
        self.assertEqual(print_dpi('normaal'), 180)
        self.assertEqual(print_dpi('hoog'), 300)
    def test_fit_preserves_ratio(self):
        self.assertEqual(fit_to_page(200, 100, 100, 100), (100, 50))

if __name__ == '__main__': unittest.main()
