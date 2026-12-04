import base64
import datetime
import unittest
from unittest.mock import patch

import flet as ft

from reportes import Reportes


class ReportsDashboardTests(unittest.TestCase):
    def test_percentage_is_based_on_revenue(self):
        self.assertEqual(Reportes._percentage(4000, 10000), 40)
        self.assertEqual(Reportes._percentage(-1000, 10000), -10)
        self.assertEqual(Reportes._percentage(100, 0), 0)

    def test_expense_dates_accept_current_and_legacy_formats(self):
        expected = datetime.date(2026, 12, 4)

        self.assertEqual(Reportes._parse_date("2026-12-04"), expected)
        self.assertEqual(Reportes._parse_date("04-12-2026"), expected)
        self.assertIsNone(Reportes._parse_date("fecha invalida"))

    def test_percentage_uses_spanish_decimal_separator(self):
        self.assertEqual(Reportes._percentage_text(35.25), "35,2 %")

    def test_dashboard_uses_charged_total_and_allocates_discount(self):
        summary = Reportes._summarize_sales(
            [
                {
                    "factura": 1,
                    "fecha": "2026-12-04",
                    "producto": "Arroz",
                    "cantidad": 1,
                    "total": 100,
                    "costo": 60,
                    "operation_total": 180,
                },
                {
                    "factura": 1,
                    "fecha": "2026-12-04",
                    "producto": "Sal",
                    "cantidad": 2,
                    "total": 100,
                    "costo": 80,
                    "operation_total": 180,
                },
                {
                    "factura": 2,
                    "fecha": "2026-12-04",
                    "producto": "Arroz",
                    "cantidad": 1,
                    "total": 50,
                    "costo": 20,
                    "operation_total": None,
                },
            ]
        )

        self.assertEqual(summary["invoice_count"], 2)
        self.assertEqual(summary["sales"], 230)
        self.assertEqual(summary["cost"], 160)
        self.assertEqual(summary["units"], 4)
        self.assertEqual(summary["products"]["Arroz"]["sales"], 140)
        self.assertEqual(summary["products"]["Sal"]["sales"], 90)

    def test_chart_is_rendered_as_portable_png(self):
        reports = Reportes.__new__(Reportes)
        reports.organization_id = "org-test"
        reports.chart_note = ft.Text("")

        with patch("reportes.format_currency", side_effect=lambda value, _org: f"${value:,.0f}"):
            chart = reports._build_performance_chart(
                {
                    "2026-12-03": {"sales": 10000, "cost": 6000, "profit": 4000},
                    "2026-12-04": {"sales": 15000, "cost": 8000, "profit": 7000},
                }
            )

        self.assertIsInstance(chart, ft.Image)
        self.assertIsInstance(chart.src, str)
        self.assertTrue(chart.src.startswith("data:image/png;base64,"))
        payload = chart.src.removeprefix("data:image/png;base64,")
        self.assertTrue(base64.b64decode(payload).startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertTrue(chart.expand)
        self.assertIn("Barras:", reports.chart_note.value)


if __name__ == "__main__":
    unittest.main()
