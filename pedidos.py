import datetime

import flet as ft

from flet_utils import FieldSpec, SimpleCrudModule, fetch_all
from tenant_context import TenantContext


class Pedidos(SimpleCrudModule):
    def __init__(self, page: ft.Page, user: str | None = None, context: TenantContext | None = None) -> None:
        self.user = user
        organization_id = context.require_organization() if context else None
        where = " WHERE organization_id=?" if organization_id else ""
        params = (organization_id,) if organization_id else ()
        proveedores = [row["nombre"] for row in fetch_all("SELECT nombre FROM proveedores" + where + " ORDER BY nombre", params)]
        productos = [row["nombre"] for row in fetch_all("SELECT nombre FROM inventario" + where + " ORDER BY nombre", params)]
        super().__init__(
            page=page,
            title="Pedidos",
            subtitle="Registra pedidos a proveedores sobre la misma base de datos ya existente.",
            table_name="pedidos",
            search_field="proveedor",
            fields=[
                FieldSpec("numero_pedido", "Nro. pedido"),
                FieldSpec("proveedor", "Proveedor", kind="dropdown", options=proveedores),
                FieldSpec("producto", "Producto", kind="dropdown", options=productos),
                FieldSpec("cantidad", "Cantidad"),
                FieldSpec("fecha", "Fecha"),
                FieldSpec("hora", "Hora"),
                FieldSpec("precio", "Precio", kind="money"),
                FieldSpec("costo", "Costo", kind="money"),
                FieldSpec("fecha_vencimiento", "Fecha vencimiento"),
                FieldSpec("lote", "Lote"),
            ],
            context=context,
        )
        now = datetime.datetime.now()
        fecha = self.form_controls["fecha"]
        hora = self.form_controls["hora"]
        if isinstance(fecha, ft.TextField):
            fecha.value = now.strftime("%d-%m-%Y")
        if isinstance(hora, ft.TextField):
            hora.value = now.strftime("%H:%M:%S")
