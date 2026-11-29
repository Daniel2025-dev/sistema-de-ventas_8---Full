import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import flet as ft

from supabase_service import upload_private_file
from ventas import Ventas


class PdfStorageTests(unittest.TestCase):
    def test_private_upload_accepts_service_role_and_returns_absolute_signed_url(self):
        storage_bucket = Mock()
        storage_bucket.create_signed_url.return_value = {
            "signedURL": "/storage/v1/object/sign/comprobantes/ticket.pdf?token=test"
        }
        client = Mock()
        client.storage.from_.return_value = storage_bucket

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ticket.pdf"
            path.write_bytes(b"%PDF-1.4")
            with patch.dict(
                "os.environ",
                {
                    "SUPABASE_URL": "https://project.supabase.co",
                    "SUPABASE_SECRET_KEY": "",
                    "SUPABASE_SERVICE_ROLE_KEY": "service-role",
                },
            ), patch("supabase.create_client", return_value=client):
                url = upload_private_file(path, "comprobantes", "store/ticket.pdf")

        self.assertTrue(url.startswith("https://project.supabase.co/storage/"))
        storage_bucket.create_signed_url.assert_called_once_with("store/ticket.pdf", 86400)

    def test_web_pdf_button_is_a_direct_new_tab_link(self):
        sales = Ventas.__new__(Ventas)
        sales.page = Mock()
        sales.page.web = True
        sales.page.width = 1280

        with patch("ventas.show_dialog") as show:
            sales._mostrar_voucher_generado(Path("ticket.pdf"), "https://signed.example/ticket.pdf")

        dialog = show.call_args.args[1]
        button = dialog.actions[1]
        self.assertEqual(button.url.url, "https://signed.example/ticket.pdf")
        self.assertEqual(button.url.target, ft.UrlTarget.BLANK)


if __name__ == "__main__":
    unittest.main()
