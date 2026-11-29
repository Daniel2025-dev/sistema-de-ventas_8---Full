import unittest
from unittest.mock import Mock, patch

import flet as ft

from ventas import Ventas


class FastPosTests(unittest.TestCase):
    def _cart_view(self) -> Ventas:
        sales = Ventas.__new__(Ventas)
        sales.page = Mock()
        sales.currency = "$"
        sales.cart = []
        sales._cart_rows = {}
        sales.selected_cart_index = None
        sales.cart_table = ft.DataTable(columns=[], rows=[])
        sales.label_precio_total = ft.Text()
        sales.label_stock = ft.Text()
        sales.scan_status = ft.Text()
        sales.scan_input = ft.TextField()
        sales.entry_nombre = ft.Dropdown()
        sales.entry_cantidad = ft.TextField(value="1")
        sales.product_lookup_by_name = {}
        return sales

    def test_repeated_scan_updates_existing_row_in_place(self):
        sales = self._cart_view()
        item = {
            "factura": 1,
            "cliente": "Cliente Mostrador",
            "producto": "Arroz 1 kg",
            "lote": "",
            "fecha_vencimiento": "",
            "precio": 1000.0,
            "cantidad": 1,
            "impuesto": 0.0,
            "total": 1000.0,
        }
        sales.cart.append(item)
        sales.refresh_cart(changed_index=0)
        first_row = sales.cart_table.rows[0]

        item["cantidad"] = 2
        item["total"] = 2000.0
        sales.refresh_cart(changed_index=0)

        self.assertIs(sales.cart_table.rows[0], first_row)
        self.assertEqual(first_row.cells[6].content.value, "2")
        self.assertEqual(first_row.cells[8].content.value, "2,000.00")
        self.assertIn(sales.entry_cantidad, sales.page.update.call_args.args)

    def test_exact_quantity_can_be_applied_after_one_scan(self):
        sales = self._cart_view()
        sales._notify = Mock()
        sales._schedule_scan_focus = Mock()
        sales._schedule_quantity_focus = Mock()
        sales.actualizar_stock = Mock()
        sales.product_lookup_by_name = {
            "Sal": {"id": 10, "nombre": "Sal", "stock": 100}
        }
        sales.cart = [{
            "factura": 1,
            "cliente": "Cliente Mostrador",
            "producto": "Sal",
            "product_id": 10,
            "precio": 500.0,
            "cantidad": 1,
            "impuesto": 0.0,
            "total": 500.0,
            "costo": 300.0,
            "manual": False,
        }]
        sales.selected_cart_index = 0
        sales.entry_cantidad.value = "50"

        sales.aplicar_cantidad()

        self.assertEqual(sales.cart[0]["cantidad"], 50)
        self.assertEqual(sales.cart[0]["total"], 25000.0)
        sales._schedule_scan_focus.assert_called_once_with()

    def test_scanner_is_blocked_with_actionable_message_when_register_is_closed(self):
        sales = self._cart_view()
        sales.caja_abierta = False
        sales._scan_busy = False
        sales.scan_input.value = "7801234567890"
        sales._notify = Mock()

        sales.escanear_codigo()

        self.assertEqual(sales.cart, [])
        self.assertEqual(sales.scan_input.value, "")
        self.assertIn("Abrir caja", sales.scan_status.value)
        sales._notify.assert_called_once()

    def test_sales_history_is_aggregated_and_limited_in_database(self):
        sales = Ventas.__new__(Ventas)
        sales.organization_id = "store-a"
        sales.invoice_filter = ft.TextField(value="")
        sales.client_filter = ft.TextField(value="")
        with patch("ventas.fetch_all", return_value=[]) as fetch:
            sales._sales_summary_rows()

        query, params = fetch.call_args.args
        self.assertIn("GROUP BY factura", query)
        self.assertIn("LIMIT 100", query)
        self.assertEqual(params, ("store-a",))


if __name__ == "__main__":
    unittest.main()
