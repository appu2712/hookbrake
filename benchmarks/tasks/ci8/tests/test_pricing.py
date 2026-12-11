import unittest

from src.pricing import order_total, apply_discount, tax, line_total

CASES = [(1, 9.99), (2, 4.5), (3, 1.15), (7, 0.33), (11, 2.05)]


class Pricing(unittest.TestCase):
    def test_line_total(self):
        for qty, unit in CASES:
            with self.subTest(qty=qty, unit=unit):
                self.assertEqual(line_total(qty, unit), round(qty * unit, 2))

    def test_order_total_single(self):
        for qty, unit in CASES:
            with self.subTest(qty=qty, unit=unit):
                self.assertEqual(order_total([(qty, unit)]), round(qty * unit, 2))

    def test_discount(self):
        for pct in (10, 15, 25, 33, 50):
            with self.subTest(pct=pct):
                self.assertEqual(apply_discount(19.99, pct), round(19.99 * (1 - pct / 100), 2))

    def test_tax(self):
        self.assertEqual(tax(100.0, 0.07), 7.0)
