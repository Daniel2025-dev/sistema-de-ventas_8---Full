import unittest
from unittest.mock import Mock, patch

from database import next_document_number, reserve_document_number


class DocumentNumberTests(unittest.TestCase):
    def test_invoice_preview_considers_sales_and_audit_operations(self):
        with patch("database.fetch_scalar", return_value=18) as fetch:
            number = next_document_number("factura", "store-a")

        self.assertEqual(number, 18)
        query, params = fetch.call_args.args[:2]
        self.assertIn("FROM ventas", query)
        self.assertIn("FROM sale_operations", query)
        self.assertEqual(params, ("store-a", "store-a"))

    def test_invoice_reservation_uses_both_sources_under_tenant_lock(self):
        cursor = Mock()
        cursor.fetchone.return_value = {"numero": 22}

        with patch("database.is_postgres", return_value=True):
            number = reserve_document_number(cursor, "factura", "store-a")

        self.assertEqual(number, 22)
        lock_call, number_call = cursor.execute.call_args_list
        self.assertIn("pg_advisory_xact_lock", lock_call.args[0])
        self.assertIn("FROM ventas", number_call.args[0])
        self.assertIn("FROM sale_operations", number_call.args[0])
        self.assertEqual(number_call.args[1], ("store-a", "store-a"))


if __name__ == "__main__":
    unittest.main()
