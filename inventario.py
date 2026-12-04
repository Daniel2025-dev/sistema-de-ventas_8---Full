import hashlib
import mimetypes
import uuid
from pathlib import Path

import flet as ft

from database import transaction
from flet_utils import PALETTE, close_dialog, execute, expiry_badge, fetch_all, fetch_one, format_currency, normalize_expiry_date, page_title, responsive_dialog_height, responsive_dialog_width, shell_card, show_dialog, table_view
from tenant_context import TenantContext
from supabase_service import upload_public_bytes


class Inventario:
    def __init__(self, page: ft.Page, user: str | None = None, context: TenantContext | None = None) -> None:
        self.page = page
        self.user = user
        self.context = context
        self.organization_id = context.require_organization() if context else None
        self.selected_id: int | None = None
        self.impuestos = {
            row["nombre"]: row["id"] for row in fetch_all("SELECT id, nombre FROM impuestos WHERE organization_id=? ORDER BY nombre", (self.organization_id,))
        }
        self.impuestos_por_id = {value: key for key, value in self.impuestos.items()}
        self.search = ft.TextField(
            label="Buscar producto",
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
            prefix_icon=ft.Icons.SEARCH,
            on_submit=lambda _: self.refresh(),
        )
        self.nombre = ft.TextField(label="Producto", border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.codigo = ft.TextField(label="Codigo interno", border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.codigo_barras = ft.TextField(
            label="Codigo de barras",
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
            hint_text="EAN / UPC / Code128",
        )
        self.proveedor = ft.Dropdown(
            label="Proveedor",
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
            options=[ft.dropdown.Option(row["nombre"]) for row in fetch_all("SELECT nombre FROM proveedores WHERE organization_id=? ORDER BY nombre", (self.organization_id,))],
        )
        self.precio = ft.TextField(label="Precio de venta", border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.costo = ft.TextField(label="Costo unitario", border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.stock = ft.TextField(label="Saldo actual", border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.fecha_vencimiento = ft.TextField(
            label="Fecha vencimiento",
            hint_text="AAAA-MM-DD",
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
        )
        self.lote = ft.TextField(label="Lote", border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.categoria = ft.Dropdown(
            label="Categoria",
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
            options=[ft.dropdown.Option(row["nombre"]) for row in fetch_all("SELECT nombre FROM categorias WHERE organization_id=? ORDER BY nombre", (self.organization_id,))],
        )
        self.sucursal = ft.Dropdown(
            label="Sucursal",
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
            options=[ft.dropdown.Option(row["nombre"]) for row in fetch_all("SELECT nombre FROM sucursal WHERE organization_id=? ORDER BY nombre", (self.organization_id,))],
        )
        self.estado = ft.Dropdown(
            label="Estado",
            value="Activo",
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
            options=[ft.dropdown.Option("Activo"), ft.dropdown.Option("Inactivo")],
        )
        self.impuesto = ft.Dropdown(
            label="Impuesto",
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
            options=[ft.dropdown.Option(nombre) for nombre in self.impuestos],
        )
        self.image_path = ft.TextField(
            label="Imagen del producto",
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
            hint_text="Selecciona una imagen para publicarla",
            read_only=True,
            on_submit=lambda _: self._update_preview(),
        )
        self.file_picker = ft.FilePicker()
        services = getattr(self.page, "services", None)
        if isinstance(services, list) and self.file_picker not in services:
            services.append(self.file_picker)
        self.image_feedback = ft.Text(
            "Selecciona JPG, PNG o WEBP. La imagen quedará disponible en todos los dispositivos.",
            color=PALETTE["muted"],
        )
        self.preview = ft.Container(
            height=220,
            border_radius=20,
            bgcolor=PALETTE["surface_alt"],
            alignment=ft.Alignment(0, 0),
        )
        self.table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("ID")),
                ft.DataColumn(ft.Text("Producto")),
                ft.DataColumn(ft.Text("Codigo")),
                ft.DataColumn(ft.Text("Cod. barras")),
                ft.DataColumn(ft.Text("Proveedor")),
                ft.DataColumn(ft.Text("Precio venta", tooltip="Precio de venta configurado"), numeric=True),
                ft.DataColumn(ft.Text("Costo", tooltip="Costo unitario del producto"), numeric=True),
                ft.DataColumn(ft.Text("Margen", tooltip="Precio de venta menos costo"), numeric=True),
                ft.DataColumn(
                    ft.Text("Margen %", tooltip="(Precio de venta - costo) / precio de venta"),
                    numeric=True,
                ),
                ft.DataColumn(ft.Text("Entradas")),
                ft.DataColumn(ft.Text("Salidas")),
                ft.DataColumn(ft.Text("Saldo")),
                ft.DataColumn(ft.Text("Vencimiento")),
                ft.DataColumn(ft.Text("Lote")),
                ft.DataColumn(ft.Text("Semaforo")),
                ft.DataColumn(ft.Text("Estado")),
            ],
            rows=[],
            border=ft.Border.all(1, PALETTE["border"]),
            border_radius=12,
            heading_row_color=PALETTE["surface_alt"],
            column_spacing=18,
        )

    def _notify(self, message: str, error: bool = False) -> None:
        self.page.snack_bar = ft.SnackBar(
            content=ft.Text(message),
            bgcolor=PALETTE["danger"] if error else PALETTE["primary"],
            open=True,
        )
        self.page.update()

    def _update_preview(self) -> None:
        path = (self.image_path.value or "").strip()
        if path:
            self.preview.content = ft.Image(src=path, fit="contain")
        else:
            self.preview.content = ft.Icon(ft.Icons.IMAGE_OUTLINED, size=64, color=PALETTE["muted"])
        self.page.update()

    async def pick_product_image(self, _: ft.ControlEvent | None = None) -> None:
        try:
            files = await self.file_picker.pick_files(
                dialog_title="Seleccionar imagen del producto",
                allowed_extensions=["png", "jpg", "jpeg", "webp"],
                file_type=ft.FilePickerFileType.CUSTOM,
                allow_multiple=False,
                with_data=True,
                compression_quality=90,
                cancel_upload_on_window_blur=False,
            )
            if not files:
                return
            selected = files[0]
            content = getattr(selected, "bytes", None)
            local_path = getattr(selected, "path", None)
            if not content and local_path:
                content = Path(local_path).read_bytes()
            if not content:
                raise RuntimeError("El navegador no entregó el contenido de la imagen")
            if len(content) > 10 * 1024 * 1024:
                raise ValueError("La imagen no puede superar 10 MB")

            filename = str(getattr(selected, "name", "producto.png") or "producto.png")
            extension = Path(filename).suffix.lower()
            if extension not in {".png", ".jpg", ".jpeg", ".webp"}:
                raise ValueError("Formato no permitido. Usa JPG, PNG o WEBP")
            content_type = mimetypes.guess_type(filename)[0] or "image/png"
            digest = hashlib.sha256(content).hexdigest()[:24]
            public_url = upload_public_bytes(
                content,
                "imagenes",
                f"productos/{self.organization_id}/{digest}{extension}",
                content_type,
            )
            self.image_path.value = f"{public_url}?v={digest}"
            self.preview.content = ft.Image(src=content, fit="contain")
            self.image_feedback.value = "Imagen cargada. Presiona Guardar para asociarla al producto."
            self.image_feedback.color = PALETTE["success"]
        except Exception as error:
            self.image_feedback.value = f"No se pudo cargar la imagen: {error}"
            self.image_feedback.color = PALETTE["danger"]
        self.page.update()

    @staticmethod
    def _normalize_code(value: object) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        if text.endswith(".0"):
            integer_part = text[:-2]
            if integer_part.isdigit():
                return integer_part
        return text

    def _clear(self, _: ft.ControlEvent | None = None) -> None:
        self.selected_id = None
        for control in [
            self.nombre,
            self.codigo,
            self.codigo_barras,
            self.precio,
            self.costo,
            self.stock,
            self.fecha_vencimiento,
            self.lote,
            self.image_path,
        ]:
            control.value = ""
        for dropdown, default in [
            (self.proveedor, None),
            (self.categoria, None),
            (self.sucursal, None),
            (self.impuesto, None),
            (self.estado, "Activo"),
        ]:
            dropdown.value = default
        self._update_preview()

    def _validate(self) -> bool:
        required = [
            ("Producto", self.nombre.value),
            ("Codigo interno", self.codigo.value),
            ("Precio", self.precio.value),
            ("Costo", self.costo.value),
            ("Stock", self.stock.value),
            ("Estado", self.estado.value),
        ]
        missing = [label for label, value in required if not value or not str(value).strip()]
        if missing:
            self._notify(f"Faltan datos obligatorios: {', '.join(missing)}.", error=True)
            return False

        for label, value in [("Precio", self.precio.value), ("Costo", self.costo.value), ("Stock", self.stock.value)]:
            try:
                float(value)
            except (TypeError, ValueError):
                self._notify(f"El campo {label} debe ser numerico.", error=True)
                return False

        codigo = self._normalize_code(self.codigo.value)
        codigo_barras = self._normalize_code(self.codigo_barras.value) or codigo
        lote = (self.lote.value or "").strip()
        duplicate = fetch_one(
            """
            SELECT id, nombre
            FROM inventario
            WHERE organization_id=? AND id != COALESCE(?, -1)
              AND TRIM(COALESCE(lote, '')) = ?
              AND (
                    TRIM(CAST(codigo AS TEXT)) = ?
                    OR (? <> '' AND TRIM(COALESCE(codigo_barras, '')) = ?)
                  )
            LIMIT 1
            """,
            (self.organization_id, self.selected_id, lote, codigo, codigo_barras, codigo_barras),
        )
        if duplicate:
            self._notify(
                f"El código y lote ya existen en el producto {duplicate['nombre']}.",
                error=True,
            )
            return False
        return True

    def save(self, _: ft.ControlEvent | None = None) -> None:
        if not self._validate():
            return

        impuesto_id = self.impuestos.get(self.impuesto.value or "")
        codigo = self._normalize_code(self.codigo.value)
        codigo_barras = self._normalize_code(self.codigo_barras.value) or codigo
        try:
            values = (
                self.nombre.value.strip(),
                self.proveedor.value or "",
                float(self.precio.value),
                float(self.costo.value),
                int(float(self.stock.value)),
                self.categoria.value or "",
                self.sucursal.value or "",
                self.estado.value or "Activo",
                self.image_path.value or "",
                codigo,
                codigo_barras,
                impuesto_id,
                normalize_expiry_date(self.fecha_vencimiento.value),
                (self.lote.value or "").strip(),
            )
            with transaction(self.context) as cursor:
                if self.selected_id is None:
                    cursor.execute(
                    """
                    INSERT INTO inventario
                    (organization_id, nombre, proveedor, precio, costo, stock, categoria, sucursal, estado, image_path, codigo, codigo_barras, impuesto_id, fecha_vencimiento, lote)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    RETURNING id
                    """,
                    (self.organization_id,) + values,
                    )
                    product_id = int(cursor.fetchone()["id"])
                    opening_stock = int(values[4])
                    if opening_stock > 0:
                        cursor.execute(
                            """INSERT INTO inventory_movements
                               (organization_id, product_id, movement_type, quantity,
                                balance_after, lot, expiry_date, reference_type,
                                reference_id, created_by)
                               VALUES (?, ?, 'entrada', ?, ?, ?, ?, 'alta_producto', ?, ?)""",
                            (
                                self.organization_id, product_id, opening_stock,
                                opening_stock, values[13] or "", values[12] or "",
                                f"producto-{product_id}", self.context.auth_user_id,
                            ),
                        )
                    message = "Producto agregado correctamente."
                else:
                    cursor.execute(
                        "SELECT stock, lote, fecha_vencimiento FROM inventario "
                        "WHERE id=? AND organization_id=? FOR UPDATE",
                        (self.selected_id, self.organization_id),
                    )
                    previous = cursor.fetchone()
                    if not previous:
                        raise ValueError("El producto ya no existe en este almacén")
                    cursor.execute(
                    """
                    UPDATE inventario
                    SET nombre=?, proveedor=?, precio=?, costo=?, stock=?, categoria=?, sucursal=?, estado=?, image_path=?, codigo=?, codigo_barras=?, impuesto_id=?, fecha_vencimiento=?, lote=?
                    WHERE id=? AND organization_id=?
                    """,
                    values + (self.selected_id, self.organization_id),
                    )
                    old_stock = int(previous["stock"] or 0)
                    new_stock = int(values[4])
                    difference = new_stock - old_stock
                    if difference:
                        cursor.execute(
                            """INSERT INTO inventory_movements
                               (organization_id, product_id, movement_type, quantity,
                                balance_after, lot, expiry_date, reference_type,
                                reference_id, created_by)
                               VALUES (?, ?, ?, ?, ?, ?, ?, 'ajuste_manual', ?, ?)""",
                            (
                                self.organization_id,
                                self.selected_id,
                                "ajuste_entrada" if difference > 0 else "ajuste_salida",
                                abs(difference),
                                new_stock,
                                values[13] or "",
                                values[12] or "",
                                str(uuid.uuid4()),
                                self.context.auth_user_id,
                            ),
                        )
                    message = "Producto actualizado correctamente."
            self._notify(message)
        except Exception as error:
            self._notify(f"No se pudo guardar el producto: {error}", error=True)
            return
        self._clear()
        self.refresh()

    def delete(self, _: ft.ControlEvent | None = None) -> None:
        if self.selected_id is None:
            self._notify("Seleccione un producto para eliminar.", error=True)
            return
        try:
            execute("DELETE FROM inventario WHERE id=? AND organization_id=?", (self.selected_id, self.organization_id))
        except Exception as error:
            self._notify(f"No se pudo eliminar el producto: {error}", error=True)
            return
        self._notify("Producto eliminado correctamente.")
        self._clear()
        self.refresh()

    def view_movements(self, _: ft.ControlEvent | None = None) -> None:
        if self.selected_id is None:
            self._notify("Seleccione un producto para consultar su kardex.", error=True)
            return
        rows = fetch_all(
            """SELECT movement_type, quantity, balance_after, lot, expiry_date,
                      reference_type, reference_id, created_at
               FROM inventory_movements
               WHERE organization_id=? AND product_id=?
               ORDER BY id DESC LIMIT 500""",
            (self.organization_id, self.selected_id),
        )
        table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("Fecha")),
                ft.DataColumn(ft.Text("Movimiento")),
                ft.DataColumn(ft.Text("Entrada")),
                ft.DataColumn(ft.Text("Salida")),
                ft.DataColumn(ft.Text("Saldo")),
                ft.DataColumn(ft.Text("Lote")),
                ft.DataColumn(ft.Text("Vencimiento")),
                ft.DataColumn(ft.Text("Referencia")),
            ],
            rows=[
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(str(row.get("created_at") or ""))),
                        ft.DataCell(ft.Text(str(row["movement_type"]).replace("_", " ").title())),
                        ft.DataCell(ft.Text(str(row["quantity"]) if row["movement_type"] in ("entrada", "ajuste_entrada", "anulacion") else "")),
                        ft.DataCell(ft.Text(str(row["quantity"]) if row["movement_type"] in ("salida", "ajuste_salida") else "")),
                        ft.DataCell(ft.Text(str(row["balance_after"]))),
                        ft.DataCell(ft.Text(str(row.get("lot") or ""))),
                        ft.DataCell(ft.Text(str(row.get("expiry_date") or ""))),
                        ft.DataCell(ft.Text(f"{row.get('reference_type') or ''} {row.get('reference_id') or ''}".strip())),
                    ]
                )
                for row in rows
            ],
            border=ft.Border.all(1, PALETTE["border"]),
            heading_row_color=PALETTE["surface_alt"],
        )
        dialog = ft.AlertDialog(
            title=ft.Text(f"Kardex · {self.nombre.value or 'Producto'}"),
            content=ft.Container(
                width=responsive_dialog_width(self.page, 980),
                height=responsive_dialog_height(self.page, 520),
                content=table_view(table, expand=True),
            ),
            actions=[ft.TextButton("Cerrar", on_click=lambda event: close_dialog(self.page, dialog))],
        )
        show_dialog(self.page, dialog)

    def select_row(self, row: dict) -> None:
        self.selected_id = int(row["id"])
        self.nombre.value = row.get("nombre", "")
        self.codigo.value = self._normalize_code(row.get("codigo", ""))
        self.codigo_barras.value = self._normalize_code(row.get("codigo_barras", ""))
        self.proveedor.value = row.get("proveedor", "")
        self.precio.value = str(row.get("precio", ""))
        self.costo.value = str(row.get("costo", ""))
        self.stock.value = str(row.get("stock", ""))
        self.fecha_vencimiento.value = row.get("fecha_vencimiento", "")
        self.lote.value = row.get("lote", "")
        self.categoria.value = row.get("categoria", "")
        self.sucursal.value = row.get("sucursal", "")
        self.estado.value = row.get("estado", "Activo")
        self.impuesto.value = self.impuestos_por_id.get(row.get("impuesto_id"))
        self.image_path.value = row.get("image_path", "")
        if self.image_path.value and not str(self.image_path.value).startswith(("https://", "http://", "data:image/")):
            self.image_feedback.value = "Esta ruta es local y no puede mostrarse en la web. Selecciona nuevamente la imagen."
            self.image_feedback.color = PALETTE["danger"]
        else:
            self.image_feedback.value = "Imagen disponible para todos los dispositivos."
            self.image_feedback.color = PALETTE["muted"]
        self._update_preview()

    @staticmethod
    def _profit_metrics(price: object, cost: object) -> tuple[float, float]:
        """Return gross profit and gross margin percentage for one unit."""
        try:
            sale_price = float(price or 0)
        except (TypeError, ValueError):
            sale_price = 0.0
        try:
            unit_cost = float(cost or 0)
        except (TypeError, ValueError):
            unit_cost = 0.0

        profit = sale_price - unit_cost
        percentage = (profit / sale_price * 100) if sale_price else 0.0
        return profit, percentage

    def _profit_cells(self, row: dict) -> list[ft.DataCell]:
        profit, percentage = self._profit_metrics(row.get("precio"), row.get("costo"))
        color = (
            PALETTE["success"]
            if profit > 0
            else PALETTE["danger"]
            if profit < 0
            else PALETTE["muted"]
        )
        return [
            ft.DataCell(
                ft.Text(
                    format_currency(row.get("costo"), self.organization_id),
                    no_wrap=True,
                )
            ),
            ft.DataCell(
                ft.Text(
                    format_currency(profit, self.organization_id),
                    color=color,
                    weight=ft.FontWeight.W_600,
                    no_wrap=True,
                )
            ),
            ft.DataCell(
                ft.Text(
                    f"{percentage:.1f} %".replace(".", ","),
                    color=color,
                    weight=ft.FontWeight.W_600,
                    no_wrap=True,
                )
            ),
        ]

    def refresh(self) -> None:
        term = (self.search.value or "").strip()
        if term:
            rows = fetch_all(
                """
                SELECT inventario.id, inventario.nombre, inventario.codigo, inventario.codigo_barras,
                       inventario.proveedor, inventario.precio, inventario.stock, inventario.estado,
                       inventario.costo, inventario.categoria, inventario.sucursal,
                       inventario.image_path, inventario.impuesto_id,
                       inventario.fecha_vencimiento, inventario.lote,
                       COALESCE(movements.entries, 0) AS entries,
                       COALESCE(movements.exits, 0) AS exits
                FROM inventario
                LEFT JOIN (
                    SELECT product_id,
                           SUM(CASE WHEN movement_type IN ('entrada','ajuste_entrada','anulacion') THEN quantity ELSE 0 END) AS entries,
                           SUM(CASE WHEN movement_type IN ('salida','ajuste_salida') THEN quantity ELSE 0 END) AS exits
                    FROM inventory_movements WHERE organization_id=? GROUP BY product_id
                ) movements ON movements.product_id=inventario.id
                WHERE inventario.organization_id=? AND (nombre LIKE ? OR CAST(codigo AS TEXT) LIKE ? OR COALESCE(codigo_barras, '') LIKE ? OR COALESCE(lote, '') LIKE ?)
                ORDER BY inventario.id DESC
                """,
                (self.organization_id, self.organization_id, f"%{term}%", f"%{term}%", f"%{term}%", f"%{term}%"),
            )
        else:
            rows = fetch_all(
                """
                SELECT inventario.id, inventario.nombre, inventario.codigo, inventario.codigo_barras,
                       inventario.proveedor, inventario.precio, inventario.stock, inventario.estado,
                       inventario.costo, inventario.categoria, inventario.sucursal,
                       inventario.image_path, inventario.impuesto_id,
                       inventario.fecha_vencimiento, inventario.lote,
                       COALESCE(movements.entries, 0) AS entries,
                       COALESCE(movements.exits, 0) AS exits
                FROM inventario
                LEFT JOIN (
                    SELECT product_id,
                           SUM(CASE WHEN movement_type IN ('entrada','ajuste_entrada','anulacion') THEN quantity ELSE 0 END) AS entries,
                           SUM(CASE WHEN movement_type IN ('salida','ajuste_salida') THEN quantity ELSE 0 END) AS exits
                    FROM inventory_movements WHERE organization_id=? GROUP BY product_id
                ) movements ON movements.product_id=inventario.id
                WHERE inventario.organization_id=? ORDER BY inventario.id DESC
                """, (self.organization_id, self.organization_id)
            )

        self.table.rows = [
            ft.DataRow(
                cells=[
                    ft.DataCell(ft.Text(str(row["id"]))),
                    ft.DataCell(ft.Text(str(row["nombre"]))),
                    ft.DataCell(ft.Text(self._normalize_code(row["codigo"]))),
                    ft.DataCell(ft.Text(self._normalize_code(row.get("codigo_barras", "")))),
                    ft.DataCell(ft.Text(str(row["proveedor"]))),
                    ft.DataCell(ft.Text(format_currency(row["precio"], self.organization_id), no_wrap=True)),
                    *self._profit_cells(row),
                    ft.DataCell(ft.Text(str(row.get("entries") or 0))),
                    ft.DataCell(ft.Text(str(row.get("exits") or 0))),
                    ft.DataCell(ft.Text(str(row["stock"]))),
                    ft.DataCell(ft.Text(str(row.get("fecha_vencimiento") or ""))),
                    ft.DataCell(ft.Text(str(row.get("lote") or ""))),
                    ft.DataCell(expiry_badge(row.get("fecha_vencimiento"))),
                    ft.DataCell(ft.Text(str(row["estado"]))),
                ],
                on_select_change=lambda event, row=row: self.select_row(row),
            )
            for row in rows
        ]
        self.page.update()

    def build(self) -> ft.Control:
        self._update_preview()
        self.refresh()
        form = ft.Column(
            [
                page_title("Inventario", "Gestion completa de productos con catalogos y previsualizacion."),
                self.nombre,
                ft.ResponsiveRow(
                    [
                        ft.Container(col={"xs": 12, "md": 6}, content=self.codigo),
                        ft.Container(col={"xs": 12, "md": 6}, content=self.codigo_barras),
                        ft.Container(col={"xs": 12, "md": 6}, content=self.proveedor),
                    ]
                ),
                ft.ResponsiveRow(
                    [
                        ft.Container(col={"xs": 12, "md": 4}, content=self.precio),
                        ft.Container(col={"xs": 12, "md": 4}, content=self.costo),
                        ft.Container(col={"xs": 12, "md": 4}, content=self.stock),
                    ]
                ),
                ft.ResponsiveRow(
                    [
                        ft.Container(col={"xs": 12, "md": 6}, content=self.categoria),
                        ft.Container(col={"xs": 12, "md": 6}, content=self.sucursal),
                    ]
                ),
                ft.ResponsiveRow(
                    [
                        ft.Container(col={"xs": 12, "md": 6}, content=self.fecha_vencimiento),
                        ft.Container(col={"xs": 12, "md": 6}, content=self.lote),
                        ft.Container(col={"xs": 12, "md": 6}, content=self.estado),
                    ]
                ),
                ft.ResponsiveRow(
                    [
                        ft.Container(col={"xs": 12, "md": 6}, content=self.impuesto),
                    ]
                ),
                ft.ResponsiveRow(
                    [
                        ft.Container(col={"xs": 12, "md": 8}, content=self.image_path),
                        ft.Container(
                            col={"xs": 12, "md": 4},
                            content=ft.ElevatedButton(
                                "Examinar imagen",
                                icon=ft.Icons.UPLOAD_FILE_ROUNDED,
                                on_click=self.pick_product_image,
                            ),
                        ),
                    ]
                ),
                self.image_feedback,
                ft.Row(
                    [
                        ft.ElevatedButton(
                            "Guardar",
                            icon=ft.Icons.SAVE_OUTLINED,
                            on_click=self.save,
                            style=ft.ButtonStyle(
                                shape=ft.RoundedRectangleBorder(radius=16),
                                bgcolor=PALETTE["primary"],
                                color=ft.Colors.WHITE,
                            ),
                        ),
                        ft.OutlinedButton("Limpiar", on_click=self._clear),
                        ft.OutlinedButton("Eliminar", on_click=self.delete),
                        ft.OutlinedButton(
                            "Ver kardex",
                            icon=ft.Icons.RECEIPT_LONG_OUTLINED,
                            on_click=self.view_movements,
                        ),
                    ],
                    wrap=True,
                ),
            ],
            spacing=14,
            scroll=ft.ScrollMode.AUTO,
        )
        right = ft.Column(
            [
                ft.Row(
                    [
                        self.search,
                        ft.IconButton(ft.Icons.REFRESH_ROUNDED, on_click=lambda _: self.refresh()),
                    ]
                ),
                self.preview,
                table_view(self.table, expand=True),
            ],
            spacing=14,
            expand=True,
        )
        return ft.ResponsiveRow(
            [
                ft.Container(col={"xs": 12, "lg": 5}, content=shell_card(form, expand=True)),
                ft.Container(col={"xs": 12, "lg": 7}, content=shell_card(right, expand=True)),
            ],
            expand=True,
            scroll=ft.ScrollMode.AUTO,
        )
