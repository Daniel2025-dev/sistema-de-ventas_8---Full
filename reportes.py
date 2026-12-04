import base64
import datetime
from collections import defaultdict
from io import BytesIO

import flet as ft

from flet_utils import PALETTE, fetch_all, fetch_one, format_currency, page_title, shell_card, stat_card, table_view
from tenant_context import TenantContext


class Reportes:
    def __init__(self, page: ft.Page, user: str | None = None, context: TenantContext | None = None) -> None:
        self.page = page
        self.user = user
        self.organization_id = context.require_organization() if context else None
        hoy = datetime.date.today().strftime("%Y-%m-%d")
        self.desde = ft.TextField(label="Desde (YYYY-MM-DD)", value=hoy, border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.hasta = ft.TextField(label="Hasta (YYYY-MM-DD)", value=hoy, border_radius=16, filled=True, bgcolor=PALETTE["surface_alt"])
        self.sales_table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("Producto")),
                ft.DataColumn(ft.Text("Cantidad"), numeric=True),
                ft.DataColumn(ft.Text("Ventas"), numeric=True),
                ft.DataColumn(ft.Text("Costo"), numeric=True),
                ft.DataColumn(ft.Text("Utilidad"), numeric=True),
                ft.DataColumn(ft.Text("Margen %"), numeric=True),
            ],
            rows=[],
            border=ft.Border.all(1, PALETTE["border"]),
            border_radius=12,
            heading_row_color=PALETTE["surface_alt"],
        )
        self.cash_table = ft.DataTable(
            columns=[ft.DataColumn(ft.Text(label)) for label in ["Apertura", "Inicial", "Total caja", "Estado", "Ventas acumuladas", "Cierre"]],
            rows=[],
            border=ft.Border.all(1, PALETTE["border"]),
            border_radius=12,
            heading_row_color=PALETTE["surface_alt"],
        )
        self.summary_section = ft.ResponsiveRow()
        self.inventory_section = ft.ResponsiveRow()
        self.performance_chart = ft.Container(
            height=340,
            alignment=ft.Alignment(0, 0),
            content=ft.Text("Sin ventas en el periodo seleccionado.", color=PALETTE["muted"]),
        )
        self.chart_note = ft.Text("", size=12, color=PALETTE["muted"])

    def _notify(self, message: str, error: bool = False) -> None:
        self.page.snack_bar = ft.SnackBar(
            content=ft.Text(message),
            bgcolor=PALETTE["danger"] if error else PALETTE["primary"],
            open=True,
        )
        self.page.update()

    def _date_clause(self, alias: str = "") -> tuple[str, tuple]:
        desde = (self.desde.value or "").strip()
        hasta = (self.hasta.value or "").strip()
        prefix = f"{alias}." if alias else ""
        if not desde or not hasta:
            return f" WHERE {prefix}organization_id=?", (self.organization_id,)
        return (
            f" WHERE {prefix}organization_id=? AND {prefix}fecha BETWEEN ? AND ? ",
            (self.organization_id, desde, hasta),
        )

    @staticmethod
    def _safe_float(value: object) -> float:
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _parse_date(value: object) -> datetime.date | None:
        text = str(value or "").strip()
        for date_format in ("%Y-%m-%d", "%d-%m-%Y", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.datetime.strptime(text, date_format).date()
            except ValueError:
                continue
        return None

    @staticmethod
    def _percentage(profit: float, revenue: float) -> float:
        return (profit / revenue * 100) if revenue else 0.0

    @staticmethod
    def _percentage_text(value: float) -> str:
        return f"{value:.1f} %".replace(".", ",")

    def _expenses_in_period(self) -> float:
        start = self._parse_date(self.desde.value)
        end = self._parse_date(self.hasta.value)
        total = 0.0
        for row in fetch_all(
            "SELECT valor, fecha FROM gastos WHERE organization_id=?",
            (self.organization_id,),
        ):
            expense_date = self._parse_date(row.get("fecha"))
            if start and expense_date and expense_date < start:
                continue
            if end and expense_date and expense_date > end:
                continue
            if (start or end) and expense_date is None:
                continue
            total += self._safe_float(row.get("valor"))
        return total

    def _build_performance_chart(self, daily: dict[str, dict[str, float]]) -> ft.Control:
        if not daily:
            self.chart_note.value = "No existen ventas en el periodo seleccionado."
            return ft.Container(
                height=300,
                alignment=ft.Alignment(0, 0),
                content=ft.Text("Sin datos para graficar.", color=PALETTE["muted"]),
            )

        days = sorted(daily)[-14:]
        truncated = len(daily) > len(days)
        self.chart_note.value = (
            "Se muestran los ultimos 14 dias con ventas del periodo para mantener el grafico legible."
            if truncated
            else "Barras: ventas cobradas y costo vendido. Linea: utilidad bruta diaria."
        )
        # Render the chart server-side.  A PNG is reliable in every Flet web
        # client, including browsers where extension chart controls stay blank.
        import matplotlib

        matplotlib.use("Agg")
        from matplotlib import pyplot as plt
        from matplotlib.ticker import FuncFormatter
        import numpy as np

        positions = np.arange(len(days))
        sales = [daily[day]["sales"] for day in days]
        costs = [daily[day]["cost"] for day in days]
        profits = [daily[day]["profit"] for day in days]

        # The chart is scaled down by responsive web layouts, so typography
        # must be deliberately larger than Matplotlib's desktop defaults.
        figure, axis = plt.subplots(figsize=(12, 4.7), dpi=180)
        figure.patch.set_facecolor("#FFFFFF")
        axis.set_facecolor("#FFFFFF")
        width = 0.34
        sales_bars = axis.bar(
            positions - width / 2,
            sales,
            width,
            color=PALETTE["primary"],
            label="Ventas cobradas",
            zorder=3,
        )
        cost_bars = axis.bar(
            positions + width / 2,
            costs,
            width,
            color=PALETTE["accent"],
            label="Costo vendido",
            zorder=3,
        )
        axis.plot(
            positions,
            profits,
            color=PALETTE["success"],
            linewidth=4,
            marker="o",
            markersize=9,
            label="Utilidad bruta",
            zorder=4,
        )
        axis.axhline(0, color="#64748B", linewidth=1.6, zorder=2)
        axis.grid(axis="y", color="#D4E0F0", linewidth=1.2, linestyle="--", alpha=0.95, zorder=1)
        axis.set_xticks(positions, [day[5:] for day in days], rotation=0)
        axis.set_xlabel("Fecha (mes-dia)", color=PALETTE["muted"], fontsize=15, fontweight="bold", labelpad=10)
        axis.set_ylabel("Monto", color=PALETTE["muted"], fontsize=15, fontweight="bold", labelpad=10)
        axis.set_title(
            "Ventas, costos y utilidad por dia",
            loc="left",
            fontsize=20,
            fontweight="bold",
            color=PALETTE["text"],
            pad=18,
        )
        axis.yaxis.set_major_formatter(
            FuncFormatter(lambda value, _position: format_currency(value, self.organization_id))
        )
        axis.tick_params(axis="both", colors=PALETTE["muted"], labelsize=13, width=1.2)
        for tick_label in [*axis.get_xticklabels(), *axis.get_yticklabels()]:
            tick_label.set_fontweight("medium")
        for side in ("top", "right"):
            axis.spines[side].set_visible(False)
        axis.spines["left"].set_color(PALETTE["border"])
        axis.spines["bottom"].set_color(PALETTE["border"])

        def label_bars(bars) -> None:
            for bar in bars:
                value = float(bar.get_height())
                axis.annotate(
                    format_currency(value, self.organization_id),
                    (bar.get_x() + bar.get_width() / 2, value),
                    xytext=(0, 7),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontsize=11,
                    fontweight="bold",
                    color=PALETTE["text"],
                    rotation=90 if len(days) > 8 else 0,
                )

        label_bars(sales_bars)
        label_bars(cost_bars)
        chart_peak = max([*sales, *costs, *profits, 1.0])
        for index, value in enumerate(profits):
            label_above = value <= chart_peak * 0.15
            axis.annotate(
                format_currency(value, self.organization_id),
                (positions[index], value),
                xytext=(0, 12 if label_above else -18),
                textcoords="offset points",
                ha="center",
                va="bottom" if label_above else "top",
                fontsize=12,
                fontweight="bold",
                color=PALETTE["success"] if value >= 0 else PALETTE["danger"],
            )
        axis.legend(
            loc="upper center",
            bbox_to_anchor=(0.5, -0.22),
            ncol=3,
            frameon=False,
            fontsize=13,
        )
        figure.tight_layout(rect=(0, 0.1, 1, 1))
        image = BytesIO()
        figure.savefig(image, format="png", bbox_inches="tight", facecolor=figure.get_facecolor())
        plt.close(figure)
        image_data_uri = "data:image/png;base64," + base64.b64encode(image.getvalue()).decode("ascii")

        return ft.Image(
            # Raw bytes travel as MessagePack binary and the Flet web client can
            # leave them blank.  An explicit data URI is portable in browsers.
            src=image_data_uri,
            fit=ft.BoxFit.CONTAIN,
            expand=True,
            anti_alias=True,
            error_content=ft.Container(
                alignment=ft.Alignment(0, 0),
                content=ft.Text(
                    "No fue posible mostrar el grafico. Pulsa Actualizar para reintentar.",
                    color=PALETTE["danger"],
                ),
            ),
            semantics_label="Grafico diario de ventas, costos y utilidad bruta",
        )

    @staticmethod
    def _legend_item(color: str, label: str) -> ft.Control:
        return ft.Row(
            [
                ft.Container(width=12, height=12, border_radius=6, bgcolor=color),
                ft.Text(label, size=12, color=PALETTE["muted"]),
            ],
            spacing=6,
            tight=True,
        )

    @classmethod
    def _summarize_sales(cls, sale_rows: list[dict]) -> dict[str, object]:
        """Reconcile charged invoice totals with line costs and products."""
        invoices: dict[object, dict[str, object]] = {}
        for row in sale_rows:
            invoice = invoices.setdefault(
                row["factura"],
                {
                    "date": str(row.get("fecha") or ""),
                    "line_total": 0.0,
                    "actual_total": None,
                    "cost": 0.0,
                    "quantity": 0,
                    "rows": [],
                },
            )
            invoice["line_total"] = float(invoice["line_total"]) + cls._safe_float(row.get("total"))
            invoice["cost"] = float(invoice["cost"]) + cls._safe_float(row.get("costo"))
            invoice["quantity"] = int(invoice["quantity"]) + int(row.get("cantidad") or 0)
            if row.get("operation_total") is not None:
                invoice["actual_total"] = cls._safe_float(row.get("operation_total"))
            invoice["rows"].append(row)

        total_sales = 0.0
        total_cost = 0.0
        total_units = 0
        daily: dict[str, dict[str, float]] = defaultdict(
            lambda: {"sales": 0.0, "cost": 0.0, "profit": 0.0}
        )
        products: dict[str, dict[str, float]] = defaultdict(
            lambda: {"quantity": 0.0, "sales": 0.0, "cost": 0.0}
        )
        for invoice in invoices.values():
            line_total = float(invoice["line_total"])
            actual_total = invoice["actual_total"]
            actual_sale = float(actual_total) if actual_total is not None else line_total
            invoice_cost = float(invoice["cost"])
            discount_factor = (actual_sale / line_total) if line_total else 0.0
            date = str(invoice["date"])

            total_sales += actual_sale
            total_cost += invoice_cost
            total_units += int(invoice["quantity"])
            daily[date]["sales"] += actual_sale
            daily[date]["cost"] += invoice_cost
            daily[date]["profit"] += actual_sale - invoice_cost

            for row in invoice["rows"]:
                product = products[str(row.get("producto") or "Sin producto")]
                product["quantity"] += int(row.get("cantidad") or 0)
                product["sales"] += cls._safe_float(row.get("total")) * discount_factor
                product["cost"] += cls._safe_float(row.get("costo"))

        return {
            "invoice_count": len(invoices),
            "sales": total_sales,
            "cost": total_cost,
            "units": total_units,
            "daily": dict(daily),
            "products": dict(products),
        }

    def refresh(self, _: ft.ControlEvent | None = None) -> None:
        clause, params = self._date_clause("v")
        sale_rows = fetch_all(
            f"""
            SELECT v.factura, v.fecha, v.producto, v.cantidad, v.total,
                   v.costo, op.total AS operation_total
            FROM ventas v
            LEFT JOIN sale_operations op
              ON op.id=v.operation_id AND op.organization_id=v.organization_id
            {clause}
            ORDER BY v.fecha, v.factura
            """,
            params,
        )

        sales_summary = self._summarize_sales(sale_rows)
        total_ventas = float(sales_summary["sales"])
        costo_ventas = float(sales_summary["cost"])
        total_productos_vendidos = int(sales_summary["units"])
        invoice_count = int(sales_summary["invoice_count"])
        daily = sales_summary["daily"]
        products = sales_summary["products"]

        utilidad_bruta = total_ventas - costo_ventas
        margen_bruto = self._percentage(utilidad_bruta, total_ventas)
        gastos = self._expenses_in_period()
        resultado_neto = utilidad_bruta - gastos
        margen_neto = self._percentage(resultado_neto, total_ventas)
        ticket_promedio = total_ventas / invoice_count if invoice_count else 0.0

        inventory = fetch_one(
            """
            SELECT COALESCE(SUM(costo * stock), 0) AS inventory_cost,
                   COALESCE(SUM(precio * stock), 0) AS inventory_sale,
                   COALESCE(SUM(stock), 0) AS units
            FROM inventario WHERE organization_id=?
            """,
            (self.organization_id,),
        ) or {}
        costo_inventario = self._safe_float(inventory.get("inventory_cost"))
        venta_inventario = self._safe_float(inventory.get("inventory_sale"))
        utilidad_inventario = venta_inventario - costo_inventario
        margen_inventario = self._percentage(utilidad_inventario, venta_inventario)

        self.summary_section.controls = [
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Ventas cobradas", format_currency(total_ventas, self.organization_id), ft.Icons.PAYMENTS_OUTLINED, "secondary")),
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Costo vendido", format_currency(costo_ventas, self.organization_id), ft.Icons.ANALYTICS_OUTLINED, "accent")),
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Utilidad bruta", format_currency(utilidad_bruta, self.organization_id), ft.Icons.TRENDING_UP_OUTLINED, "success")),
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Margen bruto", self._percentage_text(margen_bruto), ft.Icons.PERCENT, "success")),
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Gastos registrados", format_currency(gastos, self.organization_id), ft.Icons.RECEIPT_LONG_OUTLINED, "accent")),
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Resultado neto", format_currency(resultado_neto, self.organization_id), ft.Icons.ACCOUNT_BALANCE_WALLET_OUTLINED, "primary")),
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Margen neto", self._percentage_text(margen_neto), ft.Icons.QUERY_STATS_OUTLINED, "primary")),
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Ticket promedio", format_currency(ticket_promedio, self.organization_id), ft.Icons.RECEIPT_OUTLINED, "secondary")),
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Transacciones", str(invoice_count), ft.Icons.POINT_OF_SALE_OUTLINED, "secondary")),
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Unidades vendidas", str(total_productos_vendidos), ft.Icons.SHOPPING_CART_OUTLINED, "secondary")),
        ]

        self.inventory_section.controls = [
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Costo del inventario", format_currency(costo_inventario, self.organization_id), ft.Icons.INVENTORY_2_OUTLINED, "primary")),
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Venta potencial", format_currency(venta_inventario, self.organization_id), ft.Icons.STORE_OUTLINED, "secondary")),
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Utilidad potencial", format_currency(utilidad_inventario, self.organization_id), ft.Icons.SAVINGS_OUTLINED, "success")),
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Margen potencial", self._percentage_text(margen_inventario), ft.Icons.PERCENT, "success")),
            ft.Container(col={"xs": 12, "md": 6, "xl": 3}, content=stat_card("Unidades en stock", str(int(self._safe_float(inventory.get("units")))), ft.Icons.WAREHOUSE_OUTLINED, "primary")),
        ]

        top_products = sorted(
            products.items(),
            key=lambda item: item[1]["sales"],
            reverse=True,
        )[:15]
        self.sales_table.rows = [
            ft.DataRow(
                cells=[
                    ft.DataCell(ft.Text(product)),
                    ft.DataCell(ft.Text(str(int(values["quantity"])))),
                    ft.DataCell(ft.Text(format_currency(values["sales"], self.organization_id), no_wrap=True)),
                    ft.DataCell(ft.Text(format_currency(values["cost"], self.organization_id), no_wrap=True)),
                    ft.DataCell(ft.Text(format_currency(values["sales"] - values["cost"], self.organization_id), no_wrap=True)),
                    ft.DataCell(ft.Text(self._percentage_text(self._percentage(values["sales"] - values["cost"], values["sales"])), no_wrap=True)),
                ]
            )
            for product, values in top_products
        ]

        self.performance_chart.content = self._build_performance_chart(daily)

        cajas = fetch_all(
            """
            SELECT fecha_apertura, monto_inicial, total_en_caja, estado, total_ventas_acumuladas, fecha_cierre
            FROM caja
            WHERE organization_id=?
            ORDER BY id DESC
            LIMIT 20
            """, (self.organization_id,)
        )
        self.cash_table.rows = [
            ft.DataRow(
                cells=[
                    ft.DataCell(ft.Text(str(row["fecha_apertura"] or ""))),
                    ft.DataCell(ft.Text(format_currency(row["monto_inicial"], self.organization_id))),
                    ft.DataCell(ft.Text(format_currency(row["total_en_caja"], self.organization_id))),
                    ft.DataCell(ft.Text(str(row["estado"] or ""))),
                    ft.DataCell(ft.Text(format_currency(row["total_ventas_acumuladas"], self.organization_id))),
                    ft.DataCell(ft.Text(str(row["fecha_cierre"] or ""))),
                ]
            )
            for row in cajas
        ]
        self.page.update()

    def build(self) -> ft.Control:
        self.refresh()
        return ft.Column(
            [
                page_title("Reportes", "Dashboard de ventas, rentabilidad, inventario y caja."),
                shell_card(
                    ft.ResponsiveRow(
                        [
                            ft.Container(col={"xs": 12, "md": 4}, content=self.desde),
                            ft.Container(col={"xs": 12, "md": 4}, content=self.hasta),
                            ft.Container(
                                col={"xs": 12, "md": 4},
                                content=ft.Row(
                                    [
                                        ft.ElevatedButton("Actualizar", icon=ft.Icons.FILTER_ALT_OUTLINED, on_click=self.refresh),
                                    ]
                                ),
                            ),
                        ]
                    )
                ),
                ft.Text("Resultados del periodo", size=22, weight=ft.FontWeight.BOLD),
                ft.Text(
                    "Ventas cobradas menos costo vendido determinan la utilidad bruta; al descontar los gastos registrados se obtiene el resultado neto.",
                    color=PALETTE["muted"],
                ),
                self.summary_section,
                ft.Text("Valorizacion actual del inventario", size=22, weight=ft.FontWeight.BOLD),
                ft.Text(
                    "La venta potencial supone vender el stock actual al precio configurado. No representa una venta realizada.",
                    color=PALETTE["muted"],
                ),
                self.inventory_section,
                shell_card(
                    ft.Column(
                        [
                            ft.Text("Evolucion del periodo", size=20, weight=ft.FontWeight.BOLD),
                            ft.Row(
                                [
                                    self._legend_item(PALETTE["primary"], "Ventas"),
                                    self._legend_item(PALETTE["accent"], "Costo"),
                                    self._legend_item(PALETTE["success"], "Utilidad bruta"),
                                ],
                                spacing=18,
                                wrap=True,
                            ),
                            self.performance_chart,
                            self.chart_note,
                        ],
                        spacing=12,
                    )
                ),
                ft.ResponsiveRow(
                    [
                        ft.Container(
                            col={"xs": 12, "lg": 6},
                            content=shell_card(
                                ft.Column(
                                    [
                                        ft.Text("Rentabilidad por producto", size=20, weight=ft.FontWeight.BOLD),
                                        table_view(self.sales_table, height=360),
                                    ],
                                    spacing=14,
                                ),
                                expand=True,
                            ),
                        ),
                        ft.Container(
                            col={"xs": 12, "lg": 6},
                            content=shell_card(
                                ft.Column(
                                    [
                                        ft.Text("Historial de caja", size=20, weight=ft.FontWeight.BOLD),
                                        table_view(self.cash_table, height=360),
                                    ],
                                    spacing=14,
                                ),
                                expand=True,
                            ),
                        ),
                    ]
                ),
            ],
            spacing=18,
            scroll=ft.ScrollMode.AUTO,
        )
