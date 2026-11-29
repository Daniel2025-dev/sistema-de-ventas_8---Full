import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from inventario import Inventario
from supabase_service import upload_public_bytes


class InventoryImageTests(unittest.TestCase):
    def test_public_upload_accepts_service_role_and_normalizes_url(self):
        bucket = Mock()
        bucket.get_public_url.return_value = "/storage/v1/object/public/imagenes/product.png"
        client = Mock()
        client.storage.from_.return_value = bucket

        with patch.dict(
            "os.environ",
            {
                "SUPABASE_URL": "https://project.supabase.co",
                "SUPABASE_SECRET_KEY": "",
                "SUPABASE_SERVICE_ROLE_KEY": "service-role",
            },
        ), patch("supabase.create_client", return_value=client):
            url = upload_public_bytes(b"image", "imagenes", "productos/store/product.png", "image/png")

        self.assertEqual(
            url,
            "https://project.supabase.co/storage/v1/object/public/imagenes/product.png",
        )

    def test_product_picker_uploads_under_current_organization(self):
        inventory = Inventario.__new__(Inventario)
        inventory.organization_id = "store-123"
        inventory.page = Mock()
        inventory.file_picker = Mock()
        inventory.file_picker.pick_files = AsyncMock(
            return_value=[SimpleNamespace(name="arroz.png", bytes=b"png-data", path=None)]
        )
        inventory.image_path = SimpleNamespace(value="")
        inventory.preview = SimpleNamespace(content=None)
        inventory.image_feedback = SimpleNamespace(value="", color=None)

        with patch(
            "inventario.upload_public_bytes",
            return_value="https://project.supabase.co/storage/v1/object/public/imagenes/product.png",
        ) as upload:
            asyncio.run(inventory.pick_product_image())

        object_name = upload.call_args.args[2]
        self.assertTrue(object_name.startswith("productos/store-123/"))
        self.assertTrue(object_name.endswith(".png"))
        self.assertTrue(inventory.image_path.value.startswith("https://"))


if __name__ == "__main__":
    unittest.main()
