import unittest

from ventas import Ventas


class PaymentChangeTests(unittest.TestCase):
    def test_cash_change_is_calculated(self):
        self.assertEqual(Ventas._payment_change(7800, 10000, "efectivo"), 2200)

    def test_cash_change_never_becomes_negative(self):
        self.assertEqual(Ventas._payment_change(7800, 7000, "efectivo"), 0)

    def test_electronic_payment_has_no_change(self):
        self.assertEqual(Ventas._payment_change(7800, 10000, "tarjeta_debito"), 0)


if __name__ == "__main__":
    unittest.main()
