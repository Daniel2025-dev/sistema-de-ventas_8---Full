import datetime
import io
import os
from typing import Callable

import flet as ft
import pandas as pd

from database import transaction
from flet_utils import (
    DB_NAME,
    DEFAULT_COMPANY_LOGO,
    PALETTE,
    DOCUMENT_TYPES,
    FieldSpec,
    SimpleCrudModule,
    execute,
    fetch_all,
    fetch_one,
    fetch_scalar,
    get_company_info,
    image_base64,
    invalidate_reference_caches,
    normalize_expiry_date,
    page_title,
    shell_card,
)
from supabase_service import upload_public_bytes
from tenant_context import TenantContext


class Configuracion:
    def __init__(
        self,
        page: ft.Page,
        user: str | None = None,
        context: TenantContext | None = None,
        on_company_updated: Callable[[], None] | None = None,
        on_data_updated: Callable[[], None] | None = None,
    ) -> None:
        self.page = page
        self.user = user
        self.context = context
        self.organization_id = context.require_organization() if context else None
        self.on_company_updated = on_company_updated
        self.on_data_updated = on_data_updated
        self.current_section = "empresa"
        self.navigation_container = ft.Container()
        self.section_content = ft.Container(expand=True)
        self.import_feedback = ft.Text("", color=PALETTE["muted"])
        self.file_picker = ft.FilePicker()
        services = getattr(self.page, "services", None)
        if isinstance(services, list) and self.file_picker not in services:
            services.append(self.file_picker)
        company = get_company_info(self.organization_id)
        self.nombre = ft.TextField(label="Nombre empresa", value=company["nombre"], border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.tipo_id = ft.Dropdown(
            label="Tipo de identificacion",
            value=company["tipo_id"] or None,
            options=[ft.dropdown.Option(option) for option in DOCUMENT_TYPES],
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
        )
        self.numero_id = ft.TextField(label="Numero identificacion", value=company["numero_id"], border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.direccion = ft.TextField(label="Direccion", value=company["direccion"], border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.telefono = ft.TextField(label="Telefono", value=company["telefono"], border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.email = ft.TextField(label="Email", value=company["email"], border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.website = ft.TextField(label="Sitio web", value=company["website"], border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.image_path = ft.TextField(label="Ruta del logo", value=company["image_path"], border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        initial_logo = image_base64(company["image_path"], DEFAULT_COMPANY_LOGO)
        self.logo_preview = ft.Image(src=initial_logo, height=280, fit="contain")
        self.logo_feedback = ft.Text(
            "Selecciona JPG, PNG o WEBP. Se ajustará automáticamente a un logo cuadrado.",
            color=PALETTE["muted"],
        )

        self.categories = SimpleCrudModule(
            page=page,
            title="Categorias",
            subtitle="Catalogo de categorias.",
            table_name="categorias",
            search_field="nombre",
            fields=[FieldSpec("nombre", "Nombre")],
            context=context,
        )
        self.branches = SimpleCrudModule(
            page=page,
            title="Sucursales",
            subtitle="Catalogo de sucursales.",
            table_name="sucursal",
            search_field="nombre",
            fields=[FieldSpec("nombre", "Nombre")],
            context=context,
        )
        self.taxes = SimpleCrudModule(
            page=page,
            title="Impuestos",
            subtitle="Tabla de impuestos disponible para productos y ventas.",
            table_name="impuestos",
            search_field="nombre",
            fields=[
                FieldSpec("nombre", "Nombre"),
                FieldSpec("tasa", "Tasa"),
            ],
            context=context,
        )
        self.currency = SimpleCrudModule(
            page=page,
            title="Moneda",
            subtitle="Simbolo monetario usado por el sistema.",
            table_name="moneda",
            search_field="nombre",
            fields=[
                FieldSpec("nombre", "Nombre"),
                FieldSpec("simbolo", "Simbolo"),
                FieldSpec("decimales", "Decimales", kind="dropdown", options=["0", "2"]),
            ],
            context=context,
        )

        self.section_builders = {
            "empresa": self.company_tab,
            "categorias": self.categories.build,
            "sucursales": self.branches.build,
            "impuestos": self.taxes.build,
            "moneda": self.currency.build,
            "importacion": self.import_tab,
            "plantillas": self.templates_tab,
        }

    def _notify(self, message: str, error: bool = False) -> None:
        self.page.snack_bar = ft.SnackBar(
            content=ft.Text(message),
            bgcolor=PALETTE["danger"] if error else PALETTE["primary"],
            open=True,
        )
        self.page.update()

    def _refresh_import_section(self) -> None:
        if self.current_section == "importacion":
            self.section_content.content = self.import_tab()
            self.navigation_container.content = self.navigation_bar()
        self.page.update()

    def refresh_import_data(self, _: ft.ControlEvent | None = None) -> None:
        invalidate_reference_caches()
        if self.on_data_updated:
            self.on_data_updated()
        self.import_feedback.value = "Datos actualizados desde Supabase."
        self._refresh_import_section()

    def save_company(self, _: ft.ControlEvent | None = None) -> None:
        values = (
            self.nombre.value or "",
            self.direccion.value or "",
            self.telefono.value or "",
            self.email.value or "",
            self.website.value or "",
            self.image_path.value or "",
            self.tipo_id.value or "",
            self.numero_id.value or "",
        )
        if not values[0].strip():
            self._notify("Ingrese al menos el nombre de la empresa.", error=True)
            return

        existing = fetch_one("SELECT id FROM empresa WHERE organization_id=? LIMIT 1", (self.organization_id,)) if self.organization_id else fetch_one("SELECT id FROM empresa LIMIT 1")
        if existing:
            execute(
                """
                UPDATE empresa
                SET nombre=?, direccion=?, telefono=?, email=?, website=?, image_path=?, tipo_id=?, numero_id=?
                WHERE id=? AND organization_id=?
                """,
                values + (existing["id"], self.organization_id),
            )
        else:
            execute(
                """
                INSERT INTO empresa (organization_id, nombre, direccion, telefono, email, website, image_path, tipo_id, numero_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (self.organization_id,) + values,
            )
        invalidate_reference_caches()
        if self.on_company_updated:
            self.on_company_updated()
        self._notify("Informacion de empresa actualizada.")

    @staticmethod
    def _prepare_logo(content: bytes) -> bytes:
        """Normalize any supported image into a lightweight 512px transparent PNG."""
        from PIL import Image

        with Image.open(io.BytesIO(content)) as source:
            source = source.convert("RGBA")
            source.thumbnail((480, 480), Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", (512, 512), (255, 255, 255, 0))
            position = ((512 - source.width) // 2, (512 - source.height) // 2)
            canvas.alpha_composite(source, position)
            output = io.BytesIO()
            canvas.save(output, format="PNG", optimize=True)
            return output.getvalue()

    async def pick_company_logo(self, _: ft.ControlEvent | None = None) -> None:
        try:
            files = await self.file_picker.pick_files(
                dialog_title="Seleccionar logo de la empresa",
                allowed_extensions=["png", "jpg", "jpeg", "webp"],
                file_type=ft.FilePickerFileType.CUSTOM,
                allow_multiple=False,
                with_data=True,
                compression_quality=90,
            )
            if not files:
                return
            selected = files[0]
            content = getattr(selected, "bytes", None)
            if not content and getattr(selected, "path", None):
                with open(selected.path, "rb") as file_handle:
                    content = file_handle.read()
            if not content:
                raise RuntimeError("El navegador no entregó el contenido del archivo")
            if len(content) > 10 * 1024 * 1024:
                raise ValueError("La imagen no puede superar 10 MB")

            prepared = self._prepare_logo(content)
            self.logo_feedback.value = "Subiendo y optimizando logo..."
            self.logo_feedback.color = PALETTE["primary"]
            self.page.update()
            public_url = upload_public_bytes(
                prepared,
                "imagenes",
                f"logos/{self.organization_id}/empresa.png",
                "image/png",
            )
            # Cache-busting makes every connected device display the new logo.
            public_url = f"{public_url}?v={int(datetime.datetime.now().timestamp())}"
            self.image_path.value = public_url
            self.logo_preview.src = prepared
            self.logo_feedback.value = "Logo listo. Presiona Guardar empresa para aplicarlo."
            self.logo_feedback.color = PALETTE["success"]
            self.page.update()
        except Exception as error:
            self.logo_feedback.value = f"No se pudo procesar el logo: {error}"
            self.logo_feedback.color = PALETTE["danger"]
            self.page.update()

    def _normalize_column(self, value: str) -> str:
        return (
            value.strip()
            .lower()
            .replace(" ", "_")
            .replace("á", "a")
            .replace("é", "e")
            .replace("í", "i")
            .replace("ó", "o")
            .replace("ú", "u")
            .replace("ñ", "n")
        )

    async def _pick_excel_file(self) -> str | bytes | None:
        try:
            files = await self.file_picker.pick_files(
                dialog_title="Seleccionar archivo Excel",
                allowed_extensions=["xlsx", "xls"],
                file_type=ft.FilePickerFileType.CUSTOM,
                allow_multiple=False,
                with_data=True,
                cancel_upload_on_window_blur=False,
            )
        except Exception as error:
            self._notify(f"No se pudo abrir el selector de archivos: {error}", error=True)
            return None

        if not files:
            return None
        selected = files[0]
        file_bytes = getattr(selected, "bytes", None)
        if file_bytes:
            return file_bytes
        file_path = getattr(selected, "path", None)
        if file_path:
            return file_path
        self._notify("El navegador no entregó el contenido del archivo seleccionado.", error=True)
        return None

    def _table_count(self, table_name: str) -> int:
        return int(
            fetch_scalar(
                f"SELECT COUNT(*) FROM {table_name} WHERE organization_id=?",
                (self.organization_id,),
                default=0,
                context=self.context,
            )
        )

    def _insert_import_rows(self, cursor, table_name: str, columns: list[str], rows: list[tuple]) -> int:
        tenant_columns = ["organization_id", *columns]
        tenant_rows = [(self.organization_id, *row) for row in rows]
        placeholders = ", ".join("?" for _ in tenant_columns)
        if table_name == "inventario" and {"stock", "lote", "fecha_vencimiento"}.issubset(columns):
            stock_index = columns.index("stock")
            lot_index = columns.index("lote")
            expiry_index = columns.index("fecha_vencimiento")
            for row in rows:
                cursor.execute(
                    f"INSERT INTO {table_name} ({', '.join(tenant_columns)}) "
                    f"VALUES ({placeholders}) RETURNING id",
                    (self.organization_id, *row),
                )
                product_id = int(cursor.fetchone()["id"])
                quantity = int(row[stock_index] or 0)
                if quantity > 0:
                    cursor.execute(
                        """INSERT INTO inventory_movements
                           (organization_id, product_id, movement_type, quantity,
                            balance_after, lot, expiry_date, reference_type,
                            reference_id, created_by)
                           VALUES (?, ?, 'entrada', ?, ?, ?, ?, 'importacion_excel', ?, ?)""",
                        (
                            self.organization_id, product_id, quantity, quantity,
                            str(row[lot_index] or ""), str(row[expiry_index] or ""),
                            f"importacion-{product_id}", self.context.auth_user_id,
                        ),
                    )
            return len(rows)
        cursor.executemany(
            f"INSERT INTO {table_name} ({', '.join(tenant_columns)}) VALUES ({placeholders})",
            tenant_rows,
        )
        return len(rows)

    def _import_dataframe(self, table_name: str, columns: list[str], rows: list[tuple]) -> int:
        with transaction(self.context) as cursor:
            return self._insert_import_rows(cursor, table_name, columns, rows)

    @staticmethod
    def _excel_source(file_source: str | bytes):
        return io.BytesIO(file_source) if isinstance(file_source, bytes) else file_source

    def _read_excel(self, file_source: str | bytes) -> pd.DataFrame:
        if isinstance(file_source, str) and not os.path.exists(file_source):
            raise FileNotFoundError("El archivo seleccionado no existe.")
        dataframe = pd.read_excel(self._excel_source(file_source))
        dataframe.columns = [self._normalize_column(str(column)) for column in dataframe.columns]
        return dataframe.fillna("")

    def _read_excel_sheet(self, file_source: str | bytes, sheet_name: str) -> pd.DataFrame:
        dataframe = pd.read_excel(self._excel_source(file_source), sheet_name=sheet_name)
        dataframe.columns = [self._normalize_column(str(column)) for column in dataframe.columns]
        return dataframe.fillna("")

    def _template_definitions(self) -> dict[str, dict[str, object]]:
        return {
            "inventario": {
                "title": "Inventario",
                "file_name": "plantilla_importacion_inventario.xlsx",
                "sheet_name": "Inventario",
                "headers": [
                    "nombre",
                    "proveedor",
                    "precio",
                    "costo",
                    "stock",
                    "entradas",
                    "salidas",
                    "saldo",
                    "codigo",
                    "categoria",
                    "sucursal",
                    "estado",
                    "image_path",
                    "codigo_barras",
                    "fecha_vencimiento",
                    "lote",
                    "impuesto",
                    "impuesto_id",
                ],
            },
            "clientes": {
                "title": "Clientes",
                "file_name": "plantilla_importacion_clientes.xlsx",
                "sheet_name": "Clientes",
                "headers": ["nombre", "tipo_id", "cedula", "celular", "direccion", "correo"],
            },
            "proveedores": {
                "title": "Proveedor",
                "file_name": "plantilla_importacion_proveedor.xlsx",
                "sheet_name": "Proveedor",
                "headers": ["nombre", "tipo_id", "identificacion", "celular", "direccion", "correo"],
            },
            "pedidos": {
                "title": "Pedidos",
                "file_name": "plantilla_importacion_pedidos.xlsx",
                "sheet_name": "Pedidos",
                "headers": ["numero_pedido", "proveedor", "producto", "cantidad", "fecha", "hora", "precio", "costo", "fecha_vencimiento", "lote"],
            },
        }

    def _build_template_workbook(self, template_keys: list[str]) -> bytes:
        templates = self._template_definitions()
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            for template_key in template_keys:
                template = templates[template_key]
                headers = template["headers"]
                dataframe = pd.DataFrame(columns=headers)
                dataframe.to_excel(writer, index=False, sheet_name=str(template["sheet_name"]))
                worksheet = writer.sheets[str(template["sheet_name"])]
                for index, header in enumerate(headers, start=1):
                    worksheet.column_dimensions[worksheet.cell(row=1, column=index).column_letter].width = max(len(header) + 4, 14)
                worksheet.freeze_panes = "A2"
        return output.getvalue()

    def _build_export_workbook(self) -> bytes:
        queries = {
            "inventario": """
                SELECT inventario.nombre, inventario.proveedor, inventario.precio,
                       inventario.costo, inventario.stock,
                       COALESCE(movements.entradas, 0) AS entradas,
                       COALESCE(movements.salidas, 0) AS salidas,
                       inventario.stock AS saldo,
                       inventario.codigo,
                       inventario.categoria, inventario.sucursal, inventario.estado,
                       inventario.image_path, inventario.codigo_barras,
                       inventario.fecha_vencimiento, inventario.lote,
                       COALESCE(impuestos.nombre, '') AS impuesto,
                       inventario.impuesto_id
                FROM inventario
                LEFT JOIN impuestos ON impuestos.id=inventario.impuesto_id
                    AND impuestos.organization_id=inventario.organization_id
                LEFT JOIN (
                    SELECT product_id,
                           SUM(CASE WHEN movement_type IN ('entrada','ajuste_entrada','anulacion') THEN quantity ELSE 0 END) AS entradas,
                           SUM(CASE WHEN movement_type IN ('salida','ajuste_salida') THEN quantity ELSE 0 END) AS salidas
                    FROM inventory_movements WHERE organization_id=? GROUP BY product_id
                ) movements ON movements.product_id=inventario.id
                WHERE inventario.organization_id=?
                ORDER BY inventario.nombre
            """,
            "clientes": "SELECT nombre, tipo_id, cedula, celular, direccion, correo FROM clientes WHERE organization_id=? ORDER BY nombre",
            "proveedores": "SELECT nombre, tipo_id, identificacion, celular, direccion, correo FROM proveedores WHERE organization_id=? ORDER BY nombre",
            "pedidos": "SELECT numero_pedido, proveedor, producto, cantidad, fecha, hora, precio, costo, fecha_vencimiento, lote FROM pedidos WHERE organization_id=? ORDER BY id",
        }
        output = io.BytesIO()
        templates = self._template_definitions()
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            for template_key, template in templates.items():
                rows = fetch_all(
                    queries[template_key],
                    (self.organization_id, self.organization_id) if template_key == "inventario" else (self.organization_id,),
                    context=self.context,
                )
                dataframe = pd.DataFrame(rows, columns=template["headers"])
                dataframe.to_excel(
                    writer,
                    index=False,
                    sheet_name=str(template["sheet_name"]),
                )
                worksheet = writer.sheets[str(template["sheet_name"])]
                for index, header in enumerate(template["headers"], start=1):
                    worksheet.column_dimensions[worksheet.cell(row=1, column=index).column_letter].width = max(len(str(header)) + 4, 14)
                worksheet.freeze_panes = "A2"
        return output.getvalue()

    async def export_all_data(self, _: ft.ControlEvent | None = None) -> None:
        file_name = f"datos_almacen_{datetime.datetime.now():%Y%m%d_%H%M}.xlsx"
        try:
            await self.file_picker.save_file(
                dialog_title="Guardar datos actuales del almacén",
                file_name=file_name,
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=["xlsx"],
                src_bytes=self._build_export_workbook(),
            )
            self.import_feedback.value = f"Datos exportados: {file_name}"
            self._notify(self.import_feedback.value)
        except Exception as error:
            self.import_feedback.value = f"No se pudieron exportar los datos: {error}"
            self._notify(self.import_feedback.value, error=True)
        self._refresh_import_section()

    async def download_template(self, template_key: str | None = None) -> None:
        templates = self._template_definitions()
        if template_key:
            template_keys = [template_key]
            file_name = str(templates[template_key]["file_name"])
            title = str(templates[template_key]["title"])
        else:
            template_keys = list(templates.keys())
            file_name = "plantillas_importacion_masiva.xlsx"
            title = "todas las plantillas"

        try:
            await self.file_picker.save_file(
                dialog_title=f"Guardar plantilla de {title}",
                file_name=file_name,
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=["xlsx"],
                src_bytes=self._build_template_workbook(template_keys),
            )
            self.import_feedback.value = f"Plantilla descargada: {file_name}"
            self._notify(self.import_feedback.value)
        except Exception as error:
            self._notify(f"No se pudo descargar la plantilla: {error}", error=True)
        self._refresh_import_section()

    def _download_template_handler(self, template_key: str | None = None):
        async def handler(_: ft.ControlEvent | None = None) -> None:
            await self.download_template(template_key)

        return handler

    @staticmethod
    def _require_columns(dataframe: pd.DataFrame, required: list[str]) -> None:
        missing = [column for column in required if column not in dataframe.columns]
        if missing:
            raise ValueError(f"Faltan columnas requeridas: {', '.join(missing)}")

    @staticmethod
    def _excel_text(value: object) -> str:
        if value is None or pd.isna(value):
            return ""
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value).strip()

    def _prepare_import(self, template_key: str, dataframe: pd.DataFrame) -> tuple[str, list[str], list[tuple]]:
        now = datetime.datetime.now()
        if template_key == "clientes":
            columns = ["nombre", "tipo_id", "cedula", "celular", "direccion", "correo"]
            self._require_columns(dataframe, columns)
            rows = [
                tuple(self._excel_text(row[column]) for column in columns)
                for _, row in dataframe.iterrows()
                if str(row["nombre"]).strip()
            ]
            return "clientes", columns, rows

        if template_key == "proveedores":
            columns = ["nombre", "tipo_id", "identificacion", "celular", "direccion", "correo"]
            self._require_columns(dataframe, columns)
            rows = [
                tuple(self._excel_text(row[column]) for column in columns)
                for _, row in dataframe.iterrows()
                if str(row["nombre"]).strip()
            ]
            return "proveedores", columns, rows

        if template_key == "pedidos":
            required = ["numero_pedido", "proveedor", "producto", "cantidad"]
            self._require_columns(dataframe, required)
            columns = ["numero_pedido", "proveedor", "producto", "cantidad", "fecha", "hora", "precio", "costo", "fecha_vencimiento", "lote"]
            rows = []
            for _, row in dataframe.iterrows():
                if not str(row["numero_pedido"]).strip():
                    continue
                rows.append((
                    self._excel_text(row["numero_pedido"]),
                    str(row["proveedor"]).strip(),
                    str(row["producto"]).strip(),
                    int(float(row["cantidad"])),
                    normalize_expiry_date(row.get("fecha", "")) or now.strftime("%Y-%m-%d"),
                    self._excel_text(row.get("hora", "")) or now.strftime("%H:%M:%S"),
                    float(row["precio"]) if str(row.get("precio", "")).strip() else 0.0,
                    float(row["costo"]) if str(row.get("costo", "")).strip() else 0.0,
                    normalize_expiry_date(row.get("fecha_vencimiento", "")),
                    str(row.get("lote", "")).strip(),
                ))
            return "pedidos", columns, rows

        required = ["nombre", "proveedor", "precio", "costo", "stock", "codigo"]
        self._require_columns(dataframe, required)
        with transaction(self.context) as cursor:
            impuesto_rows = cursor.execute(
                "SELECT id, nombre FROM impuestos WHERE organization_id=?",
                (self.organization_id,),
            ).fetchall()
        impuestos = {
            self._normalize_column(str(row["nombre"])): row["id"]
            for row in impuesto_rows
        }
        impuesto_ids = {int(row["id"]) for row in impuesto_rows}
        columns = ["nombre", "proveedor", "precio", "costo", "stock", "categoria", "sucursal", "estado", "image_path", "codigo", "codigo_barras", "impuesto_id", "fecha_vencimiento", "lote"]
        rows = []
        for _, row in dataframe.iterrows():
            nombre = str(row["nombre"]).strip()
            if not nombre:
                continue
            impuesto_name = self._normalize_column(str(row.get("impuesto", "")).strip())
            impuesto_id = None
            raw_tax_id = self._excel_text(row.get("impuesto_id", ""))
            if raw_tax_id:
                parsed_tax_id = int(float(raw_tax_id))
                if parsed_tax_id > 0:
                    if parsed_tax_id not in impuesto_ids:
                        raise ValueError(
                            f"El impuesto_id {parsed_tax_id} no pertenece a este almacén."
                        )
                    impuesto_id = parsed_tax_id
            elif impuesto_name:
                impuesto_id = impuestos.get(impuesto_name)
            codigo = self._excel_text(row["codigo"])
            codigo_barras = (
                self._excel_text(row.get("codigo_barras", ""))
                or self._excel_text(row.get("codigo_de_barras", ""))
                or self._excel_text(row.get("barcode", ""))
                or codigo
            )
            rows.append((
                nombre,
                str(row["proveedor"]).strip(),
                float(row["precio"]),
                float(row["costo"]),
                int(float(row["stock"])),
                str(row.get("categoria", "")).strip(),
                str(row.get("sucursal", "")).strip(),
                str(row.get("estado", "")).strip() or "Activo",
                str(row.get("image_path", "")).strip(),
                codigo,
                codigo_barras,
                impuesto_id,
                normalize_expiry_date(row.get("fecha_vencimiento", "")),
                str(row.get("lote", "")).strip(),
            ))
        return "inventario", columns, rows

    async def _import_single_template(self, template_key: str) -> None:
        file_source = await self._pick_excel_file()
        if not file_source:
            return
        template = self._template_definitions()[template_key]
        try:
            dataframe = self._read_excel(file_source)
            table_name, columns, rows = self._prepare_import(template_key, dataframe)
            imported = self._import_dataframe(table_name, columns, rows)
            self.import_feedback.value = f"{template['title']} importado correctamente: {imported} registros."
            invalidate_reference_caches()
            if self.on_data_updated:
                self.on_data_updated()
            self._notify(self.import_feedback.value)
        except Exception as error:
            self.import_feedback.value = f"No se pudo importar {str(template['title']).lower()}: {error}"
            self._notify(self.import_feedback.value, error=True)
        self._refresh_import_section()

    async def import_clientes(self, _: ft.ControlEvent | None = None) -> None:
        await self._import_single_template("clientes")

    async def import_proveedores(self, _: ft.ControlEvent | None = None) -> None:
        await self._import_single_template("proveedores")

    async def import_pedidos(self, _: ft.ControlEvent | None = None) -> None:
        await self._import_single_template("pedidos")

    async def import_inventario(self, _: ft.ControlEvent | None = None) -> None:
        await self._import_single_template("inventario")

    async def import_all_templates(self, _: ft.ControlEvent | None = None) -> None:
        file_source = await self._pick_excel_file()
        if not file_source:
            return
        try:
            templates = self._template_definitions()
            excel_file = pd.ExcelFile(self._excel_source(file_source))
            available = {
                self._normalize_column(sheet_name): sheet_name
                for sheet_name in excel_file.sheet_names
            }
            prepared = []
            missing_sheets = []
            for template_key, template in templates.items():
                normalized_sheet = self._normalize_column(str(template["sheet_name"]))
                actual_sheet = available.get(normalized_sheet)
                if not actual_sheet:
                    missing_sheets.append(str(template["sheet_name"]))
                    continue
                dataframe = self._read_excel_sheet(file_source, actual_sheet)
                prepared.append((template_key, *self._prepare_import(template_key, dataframe)))
            if missing_sheets:
                raise ValueError(f"Faltan hojas: {', '.join(missing_sheets)}")

            totals: dict[str, int] = {}
            with transaction(self.context) as cursor:
                for template_key, table_name, columns, rows in prepared:
                    totals[template_key] = self._insert_import_rows(cursor, table_name, columns, rows)
            summary = ", ".join(
                f"{templates[key]['title']}: {totals[key]}"
                for key in templates
            )
            self.import_feedback.value = f"Libro completo importado correctamente. {summary}."
            self._notify(self.import_feedback.value)
            invalidate_reference_caches()
            if self.on_data_updated:
                self.on_data_updated()
        except Exception as error:
            self.import_feedback.value = f"No se pudo importar el libro completo: {error}"
            self._notify(self.import_feedback.value, error=True)
        self._refresh_import_section()

    def import_tab(self) -> ft.Control:
        stats = ft.ResponsiveRow(
            [
                ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=shell_card(ft.Column([ft.Text("Inventario", size=18, weight=ft.FontWeight.BOLD), ft.Text(str(self._table_count("inventario")), size=28)]))),
                ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=shell_card(ft.Column([ft.Text("Clientes", size=18, weight=ft.FontWeight.BOLD), ft.Text(str(self._table_count("clientes")), size=28)]))),
                ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=shell_card(ft.Column([ft.Text("Proveedor", size=18, weight=ft.FontWeight.BOLD), ft.Text(str(self._table_count("proveedores")), size=28)]))),
                ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=shell_card(ft.Column([ft.Text("Pedidos", size=18, weight=ft.FontWeight.BOLD), ft.Text(str(self._table_count("pedidos")), size=28)]))),
            ]
        )
        return ft.Column(
            [
                page_title("Importacion Masiva", "Carga archivos Excel por tabla para insertar registros masivos en el sistema."),
                ft.Row(
                    [
                        ft.ElevatedButton(
                            "Actualizar datos",
                            icon=ft.Icons.REFRESH_ROUNDED,
                            on_click=self.refresh_import_data,
                        ),
                        ft.ElevatedButton(
                            "Importar todas las plantillas",
                            icon=ft.Icons.UPLOAD_FILE_OUTLINED,
                            on_click=self.import_all_templates,
                        ),
                        ft.ElevatedButton(
                            "Exportar datos actuales",
                            icon=ft.Icons.FILE_DOWNLOAD_OUTLINED,
                            on_click=self.export_all_data,
                        ),
                    ],
                    wrap=True,
                ),
                stats,
                shell_card(
                    ft.Column(
                        [
                            ft.Text("Botones de importacion", size=20, weight=ft.FontWeight.BOLD),
                            ft.Text("Importa una tabla individual o carga el libro completo descargado desde Plantillas Excel. Todos los registros quedan vinculados al almacén de la sesión.", color=PALETTE["muted"]),
                            ft.Row(
                                [
                                    ft.ElevatedButton("Importar Inventario", icon=ft.Icons.INVENTORY_2_OUTLINED, on_click=self.import_inventario),
                                    ft.ElevatedButton("Importar Clientes", icon=ft.Icons.GROUPS_OUTLINED, on_click=self.import_clientes),
                                ],
                                wrap=True,
                            ),
                            ft.Row(
                                [
                                    ft.ElevatedButton("Importar Proveedor", icon=ft.Icons.LOCAL_SHIPPING_OUTLINED, on_click=self.import_proveedores),
                                    ft.ElevatedButton("Importar Pedidos", icon=ft.Icons.SHOPPING_BAG_OUTLINED, on_click=self.import_pedidos),
                                    ft.ElevatedButton("Descargar Plantillas", icon=ft.Icons.DOWNLOAD_OUTLINED, on_click=self._download_template_handler()),
                                ],
                                wrap=True,
                            ),
                            self.import_feedback,
                        ],
                        spacing=14,
                    )
                ),
                shell_card(
                    ft.Column(
                        [
                            ft.Text("Columnas esperadas", size=20, weight=ft.FontWeight.BOLD),
                            ft.Text("Inventario: nombre, proveedor, precio, costo, stock, codigo, fecha_vencimiento, lote, categoria, sucursal, estado, image_path, codigo_barras opcional, impuesto o impuesto_id"),
                            ft.Text("Clientes: nombre, tipo_id, cedula, celular, direccion, correo"),
                            ft.Text("Proveedor: nombre, tipo_id, identificacion, celular, direccion, correo"),
                            ft.Text("Pedidos: numero_pedido, proveedor, producto, cantidad, fecha, hora, precio, costo, fecha_vencimiento, lote"),
                        ],
                        spacing=10,
                    )
                ),
            ],
            spacing=18,
            scroll=ft.ScrollMode.AUTO,
        )

    def templates_tab(self) -> ft.Control:
        templates = self._template_definitions()
        buttons = [
            ft.ElevatedButton(
                "Todas las plantillas",
                icon=ft.Icons.DOWNLOAD_OUTLINED,
                on_click=self._download_template_handler(),
            )
        ]
        for template_key, template in templates.items():
            buttons.append(
                ft.ElevatedButton(
                    f"Plantilla {template['title']}",
                    icon=ft.Icons.TABLE_VIEW_OUTLINED,
                    on_click=self._download_template_handler(template_key),
                )
            )

        return ft.Column(
            [
                page_title("Plantillas Excel", "Descarga archivos listos con las cabeceras para importacion masiva."),
                shell_card(
                    ft.Column(
                        [
                            ft.Text("Descargar planillas", size=20, weight=ft.FontWeight.BOLD),
                            ft.Text("Puedes bajar un libro con todas las hojas o una plantilla individual por modulo.", color=PALETTE["muted"]),
                            ft.Row(buttons, wrap=True),
                            self.import_feedback,
                        ],
                        spacing=14,
                    )
                ),
                shell_card(
                    ft.Column(
                        [
                            ft.Text("Cabeceras incluidas", size=20, weight=ft.FontWeight.BOLD),
                            *[
                                ft.Text(f"{template['title']}: {', '.join(template['headers'])}")
                                for template in templates.values()
                            ],
                        ],
                        spacing=10,
                    )
                ),
            ],
            spacing=18,
            scroll=ft.ScrollMode.AUTO,
        )

    def company_tab(self) -> ft.Control:
        preview = image_base64(self.image_path.value or "", DEFAULT_COMPANY_LOGO)
        return ft.ResponsiveRow(
            [
                ft.Container(
                    col={"xs": 12, "lg": 7},
                    content=shell_card(
                        ft.Column(
                            [
                                page_title("Empresa", "Actualiza los datos institucionales usados en login y dashboard."),
                                self.nombre,
                                ft.ResponsiveRow(
                                    [
                                        ft.Container(col={"xs": 12, "md": 5}, content=self.tipo_id),
                                        ft.Container(col={"xs": 12, "md": 7}, content=self.numero_id),
                                    ]
                                ),
                                self.direccion,
                                ft.ResponsiveRow(
                                    [
                                        ft.Container(col={"xs": 12, "md": 6}, content=self.telefono),
                                        ft.Container(col={"xs": 12, "md": 6}, content=self.email),
                                    ]
                                ),
                                self.website,
                                ft.ResponsiveRow(
                                    [
                                        ft.Container(col={"xs": 12, "md": 8}, content=self.image_path),
                                        ft.Container(
                                            col={"xs": 12, "md": 4},
                                            content=ft.ElevatedButton(
                                                "Examinar logo",
                                                icon=ft.Icons.UPLOAD_FILE_OUTLINED,
                                                on_click=self.pick_company_logo,
                                            ),
                                        ),
                                    ]
                                ),
                                self.logo_feedback,
                                ft.ElevatedButton(
                                    "Guardar empresa",
                                    icon=ft.Icons.SAVE_OUTLINED,
                                    on_click=self.save_company,
                                    style=ft.ButtonStyle(
                                        shape=ft.RoundedRectangleBorder(radius=16),
                                        bgcolor=PALETTE["primary"],
                                        color=ft.Colors.WHITE,
                                    ),
                                ),
                            ],
                            spacing=14,
                        ),
                        expand=True,
                    ),
                ),
                ft.Container(
                    col={"xs": 12, "lg": 5},
                    content=shell_card(
                        ft.Column(
                            [
                                ft.Text("Vista previa", size=22, weight=ft.FontWeight.BOLD),
                                ft.Container(
                                    height=300,
                                    alignment=ft.Alignment(0, 0),
                                    content=self.logo_preview
                                    if preview
                                    else ft.Icon(ft.Icons.STOREFRONT, size=80),
                                ),
                                ft.Text(
                                    "La imagen se centra, conserva su proporción y se guarda en Supabase para todos los dispositivos.",
                                    color=PALETTE["muted"],
                                ),
                            ],
                            spacing=12,
                        ),
                        expand=True,
                    ),
                ),
            ]
        )

    def change_section(self, section: str) -> None:
        self.current_section = section
        self.navigation_container.content = self.navigation_bar()
        self.section_content.content = self.section_builders[section]()
        self.page.update()

    def navigation_bar(self) -> ft.Control:
        buttons = [
            ("empresa", "Empresa"),
            ("categorias", "Categorias"),
            ("sucursales", "Sucursales"),
            ("impuestos", "Impuestos"),
            ("moneda", "Moneda"),
            ("importacion", "Importacion Excel"),
            ("plantillas", "Plantillas Excel"),
        ]
        controls: list[ft.Control] = []
        for section, label in buttons:
            active = section == self.current_section
            controls.append(
                ft.TextButton(
                    label,
                    on_click=lambda event, section=section: self.change_section(section),
                    style=ft.ButtonStyle(
                        shape=ft.RoundedRectangleBorder(radius=16),
                        bgcolor=PALETTE["primary"] if active else PALETTE["surface"],
                        color=ft.Colors.WHITE if active else PALETTE["text"],
                        side=ft.BorderSide(1, PALETTE["border"]),
                        padding=16,
                    ),
                )
            )
        return ft.Row(controls, wrap=True)

    def build(self) -> ft.Control:
        self.navigation_container.content = self.navigation_bar()
        self.section_content.content = self.section_builders[self.current_section]()
        return ft.Column(
            [
                page_title("Configuracion", "Catalogos y datos maestros del sistema."),
                self.navigation_container,
                self.section_content,
            ],
            spacing=16,
            expand=True,
            scroll=ft.ScrollMode.AUTO,
        )
