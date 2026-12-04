import unittest

from inventario import Inventario


class InventoryProfitTests(unittest.TestCase):
    def test_calculates_gross_profit_and_margin(self):
        profit, percentage = Inventario._profit_metrics(15000, 9000)

        self.assertEqual(profit, 6000)
        self.assertEqual(percentage, 40)

    def test_zero_sale_price_has_safe_percentage(self):
        profit, percentage = Inventario._profit_metrics(0, 500)

        self.assertEqual(profit, -500)
        self.assertEqual(percentage, 0)

    def test_invalid_values_are_treated_as_zero(self):
        profit, percentage = Inventario._profit_metrics("", "sin costo")

        self.assertEqual(profit, 0)
        self.assertEqual(percentage, 0)


if __name__ == "__main__":
    unittest.main()
