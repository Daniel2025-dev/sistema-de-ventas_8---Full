import datetime
import os
import subprocess
import sys
import uuid
from pathlib import Path

import flet as ft
from database import next_document_number, reserve_document_number, transaction
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from supabase_service import supabase_enabled, upload_private_file
from tenant_context import TenantContext

from flet_utils import (
    DB_NAME,
    DOCUMENT_TYPES,
    PALETTE,
    close_dialog,
    execute,
    expiry_badge,
    fetch_all,
    fetch_one,
    format_currency,
    fetch_scalar,
    get_company_info,
    get_currency_symbol,
    page_title,
    responsive_dialog_height,
    responsive_dialog_width,
    shell_card,
    show_dialog,
    table_view,
)


class Ventas:
    db_name = DB_NAME

    def __init__(self, page: ft.Page, user: str | None = None, context: TenantContext | None = None) -> None:
        self.page = page
        self.user = user or "Sistema"
        self.context = context
        self.organization_id = context.require_organization() if context else None
        self.sale_request_id = str(uuid.uuid4())
        self.currency = get_currency_symbol(self.organization_id)
        self.cart: list[dict] = []
        self.product_lookup_by_name: dict[str, dict] = {}
        self.product_lookup_by_code: dict[str, list[dict]] = {}
        self.product_lookup_by_id: dict[int, dict] = {}
        self.selected_cart_index: int | None = None
        self._cart_rows: dict[int, ft.DataRow] = {}
        self._scan_busy = False
        self.selected_invoice: int | None = None
        self.caja_abierta = False
        self.monto_total_ventas = 0.0
        self.numero_factura = self.obtener_numero_factura_actual()

        self.scan_input = ft.TextField(
            label="Escanear codigo de barras",
            hint_text="Pase el lector y envie Enter",
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
            prefix_icon=ft.Icons.QR_CODE_SCANNER_ROUNDED,
            autofocus=True,
            on_submit=self.escanear_codigo,
        )
        self.scan_status = ft.Text(
            "Escanee un producto para agregarlo rapido al carrito.",
            color=PALETTE["muted"],
        )

        self.entry_cliente = ft.Dropdown(
            label="Cliente",
            expand=True,
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
        )
        self.entry_nombre = ft.Dropdown(
            label="Producto",
            expand=True,
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
            on_select=lambda _: self.actualizar_stock(),
        )
        self.entry_cantidad = ft.TextField(
            label="Cantidad",
            value="1",
            hint_text="Escriba la cantidad y presione Enter",
            border_radius=16,
            filled=True,
            bgcolor=PALETTE["surface_alt"],
            keyboard_type=ft.KeyboardType.NUMBER,
            on_submit=self.aplicar_cantidad,
            on_focus=self._select_quantity_text,
        )
        self.label_stock = ft.Text("Stock: -", color=PALETTE["muted"])
        self.label_numero_factura = ft.Text(str(self.numero_factura), size=18, weight=ft.FontWeight.BOLD)
        self.label_precio_total = ft.Text(
            f"Precio a pagar: {format_currency(0, self.organization_id)}",
            size=22,
            weight=ft.FontWeight.BOLD,
        )
        self.estado_caja = ft.Text("", weight=ft.FontWeight.BOLD)
        self.invoice_filter = ft.TextField(label="Factura", border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.client_filter = ft.TextField(label="Cliente", border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])

        self.cart_table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("Factura")),
                ft.DataColumn(ft.Text("Cliente")),
                ft.DataColumn(ft.Text("Producto")),
                ft.DataColumn(ft.Text("Lote")),
                ft.DataColumn(ft.Text("Vencimiento")),
                ft.DataColumn(ft.Text("Precio")),
                ft.DataColumn(ft.Text("Cantidad")),
                ft.DataColumn(ft.Text("Impuesto")),
                ft.DataColumn(ft.Text("Total")),
            ],
            rows=[],
            border=ft.Border.all(1, PALETTE["border"]),
            border_radius=12,
            heading_row_color=PALETTE["surface_alt"],
            column_spacing=20,
        )
        self.sales_table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("Factura")),
                ft.DataColumn(ft.Text("Cliente")),
                ft.DataColumn(ft.Text("Total")),
                ft.DataColumn(ft.Text("Fecha")),
                ft.DataColumn(ft.Text("Hora")),
                ft.DataColumn(ft.Text("Cajero")),
            ],
            rows=[],
            border=ft.Border.all(1, PALETTE["border"]),
            border_radius=12,
            heading_row_color=PALETTE["surface_alt"],
        )
        self.load_clients()
        self.load_products()
        self.cargar_estado_caja()

    def _notify(self, message: str, error: bool = False) -> None:
        self.page.snack_bar = ft.SnackBar(
            content=ft.Text(message),
            bgcolor=PALETTE["danger"] if error else PALETTE["primary"],
            open=True,
        )
        self.page.update()

    def obtener_numero_factura_actual(self) -> int:
        return next_document_number("factura", self.organization_id)

    @staticmethod
    def _normalize_code(value: object) -> str:
        text = "".join(char for char in str(value or "").strip() if char.isprintable())
        if not text:
            return ""
        if text.endswith(".0"):
            integer_part = text[:-2]
            if integer_part.isdigit():
                return integer_part
        return text

    @classmethod
    def _code_candidates(cls, value: object) -> list[str]:
        code = cls._normalize_code(value)
        if not code:
            return []
        candidates = [code]
        digits = "".join(char for char in code if char.isdigit())
        if digits and digits not in candidates:
            candidates.append(digits)
        if len(digits) > 8:
            for length in range(min(13, len(digits)) - 1, 7, -1):
                suffix = digits[-length:]
                if suffix and suffix not in candidates:
                    candidates.append(suffix)
        return candidates

    async def _focus_scan_input(self) -> None:
        await self.scan_input.focus()

    async def _focus_quantity_input(self) -> None:
        await self.entry_cantidad.focus()

    def _schedule_scan_focus(self) -> None:
        if hasattr(self.page, "run_task"):
            self.page.run_task(self._focus_scan_input)

    def _schedule_quantity_focus(self) -> None:
        if hasattr(self.page, "run_task"):
            self.page.run_task(self._focus_quantity_input)

    def _select_quantity_text(self, _: ft.ControlEvent | None = None) -> None:
        """Replace the current quantity immediately when the cashier types."""
        value = str(self.entry_cantidad.value or "")
        self.entry_cantidad.selection = ft.TextSelection(0, len(value))
        self.page.update(self.entry_cantidad)

    def load_clients(self) -> None:
        rows = fetch_all("SELECT nombre FROM clientes WHERE organization_id=? ORDER BY nombre", (self.organization_id,))
        if not rows:
            execute(
                """
                INSERT INTO clientes (organization_id, nombre, tipo_id, cedula, celular, direccion, correo)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.organization_id, "Cliente Mostrador",
                    "CC",
                    "0",
                    "0",
                    "Venta rápida",
                    "sin_correo@local",
                ),
            )
            rows = [{"nombre": "Cliente Mostrador"}]
        self.entry_cliente.options = [ft.dropdown.Option(row["nombre"]) for row in rows]
        if not self.entry_cliente.value and rows:
            preferred = next(
                (
                    row["nombre"]
                    for row in rows
                    if "mostrador" in str(row["nombre"]).lower()
                ),
                rows[0]["nombre"],
            )
            self.entry_cliente.value = preferred

    def _quick_client(self) -> str:
        if self.entry_cliente.value:
            return self.entry_cliente.value

        row = fetch_one(
            """
            SELECT nombre FROM clientes WHERE organization_id=?
            ORDER BY
                CASE
                    WHEN LOWER(nombre) LIKE '%mostrador%' THEN 0
                    WHEN LOWER(nombre) LIKE '%prueba%' THEN 1
                    ELSE 2
                END,
                nombre
            LIMIT 1
            """
        , (self.organization_id,))
        if not row:
            execute(
                """
                INSERT INTO clientes (organization_id, nombre, tipo_id, cedula, celular, direccion, correo)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (self.organization_id, "Cliente Mostrador", "CC", 0, 0, "Venta rapida", "sin_correo@local"),
            )
            row = {"nombre": "Cliente Mostrador"}
            self.load_clients()

        self.entry_cliente.value = row["nombre"]
        return row["nombre"]

    def load_products(self) -> None:
        rows = fetch_all(
            """
            SELECT inventario.id, inventario.nombre, inventario.codigo, inventario.codigo_barras,
                   inventario.precio, inventario.costo, inventario.stock,
                   inventario.impuesto_id, inventario.estado,
                   inventario.fecha_vencimiento, inventario.lote,
                   COALESCE(impuestos.tasa, 0) AS tasa_impuesto
            FROM inventario
            LEFT JOIN impuestos ON impuestos.id = inventario.impuesto_id AND impuestos.organization_id=inventario.organization_id
            WHERE inventario.organization_id=?
            ORDER BY inventario.nombre,
                     CASE WHEN COALESCE(inventario.fecha_vencimiento, '')='' THEN 1 ELSE 0 END,
                     inventario.fecha_vencimiento,
                     inventario.id
            """, (self.organization_id,)
        )
        self.product_lookup_by_name = {}
        self.product_lookup_by_code = {}
        self.product_lookup_by_id = {}
        options: list[ft.dropdown.Option] = []
        for row in rows:
            if str(row.get("estado") or "Activo").strip().lower() == "inactivo":
                continue
            product = {
                **row,
                "codigo": self._normalize_code(row.get("codigo")),
                "codigo_barras": self._normalize_code(row.get("codigo_barras")),
                "stock": int(float(row.get("stock") or 0)),
                "precio": float(row.get("precio") or 0),
                "costo": float(row.get("costo") or 0),
                "fecha_vencimiento": row.get("fecha_vencimiento") or "",
                "lote": row.get("lote") or "",
                "tasa_impuesto": float(row.get("tasa_impuesto") or 0),
            }
            self.product_lookup_by_name.setdefault(product["nombre"], product)
            self.product_lookup_by_id[int(product["id"])] = product
            if not any(option.key == product["nombre"] for option in options):
                options.append(ft.dropdown.Option(product["nombre"]))
            for code in [product["codigo_barras"], product["codigo"]]:
                if code:
                    self.product_lookup_by_code.setdefault(code, []).append(product)
        self.entry_nombre.options = options

    def _find_product_by_code(self, code: object) -> dict | None:
        for candidate in self._code_candidates(code):
            products = self.product_lookup_by_code.get(candidate, [])
            for product in products:
                if self._available_stock(product) > 0:
                    return product
        return None

    def _cart_reserved_quantity(self, product_id: int, ignore_index: int | None = None) -> int:
        reserved = 0
        for index, item in enumerate(self.cart):
            if ignore_index is not None and index == ignore_index:
                continue
            if not item.get("manual") and int(item.get("product_id") or 0) == int(product_id):
                reserved += int(item.get("cantidad") or 0)
        return reserved

    def _available_stock(self, product: dict, ignore_index: int | None = None) -> int:
        return max(0, int(product["stock"]) - self._cart_reserved_quantity(int(product["id"]), ignore_index))

    def _tax_rate_for_product(self, product: dict) -> float:
        return float(product.get("tasa_impuesto") or 0)

    def _find_cart_item_index(self, cliente: str, product_id: int) -> int | None:
        for index, item in enumerate(self.cart):
            if (
                not item.get("manual")
                and item.get("factura") == self.numero_factura
                and item.get("cliente") == cliente
                and int(item.get("product_id") or 0) == int(product_id)
            ):
                return index
        return None

    def _set_cart_item_quantity(self, index: int, cantidad: int) -> bool:
        if cantidad <= 0:
            self._notify("La cantidad debe ser mayor a cero.", error=True)
            return False

        item = self.cart[index]
        if not item.get("manual"):
            product = getattr(self, "product_lookup_by_id", {}).get(int(item.get("product_id") or 0))
            if not product:
                product = self.product_lookup_by_name.get(item["producto"])
            if not product:
                self._notify("El producto ya no existe en inventario.", error=True)
                return False
            available_stock = self._available_stock(product, ignore_index=index)
            if cantidad > available_stock:
                self._notify(
                    f"Stock insuficiente. Disponible para venta: {available_stock} unidades.",
                    error=True,
                )
                return False

        current_qty = int(item["cantidad"] or 1)
        unit_price = float(item["precio"])
        unit_cost = float(item["costo"]) / max(1, current_qty)
        rate = (float(item["impuesto"]) / (unit_price * current_qty)) if unit_price * current_qty else 0
        subtotal = unit_price * cantidad
        item["cantidad"] = cantidad
        item["impuesto"] = subtotal * rate
        item["total"] = subtotal + item["impuesto"]
        item["costo"] = unit_cost * cantidad
        return True

    def _set_product_selection(self, product: dict | None) -> None:
        self.entry_nombre.value = product["nombre"] if product else None
        self.actualizar_stock(update_page=False)

    def _entry_quantity(self) -> int | None:
        try:
            cantidad = int(float(self.entry_cantidad.value or "0"))
        except ValueError:
            self._notify("Ingrese una cantidad valida.", error=True)
            return None
        if cantidad <= 0:
            self._notify("La cantidad debe ser mayor a cero.", error=True)
            return None
        return cantidad

    def _sync_selected_product_to_cart(self) -> int | None:
        if not self.entry_nombre.value:
            return None

        cliente = self._quick_client()
        cantidad = self._entry_quantity()
        if cantidad is None:
            return None

        product = self.product_lookup_by_name.get(self.entry_nombre.value or "")
        if not product:
            self._notify("Producto no encontrado.", error=True)
            return None

        cart_index = self._find_cart_item_index(cliente, int(product["id"]))
        if cart_index is None:
            if not self._upsert_catalog_item(cliente, product, cantidad):
                return None
            return len(self.cart) - 1

        if not self._set_cart_item_quantity(cart_index, cantidad):
            return None
        return cart_index

    def _upsert_catalog_item(self, cliente: str, product: dict, cantidad: int) -> bool:
        product_name = product["nombre"]
        cart_index = self._find_cart_item_index(cliente, int(product["id"]))
        available_stock = self._available_stock(product, ignore_index=cart_index)
        current_qty = self.cart[cart_index]["cantidad"] if cart_index is not None else 0
        nueva_cantidad = current_qty + cantidad
        if nueva_cantidad > available_stock:
            self._notify(
                f"Stock insuficiente. Disponible para venta: {available_stock} unidades.",
                error=True,
            )
            return False

        tasa = self._tax_rate_for_product(product)
        item = self.cart[cart_index] if cart_index is not None else None
        subtotal = float(product["precio"]) * nueva_cantidad
        impuesto_total = subtotal * (tasa / 100)
        total = subtotal + impuesto_total
        if item is None:
            self.cart.append(
                {
                    "factura": self.numero_factura,
                    "product_id": product["id"],
                    "cliente": cliente,
                    "producto": product_name,
                    "fecha_vencimiento": product.get("fecha_vencimiento") or "",
                    "lote": product.get("lote") or "",
                    "precio": float(product["precio"]),
                    "cantidad": nueva_cantidad,
                    "impuesto": impuesto_total,
                    "total": total,
                    "costo": float(product["costo"]) * nueva_cantidad,
                    "manual": False,
                }
            )
        else:
            item["cantidad"] = nueva_cantidad
            item["impuesto"] = impuesto_total
            item["total"] = total
            item["costo"] = float(product["costo"]) * nueva_cantidad
        return True

    def actualizar_stock(self, update_page: bool = True) -> None:
        if not self.entry_nombre.value:
            self.label_stock.value = "Stock: -"
            if update_page:
                self.page.update()
            return
        product = self.product_lookup_by_name.get(self.entry_nombre.value or "")
        stock = self._available_stock(product) if product else 0
        self.label_stock.value = f"Stock disponible: {stock}"
        if update_page:
            self.page.update()

    def agregar_articulo(self, _: ft.ControlEvent | None = None) -> None:
        cliente = self.entry_cliente.value or ""

        if not cliente:
            self._notify("Seleccione un cliente.", error=True)
            return
        if not self.entry_nombre.value:
            self._notify("Seleccione un producto.", error=True)
            return

        cantidad = self._entry_quantity()
        if cantidad is None:
            return

        product = self.product_lookup_by_name.get(self.entry_nombre.value or "")
        if not product:
            self._notify("Producto no encontrado.", error=True)
            return
        if not self._upsert_catalog_item(cliente, product, cantidad):
            return
        self.entry_cantidad.value = ""
        self._set_product_selection(None)
        self.scan_status.value = f"Producto agregado: {product['nombre']}"
        self.refresh_cart()
        self._schedule_scan_focus()

    def escanear_codigo(self, _: ft.ControlEvent | None = None) -> None:
        if self._scan_busy:
            return
        if not self.caja_abierta:
            self.scan_input.value = ""
            self.scan_status.value = "Caja cerrada. Pulse Abrir caja para comenzar a vender."
            self.page.update(self.scan_input, self.scan_status)
            self._notify("La caja está cerrada. Pulse Abrir caja antes de escanear productos.", error=True)
            return
        self._scan_busy = True
        barcode = self._normalize_code(self.scan_input.value)

        if not barcode:
            self._scan_busy = False
            self._notify("Escanee o escriba un codigo valido.", error=True)
            self._schedule_scan_focus()
            return

        product = self._find_product_by_code(barcode)
        if not product:
            self.scan_status.value = f"Codigo no encontrado: {barcode}"
            self.scan_input.value = ""
            self.page.update(self.scan_input, self.scan_status)
            self._scan_busy = False
            self._notify("No existe un producto con ese codigo de barras.", error=True)
            self._schedule_scan_focus()
            return

        cliente = self._quick_client()
        if not self._upsert_catalog_item(cliente, product, 1):
            self.scan_input.value = ""
            self.page.update(self.scan_input)
            self._scan_busy = False
            self._schedule_scan_focus()
            return
        cart_index = self._find_cart_item_index(cliente, int(product["id"]))
        self.selected_cart_index = cart_index
        self.scan_status.value = (
            f"Agregado: {product['nombre']} · cantidad {self.cart[cart_index]['cantidad']}. Escanee el siguiente."
        )
        self.scan_input.value = ""
        self.entry_cantidad.value = str(self.cart[cart_index]["cantidad"])
        self.refresh_cart()
        self._scan_busy = False
        self._schedule_scan_focus()

    def aplicar_cantidad(self, _: ft.ControlEvent | None = None) -> None:
        """Set the exact quantity of the selected scanned/cart line."""
        if self.selected_cart_index is None or not (0 <= self.selected_cart_index < len(self.cart)):
            if self.entry_nombre.value:
                self.agregar_articulo()
                return
            self._notify("Escanee o seleccione un producto del carrito antes de cambiar la cantidad.", error=True)
            self._schedule_scan_focus()
            return
        cantidad = self._entry_quantity()
        if cantidad is None:
            self._schedule_quantity_focus()
            return
        if not self._set_cart_item_quantity(self.selected_cart_index, cantidad):
            self._schedule_quantity_focus()
            return
        item = self.cart[self.selected_cart_index]
        self.scan_status.value = f"Cantidad actualizada: {item['producto']} · {cantidad} unidades."
        self.refresh_cart()
        self._schedule_scan_focus()

    def productos_no_registrados(self, _: ft.ControlEvent | None = None) -> None:
        if not self.entry_cliente.value:
            self._notify("Seleccione primero un cliente.", error=True)
            return
        producto = ft.TextField(label="Producto", border_radius=14)
        cantidad = ft.TextField(label="Cantidad", value="1", border_radius=14)
        precio = ft.TextField(label="Precio", border_radius=14)
        costo = ft.TextField(label="Costo", border_radius=14)
        impuestos = fetch_all("SELECT nombre, tasa FROM impuestos WHERE organization_id=? ORDER BY nombre", (self.organization_id,))
        impuesto = ft.Dropdown(
            label="Impuesto",
            border_radius=14,
            options=[ft.dropdown.Option(row["nombre"]) for row in impuestos],
        )

        def guardar(event: ft.ControlEvent) -> None:
            try:
                qty = int(float(cantidad.value or "0"))
                price = float(precio.value or "0")
                cost = float(costo.value or "0")
            except ValueError:
                close_dialog(self.page, dialog)
                self._notify("Cantidad, precio y costo deben ser numericos.", error=True)
                return

            rate = 0.0
            for row in impuestos:
                if row["nombre"] == impuesto.value:
                    rate = float(row["tasa"])
                    break
            subtotal = price * qty
            tax = subtotal * (rate / 100)
            total = subtotal + tax
            self.cart.append(
                {
                    "factura": self.numero_factura,
                    "cliente": self.entry_cliente.value,
                    "producto": producto.value or "Manual",
                    "fecha_vencimiento": "",
                    "lote": "",
                    "precio": price,
                    "cantidad": qty,
                    "impuesto": tax,
                    "total": total,
                    "costo": cost * qty,
                    "manual": True,
                }
            )
            close_dialog(self.page, dialog)
            self.refresh_cart()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Producto no registrado"),
            content=ft.Container(
                width=responsive_dialog_width(self.page, 420),
                content=ft.Column([producto, impuesto, cantidad, precio, costo], tight=True),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda event: close_dialog(self.page, dialog)),
                ft.ElevatedButton("Agregar", on_click=guardar),
            ],
        )
        show_dialog(self.page, dialog)

    def abrir_cliente(self, _: ft.ControlEvent | None = None) -> None:
        nombre = ft.TextField(label="Nombre", border_radius=14)
        tipo_id = ft.Dropdown(
            label="Tipo de ID",
            border_radius=14,
            options=[ft.dropdown.Option(option) for option in DOCUMENT_TYPES],
        )
        cedula = ft.TextField(label="Numero ID", border_radius=14)
        celular = ft.TextField(label="Celular", border_radius=14)
        direccion = ft.TextField(label="Direccion", border_radius=14)
        correo = ft.TextField(label="Correo", border_radius=14)

        def guardar(event: ft.ControlEvent) -> None:
            values = [nombre.value, tipo_id.value, cedula.value, celular.value, direccion.value, correo.value]
            if not all(values):
                close_dialog(self.page, dialog)
                self._notify("Complete todos los datos del cliente.", error=True)
                return
            execute(
                "INSERT INTO clientes (nombre, tipo_id, cedula, celular, direccion, correo) VALUES (?, ?, ?, ?, ?, ?)",
                tuple(values),
            )
            self.load_clients()
            self.entry_cliente.value = nombre.value
            close_dialog(self.page, dialog)
            self._notify("Cliente creado correctamente.")
            self.page.update()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Crear cliente"),
            content=ft.Container(
                width=responsive_dialog_width(self.page, 420),
                content=ft.Column([nombre, tipo_id, cedula, celular, direccion, correo], tight=True),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda event: close_dialog(self.page, dialog)),
                ft.ElevatedButton("Guardar", on_click=guardar),
            ],
        )
        show_dialog(self.page, dialog)

    def seleccionar_cart(self, index: int) -> None:
        self.selected_cart_index = index
        self.entry_cantidad.value = str(self.cart[index]["cantidad"])
        self.refresh_cart()

    def eliminar_articulo(self, _: ft.ControlEvent | None = None) -> None:
        if self.selected_cart_index is None:
            self._notify("Seleccione un item del carrito para eliminar.", error=True)
            return
        self.cart.pop(self.selected_cart_index)
        self.selected_cart_index = None
        self.entry_cantidad.value = "1"
        self.refresh_cart()
        self._schedule_scan_focus()

    def limpiar_lista(self, _: ft.ControlEvent | None = None) -> None:
        self.cart.clear()
        self.selected_cart_index = None
        self.scan_status.value = "Carrito limpio. Puede volver a escanear productos."
        self.entry_cantidad.value = "1"
        self.refresh_cart()
        self._schedule_scan_focus()

    def calcular_precio_total(self) -> float:
        return sum(item["total"] for item in self.cart)

    def _money(self, amount: float) -> str:
        return format_currency(amount, getattr(self, "organization_id", None))

    def _cart_values(self, item: dict) -> list[str]:
        organization_id = getattr(self, "organization_id", None)
        return [
            str(item["factura"]),
            item["cliente"],
            item["producto"],
            str(item.get("lote") or ""),
            str(item.get("fecha_vencimiento") or ""),
            format_currency(item["precio"], organization_id, include_symbol=False),
            str(item["cantidad"]),
            format_currency(item["impuesto"], organization_id, include_symbol=False),
            format_currency(item["total"], organization_id, include_symbol=False),
        ]

    def _build_cart_row(self, index: int, item: dict) -> ft.DataRow:
        row = ft.DataRow(
            cells=[ft.DataCell(ft.Text(value)) for value in self._cart_values(item)],
            selected=index == self.selected_cart_index,
            on_select_change=lambda event, index=index: self.seleccionar_cart(index),
        )
        self._cart_rows[id(item)] = row
        return row

    def refresh_cart(self, changed_index: int | None = None) -> None:
        incremental = changed_index is not None and 0 <= changed_index < len(self.cart)
        if incremental:
            item = self.cart[changed_index]
            row = self._cart_rows.get(id(item))
            if row is None:
                row = self._build_cart_row(changed_index, item)
                self.cart_table.rows.append(row)
            else:
                for cell, value in zip(row.cells, self._cart_values(item)):
                    cell.content.value = value
        else:
            self._cart_rows.clear()
            self.cart_table.rows = [
                self._build_cart_row(index, item)
                for index, item in enumerate(self.cart)
            ]
        self.label_precio_total.value = f"Precio a pagar: {self._money(self.calcular_precio_total())}"
        self.actualizar_stock(update_page=False)
        self.page.update(
            self.cart_table,
            self.label_precio_total,
            self.label_stock,
            self.scan_status,
            self.scan_input,
            self.entry_cantidad,
        )

    def abrir_caja(self, _: ft.ControlEvent | None = None) -> None:
        abierta = fetch_scalar("SELECT COUNT(*) FROM caja WHERE estado='abierta' AND organization_id=?", (self.organization_id,), default=0)
        if abierta:
            self._notify("Ya existe una caja abierta.", error=True)
            return
        monto = ft.TextField(label="Monto inicial", border_radius=14)

        def confirmar(event: ft.ControlEvent) -> None:
            try:
                monto_inicial = float(monto.value or "0")
            except ValueError:
                close_dialog(self.page, dialog)
                self._notify("Monto inicial invalido.", error=True)
                return
            execute(
                "INSERT INTO caja (organization_id, fecha_apertura, monto_inicial, total_en_caja, estado) VALUES (?, ?, ?, ?, ?)",
                (self.organization_id, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), monto_inicial, monto_inicial, "abierta"),
            )
            close_dialog(self.page, dialog)
            self.cargar_estado_caja()
            self._notify(f"Caja abierta con {self._money(monto_inicial)}.")

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Abrir caja"),
            content=monto,
            actions=[
                ft.TextButton("Cancelar", on_click=lambda event: close_dialog(self.page, dialog)),
                ft.ElevatedButton("Abrir", on_click=confirmar),
            ],
        )
        show_dialog(self.page, dialog)

    def cerrar_caja(self, _: ft.ControlEvent | None = None) -> None:
        caja = fetch_one(
            "SELECT id, monto_inicial, total_en_caja, total_ventas_acumuladas FROM caja WHERE estado='abierta' AND organization_id=? ORDER BY id DESC LIMIT 1", (self.organization_id,)
        )
        if not caja:
            self._notify("La caja no esta abierta.", error=True)
            return
        execute(
            "UPDATE caja SET estado='cerrada', fecha_cierre=? WHERE id=? AND organization_id=?",
            (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), caja["id"], self.organization_id),
        )
        self.caja_abierta = False
        resumen = (
            f"Monto inicial: {self._money(float(caja['monto_inicial']))}\n"
            f"Ventas acumuladas: {self._money(float(caja['total_ventas_acumuladas'] or 0))}\n"
            f"Total en caja: {self._money(float(caja['total_en_caja'] or 0))}"
        )
        dialog = ft.AlertDialog(title=ft.Text("Caja cerrada"), content=ft.Text(resumen))
        show_dialog(self.page, dialog)
        self.cargar_estado_caja()

    def cargar_estado_caja(self) -> None:
        caja = fetch_one(
            "SELECT estado, total_ventas_acumuladas FROM caja WHERE estado='abierta' AND organization_id=? ORDER BY id DESC LIMIT 1", (self.organization_id,)
        )
        self.caja_abierta = caja is not None
        self.monto_total_ventas = float(caja["total_ventas_acumuladas"]) if caja else 0.0
        self.estado_caja.value = (
            f"● CAJA ABIERTA · Puede escanear y cobrar · Ventas {self._money(self.monto_total_ventas)}"
            if caja
            else "● CAJA CERRADA · Pulse “Abrir caja” antes de comenzar una venta"
        )
        self.estado_caja.color = PALETTE["secondary"] if caja else PALETTE["danger"]
        self.scan_status.value = (
            "Caja abierta. Pase el lector y presione Enter."
            if caja
            else "Caja cerrada. Abra la caja para habilitar el lector y el cobro."
        )
        self.page.update()
        if caja:
            self._schedule_scan_focus()

    def _mostrar_vuelto(self, factura: int, total_venta: float, monto_pagado: float, cambio: float, metodo_pago: str) -> None:
        def aceptar(event: ft.ControlEvent) -> None:
            close_dialog(self.page, dialog)
            self._schedule_scan_focus()

        def imprimir(event: ft.ControlEvent) -> None:
            close_dialog(self.page, dialog)
            self.selected_invoice = factura
            self.generar_voucher()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Pago registrado"),
            content=ft.Container(
                width=responsive_dialog_width(self.page, 360),
                content=ft.Column(
                    [
                        ft.Text(f"Factura: {factura}", weight=ft.FontWeight.BOLD),
                        ft.Text(f"Medio de pago: {metodo_pago}"),
                        ft.Text(f"Total venta: {self._money(total_venta)}"),
                        ft.Text(f"Monto recibido: {self._money(monto_pagado)}"),
                        ft.Divider(),
                        ft.Text(
                            f"Vuelto a entregar: {self._money(cambio)}",
                            size=22,
                            weight=ft.FontWeight.BOLD,
                            color=PALETTE["secondary"],
                        ),
                    ],
                    tight=True,
                    spacing=8,
                ),
            ),
            actions=[
                ft.OutlinedButton(
                    "Imprimir ticket 80 mm",
                    icon=ft.Icons.RECEIPT_LONG_OUTLINED,
                    on_click=imprimir,
                ),
                ft.ElevatedButton("Aceptar", on_click=aceptar),
            ],
        )
        show_dialog(self.page, dialog)

    @staticmethod
    def _payment_change(total_due: float, amount_received: float, payment_method: str) -> float:
        """Return cash change; electronic payments never generate change."""
        if payment_method != "efectivo":
            return 0.0
        return max(0.0, round(amount_received - total_due, 2))

    def procesar_pago(
        self,
        monto: str,
        metodo_pago: str,
        descuento: str,
        dialog: ft.AlertDialog | None,
        mostrar_vuelto: bool = True,
    ) -> None:
        if not self.caja_abierta:
            if dialog:
                close_dialog(self.page, dialog)
            self._notify("La caja está cerrada. Pulse Abrir caja antes de cobrar.", error=True)
            return
        try:
            monto_pagado = float(str(monto or "0").replace(",", "."))
            descuento_valor = float(str(descuento or "0").replace(",", "."))
        except ValueError:
            if dialog:
                close_dialog(self.page, dialog)
            self._notify("Monto o descuento invalidos.", error=True)
            return
        total_original = self.calcular_precio_total()
        if descuento_valor < 0 or descuento_valor > total_original:
            if dialog:
                close_dialog(self.page, dialog)
            self._notify("El descuento debe estar entre cero y el total de la venta.", error=True)
            return
        total_venta = max(0.0, total_original - descuento_valor)
        if metodo_pago != "efectivo":
            monto_pagado = total_venta
        if monto_pagado < total_venta:
            if dialog:
                close_dialog(self.page, dialog)
            self._notify("El monto pagado es insuficiente.", error=True)
            return
        if not metodo_pago:
            if dialog:
                close_dialog(self.page, dialog)
            self._notify("Seleccione un medio de pago.", error=True)
            return

        fecha_actual = datetime.datetime.now().strftime("%Y-%m-%d")
        hora_actual = datetime.datetime.now().strftime("%H:%M:%S")
        total_impuesto = sum(item["impuesto"] for item in self.cart)
        factura_cobrada = 0

        with transaction(self.context) as cursor:
            cursor.execute("SELECT factura FROM sale_operations WHERE organization_id=? AND request_id=?", (self.organization_id, self.sale_request_id))
            replay = cursor.fetchone()
            if replay:
                factura_cobrada = int(replay["factura"])
                if dialog:
                    close_dialog(self.page, dialog)
                self._notify(f"La venta #{factura_cobrada} ya había sido registrada; no se volvió a cobrar.")
                return
            else:
                cursor.execute("SELECT id FROM caja WHERE organization_id=? AND estado='abierta' ORDER BY id DESC LIMIT 1 FOR UPDATE", (self.organization_id,))
                caja = cursor.fetchone()
                if not caja:
                    raise ValueError("La caja no está abierta para este almacén")
                factura_cobrada = reserve_document_number(cursor, "factura", self.organization_id)
                operation_id = str(uuid.uuid4())
                cambio = self._payment_change(total_venta, monto_pagado, metodo_pago)
                cursor.execute("INSERT INTO sale_operations (id, organization_id, request_id, factura, caja_id, total, payment_method, amount_received, change_due, created_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (operation_id, self.organization_id, self.sale_request_id, factura_cobrada, caja["id"], total_venta, metodo_pago, monto_pagado, cambio, self.context.auth_user_id))
            sale_rows = [
                (
                    self.organization_id, operation_id, item.get("product_id"), factura_cobrada,
                    item["cliente"],
                    item["producto"],
                    item["precio"],
                    item["cantidad"],
                    item["total"],
                    fecha_actual,
                    hora_actual,
                    item["costo"],
                    self.user,
                    metodo_pago,
                    item["impuesto"],
                    item.get("fecha_vencimiento") or "",
                    item.get("lote") or "",
                )
                for item in self.cart
            ]
            cursor.executemany(
                """
                INSERT INTO ventas
                (organization_id, operation_id, product_id, factura, cliente, producto, precio, cantidad, total, fecha, hora, costo, cajero, medio_pago, impuesto, fecha_vencimiento, lote)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                sale_rows,
            )
            for item in self.cart:
                if item["manual"]:
                    continue
                cursor.execute(
                    "SELECT stock, lote, fecha_vencimiento FROM inventario "
                    "WHERE id=? AND organization_id=? FOR UPDATE",
                    (item["product_id"], self.organization_id),
                )
                current_product = cursor.fetchone()
                quantity = int(item["cantidad"])
                if not current_product or int(current_product["stock"]) < quantity:
                    raise ValueError(
                        f"Stock insuficiente para {item['producto']}. Actualice el carrito."
                    )
                new_balance = int(current_product["stock"]) - quantity
                cursor.execute(
                    "UPDATE inventario SET stock=? WHERE id=? AND organization_id=?",
                    (new_balance, item["product_id"], self.organization_id),
                )
                cursor.execute(
                    """INSERT INTO inventory_movements
                       (organization_id, product_id, movement_type, quantity,
                        balance_after, lot, expiry_date, reference_type,
                        reference_id, created_by)
                       VALUES (?, ?, 'salida', ?, ?, ?, ?, 'venta', ?, ?)""",
                    (
                        self.organization_id,
                        item["product_id"],
                        quantity,
                        new_balance,
                        current_product.get("lote") or "",
                        current_product.get("fecha_vencimiento") or "",
                        str(operation_id),
                        self.context.auth_user_id,
                    ),
                )

            cursor.execute(
                """
                UPDATE caja
                SET total_en_caja=COALESCE(total_en_caja, 0) + ?,
                    total_ventas_acumuladas=COALESCE(total_ventas_acumuladas, 0) + ?,
                    impuesto=COALESCE(impuesto, 0) + ?,
                    descuento=COALESCE(descuento, 0) + ?
                WHERE id=? AND organization_id=?
                """,
                (total_venta, total_venta, total_impuesto, descuento_valor, caja["id"], self.organization_id),
                )

        cambio = self._payment_change(total_venta, monto_pagado, metodo_pago)
        if dialog:
            close_dialog(self.page, dialog)
        sold_items = list(self.cart)
        for item in sold_items:
            if item["manual"]:
                continue
            product = self.product_lookup_by_id.get(int(item.get("product_id") or 0))
            if product:
                product["stock"] = max(
                    0, int(product["stock"]) - int(item["cantidad"])
                )
        self.cart.clear()
        self.sale_request_id = str(uuid.uuid4())
        self.selected_cart_index = None
        self.numero_factura = self.obtener_numero_factura_actual()
        self.selected_invoice = factura_cobrada
        self.label_numero_factura.value = str(self.numero_factura)
        self.scan_status.value = "Venta cobrada. Escanee el siguiente producto."
        self.scan_input.value = ""
        self.entry_cantidad.value = "1"
        self._set_product_selection(None)
        self.refresh_cart()
        self.monto_total_ventas += total_venta
        self.estado_caja.value = (
            f"● CAJA ABIERTA · Puede escanear y cobrar · Ventas {self._money(self.monto_total_ventas)}"
        )
        self.page.run_thread(self.refresh_sales)
        if mostrar_vuelto:
            self._mostrar_vuelto(factura_cobrada, total_venta, monto_pagado, cambio, metodo_pago)
        else:
            self._notify(
                f"Venta rapida #{factura_cobrada}: total {self._money(total_venta)} · vuelto {self._money(cambio)}."
            )
        self._schedule_scan_focus()

    def realizar_pago(self, _: ft.ControlEvent | None = None) -> None:
        if not self.caja_abierta:
            self._notify("La caja está cerrada. Pulse Abrir caja antes de cobrar.", error=True)
            return
        synced_index = self._sync_selected_product_to_cart()
        if self.entry_nombre.value and synced_index is None:
            self._schedule_quantity_focus()
            return
        if synced_index is not None:
            self.refresh_cart()

        if not self.cart:
            self._notify("No hay productos seleccionados para cobrar.", error=True)
            self._schedule_scan_focus()
            return
        total = self.calcular_precio_total()
        monto = ft.TextField(
            label="Efectivo recibido",
            value="",
            hint_text="Escribe cuánto entrega el cliente",
            border_radius=14,
            autofocus=True,
            keyboard_type=ft.KeyboardType.NUMBER,
        )
        descuento = ft.TextField(
            label="Descuento",
            value="0",
            border_radius=14,
            keyboard_type=ft.KeyboardType.NUMBER,
        )
        metodo_pago = ft.Dropdown(
            label="Medio de pago",
            value="efectivo",
            border_radius=14,
            options=[
                ft.dropdown.Option("efectivo"),
                ft.dropdown.Option("tarjeta_debito"),
                ft.dropdown.Option("tarjeta_credito"),
                ft.dropdown.Option("transferencia"),
            ],
        )
        total_label = ft.Text(f"Total a cobrar: {self._money(total)}", weight=ft.FontWeight.BOLD)
        vuelto_label = ft.Text(
            "Ingrese el efectivo recibido para calcular el vuelto",
            size=18,
            weight=ft.FontWeight.BOLD,
            color=PALETTE["primary"],
        )

        def recalcular(_: ft.ControlEvent | None = None) -> None:
            try:
                discount_value = float(str(descuento.value or "0").replace(",", "."))
                if discount_value < 0 or discount_value > total:
                    raise ValueError
                amount_due = max(0.0, total - discount_value)
                total_label.value = f"Total a cobrar: {self._money(amount_due)}"
                if metodo_pago.value != "efectivo":
                    monto.value = str(round(amount_due, 2))
                    monto.disabled = True
                    vuelto_label.value = "Pago electrónico: no corresponde vuelto"
                    vuelto_label.color = PALETTE["primary"]
                else:
                    monto.disabled = False
                    if not str(monto.value or "").strip():
                        vuelto_label.value = "Ingrese el efectivo recibido para calcular el vuelto"
                        vuelto_label.color = PALETTE["primary"]
                        self.page.update()
                        return
                    received = float(str(monto.value or "0").replace(",", "."))
                    difference = received - amount_due
                    if difference >= 0:
                        vuelto_label.value = f"Vuelto a entregar: {self._money(difference)}"
                        vuelto_label.color = PALETTE["secondary"]
                    else:
                        vuelto_label.value = f"Monto faltante: {self._money(abs(difference))}"
                        vuelto_label.color = PALETTE["danger"]
            except (TypeError, ValueError):
                vuelto_label.value = "Revisa el monto recibido o el descuento"
                vuelto_label.color = PALETTE["danger"]
            self.page.update()

        def pago_exacto(_: ft.ControlEvent | None = None) -> None:
            try:
                discount_value = float(str(descuento.value or "0").replace(",", "."))
            except (TypeError, ValueError):
                discount_value = 0.0
            monto.value = str(round(max(0.0, total - discount_value), 2))
            recalcular()

        monto.on_change = recalcular
        descuento.on_change = recalcular
        metodo_pago.on_change = recalcular
        def confirmar_pago(_: ft.ControlEvent | None = None) -> None:
            try:
                self.procesar_pago(
                    monto.value or "0",
                    metodo_pago.value or "",
                    descuento.value or "0",
                    dialog,
                )
            except Exception as error:
                close_dialog(self.page, dialog)
                self.numero_factura = self.obtener_numero_factura_actual()
                self.label_numero_factura.value = str(self.numero_factura)
                message = str(error)
                if "sale_operations_organization_id_factura_key" in message or "duplicate key" in message.lower():
                    message = "El número de factura fue recalculado. El cobro no se registró; pulse Pagar rápido nuevamente."
                else:
                    message = f"No se pudo registrar el cobro: {message}"
                self._notify(message, error=True)
                self._schedule_scan_focus()

        monto.on_submit = confirmar_pago
        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Realizar pago"),
            content=ft.Container(
                width=responsive_dialog_width(self.page, 420),
                content=ft.Column(
                    [
                        total_label,
                        descuento,
                        monto,
                        ft.Row(
                            [
                                ft.OutlinedButton(
                                    "Pago exacto",
                                    icon=ft.Icons.PRICE_CHECK_OUTLINED,
                                    on_click=pago_exacto,
                                ),
                                ft.Text("El vuelto se calcula mientras escribe.", color=PALETTE["muted"]),
                            ],
                            wrap=True,
                        ),
                        metodo_pago,
                        ft.Container(
                            padding=12,
                            border_radius=14,
                            bgcolor=PALETTE["surface_alt"],
                            content=vuelto_label,
                        ),
                    ],
                    tight=True,
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda event: close_dialog(self.page, dialog)),
                ft.ElevatedButton(
                    "Cobrar ahora",
                    icon=ft.Icons.PAYMENTS_OUTLINED,
                    on_click=confirmar_pago,
                ),
            ],
        )
        show_dialog(self.page, dialog)

    @staticmethod
    def _wrap_text(text: str, max_chars: int) -> list[str]:
        words = str(text or "").split()
        lines: list[str] = []
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if len(candidate) <= max_chars:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word[:max_chars]
        if current:
            lines.append(current)
        return lines or [""]

    def _abrir_pdf(self, path: Path) -> None:
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _mostrar_voucher_generado(self, pdf_path: Path, remote_url: str | None = None) -> None:
        def abrir_local(event: ft.ControlEvent) -> None:
            try:
                self._abrir_pdf(pdf_path)
                close_dialog(self.page, dialog)
            except Exception:
                self._notify(f"No se pudo abrir el archivo local: {pdf_path}", error=True)

        if remote_url:
            open_button = ft.ElevatedButton(
                "Abrir PDF",
                icon=ft.Icons.PICTURE_AS_PDF_OUTLINED,
                url=ft.Url(url=remote_url, target=ft.UrlTarget.BLANK),
                on_click=lambda event: close_dialog(self.page, dialog),
            )
            location_text = "PDF protegido listo. El enlace estará disponible durante 24 horas."
        else:
            open_button = ft.ElevatedButton(
                "Abrir PDF local",
                icon=ft.Icons.PICTURE_AS_PDF_OUTLINED,
                on_click=abrir_local,
                disabled=bool(getattr(self.page, "web", False)),
            )
            location_text = (
                "No se pudo publicar el PDF en Supabase Storage. Intente nuevamente."
                if bool(getattr(self.page, "web", False))
                else str(pdf_path)
            )

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Voucher generado"),
            content=ft.Container(
                width=responsive_dialog_width(self.page, 420),
                content=ft.Column(
                    [
                        ft.Text("El PDF del voucher quedo listo para imprimir."),
                        ft.Text(location_text, selectable=True, color=PALETTE["muted"]),
                    ],
                    tight=True,
                    spacing=8,
                ),
            ),
            actions=[
                ft.TextButton("Cerrar", on_click=lambda event: close_dialog(self.page, dialog)),
                open_button,
            ],
        )
        show_dialog(self.page, dialog)

    def generar_voucher(self, _: ft.ControlEvent | None = None) -> None:
        if self.selected_invoice is None:
            dialog = ft.AlertDialog(
                modal=True,
                title=ft.Text("Seleccione una factura"),
                content=ft.Text("Primero seleccione una venta realizada y luego presione Voucher."),
                actions=[ft.ElevatedButton("Aceptar", on_click=lambda event: close_dialog(self.page, dialog))],
            )
            show_dialog(self.page, dialog)
            return

        detalles = fetch_all(
            """
            SELECT factura, cliente, producto, precio, cantidad, total, fecha, hora, cajero, medio_pago, impuesto, fecha_vencimiento, lote
            FROM ventas WHERE factura=? AND organization_id=? ORDER BY rowid
            """,
            (self.selected_invoice, self.organization_id),
        )
        if not detalles:
            dialog = ft.AlertDialog(
                modal=True,
                title=ft.Text("Factura no encontrada"),
                content=ft.Text("No se encontro la factura seleccionada para generar el voucher."),
                actions=[ft.ElevatedButton("Aceptar", on_click=lambda event: close_dialog(self.page, dialog))],
            )
            show_dialog(self.page, dialog)
            return

        company = get_company_info(self.organization_id)
        subtotal = sum(float(row["total"] or 0) for row in detalles)
        operation = fetch_one(
            "SELECT total, payment_method, amount_received, change_due FROM sale_operations WHERE factura=? AND organization_id=?",
            (self.selected_invoice, self.organization_id),
        )
        total = float(operation["total"]) if operation else subtotal
        descuento = max(0.0, subtotal - total)
        impuesto = sum(float(row["impuesto"] or 0) for row in detalles)
        cliente = str(detalles[0]["cliente"] or "")
        fecha = str(detalles[0]["fecha"] or "")
        hora = str(detalles[0]["hora"] or "")
        cajero = str(detalles[0]["cajero"] or "")
        medio_pago = str((operation or {}).get("payment_method") or detalles[0]["medio_pago"] or "")
        monto_recibido = float((operation or {}).get("amount_received") or total)
        vuelto = float((operation or {}).get("change_due") or 0)

        voucher_dir = Path("vouchers")
        voucher_dir.mkdir(exist_ok=True)
        pdf_path = voucher_dir / f"Voucher_{self.selected_invoice}.pdf"

        width = 80 * mm
        line_height = 4.2 * mm
        detail_lines = sum(max(1, len(self._wrap_text(row["producto"], 24))) + 1 for row in detalles)
        # One narrow PDF page works with common 80 mm thermal/Zebra drivers;
        # 58 mm drivers can use their standard "fit to printable area" option.
        height = max(90 * mm, (28 + detail_lines * 2) * line_height)
        doc = canvas.Canvas(str(pdf_path), pagesize=(width, height))
        doc.setTitle(f"Ticket venta {self.selected_invoice}")
        doc.setSubject("Comprobante térmico POS 80 mm")
        y = height - 8 * mm

        def center(text: str, size: int = 9, bold: bool = False) -> None:
            nonlocal y
            doc.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            doc.drawCentredString(width / 2, y, text)
            y -= line_height

        def left(text: str, size: int = 8, bold: bool = False) -> None:
            nonlocal y
            doc.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            doc.drawString(5 * mm, y, text)
            y -= line_height

        def right(label: str, amount: float, size: int = 8, bold: bool = False) -> None:
            nonlocal y
            doc.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            doc.drawString(5 * mm, y, label)
            doc.drawRightString(width - 5 * mm, y, self._money(amount))
            y -= line_height

        center(str(company["nombre"]), size=11, bold=True)
        if company.get("numero_id"):
            center(f"{company.get('tipo_id', '')} {company['numero_id']}".strip(), size=8)
        if company.get("direccion"):
            for line in self._wrap_text(company["direccion"], 34):
                center(line, size=8)
        if company.get("telefono"):
            center(f"Tel: {company['telefono']}", size=8)
        y -= 2 * mm
        doc.line(5 * mm, y, width - 5 * mm, y)
        y -= line_height

        left(f"Voucher venta #{self.selected_invoice}", bold=True)
        left(f"Fecha: {fecha} {hora}")
        left(f"Cliente: {cliente}")
        left(f"Cajero: {cajero}")
        left(f"Medio pago: {medio_pago}")
        if medio_pago == "efectivo":
            left(f"Recibido: {self._money(monto_recibido)}")
            left(f"Vuelto: {self._money(vuelto)}")
        y -= 1 * mm
        doc.line(5 * mm, y, width - 5 * mm, y)
        y -= line_height

        for row in detalles:
            qty = int(row["cantidad"] or 0)
            price = float(row["precio"] or 0)
            item_total = float(row["total"] or 0)
            for line in self._wrap_text(row["producto"], 30):
                left(line, size=8)
            if row.get("lote") or row.get("fecha_vencimiento"):
                left(f"Lote: {row.get('lote') or '-'}  Vence: {row.get('fecha_vencimiento') or '-'}", size=7)
            doc.setFont("Helvetica", 8)
            doc.drawString(5 * mm, y, f"{qty} x {self._money(price)}")
            doc.drawRightString(width - 5 * mm, y, self._money(item_total))
            y -= line_height

        y -= 1 * mm
        doc.line(5 * mm, y, width - 5 * mm, y)
        y -= line_height
        right("Subtotal", subtotal)
        right("Impuesto incluido", impuesto)
        if descuento:
            right("Descuento", descuento)
        right("TOTAL", total, size=10, bold=True)
        y -= 3 * mm
        center("Gracias por su compra", size=9, bold=True)
        center("Conserve este comprobante", size=7)
        doc.showPage()
        doc.save()

        remote_url = None
        if supabase_enabled():
            try:
                remote_url = upload_private_file(
                    pdf_path,
                    "comprobantes",
                    f"ventas/{self.organization_id}/Voucher_{self.selected_invoice}.pdf",
                )
            except Exception as error:
                self._notify(f"Voucher local creado, pero no se pudo subir: {error}", error=True)
        self._mostrar_voucher_generado(pdf_path, remote_url)

    def _sales_summary_rows(self) -> list[dict]:
        factura = (self.invoice_filter.value or "").strip()
        cliente = (self.client_filter.value or "").strip().lower()
        conditions = ["organization_id=?"]
        params: list[object] = [self.organization_id]
        if factura:
            conditions.append("factura=?")
            params.append(factura)
        if cliente:
            conditions.append("LOWER(cliente) LIKE ?")
            params.append(f"%{cliente}%")
        return fetch_all(
            f"""
            SELECT factura, MAX(cliente) AS cliente, SUM(total) AS total,
                   MAX(fecha) AS fecha, MAX(hora) AS hora, MAX(cajero) AS cajero
            FROM ventas
            WHERE {' AND '.join(conditions)}
            GROUP BY factura
            ORDER BY factura DESC
            LIMIT 100
            """,
            tuple(params),
        )

    def select_invoice(self, invoice: int) -> None:
        self.selected_invoice = invoice
        self.page.update()

    def refresh_sales(self) -> None:
        rows = self._sales_summary_rows()
        self.sales_table.rows = [
            ft.DataRow(
                cells=[
                    ft.DataCell(ft.Text(str(row["factura"]))),
                    ft.DataCell(ft.Text(row["cliente"])),
                    ft.DataCell(ft.Text(format_currency(row["total"], self.organization_id))),
                    ft.DataCell(ft.Text(row["fecha"])),
                    ft.DataCell(ft.Text(row["hora"])),
                    ft.DataCell(ft.Text(row["cajero"])),
                ],
                selected=row["factura"] == self.selected_invoice,
                on_select_change=lambda event, invoice=row["factura"]: self.select_invoice(invoice),
            )
            for row in rows
        ]
        self.page.update()

    def ver_detalle_factura(self, _: ft.ControlEvent | None = None) -> None:
        if self.selected_invoice is None:
            self._notify("Seleccione una factura para ver el detalle.", error=True)
            return
        detalles = fetch_all(
            """
            SELECT factura, cliente, producto, precio, cantidad, total, fecha, hora, costo, cajero, medio_pago, impuesto, fecha_vencimiento, lote
            FROM ventas WHERE factura=? AND organization_id=? ORDER BY rowid
            """,
            (self.selected_invoice, self.organization_id),
        )
        content = ft.DataTable(
            columns=[ft.DataColumn(ft.Text(col)) for col in ["Producto", "Lote", "Vencimiento", "Semaforo", "Precio", "Cantidad", "Impuesto", "Total", "Medio pago"]],
            rows=[
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(str(row["producto"]))),
                        ft.DataCell(ft.Text(str(row.get("lote") or ""))),
                        ft.DataCell(ft.Text(str(row.get("fecha_vencimiento") or ""))),
                        ft.DataCell(expiry_badge(row.get("fecha_vencimiento"))),
                        ft.DataCell(ft.Text(format_currency(row["precio"], self.organization_id))),
                        ft.DataCell(ft.Text(str(row["cantidad"]))),
                        ft.DataCell(ft.Text(format_currency(row["impuesto"], self.organization_id))),
                        ft.DataCell(ft.Text(format_currency(row["total"], self.organization_id))),
                        ft.DataCell(ft.Text(str(row["medio_pago"] or ""))),
                    ]
                )
                for row in detalles
            ],
        )
        dialog = ft.AlertDialog(
            title=ft.Text(f"Detalle factura {self.selected_invoice}"),
            content=ft.Container(
                width=responsive_dialog_width(self.page, 720),
                height=responsive_dialog_height(self.page, 360),
                content=table_view(content, expand=True),
            ),
        )
        show_dialog(self.page, dialog)

    def anular_factura(self, _: ft.ControlEvent | None = None) -> None:
        if self.selected_invoice is None:
            self._notify("Seleccione una factura para anular.", error=True)
            return
        detalles = fetch_all("SELECT operation_id, product_id, producto, cantidad, total FROM ventas WHERE factura=? AND organization_id=?", (self.selected_invoice, self.organization_id))
        if not detalles:
            self._notify("No se encontro la factura seleccionada.", error=True)
            return
        total_factura = sum(float(row["total"]) for row in detalles)
        with transaction(self.context) as cursor:
            for row in detalles:
                if not row.get("product_id"):
                    continue
                cursor.execute(
                    "SELECT stock, lote, fecha_vencimiento FROM inventario "
                    "WHERE id=? AND organization_id=? FOR UPDATE",
                    (row["product_id"], self.organization_id),
                )
                product = cursor.fetchone()
                if not product:
                    raise ValueError(f"No existe el producto {row['producto']} para restaurar el stock")
                new_balance = int(product["stock"]) + int(row["cantidad"])
                cursor.execute(
                    "UPDATE inventario SET stock=? WHERE id=? AND organization_id=?",
                    (new_balance, row["product_id"], self.organization_id),
                )
                cursor.execute(
                    """INSERT INTO inventory_movements
                       (organization_id, product_id, movement_type, quantity,
                        balance_after, lot, expiry_date, reference_type,
                        reference_id, created_by)
                       VALUES (?, ?, 'anulacion', ?, ?, ?, ?, 'venta_anulada', ?, ?)
                       ON CONFLICT DO NOTHING""",
                    (
                        self.organization_id,
                        row["product_id"],
                        int(row["cantidad"]),
                        new_balance,
                        product.get("lote") or "",
                        product.get("fecha_vencimiento") or "",
                        str(row.get("operation_id") or self.selected_invoice),
                        self.context.auth_user_id,
                    ),
                )
            cursor.execute("DELETE FROM ventas WHERE factura=? AND organization_id=?", (self.selected_invoice, self.organization_id))
            cursor.execute("SELECT id, total_ventas_acumuladas, total_en_caja FROM caja WHERE estado='abierta' AND organization_id=? ORDER BY id DESC LIMIT 1", (self.organization_id,))
            caja_row = cursor.fetchone()
            caja = dict(caja_row) if caja_row else None
            if caja:
                cursor.execute(
                "UPDATE caja SET total_ventas_acumuladas=?, total_en_caja=? WHERE id=? AND organization_id=?",
                (
                    max(0.0, float(caja["total_ventas_acumuladas"] or 0) - total_factura),
                    max(0.0, float(caja["total_en_caja"] or 0) - total_factura),
                    caja["id"], self.organization_id,
                ),
                )
        self.selected_invoice = None
        self.numero_factura = self.obtener_numero_factura_actual()
        self.label_numero_factura.value = str(self.numero_factura)
        self.load_products()
        self.refresh_sales()
        self.cargar_estado_caja()
        self._notify("Factura anulada y stock restaurado.")

    def build(self) -> ft.Control:
        self.refresh_cart()
        self.refresh_sales()
        left = ft.Column(
            [
                page_title("Ventas", "Caja, carrito y cobro de productos en una vista Flet."),
                ft.Row(
                    [
                        ft.Container(expand=True, content=self.scan_input),
                        ft.IconButton(
                            ft.Icons.CENTER_FOCUS_STRONG_ROUNDED,
                            tooltip="Volver a enfocar el lector",
                            on_click=lambda _: self._schedule_scan_focus(),
                        ),
                    ]
                ),
                self.scan_status,
                ft.Row(
                    [
                        self.entry_cliente,
                        ft.IconButton(ft.Icons.PERSON_ADD_ALT_1, on_click=self.abrir_cliente),
                    ]
                ),
                ft.Row(
                    [
                        self.entry_nombre,
                        ft.IconButton(ft.Icons.ADD_BOX_OUTLINED, on_click=self.productos_no_registrados),
                    ]
                ),
                ft.Row(
                    [
                        ft.Container(expand=True, content=self.entry_cantidad),
                        ft.Container(
                            padding=12,
                            border_radius=16,
                            bgcolor=PALETTE["surface_alt"],
                            content=ft.Column(
                                [
                                    ft.Text("Factura actual", size=12, color=PALETTE["muted"]),
                                    self.label_numero_factura,
                                ],
                                spacing=2,
                            ),
                        ),
                    ]
                ),
                self.label_stock,
                ft.Row(
                    [
                        ft.ElevatedButton(
                            "Agregar seleccionado",
                            icon=ft.Icons.ADD_SHOPPING_CART,
                            tooltip="Agrega el producto elegido manualmente",
                            on_click=self.agregar_articulo,
                        ),
                        ft.OutlinedButton(
                            "Aplicar cantidad",
                            icon=ft.Icons.FORMAT_LIST_NUMBERED,
                            tooltip="Asigna al producto seleccionado la cantidad escrita; también funciona con Enter",
                            on_click=self.aplicar_cantidad,
                        ),
                        ft.OutlinedButton(
                            "Quitar",
                            icon=ft.Icons.REMOVE_SHOPPING_CART_OUTLINED,
                            tooltip="Quita la línea seleccionada del carrito",
                            on_click=self.eliminar_articulo,
                        ),
                        ft.OutlinedButton(
                            "Vaciar carrito",
                            icon=ft.Icons.CLEANING_SERVICES_OUTLINED,
                            tooltip="Elimina todos los productos de la venta actual",
                            on_click=self.limpiar_lista,
                        ),
                    ],
                    wrap=True,
                ),
                ft.Divider(),
                ft.Row(
                    [
                        ft.ElevatedButton("Abrir caja", icon=ft.Icons.LOCK_OPEN_OUTLINED, on_click=self.abrir_caja),
                        ft.OutlinedButton("Cerrar caja", icon=ft.Icons.LOCK_OUTLINE, on_click=self.cerrar_caja),
                    ],
                    wrap=True,
                ),
                ft.Container(
                    padding=12,
                    border_radius=14,
                    bgcolor=PALETTE["surface_alt"],
                    content=self.estado_caja,
                ),
                self.label_precio_total,
                ft.ElevatedButton(
                    "Pagar rápido",
                    icon=ft.Icons.POINT_OF_SALE_ROUNDED,
                    tooltip="Abre el cobro con el total listo; Enter confirma el monto",
                    on_click=self.realizar_pago,
                    style=ft.ButtonStyle(
                        shape=ft.RoundedRectangleBorder(radius=16),
                        bgcolor=PALETTE["secondary"],
                        color=ft.Colors.WHITE,
                        padding=ft.Padding.symmetric(horizontal=24, vertical=18),
                    ),
                ),
            ],
            spacing=14,
            scroll=ft.ScrollMode.AUTO,
        )
        right = ft.Column(
            [
                ft.Text("Carrito", size=20, weight=ft.FontWeight.BOLD),
                table_view(self.cart_table, height=240),
                ft.Divider(),
                ft.Text("Ventas realizadas", size=20, weight=ft.FontWeight.BOLD),
                ft.ResponsiveRow(
                    [
                        ft.Container(col={"xs": 12, "md": 4}, content=self.invoice_filter),
                        ft.Container(col={"xs": 12, "md": 4}, content=self.client_filter),
                        ft.Container(
                            col={"xs": 12, "md": 4},
                            content=ft.Row(
                                [
                                    ft.ElevatedButton("Filtrar", on_click=lambda _: self.refresh_sales()),
                                    ft.IconButton(ft.Icons.REFRESH_ROUNDED, on_click=lambda _: self.refresh_sales()),
                                ]
                            ),
                        ),
                    ]
                ),
                ft.Row(
                    [
                        ft.OutlinedButton("Ver detalle", on_click=self.ver_detalle_factura),
                        ft.OutlinedButton("Anular factura", on_click=self.anular_factura),
                        ft.OutlinedButton(
                            "Imprimir ticket 80 mm",
                            icon=ft.Icons.RECEIPT_LONG_OUTLINED,
                            tooltip="Genera un PDF térmico compatible con impresoras POS y controladores Zebra",
                            on_click=self.generar_voucher,
                        ),
                    ],
                    wrap=True,
                ),
                table_view(self.sales_table, expand=True),
            ],
            spacing=14,
            expand=True,
        )
        return ft.ResponsiveRow(
            [
                ft.Container(col={"xs": 12, "xl": 5}, content=shell_card(left, expand=True)),
                ft.Container(col={"xs": 12, "xl": 7}, content=shell_card(right, expand=True)),
            ],
            expand=True,
            scroll=ft.ScrollMode.AUTO,
        )
