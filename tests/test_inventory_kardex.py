import unittest

from ventas import Ventas


class InventoryKardexTests(unittest.TestCase):
    def test_reserved_stock_is_isolated_by_product_lot_id(self):
        sales = Ventas.__new__(Ventas)
        sales.cart = [
            {"manual": False, "product_id": 10, "cantidad": 8},
            {"manual": False, "product_id": 11, "cantidad": 3},
        ]
        first_lot = {"id": 10, "nombre": "Sal", "stock": 10}
        second_lot = {"id": 11, "nombre": "Sal", "stock": 10}

        self.assertEqual(sales._available_stock(first_lot), 2)
        self.assertEqual(sales._available_stock(second_lot), 7)

    def test_scanner_uses_next_lot_when_first_is_exhausted(self):
        sales = Ventas.__new__(Ventas)
        sales.cart = [{"manual": False, "product_id": 10, "cantidad": 10}]
        first_lot = {"id": 10, "nombre": "Sal", "stock": 10}
        second_lot = {"id": 11, "nombre": "Sal", "stock": 10}
        sales.product_lookup_by_code = {"123": [first_lot, second_lot]}

        selected = sales._find_product_by_code("123")

        self.assertEqual(selected["id"], 11)


if __name__ == "__main__":
    unittest.main()
