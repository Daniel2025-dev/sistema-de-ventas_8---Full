import flet as ft

from container import Container
from flet_utils import APP_TITLE, PALETTE, app_theme, apply_visual_theme, ensure_app_schema
from login import Login, Registro
from tenant_context import STORE_ADMIN, TenantContext
from platform_admin import PlatformAdminView


class Manager:
    def __init__(self) -> None:
        self.page: ft.Page | None = None
        self.current_view: ft.Control | None = None

    def _configure_page(self, page: ft.Page) -> None:
        page.title = APP_TITLE
        page.theme = app_theme()
        page.bgcolor = PALETTE["bg"]
        page.padding = 0
        page.spacing = 0
        page.window_width = 1280
        page.window_height = 760
        page.window_min_width = 360
        page.window_min_height = 600
        page.window_bgcolor = PALETTE["bg"]
        page.vertical_alignment = ft.MainAxisAlignment.START
        page.horizontal_alignment = ft.CrossAxisAlignment.START

    def _mount(self, control: ft.Control) -> None:
        if not self.page:
            return
        apply_visual_theme(control)
        self.page.controls.clear()
        self.page.add(control)
        self.current_view = control
        self.page.update()

    def show_login(self) -> None:
        if not self.page:
            return
        self.page.on_resize = None
        self._mount(
            Login(
                page=self.page,
                on_success=self.show_container,
                on_register=self.show_register,
            ).build()
        )

    def show_register(self) -> None:
        if not self.page:
            return
        self.page.on_resize = None
        self._mount(
            Registro(
                page=self.page,
                on_back=self.show_login,
            ).build()
        )

    def show_container(self, context: TenantContext) -> None:
        if not self.page:
            return
        if context.is_platform_admin:
            self._mount(
                PlatformAdminView(
                    self.page, context, self.show_platform_pos, self.show_login
                ).build()
            )
            return
        self._show_pos(context)

    def show_platform_pos(self, context: TenantContext, organization_id: str | None) -> None:
        if not organization_id:
            return
        self._show_pos(
            TenantContext(
                auth_user_id=context.auth_user_id,
                email=context.email,
                username=context.username,
                organization_id=str(organization_id),
                role=STORE_ADMIN,
                is_platform_admin=True,
            )
        )

    def _show_pos(self, context: TenantContext) -> None:
        if not self.page:
            return
        container = Container(
            page=self.page,
            user=context.username,
            rol=context.role,
            context=context,
            on_logout=self.show_login,
        )
        self._mount(container.build())
        container.start()

    def main(self, page: ft.Page) -> None:
        self.page = page
        self._configure_page(page)
        ensure_app_schema()
        self.show_login()


def main() -> None:
    manager = Manager()
    ft.run(main=manager.main, assets_dir=".")


if __name__ == "__main__":
    main()
