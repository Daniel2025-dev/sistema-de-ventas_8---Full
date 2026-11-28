import os
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

import flet as ft

from configuracion import Configuracion


class ExcelImportIsolationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.module = Configuracion.__new__(Configuracion)
        self.module.organization_id = "store-los-pinos"
        self.module.context = Mock()
        self.module.import_feedback = ft.Text()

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
            for call in cursor.executemany.call_args_list:
                self.assertEqual(call.args[1][0][0], "store-los-pinos")
            self.assertIn("Libro completo importado correctamente", self.module.import_feedback.value)
        finally:
            os.unlink(file_path)


if __name__ == "__main__":
    unittest.main()
