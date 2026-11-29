import io
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

import flet as ft
import pandas as pd

from configuracion import Configuracion


class ExcelImportIsolationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.module = Configuracion.__new__(Configuracion)
        self.module.on_data_updated = Mock()
        self.module.organization_id = "store-los-pinos"
        self.module.context = Mock()
        self.module.import_feedback = ft.Text()

    async def test_web_picker_returns_uploaded_bytes_without_local_path(self):
        content = b"excel-content"
        self.module.file_picker = Mock()
        self.module.file_picker.pick_files = AsyncMock(
            return_value=[
                ft.FilePickerFile(
                    id=1,
                    name="plantillas.xlsx",
                    size=len(content),
                    path=None,
                    bytes=content,
                )
            ]
        )

        selected = await self.module._pick_excel_file()

        self.assertEqual(selected, content)
        kwargs = self.module.file_picker.pick_files.call_args.kwargs
        self.assertTrue(kwargs["with_data"])
        self.assertFalse(kwargs["cancel_upload_on_window_blur"])

    def test_insert_rows_always_adds_authenticated_store(self):
        cursor = Mock()

        imported = self.module._insert_import_rows(
            cursor,
            "clientes",
            ["nombre", "correo"],
            [("Daniel", "daniel@prueba.local")],
        )

        self.assertEqual(imported, 1)
        query, rows = cursor.executemany.call_args.args
        self.assertIn("organization_id, nombre, correo", query)
        self.assertEqual(
            rows,
            [("store-los-pinos", "Daniel", "daniel@prueba.local")],
        )

    async def test_complete_workbook_uses_one_transaction_for_four_sheets(self):
        workbook = self.module._build_template_workbook(
            list(self.module._template_definitions().keys())
        )
        handle, file_path = tempfile.mkstemp(suffix=".xlsx")
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(workbook)
            self.module._pick_excel_file = AsyncMock(return_value=file_path)
            self.module._notify = Mock()
            self.module._refresh_import_section = Mock()
            self.module._prepare_import = Mock(
                side_effect=lambda key, dataframe: (key, ["nombre"], [(key,)])
            )
            cursor = Mock()
            manager = Mock()
            manager.__enter__ = Mock(return_value=cursor)
            manager.__exit__ = Mock(return_value=False)

            with patch("configuracion.transaction", return_value=manager), patch(
                "configuracion.invalidate_reference_caches"
            ):
                await self.module.import_all_templates()

            self.assertEqual(cursor.executemany.call_count, 4)
            self.module.on_data_updated.assert_called_once_with()
            for call in cursor.executemany.call_args_list:
                self.assertEqual(call.args[1][0][0], "store-los-pinos")
            self.assertIn("Libro completo importado correctamente", self.module.import_feedback.value)
        finally:
            os.unlink(file_path)

    def test_realistic_inventory_accepts_zero_as_no_tax(self):
        dataframe = pd.DataFrame(
            [
                {
                    "nombre": "Arroz 1 kg",
                    "proveedor": "Coliseo",
                    "precio": 1500,
                    "costo": 700,
                    "stock": 100,
                    "codigo": 7804608220098,
                    "codigo_barras": 7804608220098,
                    "impuesto": 0,
                    "impuesto_id": 0,
                    "fecha_vencimiento": "26-10-2027",
                }
            ]
        ).fillna("")
        cursor = Mock()
        cursor.execute.return_value = cursor
        cursor.fetchall.return_value = []
        manager = Mock()
        manager.__enter__ = Mock(return_value=cursor)
        manager.__exit__ = Mock(return_value=False)

        with patch("configuracion.transaction", return_value=manager):
            table, columns, rows = self.module._prepare_import("inventario", dataframe)

        self.assertEqual(table, "inventario")
        self.assertEqual(rows[0][columns.index("codigo_barras")], "7804608220098")
        self.assertIsNone(rows[0][columns.index("impuesto_id")])
        self.assertEqual(rows[0][columns.index("fecha_vencimiento")], "2027-10-26")

    def test_orders_accept_alphanumeric_numbers_and_excel_dates(self):
        dataframe = pd.DataFrame(
            [
                {
                    "numero_pedido": "PRUEBA-001",
                    "proveedor": "Coliseo",
                    "producto": "Arroz 1 kg",
                    "cantidad": 10,
                    "fecha": pd.Timestamp("2026-11-28"),
                    "hora": "09:00:00",
                    "precio": "",
                    "costo": "",
                    "fecha_vencimiento": pd.Timestamp("2027-12-30"),
                    "lote": "LOTE-001",
                }
            ]
        )

        table, columns, rows = self.module._prepare_import("pedidos", dataframe)

        self.assertEqual(table, "pedidos")
        self.assertEqual(rows[0][columns.index("numero_pedido")], "PRUEBA-001")
        self.assertEqual(rows[0][columns.index("fecha")], "2026-11-28")
        self.assertEqual(rows[0][columns.index("fecha_vencimiento")], "2027-12-30")

    def test_export_contains_all_store_sheets(self):
        with patch(
            "configuracion.fetch_all",
            side_effect=lambda query, params, context=None: [],
        ) as fetch:
            workbook = self.module._build_export_workbook()

        with pd.ExcelFile(io.BytesIO(workbook)) as excel_file:
            self.assertEqual(
                excel_file.sheet_names,
                ["Inventario", "Clientes", "Proveedor", "Pedidos"],
            )
        self.assertEqual(fetch.call_count, 4)
        for call in fetch.call_args_list:
            expected = (
                ("store-los-pinos", "store-los-pinos")
                if "inventory_movements" in call.args[0]
                else ("store-los-pinos",)
            )
            self.assertEqual(call.args[1], expected)
            self.assertIs(call.kwargs["context"], self.module.context)


if __name__ == "__main__":
    unittest.main()
